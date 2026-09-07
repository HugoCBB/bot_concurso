.PHONY: help up down build logs logs-worker logs-api logs-front \
        scrape scrape-native migrate psql refresh test test-integration ps

# Um comando so: sobe banco, cache, migracoes, API, worker e frontend.
up:
	docker compose up -d --build
	@echo ""
	@echo "  API      http://localhost:8000/docs"
	@echo "  Frontend http://localhost:3000"
	@echo ""
	@echo "  Colete os concursos com: make scrape"

down:
	docker compose down

build:
	docker compose build

ps:
	docker compose ps

# O COMANDO DA COLETA. Roda as tres fontes (PCI, Querido Diario e DOU) num
# container descartavel e mostra o log ate terminar. Precisa da stack de pe.
scrape:
	docker compose run --rm scraper

# Mesma coleta, rodando na maquina em vez do container. Exige `uv` e app/.env.
scrape-native:
	cd app && uv run python -m modules.workers.run_discovery_job

# Enfileira a coleta no worker em vez de rodar aqui (nao bloqueia o terminal).
refresh:
	@test -n "$(ADMIN_API_KEY)" || (echo "defina ADMIN_API_KEY=... antes"; exit 1)
	curl -fsS -X POST -H "X-API-Key: $(ADMIN_API_KEY)" http://localhost:8000/api/contests/refresh

migrate:
	docker compose run --rm migrate

psql:
	docker compose exec postgres psql -U postgres -d concursos

logs:
	docker compose logs -f

logs-worker:
	docker compose logs -f worker

logs-api:
	docker compose logs -f api

logs-front:
	docker compose logs -f frontend

test:
	cd app && uv run pytest -q

test-integration:
	docker run -d --rm --name pg-test -e POSTGRES_PASSWORD=postgres \
		-e POSTGRES_DB=concursos -p 55432:5432 postgres:16-alpine
	sleep 5
	cd app && DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/concursos \
		uv run alembic upgrade head
	cd app && TEST_DATABASE_URL=postgresql+psycopg://postgres:postgres@localhost:55432/concursos \
		uv run pytest -q; \
		status=$$?; docker stop pg-test >/dev/null; exit $$status

help:
	@echo "  make up          sobe tudo (banco, API, worker, frontend)"
	@echo "  make scrape      roda a coleta das 3 fontes agora"
	@echo "  make down        derruba tudo"
	@echo "  make logs        acompanha os logs"
	@echo "  make psql        abre o banco"
	@echo "  make test        roda os testes"
