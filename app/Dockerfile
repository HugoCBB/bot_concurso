FROM python:3.14-slim AS builder

# Versao fixa: `latest` muda a cada release e obriga a baixar a imagem de novo
# a cada build, quebrando o build reproduzivel. Atualize de proposito.
COPY --from=ghcr.io/astral-sh/uv:0.13.6 /uv /bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /app

# uv.lock e a UNICA fonte de verdade das dependencias. Antes havia tambem um
# requirements.txt, e foi a deriva entre os dois que derrubou o worker quando
# selectolax entrou pelo uv e nao chegou ao requirements.
COPY pyproject.toml uv.lock ./

RUN uv sync --frozen --no-dev --no-install-project


FROM python:3.14-slim

COPY --from=builder /opt/venv /opt/venv

WORKDIR /app
COPY . .

ENV PATH="/opt/venv/bin:$PATH" \
    PYTHONUNBUFFERED=1

RUN useradd --create-home --uid 1000 app && chown -R app:app /app
USER app

EXPOSE 8000

CMD ["uvicorn", "server.main:app", "--host", "0.0.0.0", "--port", "8000"]
