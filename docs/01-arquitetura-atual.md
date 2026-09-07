# 01 — Arquitetura Atual (as-is)

> Documentação do sistema **como ele é hoje**, na commit `5ad3106`.
> Para onde ele precisa ir, veja [02-arquitetura-alvo.md](./02-arquitetura-alvo.md) e [03-pontos-de-melhoria.md](./03-pontos-de-melhoria.md).

## 1. Em uma frase

Um **pipeline de coleta** que raspa a listagem de concursos abertos do `pciconcursos.com.br`, baixa os PDFs dos editais para o S3, grava os metadados no Postgres e expõe a lista inteira por uma API FastAPI de duas rotas, com o Redis como cache.

Hoje é um **bot com API**, não um produto: não há usuário, sessão, busca, filtro nem permissão. Todo mundo que chama a API recebe exatamente a mesma lista.

## 2. Componentes

| Componente | Onde vive | Papel | Entrada |
| --- | --- | --- | --- |
| **API** | `app/server/main.py` | Serve a lista de concursos e enfileira jobs | `uvicorn server.main:app` (:8000) |
| **Worker** | `app/modules/workers/worker_settings.py` | Executa o scraping por cron (0/6/12/18h) e sob demanda | `arq modules.workers.worker_settings.WorkerSettings` |
| **CLI one-off** | `app/modules/workers/run_job.py` | Roda o pipeline uma vez, sem fila | `python -m modules.workers.run_job` |
| **CI cron** | `.github/workflows/fetch_contests.yaml` | Caminho alternativo de execução (diário, 08:00 UTC) | GitHub Actions |
| **Postgres** | `app/infra/db.py` | Fonte de verdade: `contests`, `editais` | SQLAlchemy async + psycopg3 |
| **Redis** | `app/infra/redis_client.py` + `arq_client.py` | Cache da listagem **e** fila do arq | `contest:list` (TTL 25h) |
| **S3** | `app/infra/s3_client.py` | Armazena os PDFs dos editais | boto3, signature v4 |
| **Playwright/Firefox** | `app/modules/scraping/extraction.py` | Navegador headless da coleta | 1 browser por job |

Há **três** entrypoints que rodam o mesmo `run_scraping()`: o worker arq, o CLI e o GitHub Actions.

## 3. Diagrama de componentes

```mermaid
graph TB
    subgraph externo["Mundo externo"]
        PCI["pciconcursos.com.br<br/>(única fonte)"]
        PDFS["PDFs dos editais<br/>(sites dos órgãos)"]
    end

    subgraph app["Aplicação"]
        API["API FastAPI<br/>server/main.py<br/>:8000"]
        WORKER["Worker arq<br/>cron 0/6/12/18h"]
        CLI["CLI run_job.py"]
        GHA["GitHub Actions<br/>cron 08:00 UTC"]
        PIPE["run_scraping()<br/>workers/pipeline.py"]
    end

    subgraph dados["Persistência"]
        PG[("Postgres<br/>contests + editais<br/>fonte de verdade")]
        RD[("Redis<br/>cache: contest:list<br/>+ fila arq")]
        S3[("S3<br/>PDFs")]
    end

    CLIENTE["Cliente HTTP"] -->|"GET /api/contests/"| API
    CLIENTE -->|"POST /refresh (sem auth)"| API
    API -->|"enqueue_job"| RD
    RD -->|"consome job"| WORKER

    WORKER --> PIPE
    CLI --> PIPE
    GHA --> PIPE

    PIPE -->|"Playwright"| PCI
    PIPE -->|"httpx GET"| PDFS
    PIPE -->|"upsert por fingerprint"| PG
    PIPE -->|"put_object / delete_object"| S3
    PIPE -->|"SET contest:list"| RD

    API -->|"1º: lê cache"| RD
    API -->|"2º: fallback"| PG
```

## 4. Fluxo de um job de scraping

O coração do sistema é `run_scraping()` em `app/modules/workers/pipeline.py:60`. É um **producer/consumer** com `asyncio.Queue`: 1 produtor, 5 consumidores (`WORKER_COUNT = 5`) e um semáforo de 5 páginas simultâneas (`MAX_CONCURRENT_PAGES = 5`).

