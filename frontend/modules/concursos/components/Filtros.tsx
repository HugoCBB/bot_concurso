"use client";

import { useRouter, useSearchParams } from "next/navigation";
import { useTransition } from "react";

import { rotuloFonte, rotuloSituacao } from "@/modules/concursos/formatters";
import type { FiltrosDisponiveis } from "@/modules/shared/api/types";

/**
 * Filtros da listagem.
 *
 * As opcoes vem do banco (/api/contests/filtros), entao a interface nunca
 * oferece uma UF ou um nivel que nao tem nenhum concurso.
 */
export function Filtros({ opcoes }: { opcoes: FiltrosDisponiveis }) {
  const router = useRouter();
  const searchParams = useSearchParams();
  const [pendente, iniciarTransicao] = useTransition();

  function aplicar(chave: string, valor: string) {
    const params = new URLSearchParams(searchParams.toString());

    if (valor) {
      params.set(chave, valor);
    } else {
      params.delete(chave);
    }

    params.delete("page");

    iniciarTransicao(() => {
      router.push(`/concursos?${params.toString()}`);
    });
  }

  const seletor =
    "w-full rounded-md border border-zinc-200 bg-white px-3 py-2 text-sm dark:border-zinc-800 dark:bg-zinc-900";

  return (
    <div
      className={`grid gap-3 sm:grid-cols-2 lg:grid-cols-4 ${pendente ? "opacity-60" : ""}`}
      aria-busy={pendente}
    >
      <label className="block">
        <span className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
          Buscar
        </span>
        <input
          type="search"
          name="q"
          defaultValue={searchParams.get("q") ?? ""}
          placeholder="Órgão ou cargo"
          className={seletor}
          onKeyDown={(evento) => {
            if (evento.key === "Enter") {
              aplicar("q", evento.currentTarget.value.trim());
            }
          }}
        />
      </label>

      <label className="block">
        <span className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
          Estado
        </span>
        <select
          className={seletor}
          value={searchParams.get("uf") ?? ""}
          onChange={(evento) => aplicar("uf", evento.target.value)}
        >
          <option value="">Todos</option>
          {opcoes.ufs.map((uf) => (
            <option key={uf} value={uf}>
              {uf}
            </option>
          ))}
        </select>
      </label>

      <label className="block">
        <span className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
          Situação
        </span>
        <select
          className={seletor}
          value={searchParams.get("situacao") ?? ""}
          onChange={(evento) => aplicar("situacao", evento.target.value)}
        >
          <option value="">Todas</option>
          {opcoes.situacoes.map((situacao) => (
            <option key={situacao} value={situacao}>
              {rotuloSituacao(situacao)}
            </option>
          ))}
        </select>
      </label>

      <label className="block">
        <span className="mb-1 block text-xs font-medium text-zinc-600 dark:text-zinc-400">
          Fonte
        </span>
        <select
          className={seletor}
          value={searchParams.get("source") ?? ""}
          onChange={(evento) => aplicar("source", evento.target.value)}
        >
          <option value="">Todas</option>
          {opcoes.fontes.map((fonte) => (
            <option key={fonte} value={fonte}>
              {rotuloFonte(fonte)}
            </option>
          ))}
        </select>
      </label>
    </div>
  );
}
