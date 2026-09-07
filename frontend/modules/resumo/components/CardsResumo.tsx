import { rotuloFonte } from "@/modules/concursos/formatters";
import { obterResumo } from "@/modules/resumo/api";

function Numero({ rotulo, valor }: { rotulo: string; valor: number | string }) {
  return (
    <div className="rounded-lg border border-zinc-200 bg-white p-4 dark:border-zinc-800 dark:bg-zinc-900">
      <p className="text-2xl font-semibold text-zinc-900 dark:text-zinc-100">
        {typeof valor === "number" ? valor.toLocaleString("pt-BR") : valor}
      </p>
      <p className="mt-0.5 text-sm text-zinc-500 dark:text-zinc-400">{rotulo}</p>
    </div>
  );
}

/** Numeros gerais da base. Componente de servidor: busca os proprios dados. */
export async function CardsResumo() {
  const resumo = await obterResumo();
  const fontes = resumo.por_fonte.slice(0, 2);

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Numero rotulo="concursos na base" valor={resumo.total} />
      <Numero rotulo="com inscrição aberta" valor={resumo.abertos} />
      {fontes.map((fonte) => (
        <Numero
          key={fonte.situacao}
          rotulo={`via ${rotuloFonte(fonte.situacao)}`}
          valor={fonte.total}
        />
      ))}
    </div>
  );
}

export function EsqueletoResumo() {
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {[0, 1, 2, 3].map((i) => (
        <div
          key={i}
          className="h-[86px] animate-pulse rounded-lg border border-zinc-200 bg-zinc-50 dark:border-zinc-800 dark:bg-zinc-900"
        />
      ))}
    </div>
  );
}
