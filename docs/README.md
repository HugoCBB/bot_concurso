# Documentação — Bot de Concurso

| Documento | O que responde |
| --- | --- |
| [01 — Arquitetura Atual](./01-arquitetura-atual.md) | Como o sistema funciona hoje: componentes, fluxo do job, rotas, modelo de dados, infraestrutura |
| [02 — Arquitetura Alvo](./02-arquitetura-alvo.md) | Para onde vai: estratégia de fontes, modelo de dados novo, busca híbrida, camada de usuário |
| [03 — Pontos de Melhoria](./03-pontos-de-melhoria.md) | 24 problemas auditados no código, com `arquivo:linha`, ordenados por gravidade |
| [04 — Roadmap](./04-roadmap.md) | Fases com duração realista, métrica de KILL/CONTINUE, custos, e o que **não** construir |
| [05 — Fase 0 executada](./05-fase-0-executada.md) | O que já foi corrigido, como foi verificado, e o que ficou para a Fase 1 |

## Leitura rápida — os três achados que mais importam

1. **O download de editais está morto e não aparece em log nenhum.** O PCI protegeu os PDFs com Cloudflare Turnstile; `href.endswith(".pdf")` nunca casa e o job termina com sucesso gravando zero editais. Verificado por requisição HTTP real em 06/09/2026. → [02 §0](./02-arquitetura-alvo.md#0-antes-de-tudo-um-achado-que-muda-a-prioridade)
2. **`cleanup_expired` apaga o histórico do banco e do S3 a cada 6 horas** — exatamente o corpus que o RAG precisaria indexar, e o único ativo que um concorrente com mais dinheiro não compra retroativamente. → [03 §A1](./03-pontos-de-melhoria.md#a1-o-histórico-é-destruído-a-cada-job)
3. **Raspar mais portais é a resposta errada.** Agregador é cópia derivada: seu teto de qualidade vira o teto dele. A saída é subir na cadeia — DOU e Querido Diário servem JSON, sem bloqueio e sem risco jurídico. → [02 §1](./02-arquitetura-alvo.md#1-as-decisões-centrais)

## Como os diagramas são renderizados

Todos os diagramas são [Mermaid](https://mermaid.js.org/) em blocos ```` ```mermaid ````. GitHub, GitLab e VS Code (com a extensão Markdown Preview Mermaid Support) renderizam nativamente.
