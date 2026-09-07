# 02 — Arquitetura Alvo (produto multiusuário)

> Para onde o sistema vai. O estado atual está em [01-arquitetura-atual.md](./01-arquitetura-atual.md); a lista de defeitos, em [03-pontos-de-melhoria.md](./03-pontos-de-melhoria.md); a ordem de execução, em [04-roadmap.md](./04-roadmap.md).

## 0. Antes de tudo: um achado que muda a prioridade

**O download de editais está morto e não aparece em nenhum log.** Verificado por requisição HTTP real em 06/09/2026:

```html
<!-- o que o pciconcursos.com.br devolve HOJE numa página de concurso -->
<li class="pdf">
  <a href="javascript:void(0);" class="edital-pdf-link"
     data-code="0a4138c4377c114cd5f86b7a74d4f3b5" data-link="1703764"
     title="EDITAL Nº 1" rel="nofollow">EDITAL Nº 1</a>
</li>
```

O código faz:

```python
# app/modules/scraping/extraction.py:45
if href and href.endswith(".pdf"):
    links.append(href)
```

`href` é `"javascript:void(0);"` → o filtro **nunca** casa → `get_pdf_links()` devolve `[]` → `edital_urls = []` → **nenhum PDF entra no S3, e `process_contest` retorna sucesso**. Contagens medidas na página:

| Verificação | Resultado |
| --- | --- |
| `href` terminados em `.pdf` na página | **0** |
| elementos `.pdf a` (o que o Playwright acha) | 18 |
| menções a Cloudflare Turnstile | 17 + `challenges.cloudflare` |
| `robots.txt` | `Disallow: /*.pdf`, `Disallow: /pdf/` |

O PCI protegeu os PDFs com Turnstile e marcou os links como `rel="nofollow"`. **Não tente contornar** — o `robots.txt` proíbe explicitamente, e isso deixa de ser "consumir dado público" e vira burla de controle de acesso. O mesmo PDF está de graça na origem oficial.

Isso reordena tudo: não adianta discutir RAG sobre um corpus que não está sendo coletado.

## 1. As decisões centrais

| Pergunta | Decisão | Razão em uma linha |
| --- | --- | --- |
| Raspar vários portais? | **Não. Subir na cadeia.** | Agregador é cópia derivada; o teto da sua qualidade vira o teto dele, com a fragilidade dele. |
| Então quais fontes? | **DOU + Querido Diário como espinha; bancas sob demanda; agregador só como canário** | Fonte oficial é JSON, sem JS, sem bloqueio, e edital é ato oficial sem proteção autoral (Lei 9.610/98, art. 8º, IV). |
| Auth? | **Sim, na fase 2. Supabase Auth.** | Postgres já é (ou será) Supabase; `auth.users` no mesmo banco elimina federação. |
| Busca híbrida? | **Sim, mas depois de tipar os dados.** | Busca híbrida sobre `data_limite VARCHAR` não resolve nada. Ordenar direito vem antes de rankear direito. |
| RAG? | **Sim, por último — e restrito.** | 90% das perguntas reais ("quando encerra?", "qual o salário?") são melhor respondidas por campo estruturado com citação: mais barato, mais rápido, sem alucinar. |
| Banco vetorial dedicado? | **Não. pgvector no mesmo Postgres.** | Projeção ~1M vetores em regime; pgvector aguenta dezenas de milhões. Cada sistema a mais é um backup, um deploy e uma fonte de verdade a mais. |

### A estratégia de fontes, em pirâmide

```mermaid
graph TB
    subgraph T0["CAMADA 0 — Espinha dorsal (oficial, JSON, sem bloqueio)"]
        DOU["DOU / Imprensa Nacional<br/>leiturajornal?data=&secao=do3<br/>JSON em &lt;script id='params'&gt;<br/>✓ verificado: 2.528 matérias/dia útil"]
        QD["Querido Diário<br/>api.queridodiario.org.br/gazettes<br/>CC-BY, sem chave, txt_url já extraído<br/>✓ verificado: 635 diários/30d com 'concurso público'"]
        IBGE["IBGE Localidades<br/>município ↔ código ↔ UF ↔ região"]
    end

    subgraph T1["CAMADA 1 — Enriquecimento SOB DEMANDA (só concursos com watcher)"]
        BANCA["Bancas via httpx puro<br/>Cesgranrio, Fundatec, FGV,<br/>Objetiva, AOCP, Quadrix"]
        ORG["Site do órgão<br/>(PDF na origem)"]
    end

    subgraph T2["CAMADA 2 — Canário de cobertura (NUNCA fonte de verdade)"]
        AGG["concursosnobrasil /wp-json<br/>PCI smap_noticias.xml<br/>→ só mede gap: 'apareceu lá e não achei'"]
    end

    T0 --> CANON["Entidade canônica<br/>contests + contest_sources"]
    T1 --> CANON
    T2 -.->|"alerta interno,<br/>não vira linha exibida"| CANON
```

