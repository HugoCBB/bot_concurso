import logging
import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..', '..'))

from arq import cron

from infra.arq_client import redis_settings
from modules.config.config import setting
from modules.workers.discovery import run_discovery

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger(__name__)


async def discover_contests(ctx: dict) -> dict:
    """arq task: descoberta multi-fonte (Querido Diario e, com credencial, INLABS)."""
    logger.info("Starting discover_contests (job %s)", ctx.get("job_id"))
    resultado = await run_discovery()
    logger.info("discover_contests done: %s", resultado)
    return resultado


class WorkerSettings:
    """arq worker entrypoint: `arq modules.workers.worker_settings.WorkerSettings`.

    O cron do arq NAO aceita timezone: ele usa o fuso do processo. Por isso o
    compose define TZ=America/Sao_Paulo nos servicos -- assim SCRAPE_HORA=8
    significa 8h de Brasilia, e nao 8h UTC (que seriam 5h da manha aqui).
    """

    functions = [discover_contests]
    redis_settings = redis_settings
    cron_jobs = [
        cron(discover_contests, hour={setting.scrape_hora}, minute=0),
    ]
    max_jobs = 1          
    job_timeout = 60 * 30 
