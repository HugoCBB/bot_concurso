import Link from "next/link";
import { notFound } from "next/navigation";

import { obterConcurso } from "@/modules/concursos/api";
import { EtiquetaSituacao } from "@/modules/concursos/components/EtiquetaSituacao";
import { diasRestantes, formatarData, rotuloFonte, textoPrazo } from "@/modules/concursos/formatters";
import { ApiError } from "@/modules/shared/api/client";
import type { Contest } from "@/modules/shared/api/types";

/** Em Next 16 `params` e uma Promise, como `searchParams`. */
type Props = { params: Promise<{ id: string }> };

async function carregar(id: string): Promise<Contest> {
  try {
    return await obterConcurso(Number(id));
  } catch (erro) {
    if (erro instanceof ApiError && erro.status === 404) notFound();
    throw erro;
  }
}

export async function generateMetadata({ params }: Props) {
  const { id } = await params;
  const concurso = await carregar(id);
  return { title: concurso.orgao };
}

function Campo({ rotulo, children }: { rotulo: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-medium uppercase tracking-wide text-zinc-500 dark:text-zinc-400">
        {rotulo}
      </dt>
      <dd className="mt-0.5 text-sm text-zinc-900 dark:text-zinc-100">{children}</dd>
    </div>
  );
}

/** Nao informado e diferente de vazio: o usuario precisa saber a diferenca. */
function Valor({ children }: { children: React.ReactNode }) {
  if (!children) {
    return <span className="text-zinc-400 dark:text-zinc-500">não informado na fonte</span>;
  }
  return <>{children}</>;
}

export default async function Page({ params }: Props) {
  const { id } = await params;
  const concurso = await carregar(id);

  const fim = formatarData(concurso.inscricao_fim);
  const restante = textoPrazo(diasRestantes(concurso.inscricao_fim));

  return (
    <article className="space-y-6">
      <Link
        href="/concursos"
        className="text-sm text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
      >
        ← Voltar
      </Link>

      <header className="space-y-2">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <h1 className="text-2xl font-semibold">{concurso.orgao}</h1>
          <EtiquetaSituacao situacao={concurso.situacao} />
        </div>
        {concurso.info && (
          <p className="text-zinc-600 dark:text-zinc-400">{concurso.info}</p>
        )}
      </header>

      <dl className="grid gap-4 rounded-lg border border-zinc-200 bg-white p-4 sm:grid-cols-2 dark:border-zinc-800 dark:bg-zinc-900">
        <Campo rotulo="Cargo">
          <Valor>{concurso.cargo}</Valor>
        </Campo>
        <Campo rotulo="Escolaridade">
          <Valor>{concurso.nivel}</Valor>
        </Campo>
        <Campo rotulo="Estado">
          <Valor>{concurso.uf}</Valor>
        </Campo>
        <Campo rotulo="Inscrições até">
          {fim ? (
            <>
              {fim}
              {restante && (
                <span className="text-zinc-500 dark:text-zinc-400"> · {restante}</span>
              )}
            </>
          ) : (
            <Valor>{null}</Valor>
          )}
        </Campo>
        <Campo rotulo="Prazo como veio da fonte">
          <Valor>{concurso.data_limite}</Valor>
        </Campo>
        <Campo rotulo="Fonte">{rotuloFonte(concurso.source)}</Campo>
      </dl>

      <section className="space-y-2">
        <h2 className="text-sm font-medium">Documentos</h2>
        {concurso.editais.length > 0 ? (
          <ul className="space-y-1 text-sm">
            {concurso.editais.map((edital) => (
              <li key={edital.id}>
                <a
                  href={edital.s3_url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="text-sky-700 underline dark:text-sky-400"
                >
                  {edital.tipo}
                </a>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-sm text-zinc-500 dark:text-zinc-400">
            Nenhum documento arquivado. Consulte a publicação original.
          </p>
        )}
      </section>

      <a
        href={concurso.link}
        target="_blank"
        rel="noopener noreferrer"
        className="inline-block rounded-md bg-zinc-900 px-4 py-2 text-sm font-medium text-white transition hover:bg-zinc-700 dark:bg-zinc-100 dark:text-zinc-900 dark:hover:bg-zinc-300"
      >
        Ver publicação oficial
      </a>
    </article>
  );
}