**Calibração honesta, medida por mim:** a Seção 3 do DOU tem ~2.400 matérias por dia útil, mas só **~15 a 16 por dia** mencionam concurso — e são federais (PF, TRE, universidades federais). O DOU é excelente e barato, mas **não cobre os municípios**, que são mais da metade dos concursos. Quem cobre parcialmente é o Querido Diário (~350 dos 5.570 municípios). Portanto:

> Não prometa "todos os concursos do Brasil". Prometa **profundidade nos concursos que o usuário segue**, e publique uma página `/sobre-os-dados` declarando a cobertura de cada fonte.

## 2. Arquitetura alvo — visão de componentes

```mermaid
graph TB
    subgraph fontes["Fontes"]
        F1["DOU (JSON)"]
        F2["Querido Diário (API)"]
        F3["Bancas / órgãos (httpx)"]
        F4["Canário (RSS/WP-REST)"]
    end

    subgraph ingest["Ingestão — worker arq, filas separadas"]
        AD["SourceAdapter registry<br/>httpx + selectolax<br/>(Playwright ~ eliminado)"]
        Q1["fila: discovery<br/>3x/dia"]
        Q2["fila: watch<br/>a cada 30 min<br/>só depth_tier ≥ 1"]
        Q3["fila: ingest<br/>concorrência 2<br/>parse + embed"]
        Q4["fila: notify"]
    end

    subgraph proc["Processamento de documento"]
        RT["Roteador de parser<br/>PyMuPDF → Docling → OCR"]
        EX["Extração estruturada<br/>Sonnet 5 + Batch API<br/>campo + página + trecho + confiança"]
        DF["Diff de retificação<br/>determinístico + Haiku só redige"]
        EM["Embedding<br/>voyage-context-4 → halfvec(1024)"]
    end

    subgraph dados["Persistência"]
        PG[("Postgres 17<br/>pgvector + tsvector(pt_unaccent)<br/>+ pg_trgm + unaccent<br/><br/>canônico · versões · chunks<br/>usuários · alertas · billing")]
        R2[("Object storage (R2/S3)<br/>content-addressed<br/>raw/{sha256}.pdf<br/>NUNCA deletado")]
        RD[("Redis<br/>cache por filtro · locks<br/>quotas · fila arq")]
    end

    subgraph app["Aplicação"]
        API["FastAPI<br/>keyset pagination<br/>response_model tipado"]
        FE["Next.js PWA<br/>SSG/ISR p/ SEO"]
        NT["Notificações<br/>e-mail · Telegram · WhatsApp"]
    end

    F1 & F2 & F3 & F4 --> AD
    AD --> Q1 --> PG
    Q1 --> Q2 --> RT
    RT --> Q3
    Q3 --> EX & DF & EM
    EX & DF & EM --> PG
    RT --> R2
    DF --> Q4 --> NT
    PG --> API
    RD --> API
    API --> FE
    R2 -.->|URL assinada 15min| FE
```

### As três mudanças estruturais

1. **Playwright some da descoberta.** DOU e Querido Diário servem JSON; as bancas raspáveis servem HTML estático. `httpx + selectolax` faz o mesmo com ~1% da memória. A imagem da API deixa de carregar Firefox.
2. **Profundidade sob demanda (`depth_tier`).** Concurso sem nenhum usuário acompanhando fica com metadado raso e custo ~zero. Quando alguém marca "vigiar", ele sobe de tier: o worker busca o PDF na origem, extrai, chunka, embeda e passa a monitorar a cada 30 min. **Isso alinha custo de LLM com valor entregue** — é a decisão que torna o produto viável para um dev solo.
3. **Nada é deletado.** Documento é imutável e endereçado por hash; retificação é **versão nova**, nunca `UPDATE`. É daí que sai o único ativo que dinheiro não compra retroativamente: a série histórica de versões de edital.

## 3. Modelo de dados alvo

