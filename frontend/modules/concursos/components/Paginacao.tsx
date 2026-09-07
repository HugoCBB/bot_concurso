import Link from "next/link";

interface Props {
  page: number;
  pages: number;
  total: number;
  /** Querystring atual sem o parametro `page`, para preservar os filtros. */
  queryBase: string;
}

function href(queryBase: string, page: number): string {
  const separador = queryBase ? "&" : "";
  return `/concursos?${queryBase}${separador}page=${page}`;
}

export function Paginacao({ page, pages, total, queryBase }: Props) {
  if (pages <= 1) return null;

  const anterior = page > 1 ? page - 1 : null;
  const proxima = page < pages ? page + 1 : null;

  const estilo =
    "rounded-md border border-zinc-200 px-3 py-1.5 text-sm transition hover:bg-zinc-50 dark:border-zinc-800 dark:hover:bg-zinc-800";

  return (
    <nav className="mt-6 flex items-center justify-between" aria-label="Paginação">
      <p className="text-sm text-zinc-500 dark:text-zinc-400">
        Página {page} de {pages} · {total.toLocaleString("pt-BR")} concursos
      </p>

      <div className="flex gap-2">
        {anterior ? (
          <Link href={href(queryBase, anterior)} className={estilo}>
            Anterior
          </Link>
        ) : (
          <span className={`${estilo} cursor-not-allowed opacity-40`}>Anterior</span>
        )}

        {proxima ? (
          <Link href={href(queryBase, proxima)} className={estilo}>
            Próxima
          </Link>
        ) : (
          <span className={`${estilo} cursor-not-allowed opacity-40`}>Próxima</span>
        )}
      </div>
    </nav>
  );
}
