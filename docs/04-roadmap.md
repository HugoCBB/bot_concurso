# 04 — Roadmap até produto multiusuário

Fases dimensionadas para **1 dev, ~25h/semana**. Cada fase tem uma **métrica de KILL/CONTINUE**: se ela não bate, a decisão não é "empurrar mais forte", é reavaliar.

```mermaid
gantt
    title Do bot ao produto
    dateFormat YYYY-MM-DD
    axisFormat %b
    section Resgate
    Fase 0 — Estancar a sangria       :f0, 2026-09-08, 7d
    section Fundação
    Fase 1 — Domínio e fontes oficiais :f1, after f0, 28d
    section Produto
    Fase 2 — Usuário, alertas, busca   :f2, after f1, 35d
    Fase 3 — Dossiê e diff             :f3, after f2, 42d
    section Escala
    Fase 4 — RAG e match de perfil     :f4, after f3, 35d
    Fase 5 — Monetização               :f5, after f4, 28d
```

---

## Fase 0 — Estancar a sangria · ✅ CONCLUÍDA

Não é refactor, é resgate. Todo dia que passa sem isso é dado perdido para sempre.

> Aplicada em 06/09/2026. Migração `0002_stop_the_bleeding` verificada contra Postgres 16 real (upgrade → downgrade → upgrade), 64 testes passando. Detalhes em [05-fase-0-executada.md](./05-fase-0-executada.md).

