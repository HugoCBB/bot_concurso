"""Testes de integracao do repositorio contra um Postgres real.

Rodam apenas quando TEST_DATABASE_URL aponta para um banco descartavel ja
migrado. Sem banco, sao pulados -- nunca falham por ausencia de infraestrutura.

    docker run -d --name pg-test -e POSTGRES_PASSWORD=postgres \\
        -e POSTGRES_DB=concursos -p 55432:5432 postgres:16-alpine
    DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/concursos \\
        uv run alembic upgrade head
    TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/concursos \\
        uv run pytest tests/test_repository_integration.py
"""

import os
from datetime import date, timedelta

import pytest
import pytest_asyncio

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL", "")

pytestmark = [
    pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL nao definida"),
    pytest.mark.asyncio,
]

if TEST_DATABASE_URL:
    os.environ["DATABASE_URL"] = TEST_DATABASE_URL


@pytest_asyncio.fixture
async def banco_limpo():
    """Zera as tabelas antes de cada teste, preservando o schema migrado."""
    from sqlalchemy import text

    from infra.db import async_session

    async with async_session() as session:
        await session.execute(text("TRUNCATE contests, editais, scrape_runs RESTART IDENTITY CASCADE"))
        await session.commit()
    yield


def concurso(fim, urls=(), orgao="Prefeitura de Olinda", link="https://x.com/olinda"):
    """Monta o dict canonico que o pipeline entrega ao repositorio."""
    from modules.scraping.transform import make_fingerprint

    return {
        "fingerprint": make_fingerprint(orgao, link),
        "orgao": orgao,
        "uf": "PE",
        "info": "PE - Concurso",
        "cargo": "Professor",
        "nivel": "Superior",
        "data_limite": "01/10 a 20/10",
        "inscricao_inicio": date(2026, 10, 1),
        "inscricao_fim": fim,
        "link": link,
        "edital_urls": list(urls),
    }


async def test_prorrogacao_atualiza_a_linha_em_vez_de_duplicar(banco_limpo):
    """O comportamento que o bug de fingerprint impedia."""
    from modules.repository.contest_repository import get_all_contests, upsert_contest

    await upsert_contest(concurso(date(2026, 10, 20)))
    await upsert_contest(concurso(date(2026, 11, 30)))

    linhas = await get_all_contests()
    assert len(linhas) == 1
    assert linhas[0]["inscricao_fim"] == "2026-11-30"


async def test_documentos_sao_cumulativos(banco_limpo):
    """Reatribuir a colecao apagava e recriava tudo a cada rodada."""
    from modules.repository.contest_repository import get_all_contests, upsert_contest

    await upsert_contest(concurso(date(2026, 10, 20), urls=["s3://a.pdf"]))
    await upsert_contest(concurso(date(2026, 11, 30), urls=["s3://a.pdf", "s3://b.pdf"]))

    (linha,) = await get_all_contests()
    assert sorted(linha["edital_urls"]) == ["s3://a.pdf", "s3://b.pdf"]


async def test_coleta_vazia_nao_apaga_documentos_ja_conhecidos(banco_limpo):
    """O cenario que esta acontecendo hoje: a fonte parou de expor os links.

    Com delete-orphan, uma coleta que devolve lista vazia zerava os documentos
    do concurso. Como get_pdf_links passou a devolver [] em toda pagina, isso
    significa perder o acervo inteiro a cada execucao.
    """
    from modules.repository.contest_repository import get_all_contests, upsert_contest

    await upsert_contest(concurso(date(2026, 10, 20), urls=["s3://a.pdf", "s3://b.pdf"]))
    await upsert_contest(concurso(date(2026, 10, 20), urls=[]))

    (linha,) = await get_all_contests()
    assert sorted(linha["edital_urls"]) == ["s3://a.pdf", "s3://b.pdf"]


async def test_archive_expired_arquiva_sem_deletar(banco_limpo):
    """Substitui o cleanup_expired, que apagava linha e PDF."""
    from modules.repository.contest_repository import (
        archive_expired,
        get_all_contests,
        upsert_contest,
    )

    ontem = date.today() - timedelta(days=1)
    await upsert_contest(concurso(ontem, urls=["s3://velho.pdf"]))

    arquivados = await archive_expired()
    assert arquivados == 1

    assert await get_all_contests() == []

    todos = await get_all_contests(incluir_arquivados=True)
    assert len(todos) == 1
    assert todos[0]["situacao"] == "encerrado"
    assert todos[0]["edital_urls"] == ["s3://velho.pdf"]


async def test_prazo_indeterminado_nunca_e_arquivado(banco_limpo):
    """Suspenso e A definir nao sao vencidos."""
    from modules.repository.contest_repository import archive_expired, upsert_contest

    dado = concurso(None)
    dado["data_limite"] = "Suspenso"
    await upsert_contest(dado)

    assert await archive_expired() == 0


async def test_reabertura_desarquiva(banco_limpo):
    """Concurso que volta a ter prazo futuro sai do arquivo."""
    from modules.repository.contest_repository import (
        archive_expired,
        get_all_contests,
        upsert_contest,
    )

    await upsert_contest(concurso(date.today() - timedelta(days=1)))
    await archive_expired()
    assert await get_all_contests() == []

    await upsert_contest(concurso(date.today() + timedelta(days=30)))

    (linha,) = await get_all_contests()
    assert linha["situacao"] == "aberto"


async def test_ordenacao_e_cronologica_e_nulos_vao_para_o_fim(banco_limpo):
    """Antes era ORDER BY sobre VARCHAR: '02/01' vinha antes de '15/12'."""
    from modules.repository.contest_repository import get_all_contests, upsert_contest

    await upsert_contest(concurso(date(2026, 12, 15), orgao="Dezembro", link="https://x.com/dez"))
    await upsert_contest(concurso(date(2027, 1, 2), orgao="Janeiro", link="https://x.com/jan"))
    sem_prazo = concurso(None, orgao="Sem Prazo", link="https://x.com/sem")
    sem_prazo["data_limite"] = "A definir"
    await upsert_contest(sem_prazo)

    linhas = await get_all_contests()
    assert [l["orgao"] for l in linhas] == ["Dezembro", "Janeiro", "Sem Prazo"]
