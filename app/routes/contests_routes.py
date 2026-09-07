import secrets
from typing import Optional

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status

from infra.arq_client import get_arq_pool
from infra.redis_client import get_redis
from modules.config.config import setting
from modules.repository import contest_repository as repo
from modules.schemas.contest import (
    ContestOut,
    FiltrosDisponiveis,
    PaginaContests,
    Resumo,
)

route = APIRouter()

SCRAPE_LOCK_KEY = "lock:discovery"


async def require_admin(x_api_key: str = Header(default="")) -> None:
    """Protege as rotas administrativas.

    Sem ADMIN_API_KEY configurada a rota fica indisponivel em vez de aberta:
    antes, qualquer um na internet enfileirava jobs longos de coleta, e com
    max_jobs=1 bastava um script para entupir a fila e travar a atualizacao.
    """
    if not setting.admin_api_key:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="ADMIN_API_KEY nao configurada.",
        )

    if not secrets.compare_digest(x_api_key, setting.admin_api_key):
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Chave invalida.")


@route.get("/", response_model=PaginaContests)
async def listar_contests(
    uf: Optional[str] = Query(None, min_length=2, max_length=2, description="Sigla do estado"),
    situacao: Optional[str] = Query(None, description="aberto, encerrado, suspenso, a_definir"),
    source: Optional[str] = Query(None, description="pci, querido_diario, dou"),
    nivel: Optional[str] = Query(None, description="Escolaridade exigida"),
    q: Optional[str] = Query(None, min_length=2, description="Busca em orgao, cargo e info"),
    incluir_arquivados: bool = Query(False),
    page: int = Query(1, ge=1),
    size: int = Query(20, ge=1, le=100),
):
    """Lista concursos com filtro e paginacao feitos no banco."""
    return await repo.buscar_contests(
        uf=uf,
        situacao=situacao,
        source=source,
        nivel=nivel,
        q=q,
        incluir_arquivados=incluir_arquivados,
        page=page,
        size=size,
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
