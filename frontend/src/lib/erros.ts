/*
 * O erro explicado (Agent 0.5.0, 10/12/2026): o Portal junta ao código fixo de um erro o que aconteceu, o que fazer e
 * quem resolve, do catálogo único (contracts/errors/v1/catalogo.json). A tela só mostra: nunca uma cópia do catálogo aqui.
 */

export type ErroExplicado = {
  codigo: string;
  titulo: string;
  o_que_fazer: string | null;
  quem_resolve: "ninguem" | "ti" | "quem_publica" | "quem_mantem" | "quem_preenche" | "pessoa_na_maquina" | string | null;
  tenta_de_novo: boolean | null;
};

const QUEM_RESOLVE: Record<string, string> = {
  ti: "a TI",
  quem_publica: "quem publica a automação",
  quem_mantem: "quem mantém o código da automação",
  quem_preenche: "quem preenche os requisitos",
  pessoa_na_maquina: "quem usa a máquina",
};

/** "Resolve: a TI." / "A máquina tenta de novo sozinha." / null. */
export function quemResolve(e: ErroExplicado | null | undefined): string | null {
  if (!e) return null;
  if (e.quem_resolve === "ninguem" || (e.tenta_de_novo && !e.quem_resolve)) return "A máquina tenta de novo sozinha.";
  const quem = e.quem_resolve ? QUEM_RESOLVE[e.quem_resolve] : undefined;
  if (!quem) return null;
  return e.tenta_de_novo ? `A máquina tenta de novo sozinha; se continuar, resolve ${quem}.` : `Resolve ${quem}.`;
}
