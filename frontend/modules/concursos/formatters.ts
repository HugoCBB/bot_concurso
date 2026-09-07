/** Formatacao de exibicao do modulo de concursos. */

const ROTULOS_SITUACAO: Record<string, string> = {
  aberto: "Inscrições abertas",
  encerrado: "Encerrado",
  suspenso: "Suspenso",
  cancelado: "Cancelado",
  a_definir: "Prazo a definir",
};

const ROTULOS_FONTE: Record<string, string> = {
  pci: "PCI Concursos",
  querido_diario: "Diário municipal",
  dou: "Diário Oficial da União",
};

export function rotuloSituacao(situacao: string): string {
  return ROTULOS_SITUACAO[situacao] ?? situacao;
}

export function rotuloFonte(fonte: string): string {
  return ROTULOS_FONTE[fonte] ?? fonte;
}

/** Classes da etiqueta de situacao, por estado do certame. */
export function corSituacao(situacao: string): string {
  switch (situacao) {
    case "aberto":
      return "bg-emerald-50 text-emerald-700 ring-emerald-600/20 dark:bg-emerald-950 dark:text-emerald-300 dark:ring-emerald-400/20";
    case "encerrado":
      return "bg-zinc-100 text-zinc-600 ring-zinc-500/20 dark:bg-zinc-800 dark:text-zinc-400 dark:ring-zinc-400/20";
    case "suspenso":
      return "bg-amber-50 text-amber-700 ring-amber-600/20 dark:bg-amber-950 dark:text-amber-300 dark:ring-amber-400/20";
    default:
      return "bg-sky-50 text-sky-700 ring-sky-600/20 dark:bg-sky-950 dark:text-sky-300 dark:ring-sky-400/20";
  }
}

/** Data ISO para dd/mm/aaaa. Devolve null quando a fonte nao informou prazo. */
export function formatarData(iso: string | null): string | null {
  if (!iso) return null;

  const data = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(data.getTime())) return null;

  return data.toLocaleDateString("pt-BR");
}

/**
 * Dias restantes ate o prazo.
 *
 * Devolve null quando nao ha prazo conhecido -- que e o caso de todo concurso
 * vindo de diario municipal, porque o trecho indexado nao traz a data e o
 * sistema nao a adivinha.
 */
export function diasRestantes(iso: string | null): number | null {
  if (!iso) return null;

  const prazo = new Date(`${iso}T00:00:00`);
  if (Number.isNaN(prazo.getTime())) return null;

  const hoje = new Date();
  hoje.setHours(0, 0, 0, 0);

  return Math.round((prazo.getTime() - hoje.getTime()) / 86_400_000);
}

/** Texto do prazo em linguagem natural, com plural correto. */
export function textoPrazo(dias: number | null): string | null {
  if (dias === null || dias < 0) return null;
  if (dias === 0) return "encerra hoje";
  if (dias === 1) return "falta 1 dia";
  return `faltam ${dias} dias`;
}
