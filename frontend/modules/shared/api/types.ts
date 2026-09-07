/**
 * Tipos espelhados do OpenAPI da API (modules/schemas/contest.py).
 *
 * Enquanto a rota devolvia `Page[dict]` nao havia contrato para espelhar. Com os
 * schemas tipados no backend, estes tipos podem ser gerados automaticamente:
 *   bunx openapi-typescript http://localhost:8000/openapi.json -o modules/shared/api/schema.d.ts
 */

export type Situacao = "aberto" | "encerrado" | "suspenso" | "cancelado" | "a_definir";

export type Fonte = "pci" | "querido_diario" | "dou";

export interface Edital {
  id: number;
  s3_url: string;
  tipo: string;
  origem_url: string | null;
}

export interface Contest {
  id: number;
  fingerprint: string;
  source: string;

  orgao: string;
  uf: string;
  info: string;
  cargo: string;
  nivel: string;

  data_limite: string;
  inscricao_inicio: string | null;
  inscricao_fim: string | null;

  situacao: string;
  link: string;

  created_at: string;
  updated_at: string;

  editais: Edital[];
}

export interface PaginaContests {
  items: Contest[];
  total: number;
  page: number;
  size: number;
  pages: number;
}

export interface FiltrosDisponiveis {
  ufs: string[];
  situacoes: string[];
  fontes: string[];
  niveis: string[];
}

export interface ContagemPorSituacao {
  situacao: string;
  total: number;
}

export interface Resumo {
  total: number;
  abertos: number;
  por_situacao: ContagemPorSituacao[];
  por_fonte: ContagemPorSituacao[];
  atualizado_em: string | null;
}