```mermaid
erDiagram
    CONTESTS ||--o{ CONTEST_SOURCES : "visto por N fontes"
    CONTESTS ||--o{ DOCUMENTS : "versões (nunca UPDATE)"
    CONTESTS ||--o{ CONTEST_CHANGES : "o que mudou"
    CONTESTS ||--o{ CONTEST_FIELDS : "campo + âncora"
    DOCUMENTS ||--o{ CHUNKS : "chunks vetoriais"
    MUNICIPIOS ||--o{ CONTESTS : "IBGE"
    PROFILES ||--o{ CONTEST_FOLLOWS : "vigia"
    PROFILES ||--o{ ALERTS : "configura"
    PROFILES ||--|| SUBSCRIPTIONS : "assina"
    ALERTS ||--o{ ALERT_DELIVERIES : "entregas idempotentes"
    CONTESTS ||--o{ CONTEST_FOLLOWS : ""

    CONTESTS {
        int id PK
        text identity_key UK "orgao+uf+ano+numero — SEM a data"
        char2 uf "promovido de dentro de info"
        int ibge_code FK
        date inscricao_inicio "DATE, não VARCHAR"
        date inscricao_fim "DATE + índice"
        date data_prova
        text data_limite_raw "texto cru, para auditoria"
        text situacao "aberto|encerrado|suspenso|cancelado"
        text banca
        text_array niveis "GIN"
        text_array areas "GIN"
        numeric salario_min
        numeric salario_max
        int vagas
        tsvector search_vector "GENERATED, pt_unaccent, GIN"
        timestamptz archived_at "soft delete — NUNCA DELETE"
    }
    CONTEST_SOURCES {
        text source "dou|querido_diario|banca|..."
        text external_id "UNIQUE(source, external_id)"
        real match_confidence
        jsonb raw_payload
    }
    DOCUMENTS {
        char64 sha256 "UNIQUE(contest_id, sha256)"
        text tipo "abertura|retificacao|anexo|convocacao"
        text s3_key "content-addressed"
        text texto_s3_key "markdown extraído"
        timestamptz first_seen_at
        timestamptz superseded_at
    }
    CONTEST_FIELDS {
        text campo
        text valor
        int pagina "CHECK: sem âncora, a linha não existe"
        text trecho_citado
        real confianca
    }
    CHUNKS {
        halfvec embedding "HNSW m=16 ef_construction=200"
        tsvector tsv "GIN, pt_unaccent"
        text_array secao_path "['8','8.2','8.2.1']"
        bigint parent_id "small-to-big"
        bool vigente "retificado = false"
        char2 uf "denormalizado: filtra ANTES do HNSW"
    }
```

**A regra que vira invariante de schema:** `contest_fields` guarda valor **+ documento + página + trecho + confiança**. Um `CHECK` garante que campo sem âncora não existe. Assim, "nunca exibir prazo sem citação" deixa de ser disciplina de código e vira impossibilidade estrutural — o que importa num domínio onde uma data errada custa um concurso ao usuário.

**A correção de identidade:** hoje `fingerprint = sha256(orgao|link|data_limite)`. Prorrogar a inscrição — o evento mais comum — muda o hash e **insere duplicata**. A identidade passa a ser `orgao+uf+ano+numero_edital`; o prazo vira atributo versionado. Isso conserta o bug e, de quebra, entrega o histórico de retificações.

## 4. Busca híbrida

Uma query SQL, sem serviço novo. RRF (Reciprocal Rank Fusion) com k=60 funde o ranking denso (pgvector/HNSW) e o lexical (tsvector com dicionário `pt_unaccent`), porque score de cosseno e `ts_rank` não são comparáveis entre si — RRF usa só **posição**, é imune a escala.

```mermaid
flowchart LR
    Q["'concurso de TI no<br/>nordeste até 5 mil'"] --> QU["Query understanding<br/>Haiku 4.5, ~50ms<br/>→ filtros estruturados"]
    QU --> CH["Chips removíveis na UI<br/>(o usuário vê como foi lido)"]
    QU --> F["WHERE uf = ANY(...)<br/>AND vigente<br/>AND salario &lt;= 5000"]
    F --> D["Denso<br/>HNSW ef_search=200<br/>LIMIT 100"]
    F --> S["Esparso<br/>ts_rank_cd<br/>LIMIT 100"]
    D --> RRF["RRF k=60<br/>w_denso 1,0 · w_lexical 0,7"]
    S --> RRF
    RRF --> RR["Rerank voyage-2.5<br/>top-50 → top-8..12"]
    RR --> G{"query é<br/>interrogativa?"}
    G -->|não, ~90%| L["lista rankeada<br/>custo de LLM: R$0"]
    G -->|sim| GEN["Sonnet 5 + citations<br/>valida cited_text literal"]
```

Três detalhes que quebram se ignorados:

- **`unaccent` no dicionário é obrigatório.** O usuário digita `nivel medio`; o edital diz `nível médio`. Sem `pt_unaccent`, não casa.
- **`SET LOCAL hnsw.iterative_scan = 'relaxed_order'`** (pgvector 0.8+). Sem isso, `ORDER BY embedding <=> ?` combinado com `WHERE uf = 'PE'` cai no *filter trap* e devolve **menos linhas que o LIMIT, em silêncio**. Toda query do produto tem filtro.
- **Peso lexical alto (0,7).** Edital é cheio de termo literal: número de item, nome exato de cargo, número do edital. Busca só semântica erra feio nisso.
- **Nunca rerankear antes de filtrar.** Rerankear 50 chunks de editais vencidos é pagar para ordenar lixo.

