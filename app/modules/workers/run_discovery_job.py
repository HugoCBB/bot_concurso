"""CLI da descoberta multi-fonte: `python -m modules.workers.run_discovery_job`."""

import asyncio
import logging
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", ".."))

from modules.workers.discovery import run_discovery

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

if __name__ == "__main__":
    resultado = asyncio.run(run_discovery())
    print(resultado)
