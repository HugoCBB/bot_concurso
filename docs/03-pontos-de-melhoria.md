# 03 — Pontos de Melhoria

Auditoria do código atual, ordenada por **gravidade para virar produto multiusuário**. Cada item foi verificado no código; a referência é `arquivo:linha`.

Legenda: 🔴 bloqueia produto · 🟠 quebra em escala · 🟡 dívida técnica · 🔵 higiene

> **Estado:** os itens da Fase 0 (A1–A5, B3, B5, B6, B7, C1, C2, C3, C5, C6, C7, D1, D4) foram corrigidos em 06/09/2026 — ver [05-fase-0-executada.md](./05-fase-0-executada.md). Este documento é mantido como o diagnóstico original, com as referências `arquivo:linha` do código anterior à correção.

---

## A. Bloqueadores de produto (🔴)

### A1. O histórico é destruído a cada job
`modules/workers/pipeline.py:35` · `contest_repository.py:68,83`

`cleanup_expired()` roda no **início de todo job** e apaga do Postgres **e do S3** todo concurso cujo prazo passou. Consequências:

- Não existe "concursos anteriores" — impossível mostrar histórico, analisar recorrência de órgão/banca, ou responder "quando foi o último concurso do TRF-1".
- **Mata o RAG antes de ele nascer**: você apaga exatamente o corpus (os PDFs) que ia indexar.
- Um bug no parser de data (veja A2) vira **perda de dado irreversível**, não um erro de exibição.

**Correção:** nunca deletar. Trocar por ciclo de vida: coluna `status` (`aberto` / `encerrado` / `suspenso` / `cancelado`) + `deleted_at` nulo. A API filtra por status; o S3 usa lifecycle policy para mover PDF antigo para classe fria, não para apagar.

### A2. `data_limite` é `VARCHAR` — data não funciona como data
`modules/models/contest.py:19` · `contest_repository.py:103`

A coluna guarda texto livre: `"15/04"`, `"01/03 a 15/04"`, `"Suspenso"`, `"A definir"`. Efeitos em cadeia:

- **A listagem sai fora de ordem.** `get_all_contests()` faz `ORDER BY data_limite` — ordenação **lexicográfica** de string. `"02/01"` vem antes de `"15/12"`, e `"A definir"` cai no meio do alfabeto. O pipeline ordena certo em memória (`extraction.py:33`), mas essa ordem é jogada fora na hora de ler do banco. **A ordem que chega no usuário está errada hoje.**
- Não dá para filtrar "inscrições até 30 dias", nem indexar por prazo.
- Comparar prazo exige carregar tudo em Python (veja B1).

**Correção:** manter `data_limite_raw TEXT` (o que o site disse, para auditoria) + `inscricao_inicio DATE`, `inscricao_fim DATE`, `data_prova DATE` nulos, com índice em `inscricao_fim`.

### A3. Bug de virada de ano descarta concursos silenciosamente
`modules/scraping/transform.py:95` + `transform.py:57`

```python
return datetime.strptime(f"{last_date}/{date.today().year}", "%d/%m/%Y")
```

Quando o site informa só `dd/mm`, o ano assumido é **sempre o ano corrente**. Em dezembro, um edital com prazo `10/01` (janeiro do ano seguinte) é lido como `10/01/<ano atual>` → data no passado → `clean_contest` faz `continue` e **descarta o concurso sem log**. Em dezembro/janeiro você perde editais e não fica sabendo.

**Correção:** se a data resolvida ficou mais de ~60 dias no passado, assumir o ano seguinte. E logar todo descarte, sempre.

### A4. `POST /api/contests/refresh` é aberto ao mundo
`routes/contests_routes.py:19` · `worker_settings.py:29-30`

Qualquer pessoa dispara um job de scraping. Com `max_jobs = 1` e `job_timeout = 1800`, um script simples enfileira milhares de jobs de 30 minutos: fila entupida, dado nunca atualiza, e sua infra passa a martelar o pciconcursos — o que também é o caminho mais rápido para tomar bloqueio de IP.