Limitação conhecida do `ts_rank`: ele **não usa IDF**, então `edital`, `concurso` e `anexo` pesam tanto quanto `papiloscopista`. Quando isso aparecer nas métricas, a saída é a extensão ParadeDB `pg_search` (BM25 real) — ainda dentro do Postgres, sem subir Elasticsearch.

## 5. Camada de usuário

```mermaid
sequenceDiagram
    participant U as Usuário
    participant FE as Next.js PWA
    participant API as FastAPI
    participant SB as Supabase Auth
    participant PG as Postgres
    participant W as Worker (arq)
    participant N as Telegram/E-mail/WhatsApp

    U->>FE: usa anônimo (device_id) — sem fricção
    U->>FE: clica "vigiar este concurso"
    FE->>SB: Google OIDC / magic link
    SB-->>FE: JWT (ES256)
    FE->>API: POST /v1/watchlist (Bearer)
    API->>API: valida JWT por JWKS (sem SDK no caminho quente)
    API->>PG: INSERT contest_follows + depth_tier++
    Note over W: a cada 30 min, só concursos com watcher
    W->>W: baixa documentos da origem, sha256
    W->>PG: sha256 novo? → INSERT documents (nunca UPDATE)
    W->>W: diff determinístico + Haiku redige o delta
    W->>PG: INSERT contest_changes
    W->>PG: fan-out ON WRITE: quais alertas casam?
    W->>N: "inscrição prorrogada de 30/09 para 15/10" + página do PDF
    Note over PG: alert_deliveries UNIQUE(alert_id,contest_id,change_id,canal)<br/>ON CONFLICT DO NOTHING = rodar 2x não notifica 2x
```

**Fan-out ON WRITE, não on read.** Edital novo é evento raro (dezenas/dia); abertura de app é frequente. A query invertida — "quais alertas casam com ESTE edital" — roda ~200x/dia sobre índices GIN, em milissegundos. Fan-out on read reavaliaria os critérios a cada abertura de tela.

| Camada | Escolha | Por quê |
| --- | --- | --- |
| Auth | Supabase Auth (Google OIDC + magic link) | `auth.users` no mesmo Postgres; `profiles.user_id` referencia direto, sem federação |
| Sessão | JWT curto + refresh opaco rotacionado em cookie `httpOnly` | revogação real no logout |
| E-mail | Resend, subdomínios separados `mail.` / `news.` com SPF+DKIM+DMARC | o SMTP embutido do Supabase tem rate limit que não serve para produção |
| Push barato | Telegram Bot API (grátis) | canal padrão do plano gratuito |
| Push caro | WhatsApp Cloud API, template **UTILITY** | `MARKETING` custa ~7,8x mais pelo mesmo envio |
| Pagamento | Mercado Pago, PIX à vista no plano anual | PIX é o meio dominante no Brasil; taxa 0,99% |
| Frontend | Next.js PWA (SSG/ISR) | busca orgânica ("edital prefeitura X 2026") é o canal de aquisição nº 1 — app nativo tem SEO zero |

**LGPD:** base legal do perfil é **execução de contrato** (art. 7º, V), não consentimento — consentimento é revogável e quebraria a funcionalidade central. E-mail promocional, aí sim, consentimento granular com checkbox desmarcado e `policy_version` gravada. **Não colete raça nem deficiência** — é dado sensível (art. 5º, II) e cortá-los custa zero em valor de produto.

## 6. O risco que define a arquitetura

Este produto tem um modo de falha que não é exceção: **é sucesso vazio**. O layout muda, o job termina `OK` e grava zero — exatamente o que está acontecendo hoje com os PDFs. Nenhum teste mockado detecta isso.

Três defesas, e as três são obrigatórias:

1. **Alarme estatístico de volume.** Tabela `scrape_runs` por fonte, com alerta quando a contagem cai mais de 40% versus a mediana móvel de 7 dias, ou a taxa de nulos por campo sobe mais de 20 pontos.
2. **Canário ao vivo diário**, fora do CI de PR (`pytest -m live`), afirmando invariantes estruturais contra o site real.
3. **Fail-closed na exibição.** Campo sem âncora não é exibido. Resposta de LLM cujo `cited_text` não existe literalmente no chunk é rejeitada, não corrigida.

> A regra de produto não-negociável: se a resposta menciona **prazo, data, taxa ou requisito** e não tem citação verificável, não exiba a resposta — mostre o trecho cru e o link do PDF. Uma data alucinada aqui custa um ano de vida do usuário.
