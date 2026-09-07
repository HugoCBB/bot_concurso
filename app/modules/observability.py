"""Sentry e a serie historica de execucoes do scraping."""

import logging
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy import select, text

from infra.db import async_session
from modules.config.config import setting
from modules.models.contest import ScrapeRun

logger = logging.getLogger(__name__)

_sentry_pronto = False


def init_sentry() -> bool:
    """Inicializa o Sentry se houver DSN configurado. Idempotente.

    O sentry-sdk ja estava declarado nas dependencias e nunca era importado,
    entao nenhuma excecao de producao chegava a lugar nenhum.
    """
    global _sentry_pronto

    if _sentry_pronto or not setting.sentry_dsn:
        return _sentry_pronto

    try:
        import sentry_sdk

        sentry_sdk.init(
            dsn=setting.sentry_dsn,
            environment=setting.environment,
            traces_sample_rate=0.1,
        )
        _sentry_pronto = True
        logger.info("Sentry inicializado (env=%s).", setting.environment)
    except Exception as e:
        logger.error("Falha ao inicializar o Sentry: %s", e)

    return _sentry_pronto


def alerta(mensagem: str, **contexto) -> None:
    """Registra um alerta operacional no log e no Sentry."""
    logger.error("%s | %s", mensagem, contexto)

    if not _sentry_pronto:
        return

    try:
        import sentry_sdk

        with sentry_sdk.push_scope() as scope:
            for chave, valor in contexto.items():
                scope.set_extra(chave, valor)
            sentry_sdk.capture_message(mensagem, level="error")
    except Exception as e:
        logger.error("Falha ao enviar alerta ao Sentry: %s", e)


async def start_run(source: str) -> int:
    """Abre uma execucao e devolve seu id."""
    async with async_session() as session:
        run = ScrapeRun(source=source)
        session.add(run)
        await session.commit()
        return run.id


async def finish_run(
    run_id: int,
    listados: int = 0,
    salvos: int = 0,
    documentos: int = 0,
    erros: int = 0,
    arquivados: int = 0,
    ok: bool = False,
    observacao: Optional[str] = None,
) -> None:
    """Fecha a execucao com os contadores medidos."""
    async with async_session() as session:
        run = await session.get(ScrapeRun, run_id)
        if run is None:
            logger.warning("ScrapeRun %s nao encontrado ao finalizar.", run_id)
            return

        run.finished_at = datetime.now(timezone.utc)
        run.listados = listados
        run.salvos = salvos
        run.documentos = documentos
        run.erros = erros
        run.arquivados = arquivados
        run.ok = ok
        run.observacao = observacao
        await session.commit()


async def mediana_recente(source: str, dias: int = 7) -> Optional[float]:
    """Mediana de itens listados nas execucoes bem-sucedidas dos ultimos dias."""
    corte = datetime.now(timezone.utc) - timedelta(days=dias)

    async with async_session() as session:
        result = await session.execute(
            text(
                """
                SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY listados)
                  FROM scrape_runs
                 WHERE source = :source
                   AND ok IS TRUE
                   AND started_at >= :corte
                """
            ),
            {"source": source, "corte": corte},
        )
        return result.scalar()


async def checar_queda_de_volume(source: str, listados: int) -> None:
    """Alerta quando o volume desaba frente a mediana recente.

    Este e o unico detector do modo de falha dominante deste sistema: o site
    muda de layout, o job termina OK e grava zero. Teste mockado nunca pega isso.
    """
    mediana = await mediana_recente(source)

    if not mediana:
        return

    limite = mediana * (1 - setting.scrape_drop_threshold)
    if listados < limite:
        alerta(
            f"Queda de volume no scraping de {source}",
            listados=listados,
            mediana_7d=round(mediana, 1),
            limite=round(limite, 1),
            queda_pct=round((1 - listados / mediana) * 100, 1),
        )