**Correção:** rota administrativa atrás de auth + `Idempotency-Key`/lock no Redis (um job de scraping por vez, no máximo 1 a cada N minutos), independente de quantas requisições cheguem.

### A5. CORS `*` com `allow_credentials=True`
`server/main.py:11-18` · `config.py:15`

O default de `cors_url` é `"*"`, e o middleware sobe com `allow_credentials=True`. Essa combinação é inválida por especificação, e a implementação do Starlette **ecoa a origem da requisição** quando há cookie — na prática, qualquer site na internet poderá fazer requisição autenticada em nome do seu usuário no dia em que você adicionar login. Hoje é inofensivo porque não há sessão; vira falha grave exatamente no passo que você quer dar.

**Correção:** lista explícita de origens, sem default permissivo. Se não houver `CORS_URL`, a app não sobe.

### A6. Não existe camada de usuário
Não há tabela de usuário, sessão, plano, ou qualquer noção de "quem está pedindo". Todo request recebe a mesma lista. Sem isso, não existe alerta personalizado, favorito, quota, nem cobrança — ou seja, não existe produto.

---

## B. Quebra em escala (🟠)

### B1. `cleanup_expired` faz full scan e filtra em Python
`contest_repository.py:68-81`

```python
result = await session.execute(select(Contest))   # TODOS os concursos
... if parse_date_for_sorting(c.data_limite) < now
```

Com `lazy="selectin"` nos `editais`, cada job carrega **todos os concursos e todos os editais** para a memória do worker, a cada 6 horas. Com uma fonte e concursos abertos, passa; com 10 fontes e histórico preservado (que é o que você quer), não. Resolvido de graça pelo A2: vira um `UPDATE ... WHERE inscricao_fim < now()`.

### B2. Cache Redis é uma chave só com a lista inteira
`infra/redis_client.py:8,22` · `routes/contests_routes.py:11-16`

`contest:list` guarda **o JSON de todos os concursos**, e a API faz `paginate(data)` **em memória**. Então:

- Pedir a página 1 transfere a lista **inteira** do Redis para a API e desserializa tudo — a cada request.
- Não existe cache por filtro, por UF, por busca. No momento em que você adicionar busca, o cache deixa de servir para qualquer coisa.
- Um único registro alterado invalida o objeto inteiro.

**Correção:** paginar e filtrar no SQL (`LIMIT/OFFSET` ou keyset), e usar o Redis para o que ele é bom: cache por chave de consulta com TTL curto, contadores de rate limit e a fila.

### B3. Todo PDF é rebaixado e resubido a cada job
`extraction.py:84-105`

`download_pdf()` não verifica se o objeto já existe no S3. A cada 6 horas, **todos** os PDFs de **todos** os concursos abertos são baixados de novo dos sites dos órgãos e resubidos. Isso é: banda desperdiçada, custo de PUT no S3, tempo de job, e tráfego repetido nos servidores dos órgãos — o comportamento que faz um scraper ser bloqueado.

**Correção:** `head_object` antes de baixar; ou guardar `etag`/`content_hash` e usar `If-None-Match`/`If-Modified-Since`. Só rebaixa o que mudou — que é, de quebra, como você detecta **retificação de edital**.

### B4. Colisão de nome de arquivo no S3 sobrescreve editais
`extraction.py:84`

```python
filename = f"{slugify(orgao)}/{slugify(url.split('/')[-1]...)}.pdf"
```

A chave usa **órgão + nome do arquivo**. Dois concursos diferentes do mesmo órgão (comum: "Prefeitura Municipal de São Paulo") cujos PDFs se chamem `edital.pdf` gravam **na mesma chave** — o segundo sobrescreve o primeiro, e ambos os registros apontam para o mesmo objeto. Silencioso.

**Correção:** chave por `fingerprint`/id do concurso + hash do conteúdo: `editais/{contest_id}/{sha256(conteudo)[:16]}.pdf`.

### B5. PDF inteiro na memória, sem limite de tamanho
`extraction.py:104-114`

