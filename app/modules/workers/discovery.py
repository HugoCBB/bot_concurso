"""Job de descoberta multi-fonte.

Percorre as fontes registradas, persiste o que cada uma encontrou e registra os
contadores de cada execucao. Substitui o pipeline de fonte unica: adicionar uma
fonte nao mexe aqui, basta registra-la em modules/sources.
"""

import logging
from datetime import date
from typing import Dict, List, Optional

from infra.redis_client import save_contests
from modules.observability import (
    checar_queda_de_volume,
    finish_run,
    init_sentry,
    start_run,
)
from modules.repository.contest_repository import (
    archive_expired,
    get_all_contests,
    upsert_contest,
)
from modules.documents import Documento, baixar_documentos
from modules.sources.base import SOURCES, CONFIANCA_BAIXA, RawContest, get_adapter

import modules.sources.dou_inlabs  # noqa: F401  registra a fonte
import modules.sources.pci  # noqa: F401  registra a fonte
import modules.sources.querido_diario  # noqa: F401  registra a fonte

from modules.sources.dou_inlabs import CredenciaisAusentes

logger = logging.getLogger(__name__)

FONTES_PADRAO = ("pci", "querido_diario", "dou")


async def coletar_fonte(
    nome: str,
    dia: Optional[date] = None,
    baixar_docs: bool = False,
    **kwargs,
) -> Dict:
    """Roda uma fonte, persiste o resultado e devolve os contadores.

    Cada fonte tem sua propria linha em scrape_runs: um Querido Diario saudavel
    nao pode mascarar um DOU quebrado na serie historica de volume.

    `baixar_docs` arquiva os documentos em paralelo. Fica desligado por padrao
    porque hoje as fontes so expoem o diario municipal INTEIRO, e guardar 600
    jornais completos por rodada e custo sem retorno. Liga quando a busca for
    dirigida (Fase 3: so os concursos que algum usuario acompanha).
    """
    run_id = await start_run(nome)

    encontrados: List[RawContest] = []
    salvos = 0
    erros = 0
    documentos = 0
    ok = False

    try:
        adapter = get_adapter(nome, **kwargs)
        encontrados = await adapter.discover(dia)
    except CredenciaisAusentes as e:
        logger.warning("Fonte %s pulada: %s", nome, e)
        await finish_run(run_id, ok=False, observacao=f"pulada: {e}")
        return {"fonte": nome, "listados": 0, "salvos": 0, "erros": 0, "ok": False, "pulada": True}

    try:
        for raw in encontrados:
            try:
                if await upsert_contest(raw.to_canonical()):
                    salvos += 1
            except Exception as e:
                erros += 1
                logger.error("Falha ao salvar %s de %s: %s", raw.external_id, nome, e)

        if baixar_docs:
            documentos += await _arquivar_documentos(encontrados)

        ok = True
    except Exception as e:
        erros += 1
        logger.exception("Fonte %s falhou: %s", nome, e)
    finally:
        baixa_confianca = sum(1 for r in encontrados if r.confianca == CONFIANCA_BAIXA)
        observacao = None
        if baixa_confianca:
            observacao = (
                f"{baixa_confianca} eventos com confianca baixa; "
                f"precisam do texto integral para confirmacao."
            )

        await finish_run(
            run_id,
            listados=len(encontrados),
            salvos=salvos,
            documentos=documentos,
            erros=erros,
            ok=ok,
            observacao=observacao,
        )

        if ok:
            await checar_queda_de_volume(nome, len(encontrados))

    return {
        "fonte": nome,
        "listados": len(encontrados),
        "salvos": salvos,
        "documentos": documentos,
        "erros": erros,
        "ok": ok,
    }


async def _arquivar_documentos(encontrados: List[RawContest]) -> int:
    """Baixa em paralelo os documentos que a fonte expoe e devolve quantos subiram."""
    documentos = [
        Documento(url=r.documento_url, orgao=r.orgao)
        for r in encontrados
        if r.documento_url
    ]
    if not documentos:
        return 0

    resultado = await baixar_documentos(documentos)
    return len(resultado.s3_urls)


async def run_discovery(fontes: Optional[tuple] = None, dia: Optional[date] = None) -> Dict:
    """Executa a descoberta em todas as fontes pedidas.

    As fontes rodam em sequencia de proposito: sao poucas, cada uma leva
    segundos, e uma falha isolada fica obvia no log em vez de se perder num
    gather. Paralelizar aqui otimizaria o que nao e gargalo.

    O arquivamento vem DEPOIS da coleta: as fontes trazem concursos ja vencidos
    (a listagem do PCI inclui certames recem-encerrados), e arquivar antes
    deixaria esses vencidos aparecendo na primeira pagina ate a rodada seguinte.
    """
    init_sentry()

    fontes = fontes or FONTES_PADRAO
    desconhecidas = [f for f in fontes if f not in SOURCES]
    if desconhecidas:
        raise KeyError(f"Fontes nao registradas: {desconhecidas}. Registradas: {sorted(SOURCES)}")

    resultados = [await coletar_fonte(nome, dia) for nome in fontes]

    arquivados = await archive_expired()

    await save_contests(await get_all_contests())

    total_salvos = sum(r["salvos"] for r in resultados)
    logger.info(
        "Descoberta concluida: %d salvos de %d fontes, %d arquivados.",
        total_salvos, len(resultados), arquivados,
    )

    return {"arquivados": arquivados, "total_salvos": total_salvos, "fontes": resultados}