- [x] **Consertar o coletor de PDF.** Ele está morto (ver [02, seção 0](./02-arquitetura-alvo.md#0-antes-de-tudo-um-achado-que-muda-a-prioridade)). Não contorne o Turnstile: aponte para a origem oficial. Enquanto isso, **logar quando `pdf_links` vier vazio** — a falha ser silenciosa é pior que a falha.
- [x] **Parar de deletar.** Remover `cleanup_expired` (`pipeline.py:35`) e o `delete_object` do S3. Vencido vira `situacao='encerrado'` + `archived_at`. Remover também o `if data_limite_obj < datetime.now(): continue` (`transform.py:57`), senão o histórico nunca começa.
- [x] **Consertar a identidade.** Tirar `data_limite` do `make_fingerprint` (`transform.py:68`) — hoje uma prorrogação cria duplicata em vez de atualizar.
- [x] **Consertar a virada de ano.** `parse_date_for_sorting` (`transform.py:95`) assume o ano corrente: em dezembro, prazo `10/01` vira data passada e o concurso é descartado **sem log**.
- [x] **Parar de destruir os editais.** Trocar `contest.editais = [...]` (`contest_repository.py:38`) por `INSERT ... ON CONFLICT DO UPDATE`; remover `delete-orphan`.
- [x] **Fechar a API.** `POST /refresh` com API key + lock no Redis; `cors_url` sem default `"*"`.
- [x] **Primeiros testes.** `pytest` + `pytest-asyncio`. Cobrir `parse_date_for_sorting`, `get_clean_data`, `clean_contest` e `make_fingerprint` — funções puras, onde moram os bugs. Caso obrigatório: *"prorrogação mantém a mesma linha"*.
- [x] **Ligar o Sentry** que já está no `requirements.txt` e nunca foi importado. Métrica de volume por job + alerta se cair >40% da mediana de 7 dias.
- [x] **Um agendador só.** Desligar o cron do GitHub Actions (fica só como CI); dono do agendamento = worker arq.

> **KILL/CONTINUE:** 7 dias corridos sem nenhuma linha deletada e sem nenhum objeto removido do bucket; suíte verde; alerta de volume disparando em teste sintético. Se em 7 dias isso não saiu, o problema não é técnico — é tempo disponível, e o roadmap inteiro precisa ser reescrito para menos horas/semana.

---

## Fase 1 — Domínio de verdade e fontes oficiais · 4 semanas (~100h)

- [ ] **Migrações 0002–0004:** tipar datas (`inscricao_inicio/fim`, `data_prova` como `DATE`), promover `uf`/`municipio`/`ibge_code`/`banca`/`niveis[]`/`areas[]`/`salario`/`situacao`, criar `contest_sources` com `UNIQUE(source, external_id)`, versionar `documents` por `sha256`, carregar `municipios` do IBGE.
- [ ] **Índices e busca lexical:** `pt_unaccent`, `search_vector` gerada, GIN em arrays e FTS, `pg_trgm` para matching cross-fonte.
- [ ] **`SourceAdapter` Protocol + registry.** `DouAdapter`, `QueridoDiarioAdapter`, `SitemapWatchdogAdapter`. Adicionar fonte passa a ser *uma classe + um YAML + uma fixture*, sem tocar no pipeline.
- [ ] **Salvar o payload bruto** no bucket antes de qualquer parsing — permite reprocessar 6 meses quando o extrator melhorar, sem re-requisitar a fonte.
- [ ] **Trocar Playwright por httpx + selectolax** na descoberta; separar as imagens Docker (`api` slim / `worker` com parsers), rodar como usuário não-root.
- [ ] **Keyset pagination no SQL**, apagar a chave `contest:list` e o `paginate()` em memória.
- [ ] **Página `/sobre-os-dados`** citando fonte e licença de cada origem (o Querido Diário é CC-BY: exige crédito).

> **KILL/CONTINUE — experimento de recall de 30 dias.** DOU+QD capturam ≥85% do que os agregadores listam **e** adicionam ≥10% de municipais que eles não têm? Então desligue o agregador como fonte. Entre 70% e 85%: mantenha um agregador como **descoberta apenas**, nunca conteúdo. Abaixo de 50%: a promessa de cobertura não se sustenta — reposicione para "vigilância de concursos federais e estaduais", escopo menor e honesto.

---

## Fase 2 — Usuário, alertas e busca · 5 semanas (~130h)

O primeiro momento em que isso vira produto.

- [ ] Supabase Auth + validação de JWT por JWKS no FastAPI; Resend como SMTP custom desde o dia 1.
- [ ] Onboarding progressivo: **uso anônimo por `device_id`**, conta exigida só no clique "vigiar".
- [ ] Migração `profiles`, `contest_follows`, `alerts` (com GIN), `alert_deliveries` (UNIQUE de idempotência).
- [ ] Fan-out **on write**; digest diário no fuso do usuário respeitando `quiet_hours`; imediato só para severidade alta.
- [ ] Canais: e-mail (Resend) + Telegram (grátis) + Web Push VAPID.
- [ ] Next.js PWA: busca com filtros reais no SQL, página de concurso em SSG/ISR para SEO, feed "Meu Vigia".
- [ ] Vigilância a cada 30 min sobre concursos com `watchers_count ≥ 1`: detecta documento novo por `sha256` e avisa — **ainda sem diff**.

> **KILL/CONTINUE:** 200 cadastrados em 60 dias, ≥40% com pelo menos 1 concurso vigiado, **CTR do alerta ≥25%**, retenção D7 ≥25%. O número que decide é o CTR. Abaixo de 15%, o alerta não é o produto: entreviste 15 usuários **antes** de construir a Fase 3, porque a Fase 3 inteira existe para melhorar esse alerta.

---

## Fase 3 — Dossiê e diff de retificação · 6 semanas (~150h)

A cunha completa — e a coisa que nenhum player brasileiro entrega.

- [ ] Pipeline de ingestão: roteador PyMuPDF → Docling → OCR; markdown e JSON persistidos no bucket; `parser_version` gravado; fila `ingest` separada com concorrência 2.
- [ ] Extração estruturada com Sonnet 5 em **Batch API** (50% off), só nas seções relevantes, cada campo com `{valor, página, trecho, confiança}`. Validação determinística cruzada; divergência marca `needs_review` e **não publica o número**.
- [ ] **Diff de retificação:** alinhamento por `secao_path`, diff determinístico, LLM barato só para redigir o delta em português.
- [ ] **Edital consolidado** (original + retificações aplicadas).
- [ ] Ficha de 1 página em template **determinístico** sobre `contest_fields` — nunca prosa gerada livre. Cada campo com deep link para a página do PDF.
- [ ] Gold set de 100 editais reais (50 federais/estaduais + 50 municipais escaneados) com os 8 campos críticos conferidos à mão.

> **KILL/CONTINUE:** ≥95% de acerto nos 8 campos críticos contra o gold set, **zero datas exibidas sem âncora**, diff correto em 20 retificações reais, p95 do tempo publicação→alerta ≤45 min. Se a acurácia em editais **municipais** ficar abaixo de 85%, restrinja a promessa de dossiê a federais/estaduais e deixe municipal com metadado + link — dado errado destrói a confiança, que é o produto inteiro.

---

## Fase 4 — RAG e "isso serve para mim?" · 5 semanas (~130h)

- [ ] Migração `chunks` (halfvec 1024, HNSW, tsv, `vigente`, `uf` denormalizado) + taxonomia de tópicos.
- [ ] Ingestão vetorial com `voyage-context-4`; busca híbrida RRF k=60 + rerank; `POST /v1/ask` com citação obrigatória, **atrás de quota medida em tokens**.
- [ ] Cobertura pessoal: *"você já estudou 71% do conteúdo deste edital"*.
- [ ] Comparador de concursos vigiados — query pura, quase sem LLM.
- [ ] Golden set de RAG (~100 perguntas estratificadas) + `ragas` offline + `deepeval` como gate de CI.

> **KILL/CONTINUE:** recall@10 ≥0,85 e **citation accuracy = 1,00** (qualquer citação inventada reprova o build). ≥30% dos ativos semanais usam o match de cobertura.

---

## Fase 5 — Monetização · 4 semanas (~100h)

- [ ] Mercado Pago: PIX à vista no anual, `preapproval` no mensal. `payment_events` com `UNIQUE(provider, event_id)` como idempotência do webhook; job diário de reconciliação.
- [ ] Planos: **free** (1 concurso vigiado, alerta por e-mail/Telegram) vs **Pro** (ilimitado, WhatsApp, diff instantâneo, ask com citação, edital consolidado).
- [ ] Entitlements com cache Redis de 60s; quota em **tokens** com 429 e mensagem clara.
- [ ] Abrir ME no Simples Nacional (MEI não serve: o CNAE de licenciamento de software geralmente não é permitido, e o teto estoura cedo).

> **KILL/CONTINUE:** ≥3% de conversão free→pago em 60 dias e ≥100 assinantes. Abaixo de 1%, **não baixe o preço** — mude o que está atrás do paywall. Se depois de dois testes continuar abaixo de 1%, o B2C não fecha e a receita real está em afiliados CPA + API B2B.

---

## O que NÃO construir

Lista curta e deliberada — cada item aqui é tempo que volta para o que importa.

| Não construa | Por quê |
| --- | --- |
| Chat livre com o edital como feature principal | Todo concorrente faz; 90% das perguntas reais são melhor respondidas por campo estruturado com citação, mais barato e sem alucinar |
| Questões e simulados sintéticos | Qconcursos e TEC têm milhões de questões **reais** com gabarito oficial. E o modo de falha é silencioso: gabarito errado não gera reclamação, gera reprovação |
| Previsão de nota de corte como número único | Erro assimétrico: um número errado faz alguém **desistir** de um concurso que passaria. Entregue faixa histórica com fonte |
| Radar preditivo ("o INSS sai em 2026") | Falso positivo faz alguém estudar meses à toa. Reformule como linha do tempo de sinais oficiais, cada um com data e link |
| Agente que faz a inscrição pelo usuário | Risco jurídico e operacional desproporcional. O "kit do candidato" para no checklist |
| Contornar o Turnstile do PCI | `robots.txt` proíbe explicitamente. Sai de "dado público" e entra em burla de controle de acesso. O PDF está de graça na origem |
| Raspar Qconcursos / TEC / Folha Dirigida | Bloqueiam ativamente, o conteúdo é autoral (diferente do edital), e são o mesmo grupo econômico |
| Prometer cobertura dos 5.570 municípios | Querido Diário cobre ~350. É a maior linha de custo **e** uma promessa que não se cumpre |
| Conteúdo (videoaula, curso, banco de questões) | É onde o dinheiro grande já está. Tentar ali é abandonar a única camada vazia do mercado |
| Elasticsearch, Qdrant, Weaviate, Pinecone | Postgres + pgvector + tsvector resolve. Cada sistema a mais é um backup, um deploy e uma fonte de verdade a mais para um dev solo operar |
| App nativo antes do PMF | SEO zero, e a Apple leva 15-30% contra ~1% do PIX |
| Fórum, feed social, ranking, streak agressivo | Público ansioso: comparação constante gera culpa, não hábito |
| Painel admin próprio / BI caseiro | Metabase na réplica resolve. Cada tela interna é uma tela que não é do usuário |

---

## Custos estimados

> Ordem de grandeza, US$1 ≈ R$5,60, snapshot de set/2026. Números de preço de API vêm da pesquisa e mudam sem aviso — confirme antes de comprometer.

| Item | MVP (~500 usuários) | 10k usuários |
| --- | --- | --- |
| VPS (Hetzner) | R$55 | R$180 |
| Postgres + Auth (Supabase Pro) | R$140 | R$336 |
| Object storage (R2, egress zero) | R$13 | R$50 |
| E-mail (Resend) | R$0 → R$112 | R$196 |
| WhatsApp (só assinantes, template UTILITY) | — | R$269 |
| Embeddings + extração + rerank | R$62 | R$335 |
| Geração com LLM (**seletiva**) | R$107 | R$538 |
| Observabilidade / taxas / domínio | R$0 | R$394 |
| **Total** | **~R$400–490/mês** | **~R$2.300/mês** |

**Onde a conta quebra:** rodar LLM em 100% das buscas custaria ~R$6.700/mês com Sonnet e ~R$16.800 com Opus — sozinho, 3x a 7x todo o resto. A diferença entre R$2.300 e R$9.000/mês não está em fornecedor nenhum: está em **responder com campo estruturado antes de responder com LLM**, e em ter **quota medida em tokens, não em queries** (uma query pode custar 100x outra).

**Ponto de equilíbrio:** ~120 assinantes mensais cobrem a operação em escala de 10k usuários. É um negócio viável para um dev solo sem capital externo — mas não é um negócio de crescer rápido queimando dinheiro.

---

## Próximo passo

A Fase 0 está fechada. O próximo item de maior valor é o **`DouAdapter`**: ~80 linhas de httpx + parse de JSON que substituem o portal que quebrou, e a primeira peça da Fase 1.

Antes dele, dois passos operacionais:

1. **Aplicar a migração em produção** (`alembic upgrade head`) com backup antes — ela funde duplicatas, e a fusão não tem volta pelo downgrade.
2. **Gerar e configurar `ADMIN_API_KEY`** (`python -c "import secrets; print(secrets.token_urlsafe(32))"`), senão `POST /refresh` responde 503.
