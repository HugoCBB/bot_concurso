import type { Metadata } from "next";
import Link from "next/link";

import "./globals.css";

export const metadata: Metadata = {
  title: {
    default: "Bot de Concurso",
    template: "%s · Bot de Concurso",
  },
  description:
    "Concursos públicos coletados do Diário Oficial da União, de diários municipais e de portais agregadores.",
};

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="pt-BR">
      <body className="min-h-screen bg-zinc-50 text-zinc-900 antialiased dark:bg-zinc-950 dark:text-zinc-100">
        <header className="border-b border-zinc-200 bg-white dark:border-zinc-800 dark:bg-zinc-900">
          <div className="mx-auto flex max-w-5xl items-center justify-between px-4 py-3">
            <Link href="/" className="font-semibold">
              Bot de Concurso
            </Link>
            <nav className="text-sm">
              <Link
                href="/concursos"
                className="text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100"
              >
                Concursos
              </Link>
            </nav>
          </div>
        </header>

        <main className="mx-auto max-w-5xl px-4 py-6">{children}</main>

        <footer className="mx-auto max-w-5xl px-4 pb-8 pt-4 text-xs text-zinc-500 dark:text-zinc-400">
          Fontes: Diário Oficial da União (INLABS/Imprensa Nacional), Querido Diário /
          Open Knowledge Brasil (CC-BY) e PCI Concursos. Os dados são informativos —
          confirme sempre no edital oficial.
        </footer>
      </body>
    </html>
  );
}
