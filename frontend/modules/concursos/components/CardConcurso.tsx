import Link from "next/link";

import { EtiquetaSituacao } from "@/modules/concursos/components/EtiquetaSituacao";
import { diasRestantes, formatarData, rotuloFonte, textoPrazo } from "@/modules/concursos/formatters";
import type { Contest } from "@/modules/shared/api/types";

/** Texto do prazo. Sem prazo conhecido nao inventa nada: diz que nao consta. */
function Prazo({ concurso }: { concurso: Contest }) {
  const data = formatarData(concurso.inscricao_fim);

  if (!data) {
    return <span className="text-zinc-400 dark:text-zinc-500">Prazo não informado na fonte</span>;
  }

  const dias = diasRestantes(concurso.inscricao_fim);
  const restante = textoPrazo(dias);
  const urgente = dias !== null && dias >= 0 && dias <= 7;

  return (
    <span className={urgente ? "font-medium text-red-600 dark:text-red-400" : ""}>
      Até {data}
      {restante && <span className="text-zinc-500 dark:text-zinc-400"> · {restante}</span>}
    </span>
  );
}

export function CardConcurso({ concurso }: { concurso: Contest }) {
  return (
    <li className="group rounded-lg border border-zinc-200 bg-white transition hover:border-zinc-300 hover:shadow-sm dark:border-zinc-800 dark:bg-zinc-900 dark:hover:border-zinc-700">
      <Link href={`/concursos/${concurso.id}`} className="block p-4">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h3 className="font-medium text-zinc-900 group-hover:underline dark:text-zinc-100">
            {concurso.orgao}
          </h3>
          <EtiquetaSituacao situacao={concurso.situacao} />
        </div>

        {(concurso.cargo || concurso.nivel) && (
          <p className="mt-1 text-sm text-zinc-600 dark:text-zinc-400">
            {[concurso.cargo, concurso.nivel].filter(Boolean).join(" · ")}
          </p>
        )}

        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <Prazo concurso={concurso} />
          {concurso.uf && (
            <span className="rounded bg-zinc-100 px-1.5 py-0.5 text-xs font-medium text-zinc-700 dark:bg-zinc-800 dark:text-zinc-300">
              {concurso.uf}
            </span>
          )}
          <span className="text-xs text-zinc-400 dark:text-zinc-500">
            {rotuloFonte(concurso.source)}
          </span>
        </div>
      </Link>
    </li>
  );
}
