"""Testes do download paralelo de documentos.

Preservam as garantias do pipeline original: concorrencia limitada por semaforo
e isolamento de falha por documento.
"""

import asyncio

import pytest

from modules import documents
from modules.documents import Documento, ResultadoDownload, baixar_documentos


@pytest.mark.asyncio
async def test_baixa_em_paralelo_e_nao_em_serie():
    """Cinco downloads de 100ms devem levar ~100ms, nao ~500ms."""
    async def fake(url, orgao, max_retries=3):
        await asyncio.sleep(0.1)
        return f"s3://{url}"

    documents.download_pdf = fake
    docs = [Documento(url=f"http://x/{i}.pdf", orgao="Orgao") for i in range(5)]

    inicio = asyncio.get_event_loop().time()
    resultado = await baixar_documentos(docs, concorrencia=5)
    decorrido = asyncio.get_event_loop().time() - inicio

    assert len(resultado.s3_urls) == 5
    assert decorrido < 0.3, f"levou {decorrido:.2f}s: rodou em serie"


@pytest.mark.asyncio
async def test_semaforo_limita_a_concorrencia():
    """O limite existe para nao martelar o servidor de origem."""
    simultaneos = 0
    pico = 0

    async def fake(url, orgao, max_retries=3):
        nonlocal simultaneos, pico
        simultaneos += 1
        pico = max(pico, simultaneos)
        await asyncio.sleep(0.05)
        simultaneos -= 1
        return f"s3://{url}"

    documents.download_pdf = fake
    docs = [Documento(url=f"http://x/{i}.pdf", orgao="Orgao") for i in range(20)]

    await baixar_documentos(docs, concorrencia=3)

    assert pico <= 3, f"pico de {pico} downloads simultaneos, limite era 3"


@pytest.mark.asyncio
async def test_um_documento_quebrado_nao_derruba_o_lote():
    """Isolamento de falha: o resto do lote precisa chegar ao S3."""
    async def fake(url, orgao, max_retries=3):
        if "quebrado" in url:
            raise RuntimeError("404 na origem")
        return f"s3://{url}"

    documents.download_pdf = fake
    docs = [
        Documento(url="http://x/ok1.pdf", orgao="A"),
        Documento(url="http://x/quebrado.pdf", orgao="A"),
        Documento(url="http://x/ok2.pdf", orgao="B"),
    ]

    resultado = await baixar_documentos(docs)

    assert len(resultado.s3_urls) == 2
    assert len(resultado.falhas) == 1
    assert resultado.falhas[0][0] == "http://x/quebrado.pdf"
    assert resultado.total == 3


@pytest.mark.asyncio
async def test_lote_vazio_nao_quebra():
    assert await baixar_documentos([]) == ResultadoDownload(s3_urls=[], falhas=[])


@pytest.mark.asyncio
async def test_falha_e_reportada_com_a_excecao_original():
    """Sem isso, "sumiu um documento" vira investigacao as cegas."""
    async def fake(url, orgao, max_retries=3):
        raise ValueError("magic number ausente")

    documents.download_pdf = fake
    resultado = await baixar_documentos([Documento(url="http://x/a.pdf", orgao="A")])

    assert isinstance(resultado.falhas[0][1], ValueError)
    assert "magic number" in str(resultado.falhas[0][1])