`response.content` carrega o arquivo todo, e o `put_object` manda tudo de uma vez. Sem `max_size`, sem streaming. Um PDF de 300 MB (existe, com anexos escaneados) ou um servidor que responde HTML de erro com `Content-Type: application/pdf` derruba o worker por memória.

**Correção:** `client.stream()`, teto de tamanho, validar o magic number `%PDF-` antes de subir, e `upload_fileobj` para multipart.

### B6. Falha no producer deixa os consumidores pendurados
`extraction.py:20` · `pipeline.py:78-81`

`get_contest()` não tem `try/except`, e as sentinelas `None` só são enfileiradas **no fim** dele. Se o `page.goto` falhar (site fora do ar, timeout, mudança de layout), nenhuma sentinela é enfileirada: os 5 consumidores ficam bloqueados em `queue.get()` para sempre, o `gather` propaga a exceção e as tasks são destruídas pendentes. O job morre de um jeito confuso, e o log não diz claramente que a **fonte** caiu.

**Correção:** `try/finally` no producer garantindo as sentinelas, e timeout global no job.

### B7. Cliente S3 criado no import, e engolindo erro
`infra/s3_client.py:5-18` · `extraction.py:16-17`

`get_s3_client()` captura `Exception`, faz `print(e)` e **retorna `None` implicitamente**. Esse `None` é atribuído a uma global no momento do `import` de `extraction.py`. Resultado: credencial errada não falha na inicialização — falha lá na frente com `AttributeError: 'NoneType' object has no attribute 'put_object'`, dentro do worker, no meio do job.

**Correção:** falhar no boot (fail fast) e injetar o cliente por dependência, não por global de import.

---

## C. Dívida técnica (🟡)

### C1. Zero testes
Não há `pytest`, `conftest.py`, nem um único teste no repositório. O `transform.py` — que é pura função, o lugar mais fácil e mais crítico de testar — está sem cobertura, e é justamente onde moram os bugs A2 e A3.

**Prioridade:** testes de `clean_contest`, `get_clean_data`, `parse_date_for_sorting` e `make_fingerprint` com HTML real salvo em fixture. Depois, um **contract test do scraper**: roda contra um snapshot do HTML e falha quando o site muda de layout — é o seu alarme de "scraper quebrou".

### C2. Nenhuma observabilidade
`sentry-sdk` está no `requirements.txt` mas **nunca é importado**. Não há métricas, tracing, nem alerta. Hoje, se o scraper voltar 0 concursos por uma semana, você descobre por acaso.

**Mínimo viável:** Sentry ativado de fato; e uma tabela `scrape_runs` (fonte, início, fim, itens encontrados, itens salvos, erros) — com alerta quando `itens_encontrados` cai mais de X% versus a média das últimas execuções. Esse é o sinal que importa num sistema de scraping.

### C3. Health check que não checa nada
`server/main.py:23` retorna `{"status":"ok"}` incondicionalmente. Sobe verde com o Postgres fora do ar. Orquestrador nenhum consegue tomar decisão com isso.

**Correção:** `/health` (liveness, trivial) e `/ready` (ping em Postgres, Redis e S3).

### C4. Fonte hardcoded — não há abstração de conector
`extraction.py:17,22,24` — URL fixa, seletores `div .da, .ea, .na` fixos, e o parsing por posição de linha dentro do `transform.py`. Não existe interface de "fonte". Adicionar um segundo portal hoje significa copiar e colar o módulo inteiro.

A coluna `source` já existe no schema (`contest.py:12`) — a estrutura foi antecipada, mas o código não a usa: o valor é sempre `"pciconcursos"`.

**Correção:** interface `SourceAdapter` (`list_contests()` / `fetch_details()`) + registry, com o `transform` específico por fonte e um modelo canônico comum na saída.

### C5. Fingerprint inclui o prazo — retificação vira registro duplicado
`transform.py:68`

```python
raw = f"{orgao}|{link}|{data_limite}"
```

