/**
 * Cliente HTTP compartilhado entre os modulos.
 *
 * Cada modulo tem seu proprio arquivo de API e usa este cliente como base, para
 * que tratamento de erro, URL base e headers fiquem em um lugar so.
 */

const BASE_URL = process.env.API_URL ?? "http://localhost:8000";

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
    readonly url: string,
  ) {
    super(message);
    this.name = "ApiError";
  }
}

type QueryValue = string | number | boolean | undefined | null;

/** Monta a querystring ignorando valores vazios, para nao enviar filtro em branco. */
export function toQuery(params: Record<string, QueryValue>): string {
  const busca = new URLSearchParams();

  for (const [chave, valor] of Object.entries(params)) {
    if (valor === undefined || valor === null || valor === "") continue;
    busca.set(chave, String(valor));
  }

  const texto = busca.toString();
  return texto ? `?${texto}` : "";
}

/**
 * GET tipado na API.
 *
 * Em Next 16 o fetch NAO e cacheado por padrao, entao cada chamada bate na API.
 * Para dados que mudam pouco, use `revalidate`.
 */
export async function apiGet<T>(
  caminho: string,
  options: { revalidate?: number; tags?: string[] } = {},
): Promise<T> {
  const url = `${BASE_URL}${caminho}`;

  const resposta = await fetch(url, {
    headers: { Accept: "application/json" },
    next: {
      revalidate: options.revalidate,
      tags: options.tags,
    },
  });

  if (!resposta.ok) {
    throw new ApiError(
      `A API respondeu ${resposta.status} em ${caminho}`,
      resposta.status,
      url,
    );
  }

  return (await resposta.json()) as T;
}
