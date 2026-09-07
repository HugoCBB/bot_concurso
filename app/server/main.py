import logging

from fastapi import FastAPI, Response, status
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from infra.db import async_session
from infra.redis_client import get_redis
from modules.config.config import setting
from modules.observability import init_sentry
from routes.contests_routes import route as contests_routes

logger = logging.getLogger(__name__)

init_sentry()

app = FastAPI(title="Bot de Concurso")

app.include_router(contests_routes, prefix="/api/contests", tags=["Contests"])


def _cors_config() -> tuple[list[str], bool]:
    """Resolve as origens permitidas e se credenciais podem ser enviadas.

    Origem coringa com allow_credentials=True e invalido por especificacao, e o
    Starlette passa a ecoar a Origin da requisicao quando ha cookie -- ou seja,
    qualquer site faria requisicao autenticada em nome do usuario. Hoje isso e
    inofensivo porque nao ha sessao; vira falha grave no dia em que houver login.
    """
    origins = [o.strip() for o in setting.cors_url.split(",") if o.strip()]

    if "*" in origins:
        logger.warning(
            "CORS_URL contem '*': credenciais desabilitadas. "
            "Defina as origens explicitamente antes de adicionar login."
        )
        return ["*"], False

    return origins, True


_origins, _allow_credentials = _cors_config()

app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins,
    allow_credentials=_allow_credentials,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
async def health():
    """Liveness: responde se o processo esta de pe."""
    return {"status": "ok"}


@app.get("/ready")
async def ready(response: Response):
    """Readiness: toca Postgres e Redis de verdade, e devolve 503 se algum falhar.

    O health check antigo devolvia {"status":"ok"} incondicionalmente, entao
    subia verde com o banco fora do ar e nenhum orquestrador conseguia decidir
    nada com ele.
    """
    checks = {}

    try:
        async with async_session() as session:
            await session.execute(text("SELECT 1"))
        checks["postgres"] = "ok"
    except Exception as e:
        checks["postgres"] = f"erro: {e}"

    try:
        redis = await get_redis()
        await redis.ping()
        checks["redis"] = "ok"
    except Exception as e:
        checks["redis"] = f"erro: {e}"

    tudo_ok = all(v == "ok" for v in checks.values())
    if not tudo_ok:
        response.status_code = status.HTTP_503_SERVICE_UNAVAILABLE
    return {"status": "ok" if tudo_ok else "degraded", "checks": checks}


@app.get("/")
async def root():
    """Raiz: mantida para compatibilidade com o health check antigo."""
    return {"status": "ok"}
