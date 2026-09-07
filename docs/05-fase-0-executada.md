# 05 — Fase 0 executada

> Aplicada em 06/09/2026. Migração `0002_stop_the_bleeding` verificada contra Postgres 16 real (upgrade → downgrade → upgrade), com 64 testes verdes.

## O que mudou, por defeito

| # | Defeito | Correção | Onde |
| --- | --- | --- | --- |
| A1 | `cleanup_expired` deletava linha e PDF a cada job | `archive_expired()`: `situacao='encerrado'` + `archived_at`. Nada é apagado, nem no S3 | `contest_repository.py`, `pipeline.py` |
| A2 | `data_limite` era `VARCHAR`; listagem saía fora de ordem | Colunas `inscricao_inicio`/`inscricao_fim` `DATE` + índice; `ORDER BY` cronológico com NULLs no fim | migração `0002`, `contest_repository.py` |
| A3 | Virada de ano descartava editais em silêncio | `parse_date_range()` resolve o ano; `"31/12 a 05/01"` → 2026-12-31 → **2027**-01-05 | `transform.py` |
| A4 | `POST /refresh` aberto ao mundo | `X-API-Key` com `compare_digest` + lock no Redis. Sem chave configurada, responde **503**, não 200 | `contests_routes.py` |
| A5 | CORS `*` com `allow_credentials=True` | Default deixa de ser `*`; com coringa, credenciais são desabilitadas e o motivo é logado | `server/main.py`, `config.py` |
| B3/B5 | PDF inteiro na memória, sem validação | Download em streaming, teto de 64 MB, magic number `%PDF-` obrigatório | `extraction.py` |
| B6 | Falha no producer deixava consumidores pendurados | Sentinelas no `finally`; a listagem devolve a contagem | `extraction.py` |
| B7 | Cliente S3 criado no import, engolindo erro | Cliente preguiçoso; `get_s3_client` levanta em vez de devolver `None` | `s3_client.py`, `extraction.py` |
| C1 | Zero testes | 64 testes: unitários, integração com Postgres, rotas HTTP | `tests/` |
| C2 | `sentry-sdk` declarado e nunca importado | `init_sentry()` + tabela `scrape_runs` + alarme de queda de volume >40% da mediana de 7 dias | `observability.py` |
| C3 | Health check sempre `ok` | `/health` (liveness) e `/ready` (toca Postgres e Redis, devolve **503** se algum falhar) | `server/main.py` |
| C5 | Fingerprint incluía o prazo | Identidade = `orgao` normalizado + link canônico. Prorrogação atualiza a linha | `transform.py` |
| C6 | UF destruída dentro de `info` | Coluna `uf` promovida e indexada, com backfill | migração `0002` |
| C7 | `toJson`, `init_db`, `upsert_contests`, `file_dirs` mortos | Removidos, junto com o `mkdir` em tempo de import | vários |
| D1 | Três manifestos de dependência | `requirements.txt` da raiz (morto, com `boto` da era Python 2) removido | raiz |
| D4 | Dois agendadores concorrentes | Cron do GitHub Actions removido; dono único é o worker arq. CI novo roda testes e o caminho de downgrade | `.github/workflows/` |

Fora do checklist original, corrigido no caminho: o guard em `migrations/env.py` rejeitava **qualquer** URL contendo `localhost`, inclusive uso legítimo em desenvolvimento. Agora a checagem é pela presença da variável de ambiente, ativada por `ALEMBIC_REQUIRE_EXPLICIT_URL=true` em CI e no Compose. E `class Config` do pydantic virou `SettingsConfigDict` — o estilo antigo sai no Pydantic V3.

## O bug que a migração revelou

O passo de fusão de duplicatas movia os documentos dos perdedores para o sobrevivente com um `NOT EXISTS` contra as linhas que o sobrevivente **já tinha**. Quando dois perdedores apontavam para o mesmo `s3_url`, ambos eram movidos e colidiam entre si — `UniqueViolation` no meio da migração.

Só apareceu porque a migração foi testada contra um Postgres real com dados que reproduzem o caso. A correção usa `DISTINCT ON (s3_url)` para escolher uma linha por documento antes de mover.

## Resultado medido com dados de teste

Sete concursos semeados, cobrindo os casos difíceis:

```
ANTES                                      DEPOIS
7 contests, 5 editais                      5 contests, 4 editais

3 duplicatas de Olinda            →        1 linha, com os 3 documentos distintos
  (prorrogação + variação de URL)            preservados; o duplicado real removido
"31/12 a 05/01"                   →        2026-12-31 → 2027-01-05, situacao='aberto'
TRF de 2020 (vencido)             →        situacao='encerrado', arquivado, PDF intacto
"Suspenso" / "A definir"          →        datas NULL, nunca arquivados
ordem: "02/01" antes de "15/12"   →        cronológica real, NULLs no fim
```

## Sobre o coletor de PDF

O download continua sem trazer documentos do pciconcursos — **e isso está correto**. A fonte protegeu os editais com Cloudflare Turnstile e o `robots.txt` tem `Disallow: /*.pdf`; contornar isso sairia de "consumir dado público" para burla de controle de acesso.

O que mudou é que agora **o sistema sabe e avisa**:

- `get_pdf_links()` devolve `PdfLinks(urls, bloqueados)`, distinguindo "não há documento" de "a fonte bloqueou".
- Cada execução loga um WARNING com a contagem e grava a observação em `scrape_runs`.
- O alarme de queda de volume dispara se a listagem despencar.

A solução real é o `DouAdapter` (Fase 1), buscando o documento na origem oficial.

## Como rodar

```bash
make test                # unitários (sem infraestrutura)
make test-integration    # sobe Postgres descartável, migra e roda tudo
```

Em produção, antes de `alembic upgrade head`: **faça backup**. A migração funde duplicatas, e o downgrade reverte o schema, não os dados.

Gere a chave administrativa, senão `POST /refresh` responde 503:

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"
```

## O que ficou para a Fase 1

Itens 🟠/🟡 conscientemente adiados: paginação por keyset no SQL (B2 — o cache de chave única ainda existe), `head_object` antes de baixar (B3), colisão de chave no S3 (B4), abstração `SourceAdapter` (C4), e a unificação de `pyproject.toml` com `app/requirements.txt` (D1 parcial).
