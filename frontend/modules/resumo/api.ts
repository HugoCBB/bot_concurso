/** API do modulo de resumo (numeros gerais da base). */

import { apiGet } from "@/modules/shared/api/client";
import type { Resumo } from "@/modules/shared/api/types";

/**
 * Busca os numeros gerais.
 *
 * Sem `revalidate` de proposito: com ele, o Next trata o fetch como cacheado e
 * tenta gerar a pagina no BUILD -- onde a API nao existe, e o build quebra. O
 * componente que chama esta dentro de <Suspense>, entao o esqueleto vai no
 * shell prerenderizado e o dado chega em tempo de requisicao.
 */
export async function obterResumo(): Promise<Resumo> {
  return apiGet<Resumo>("/api/contests/resumo", { tags: ["resumo"] });
}
