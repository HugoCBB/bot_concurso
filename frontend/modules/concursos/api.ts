/**
 * API do modulo de concursos.
 *
 * Cada pagina consome daqui, e nao do fetch cru: se o backend mudar um caminho
 * ou um parametro, muda-se este arquivo e nada mais.
 */

import { apiGet, toQuery } from "@/modules/shared/api/client";
import type {
  Contest,
  FiltrosDisponiveis,
  PaginaContests,
} from "@/modules/shared/api/types";

export interface FiltrosBusca {
  uf?: string;
  situacao?: string;
  source?: string;
  nivel?: string;
  q?: string;
  page?: number;
  size?: number;
}

/** Lista concursos com filtro e paginacao feitos no banco. */
export async function listarConcursos(filtros: FiltrosBusca = {}): Promise<PaginaContests> {
  const query = toQuery({
    uf: filtros.uf,
    situacao: filtros.situacao,
    source: filtros.source,
    nivel: filtros.nivel,
    q: filtros.q,
    page: filtros.page ?? 1,
    size: filtros.size ?? 20,
  });

  return apiGet<PaginaContests>(`/api/contests/${query}`, { tags: ["concursos"] });
}

/** Detalhe de um concurso, com seus documentos. */
export async function obterConcurso(id: number): Promise<Contest> {
  return apiGet<Contest>(`/api/contests/${id}`, { tags: ["concursos", `concurso-${id}`] });
}

/**
 * Valores de filtro presentes no banco.
 *
 * Tambem sem `revalidate`: e chamado direto no corpo da pagina, fora de
 * Suspense, entao cachea-lo faria o Next tentar resolve-lo durante o build.
 */
export async function obterFiltros(): Promise<FiltrosDisponiveis> {
  return apiGet<FiltrosDisponiveis>("/api/contests/filtros", { tags: ["filtros"] });
}