```mermaid
sequenceDiagram
    participant J as run_scraping()
    participant C as cleanup_expired()
    participant P as get_contest() [producer]
    participant Q as asyncio.Queue
    participant W as consumer × 5
    participant S3 as S3
    participant PG as Postgres
    participant RD as Redis

    J->>C: 1. limpeza
    C->>PG: SELECT * FROM contests (tudo em memória)
    C->>C: filtra data_limite < now (em Python)
    C->>S3: delete_object de cada PDF vencido
    C->>PG: DELETE dos concursos vencidos

    J->>J: 2. playwright.firefox.launch(headless)

    par Producer
        P->>P: goto pciconcursos.com.br/concursos/
        P->>P: locator("div .da, .ea, .na") → inner_text + data-url
        P->>P: clean_contest() → parse, UF, cargo, nível, data, fingerprint, dedupe
        P->>P: sort por parse_date_for_sorting
        P->>Q: put(contest) × N
        P->>Q: put(None) × 5 (sentinelas)
    and Consumers (×5)
        loop até receber None
            W->>Q: get()
            W->>W: browser.new_page()
            W->>W: get_pdf_links → locator(".pdf a")[href$=.pdf]
            W->>S3: download_pdf (httpx, retry 3× backoff 2ⁿ) → put_object
            W->>PG: upsert_contest (SELECT by fingerprint → INSERT/UPDATE)
        end
    end

    J->>J: 3. browser.close()
    J->>PG: 4. get_all_contests()
    J->>RD: 5. SET contest:list = JSON completo (TTL 25h)
```

### Etapas em detalhe

1. **`cleanup_expired()`** (`pipeline.py:35`) — carrega **todos** os concursos, filtra em Python quem tem `data_limite` no passado, apaga os PDFs do S3 e depois as linhas do Postgres. É destrutivo: o histórico some.
2. **Producer `get_contest()`** (`extraction.py:20`) — abre a listagem, extrai texto + `data-url` de cada card, normaliza em `clean_contest()`, ordena por prazo e empurra na fila. No fim, enfileira uma sentinela `None` por consumidor.
3. **Consumers** (`pipeline.py:20`) — cada um pega um concurso, abre uma página nova, colhe os links `.pdf`, baixa em paralelo com retry, sobe para o S3 e faz o **upsert imediato** (salvamento incremental: um crash no meio não perde o que já foi feito).
4. **Refresh do cache** — no fim, relê tudo do Postgres e regrava a chave `contest:list` inteira no Redis.

### Isolamento de falhas

`process_contest()` (`extraction.py:50`) envolve tudo num `try/except` e devolve `None` em caso de erro — um concurso quebrado é logado e ignorado, não derruba o job. Os downloads usam `asyncio.gather(..., return_exceptions=True)`, então um PDF ruim não invalida os outros do mesmo concurso.

## 5. Fluxo das rotas da API

```mermaid
flowchart TD
    A["GET /api/contests/"] --> B{"Redis tem<br/>contest:list?"}
    B -->|sim| C["json.loads da lista inteira"]
    B -->|não| D["get_all_contests() no Postgres"]
    D --> E["save_contests() reaquece o Redis"]
    E --> C
    C --> F["fastapi_pagination.paginate()<br/>fatia em memória"]
    F --> G["Page[dict]"]

    H["POST /api/contests/refresh"] --> I["get_arq_pool()"]
    I --> J["enqueue_job('scrape_contests')"]
    J --> K["202 {status, job_id}"]
```

| Método | Rota | Arquivo | Auth |
| --- | --- | --- | --- |
| `GET` | `/api/contests/` | `routes/contests_routes.py:9` | ❌ nenhuma |
| `POST` | `/api/contests/refresh` | `routes/contests_routes.py:19` | ❌ nenhuma |
| `GET` | `/` | `server/main.py:23` | ❌ nenhuma (health falso: sempre `ok`) |

## 6. Modelo de dados

```mermaid
erDiagram
    CONTESTS ||--o{ EDITAIS : "possui (CASCADE)"

    CONTESTS {
        int id PK
        varchar(32) fingerprint UK "sha256(orgao|link|data)[:16]"
        varchar(50) source "default 'pciconcursos'"
        varchar(255) orgao
        varchar(255) info "'UF - texto'"
        varchar(255) cargo
        varchar(100) nivel
        varchar(50) data_limite "TEXTO, não date!"
        varchar(1024) link
        timestamptz created_at
        timestamptz updated_at
    }

    EDITAIS {
        int id PK
        int contest_id FK
        varchar(1024) s3_url
        timestamptz created_at
    }
```

Índices existentes (`migrations/versions/0001_initial.py`): `ix_contests_fingerprint` (único), `ix_contests_source`, `ix_editais_contest_id`. Nada mais — não há índice para busca, filtro por UF, por nível ou por prazo.

### Idempotência

`make_fingerprint()` (`transform.py:68`) gera `sha256(orgao|link|data_limite)[:16]`. O upsert é por fingerprint, então rodar o job N vezes é seguro. **Mas**: se o site corrigir a grafia do órgão ou o prazo mudar, o fingerprint muda e nasce um **registro duplicado** — o antigo só some quando vence.

## 7. Normalização dos dados (`transform.py`)

