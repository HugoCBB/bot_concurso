"""Download paralelo e armazenamento de documentos de edital.

Mantem o desenho do pipeline original -- pool de workers com semaforo limitando
os downloads simultaneos e isolamento de falha por documento -- mas desacoplado
da fonte: serve para buscar o documento na ORIGEM oficial (site da banca, do
orgao, ou o diario do Querido Diario), nao so de um portal especifico.

Nao coleta PDFs de agregador: o robots.txt do PCI proibe `/*.pdf` e o site os
serve atras de Cloudflare Turnstile.
"""

import asyncio
import logging
from dataclasses import dataclass
from typing import List, Optional, Sequence

import httpx
from slugify import slugify

from infra.s3_client import get_s3_client
from modules.config.config import setting

logger = logging.getLogger(__name__)

MAX_PDF_BYTES = 64 * 1024 * 1024
MAGIC_PDF = b"%PDF-"

_s3 = None


def s3():
    """Cliente S3 preguicoso, criado no primeiro uso e nao no import."""
    global _s3
    if _s3 is None:
        _s3 = get_s3_client()
    return _s3


async def download_pdf(url: str, orgao: str, max_retries: int = 3) -> str:
    """Baixa um PDF com retry e sobe para o S3, devolvendo a URL armazenada."""
    filename = f"{slugify(orgao)}/{slugify(url.split('/')[-1].replace('.pdf', ''))}.pdf"

    ultima: Optional[Exception] = None
    for tentativa in range(1, max_retries + 1):
        try:
            conteudo = await fetch_pdf(url)
            await upload_to_s3(filename, conteudo)
            return f"{setting.s3_endpoint}/{setting.s3_bucket}/{filename}"
        except Exception as e:
            ultima = e
            if tentativa < max_retries:
                espera = 2 ** (tentativa - 1)
                logger.warning(
                    "Falha ao baixar %s (tentativa %d/%d): %s. Retentando em %ds",
                    url, tentativa, max_retries, e, espera,
                )
                await asyncio.sleep(espera)

    raise ultima


async def fetch_pdf(url: str) -> bytes:
    """Baixa em streaming, com teto de tamanho e validacao do magic number.

    Sem isso, um servidor que responde HTML de erro com Content-Type de PDF, ou
    um anexo escaneado de centenas de MB, entra inteiro na memoria do worker e
    vai parar no S3 como se fosse um edital valido.
    """
    async with httpx.AsyncClient(timeout=30, follow_redirects=True) as client:
        async with client.stream("GET", url) as resposta:
            resposta.raise_for_status()

            buffer = bytearray()
            async for chunk in resposta.aiter_bytes():
                buffer.extend(chunk)
                if len(buffer) > MAX_PDF_BYTES:
                    raise ValueError(f"PDF excede {MAX_PDF_BYTES} bytes: {url}")

    if not bytes(buffer).startswith(MAGIC_PDF):
        raise ValueError(f"Conteudo nao e um PDF (magic number ausente): {url}")

    return bytes(buffer)


async def upload_to_s3(filename: str, conteudo: bytes) -> None:
    """Sobe o objeto para o bucket configurado."""
    loop = asyncio.get_event_loop()
    await loop.run_in_executor(
        None,
        lambda: s3().put_object(
            Bucket=setting.s3_bucket,
            Key=filename,
            Body=conteudo,
            ContentType="application/pdf",
        ),
    )


def s3_key_from_url(s3_url: str) -> str:
    """Recupera a chave do objeto a partir da URL armazenada."""
    return s3_url.split(f"/{setting.s3_bucket}/", 1)[-1]


MAX_DOWNLOADS_SIMULTANEOS = 5


@dataclass(frozen=True)
class Documento:
    """Um documento a baixar, com o orgao que da nome a pasta no bucket."""

    url: str
    orgao: str


@dataclass
class ResultadoDownload:
    """O que saiu de um lote: o que subiu e o que falhou, sem perder nenhum."""

    s3_urls: List[str]
    falhas: List[tuple]

    @property
    def total(self) -> int:
        return len(self.s3_urls) + len(self.falhas)


async def baixar_documentos(
    documentos: Sequence[Documento],
    concorrencia: int = MAX_DOWNLOADS_SIMULTANEOS,
) -> ResultadoDownload:
    """Baixa e arquiva varios documentos em paralelo, com concorrencia limitada.

    O semaforo existe para nao martelar o servidor de origem: um scraper que
    dispara 600 downloads simultaneos e indistinguivel de um ataque e e o
    caminho mais curto para tomar bloqueio de IP.

    Uma falha isolada nao derruba o lote: cada documento e reportado
    separadamente em `falhas`, com a excecao que o quebrou.
    """
    if not documentos:
        return ResultadoDownload(s3_urls=[], falhas=[])

    sem = asyncio.Semaphore(concorrencia)

    async def um(doc: Documento):
        async with sem:
            return await download_pdf(doc.url, doc.orgao)

    resultados = await asyncio.gather(
        *[um(d) for d in documentos], return_exceptions=True
    )

    s3_urls = []
    falhas = []
    for doc, resultado in zip(documentos, resultados):
        if isinstance(resultado, Exception):
            logger.error("Falha no documento %s (%s): %s", doc.url, doc.orgao, resultado)
            falhas.append((doc.url, resultado))
        elif resultado:
            s3_urls.append(resultado)

    logger.info(
        "Documentos: %d baixados, %d falharam (concorrencia %d).",
        len(s3_urls), len(falhas), concorrencia,
    )

    return ResultadoDownload(s3_urls=s3_urls, falhas=falhas)
