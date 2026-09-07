# Bot de Concurso

Coleta automatizada de concursos públicos brasileiros a partir de **fontes oficiais**, com API e interface web.

![Python](https://img.shields.io/badge/Python_3.14-3776AB?style=for-the-badge&logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-009688?style=for-the-badge&logo=fastapi&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js_16-000000?style=for-the-badge&logo=nextdotjs&logoColor=white)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white)
![Redis](https://img.shields.io/badge/Redis-DC382D?style=for-the-badge&logo=redis&logoColor=white)
![Docker](https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white)

---

## Começando

Precisa de **Docker** e **Make**.

```bash
cp app/.env.example app/.env    # preencha o que for usar (veja Configuração)
make up                         # sobe banco, cache, migrações, API, worker e frontend
make scrape                     # coleta as três fontes agora
```

| | |
| --- | --- |
| Interface | http://localhost:3000 |
| API (Swagger) | http://localhost:8000/docs |

`make help` lista os demais comandos.

---

## As fontes

A escolha das fontes é a decisão central do projeto: **agregador é cópia derivada**, e o teto de qualidade dele vira o seu. Por isso a coleta sobe na cadeia até a origem.

| Fonte | O que traz | Como é acessada |
| --- | --- | --- |
| **DOU** (Imprensa Nacional) | Concursos federais, texto integral | [INLABS](https://inlabs.in.gov.br), o canal oficial de dados abertos em XML — exige cadastro gratuito |
| **Querido Diário** | Concursos municipais, texto já extraído | [API pública](https://api.queridodiario.org.br) da Open Knowledge Brasil, CC-BY |
| **PCI Concursos** | Listagem com cargo, nível e prazo estruturados | HTML da listagem pública, permitida pelo `robots.txt` |

### O que este projeto não faz

- **Não contorna proteção de acesso.** O PCI passou a servir os PDFs de edital atrás de Cloudflare Turnstile e o `robots.txt` deles proíbe `/*.pdf` — então os documentos vêm da origem oficial, não de lá.
- **Não raspa o site do DOU.** O `in.gov.br/robots.txt` é `Disallow: /` e o WAF derruba qualquer User-Agent que se identifique como robô. O acesso é pelo INLABS, que existe justamente para consumo automatizado.
- **Não inventa dado.** Fonte que não informa cargo, nível ou prazo deixa o campo vazio, e a interface diz *"não informado na fonte"*. Deduzir por heurística produziria dado errado com aparência de dado bom — e num domínio onde uma data equivocada custa um concurso ao usuário, isso é pior que campo vazio.

---

## Arquitetura

```text
┌─ Fontes ────────────┐   ┌─ Coleta ─────────────┐   ┌─ Dados ──────────┐
│  DOU (XML/INLABS)   │   │  SourceAdapter       │   │  Postgres        │
│  Querido Diário     │──▶│  ├─ discover()       │──▶│  contests        │
│  PCI (HTML)         │   │  └─ fetch_full_text()│   │  editais         │
└─────────────────────┘   │                      │   │  scrape_runs     │
                          │  worker arq (cron)   │   │                  │
                          └──────────────────────┘   │  Redis (cache)   │
                                                     │  S3 (documentos) │
                                                     └────────┬─────────┘
                                                              │
                          ┌───────────────────────────────────┴──────────┐
                          │  API FastAPI  ──▶  Frontend Next.js          │
                          └──────────────────────────────────────────────┘
```

Adicionar uma fonte é **uma classe + uma fixture**: implemente `SourceAdapter` em `app/modules/sources/`, registre com `@register`, e o pipeline não muda.

### Estrutura

```text
bot-concurso/
├── app/                          # Backend (Python 3.14 / FastAPI)
│   ├── modules/
│   │   ├── sources/              # Um adapter por fonte + classificação
│   │   ├── workers/              # Job de descoberta, worker arq, CLIs
│   │   ├── repository/           # Acesso a dados (nada aqui apaga histórico)
│   │   ├── schemas/              # Contratos da API (viram o OpenAPI)
│   │   ├── models/               # ORM
│   │   ├── documents.py          # Download paralelo de PDF para o S3
│   │   └── observability.py      # Sentry + série histórica de execuções
│   ├── routes/  server/  infra/  migrations/  tests/
│
├── frontend/                     # Next.js 16 (App Router, React 19, Tailwind 4)
│   ├── app/                      # Rotas
│   └── modules/                  # Um módulo por domínio, cada um com sua API
│       ├── shared/api/           # Cliente HTTP e tipos espelhados do OpenAPI
│       ├── concursos/            # api.ts · formatters.ts · components/
│       └── resumo/
│
├── docs/                         # Arquitetura, auditoria e roadmap
└── docker-compose.yaml
```

---

## Comandos

| Comando | O que faz |
| --- | --- |
| `make up` | Sobe tudo (banco, cache, migrações, API, worker, frontend) |
| `make scrape` | **Roda a coleta das três fontes agora**, num container descartável |
| `make scrape-native` | Mesma coleta, na máquina em vez do container (exige `uv`) |
| `make refresh` | Enfileira a coleta no worker sem bloquear o terminal (exige `ADMIN_API_KEY`) |
| `make down` | Derruba tudo |
| `make logs` / `logs-worker` / `logs-api` / `logs-front` | Acompanha os logs |
| `make migrate` | Aplica as migrações |
| `make psql` | Abre um shell no banco |
| `make test` | Testes (não precisa de infraestrutura) |
| `make test-integration` | Sobe um Postgres descartável e roda tudo |

O worker também executa a coleta por **cron**, sem intervenção.

---

## Configuração

`app/.env` (veja `app/.env.example`):

| Variável | Para quê | Obrigatória |
| --- | --- | --- |
| `DATABASE_URL` | Postgres, driver async `postgresql+psycopg://` | Sim (o Compose injeta) |
| `REDIS_URL` | Cache e fila do worker | Sim (o Compose injeta) |
| `CORS_URL` | Origens permitidas, separadas por vírgula | Sim em produção |
| `ADMIN_API_KEY` | Protege `POST /api/contests/refresh` | Para usar a rota |
| `INLABS_EMAIL` / `INLABS_PASSWORD` | Acesso ao DOU ([cadastro gratuito](https://inlabs.in.gov.br/acessar.php)) | Para coletar o DOU |
| `SENTRY_DSN` | Rastreamento de erro | Não |
| `S3_*` | Armazenamento de documentos | Só ao arquivar PDFs |

**Sem `CORS_URL` explícita** o padrão é `http://localhost:3000`. Origem coringa (`*`) desabilita credenciais automaticamente: `*` com `allow_credentials` faz o Starlette ecoar qualquer Origin, o que vira falha grave no dia em que houver login.

**Sem `ADMIN_API_KEY`** a rota de refresh responde **503**, não 200. Ausência de configuração não pode significar rota aberta.

**Sem as credenciais do INLABS** a coleta pula o DOU com um aviso e segue com as outras duas fontes.

Diagnóstico do DOU:

```bash
cd app && uv run python -m modules.workers.verificar_inlabs
```

Faz login, baixa o pacote do dia e confere se o XML casa com o parser — apontando o campo exato a ajustar se a Imprensa Nacional mudar o formato.

---

## API

| Método | Rota | Descrição |
| --- | --- | --- |
| `GET` | `/api/contests/` | Lista com filtros (`uf`, `situacao`, `source`, `nivel`, `q`) e paginação no SQL |
| `GET` | `/api/contests/{id}` | Detalhe do concurso com seus documentos |
| `GET` | `/api/contests/filtros` | Valores presentes no banco, para a interface não oferecer filtro vazio |
| `GET` | `/api/contests/resumo` | Contagens gerais |
| `POST` | `/api/contests/refresh` | Enfileira a coleta (exige `X-API-Key`, com lock no Redis) |
| `GET` | `/health` | Liveness |
| `GET` | `/ready` | Readiness: toca Postgres e Redis, devolve **503** se algum falhar |

A busca textual é **insensível a acento**: `policia` encontra `Polícia`.

---

## Como o dado é tratado

**Nada é apagado.** Concurso vencido vira `situacao='encerrado'` com `archived_at`, e os documentos permanecem. O acervo histórico é o único ativo que não se compra retroativamente.

**A identidade não depende do prazo.** O fingerprint é `sha256(órgão normalizado | link canônico)`. Prorrogar a inscrição — o evento mais comum do domínio — atualiza a linha existente em vez de criar uma duplicata.

**Documentos são cumulativos.** `INSERT ... ON CONFLICT` em vez de reatribuir a coleção: uma coleta que volte vazia por erro de rede não pode zerar o acervo do concurso.

**Cada ato é classificado** em abertura, retificação, convocação, resultado ou outro. Isso importa porque buscar "concurso público" em diário oficial traz sobretudo atos que *citam* concursos antigos — nomeações, homologações e convocações. Numa medição com 634 trechos municipais reais, apenas **1,3%** eram abertura.

**Toda execução é registrada** em `scrape_runs`. O modo de falha dominante deste sistema não é exceção: é sucesso vazio — o site muda de layout, o job termina `OK` e grava zero. Só uma série histórica de volume detecta isso, e o alarme dispara quando a coleta cai mais de 40% da mediana de 7 dias.

---

## Desenvolvimento

### Backend

```bash
cd app
uv sync                                          # uv.lock é a fonte única
uv run alembic upgrade head
uv run fastapi dev server/main.py
uv run pytest -q
```

### Frontend

```bash
cd frontend
bun install
API_URL=http://localhost:8000 bun run dev
```

O `frontend/AGENTS.md` avisa que este Next tem breaking changes relevantes — `params` e `searchParams` são **Promises** e `fetch` **não é cacheado por padrão**. Os docs da versão instalada ficam em `frontend/node_modules/next/dist/docs/`.

### Migrações

```bash
cd app
uv run alembic upgrade head
uv run alembic revision --autogenerate -m "mensagem"
```

Em CI, defina `ALEMBIC_REQUIRE_EXPLICIT_URL=true` para que uma `DATABASE_URL` ausente falhe cedo com mensagem clara, em vez de cair no default local.

---

## Documentação

| | |
| --- | --- |
| [docs/01](docs/01-arquitetura-atual.md) | Arquitetura, fluxos e modelo de dados, com diagramas |
| [docs/02](docs/02-arquitetura-alvo.md) | Para onde o sistema vai |
| [docs/03](docs/03-pontos-de-melhoria.md) | Auditoria do código, por gravidade |
| [docs/04](docs/04-roadmap.md) | Fases, custos e o que **não** construir |
| [docs/05](docs/05-fase-0-executada.md) | O que já foi corrigido e como foi verificado |

---

## Aviso

Os dados são **informativos** e coletados automaticamente. Confirme sempre no edital oficial antes de tomar qualquer decisão. Dados de diários municipais vêm do [Querido Diário](https://queridodiario.ok.org.br) / Open Knowledge Brasil, sob licença CC-BY.