Quando o órgão **prorroga as inscrições** (rotineiro), `data_limite` muda → o fingerprint muda → nasce uma **linha nova**, e a antiga fica no banco até vencer. O usuário vê o mesmo concurso duas vezes, com prazos diferentes — a pior forma de erro para esse público.

**Correção:** identidade estável = `(source, link)` normalizado. O prazo vira **atributo versionado**, não parte da identidade. Isso te dá de graça o histórico de retificações.

### C6. `info` mistura UF com texto livre
`transform.py:38-42` monta `"SP - texto"` numa coluna só. Filtrar por estado — provavelmente o filtro nº 1 do usuário — exige `LIKE 'SP - %'`.

**Correção:** coluna `uf CHAR(2)` indexada, mais `municipio`.

### C7. Código morto
- `transform.py:12` `toJson()` — nunca chamada.
- `infra/db.py:25` `init_db()` — nunca chamada (correto: Alembic assumiu).
- `contest_repository.py:53` `upsert_contests()` (plural) — nunca chamada.
- `modules/utils/file_dirs.py:9-11` cria diretórios **como efeito colateral do import**, para um fluxo (salvar PDF/JSON local) que não existe mais.

### C8. PDFs armazenados e nunca lidos
O sistema baixa e guarda os editais, mas **nenhuma linha de código abre um PDF**. Todo o valor está parado no S3. É aqui que entram RAG e busca híbrida — a base já está coletada, falta processá-la.

---

## D. Higiene (🔵)

### D1. Três manifestos de dependência em desacordo
| Arquivo | Quem usa | Situação |
| --- | --- | --- |
| `app/pyproject.toml` | `uv` | Declarativo, com versões `>=` |
| `app/requirements.txt` | Dockerfile **e** GitHub Actions | O que realmente instala |
| `requirements.txt` (raiz) | ninguém | **Morto** — sem SQLAlchemy/Alembic/arq, e com `boto` (era Python 2) |

**Correção:** escolher **um** (`uv` + `uv.lock`, já que o lock existe e está versionado), apagar os outros e fazer Dockerfile e CI usarem `uv sync --frozen`.

### D2. Dependências declaradas e nunca importadas
`sentry-sdk`, `APScheduler`, `uvloop`, `jinja2`, `fastar`, `rignore`. Aumentam a imagem, o tempo de build e a superfície de CVE sem entregar nada. (`sentry-sdk` merece ser **usado**, não removido — veja C2.)

### D3. Uma imagem Docker só para API e worker
`app/Dockerfile:20` instala o Firefox do Playwright (~400 MB + libs do SO) na imagem que também serve a API. A API não abre navegador. Deploy e cold start ficam lentos à toa.

**Correção:** dois targets no mesmo Dockerfile — `api` (slim) e `worker` (com Playwright).

### D4. Dois caminhos de agendamento concorrentes
O cron do arq (`worker_settings.py:33`, a cada 6h) e o GitHub Actions (`fetch_contests.yaml`, diário às 08:00 UTC) rodam **o mesmo pipeline**, sem lock compartilhado. Se ambos estiverem ativos, dois jobs podem raspar em paralelo, duplicando requisições ao site-alvo.

**Correção:** escolher um (o worker) e deixar o CI apenas para `workflow_dispatch` manual, ou usar um lock distribuído no Redis.

### D5. `.gitignore` incompleto
Ignora `venv` mas não `.venv` — e existe um `app/.venv/` no diretório de trabalho. Hoje não está versionado, mas um `git add -A` distraído versiona milhares de arquivos. Faltam também `.env.*`, `datas/`, `__pycache__/` já existe.

### D6. Sem rate limit nem identificação no scraping
Nenhum `User-Agent` próprio, nenhum atraso entre requisições, nenhuma leitura de `robots.txt`. Com 5 páginas simultâneas contra um mesmo site, você é indistinguível de um ataque. Um scraper que se identifica, respeita `Crawl-delay` e usa cache condicional (B3) dura anos; o outro tipo dura até o primeiro bloqueio.
