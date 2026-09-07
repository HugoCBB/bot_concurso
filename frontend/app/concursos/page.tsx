import { Suspense } from "react";

import { listarConcursos, obterFiltros } from "@/modules/concursos/api";
import { CardConcurso } from "@/modules/concursos/components/CardConcurso";
import { Filtros } from "@/modules/concursos/components/Filtros";
import { Paginacao } from "@/modules/concursos/components/Paginacao";

export const metadata = { title: "Concursos" };

/**
 * Em Next 16 `searchParams` e uma Promise: o acesso sincrono da v15 foi
 * removido de vez.
 */
type Props = {
  searchParams: Promise<Record<string, string | string[] | undefined>>;
};

function primeiro(valor: string | string[] | undefined): string | undefined {
  return Array.isArray(valor) ? valor[0] : valor;
}

async function Lista({ busca }: { busca: Record<string, string | undefined> }) {
  const pagina = await listarConcursos({
    uf: busca.uf,
    situacao: busca.situacao,
    source: busca.source,
    nivel: busca.nivel,
    q: busca.q,
    page: Number(busca.page ?? 1),
  });

  if (pagina.items.length === 0) {
    return (
      <p className="rounded-lg border border-dashed border-zinc-300 p-8 text-center text-zinc-500 dark:border-zinc-700 dark:text-zinc-400">
        Nenhum concurso encontrado com esses filtros.
      </p>
    );
  }

  const queryBase = new URLSearchParams(
    Object.entries(busca).filter(([chave, valor]) => valor && chave !== "page") as [string, string][],
  ).toString();

  return (
    <>
      <ul className="space-y-3">
        {pagina.items.map((concurso) => (
          <CardConcurso key={concurso.id} concurso={concurso} />
        ))}
      </ul>

      <Paginacao
        page={pagina.page}
        pages={pagina.pages}
        total={pagina.total}
        queryBase={queryBase}
      />
    </>
  );
}

function EsqueletoLista() {
  return (
    <ul className="space-y-3">
      {[0, 1, 2, 3, 4].map((i) => (
        <li
          key={i}
          className="h-[104px] animate-pulse rounded-lg border border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900"
        />
      ))}
    </ul>
  );
}

export default async function Page({ searchParams }: Props) {
  const params = await searchParams;

  const busca = {
    uf: primeiro(params.uf),
    situacao: primeiro(params.situacao),
    source: primeiro(params.source),
    nivel: primeiro(params.nivel),
    q: primeiro(params.q),
    page: primeiro(params.page),
  };

  const opcoes = await obterFiltros();
  const chaveSuspense = JSON.stringify(busca);

  return (
    <div className="space-y-5">
      <h1 className="text-2xl font-semibold">Concursos</h1>

      <Filtros opcoes={opcoes} />

      <Suspense key={chaveSuspense} fallback={<EsqueletoLista />}>
        <Lista busca={busca} />
      </Suspense>
    </div>
  );
}
