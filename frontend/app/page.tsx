import Link from "next/link";
import { Suspense } from "react";

import { CardsResumo, EsqueletoResumo } from "@/modules/resumo/components/CardsResumo";

/**
 * Renderizada a cada requisicao.
 *
 * Sem isto, esta rota nao usa nenhuma API de request-time (nao le searchParams
 * nem cookies), entao o Next a prerenderiza durante `next build` -- e o fetch
 * do resumo roda no build, onde a API nao existe. As rotas /concursos ja sao
 * dinamicas porque leem searchParams e params.
 */
export const dynamic = "force-dynamic";

export default function Page() {
  return (
    <div className="space-y-6">
      <section>
        <h1 className="text-2xl font-semibold">Concursos públicos, de fonte oficial</h1>
        <p className="mt-2 max-w-2xl text-zinc-600 dark:text-zinc-400">
          Coleta diária do Diário Oficial da União, de diários municipais e de portais
          agregadores, com o prazo de inscrição tipado quando a fonte o informa.
        </p>
      </section>

      <Suspense fallback={<EsqueletoResumo />}>
        <CardsResumo />
      </Suspense>

      <Link
        href="/concursos"
        className="inline-block rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-zinc-700 dark:bg-zinc-100 dark:text-zinc-900 dark:hover:bg-zinc-300"
      >
        Ver concursos
      </Link>
    </div>
  );
}
