from typing import Annotated

from .middleware.contests_middleware import require_admin

from fastapi import APIRouter, Depends, HTTPException, Query, status

from infra.arq_client import get_arq_pool
from infra.redis_client import get_redis
from modules.config.config import setting
from modules.repository import contest_repository as repo
from modules.schemas.contest import (
    ContestOut,
    FiltrosDisponiveis,
    PaginaContests,
    Resumo,
    PaginaContestsRequest
)

route = APIRouter()

SCRAPE_LOCK_KEY = "lock:discovery"



@route.get("/", response_model=PaginaContests)
async def listar_contests(
    req: Annotated[PaginaContestsRequest, Query()]
):
    """Lista concursos com filtro e paginacao feitos no banco."""
    return await repo.buscar_contests(
        uf=req.uf,
        situacao=req.situacao,
        source=req.source,
        nivel=req.nivel,
        q=req.q,
        incluir_arquivados=req.incluir_arquivados,
        page=req.page,
        size=req.size,
    )


@route.get("/filtros", response_model=FiltrosDisponiveis)
async def listar_filtros():
    """Valores presentes no banco, para a interface nao oferecer filtro vazio."""
    return await repo.filtros_disponiveis()


@route.get("/resumo", response_model=Resumo)
async def obter_resumo():
    """Numeros gerais da base, para a tela inicial."""
    return await repo.resumo()


@route.get("/{contest_id}", response_model=ContestOut)
async def obter_contest(contest_id: int):
    """Detalhe de um concurso, com seus documentos."""
    contest = await repo.get_contest(contest_id)

    if contest is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Concurso nao encontrado.")

    return contest


@route.post("/refresh", status_code=202, dependencies=[Depends(require_admin)])
async def trigger_refresh():
    """Enfileira uma execucao da descoberta multi-fonte, no maximo uma por vez.

    O lock no Redis torna a rota idempotente na janela do job: chamadas
    concorrentes recebem 409 em vez de empilharem execucoes duplicadas.
    """
    redis = await get_redis()
    adquiriu = await redis.set(SCRAPE_LOCK_KEY, "1", ex=setting.scrape_lock_ttl, nx=True)

    if not adquiriu:
        ttl = await redis.ttl(SCRAPE_LOCK_KEY)
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Ja existe uma coleta em andamento. Tente em {max(ttl, 0)}s.",
        )

    pool = await get_arq_pool()
    job = await pool.enqueue_job("discover_contests")
    return {"status": "enqueued", "job_id": job.job_id if job else None}