```mermaid
flowchart LR
    A["texto bruto do card<br/>+ data-url"] --> B["split por linha,<br/>descarta vazias"]
    B --> C{"≥ 4 partes?"}
    C -->|não| X["descarta"]
    C -->|sim| D{"1ª parte do meio<br/>é UF (2 maiúsculas)?"}
    D -->|sim| E["uf = parte; info = 'UF - resto'"]
    D -->|não| F["uf = ''"]
    E --> G["cargo = meio[1]<br/>nivel = meio[2]"]
    F --> G
    G --> H["get_clean_data():<br/>'Suspenso' | intervalo dd/mm a dd/mm |<br/>última data | 'A definir'"]
    H --> I{"parse_date_for_sorting<br/>< agora?"}
    I -->|sim| X
    I -->|não| J["make_fingerprint()"]
    J --> K["dedupe por fingerprint"]
```

`parse_date_for_sorting()` (`transform.py:95`) pega o trecho após o caractere `a` (o separador de intervalo), completa com o ano corrente quando vem só `dd/mm`, e devolve `datetime.max` quando não consegue parsear — é isso que faz `"Suspenso"` e `"A definir"` **nunca** expirarem.

## 8. Infraestrutura e execução

```mermaid
graph LR
    subgraph compose["docker-compose.yaml"]
        PG[(postgres:16-alpine<br/>healthcheck)]
        RD[(redis:alpine)]
        MG["migrate<br/>alembic upgrade head<br/>restart: no"]
        AP["api<br/>:8000"]
        WK["worker<br/>arq"]
    end
    PG -->|service_healthy| MG
    MG -->|completed_successfully| AP
    MG -->|completed_successfully| WK
    RD --> AP
    RD --> WK
```

A ordem de subida é garantida por `depends_on` com condição: **postgres saudável → migrate concluído → api + worker**. A imagem (`app/Dockerfile`) é multi-stage: venv no builder, e no runtime instala o Firefox do Playwright — o que faz **a mesma imagem** servir API e worker, ficando pesada para a API (que não usa navegador).

### Configuração

`modules/config/config.py` usa `pydantic-settings` com um validador `_fallback_on_empty` que troca string vazia pelo default — necessário porque **secret não configurado no GitHub Actions chega como `""`**, não como ausente. `migrations/env.py:19` complementa com um *fail fast*: se a URL resolvida contiver `localhost` em CI, aborta com mensagem explicando o erro.

### Estado das dependências

Existem **três manifestos** de dependência, em desacordo:

| Arquivo | Usado por | Problema |
| --- | --- | --- |
| `app/pyproject.toml` | `uv` | Fonte declarativa; não é o que o CI instala |
| `app/requirements.txt` | Dockerfile **e** GitHub Actions | Fonte real de verdade |
| `requirements.txt` (raiz) | ninguém | **Morto**: sem SQLAlchemy/Alembic/arq, e traz `boto` (lib da era Python 2) |

Declaradas mas nunca importadas: `sentry-sdk`, `APScheduler`, `uvloop`, `jinja2`, `fastar`, `rignore`.

## 9. O que já está bem feito

Vale registrar, porque é a base que se aproveita:

- **Separação em camadas** (`infra` / `modules` / `routes` / `server`) já está correta — dá para crescer sem reescrever.
- **Salvamento incremental** por concurso: crash no meio do job não perde trabalho.
- **Isolamento de falhas** por concurso e por PDF.
- **Idempotência** via fingerprint + upsert.
- **Retry com backoff exponencial** no download de PDF.
- **Alembic** desde o início, com `compare_type=True` e sem `create_all` em produção.
- **Compose com ordenação por healthcheck** — migrações rodam antes da app.
- **Pipeline paralelo real** (producer/consumer + semáforo), não um `for` sequencial.

## 10. Limites estruturais (resumo)

Detalhamento e correções em [03-pontos-de-melhoria.md](./03-pontos-de-melhoria.md).

| # | Limite | Onde |
| --- | --- | --- |
| 1 | Uma única fonte, com seletores CSS hardcoded | `extraction.py:17,22` |
| 2 | Histórico é apagado (DB + S3) a cada job | `pipeline.py:35` |
| 3 | Cache é uma chave só com a lista inteira; paginação em memória | `redis_client.py:8`, `contests_routes.py:15` |
| 4 | `data_limite` é `VARCHAR` — ordenação e filtro por data não funcionam | `contest.py:19` |
| 5 | Sem usuário, sem auth, sem rate limit; `POST /refresh` é aberto | `contests_routes.py:19` |
| 6 | PDFs são rebaixados e resubidos a cada job (sem checagem de existência) | `extraction.py:78` |
| 7 | Sem testes, sem métricas, sem tracing, sem alerta de scraper quebrado | — |
| 8 | Os PDFs são armazenados mas **nunca lidos** — não há extração de conteúdo | — |
