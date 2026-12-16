import { ErroDaApi } from "@/lib/api";

/**
 * O que a tela mostra quando uma consulta ao GitHub não dá certo (16/12/2026). O Portal manda o tipo em
 * `error.code` (`GITHUB_TOKEN_RECUSADO`, `GITHUB_SEM_ACESSO`, `GITHUB_LIMITE`...; `github_recusas.py`) e a frase que
 * explica e orienta; a tela soma o título e o que dá para fazer.
 */
export type TipoDeProblema = "token_recusado" | "sem_acesso" | "limite" | "indisponivel" | "vazio" | "grande_demais"
  | "desativada" | "demorou" | "outro";

export type ProblemaDoGithub = { tipo: TipoDeProblema; titulo: string; mensagem: string };

const TITULOS: Record<TipoDeProblema, string> = {
  token_recusado: "O GitHub recusou o token desta conexão",
  sem_acesso: "Sem acesso a este repositório",
  limite: "O GitHub pediu uma pausa",
  indisponivel: "O GitHub não respondeu",
  vazio: "Repositório vazio",
  grande_demais: "Repositório grande demais",
  desativada: "Conexão desativada",
  demorou: "Demorou mais que o normal",
  outro: "Não deu para continuar",
};

/** A consulta passou do tempo (a tela cancelou o pedido). */
export class TempoEsgotado extends Error {
  constructor(segundos: number) {
    super(`O GitHub não respondeu em ${segundos} s. Pode ser a internet do servidor do Portal ou um repositório muito grande.`);
  }
}

export function problemaDoGithub(err: unknown, padrao: string): ProblemaDoGithub {
  if (err instanceof TempoEsgotado) return { tipo: "demorou", titulo: TITULOS.demorou, mensagem: err.message };
  let tipo: TipoDeProblema = "outro";
  if (err instanceof ErroDaApi) {
    const codigo = (err.dados?.error as { code?: unknown } | undefined)?.code;
    const doPortal = typeof codigo === "string" && codigo.startsWith("GITHUB_") ? codigo.slice(7).toLowerCase() : null;
    if (doPortal && doPortal in TITULOS) tipo = doPortal as TipoDeProblema;
    else if (err.status === 409) tipo = "desativada";
    else if (err.status === 502 || err.status === 504) tipo = "indisponivel";
  }
  const mensagem = err instanceof Error && err.message ? err.message : padrao;
  return { tipo, titulo: TITULOS[tipo], mensagem };
}
