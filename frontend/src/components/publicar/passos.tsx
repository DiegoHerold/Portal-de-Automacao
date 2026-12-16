import { AlertTriangle, Check, X } from "lucide-react";

import { ESPERANDO_ENVIO, type Rascunho } from "@/lib/publicar";
import { cn } from "@/lib/utils";

/**
 * Os passos do alto de Publicar automação (12/12/2026): Repositório e Análise (ou os da pasta) até a versão entrar no
 * catálogo; depois, os que a versão pede (ENV e segredos, Dados, Assinar e instalar).
 * 16/12/2026: cada passo diz se está feito, é o atual, falta, deu erro ou pede atenção (`estados`), e o atual pode
 * trazer onde está dentro dele (`detalhe`, ex.: "Automações").
 */
export const PASSOS_DO_GITHUB = ["Repositório", "Análise"];
export const PASSOS_DA_PASTA = ["Origem", "Relatório", "Envio"];
export const PASSOS_DEPOIS = ["ENV e segredos", "Dados", "Assinar e instalar"];

export type EstadoDoPasso = "erro" | "atencao";

/** Em que passo está um rascunho aberto (o relatório já existe). */
export function passoDoRascunho(r: Rascunho): number {
  if (r.origem === "pasta") {
    if (r.situacao === "com_pendencias") return 1;
    return ESPERANDO_ENVIO.has(r.situacao) || r.situacao === "pronto" ? 2 : PASSOS_DA_PASTA.length;
  }
  return r.situacao === "com_pendencias" || r.situacao === "pronto" ? 1 : PASSOS_DO_GITHUB.length;
}

export function Passos({ nomes, atual, onIr, podeIr, estados, detalhe }: {
  nomes: string[];
  atual: number;
  onIr?: (indice: number) => void;
  podeIr?: (indice: number) => boolean;
  /** Passos com erro ou que pedem atenção (pelo índice). */
  estados?: Partial<Record<number, EstadoDoPasso>>;
  /** Onde a pessoa está dentro do passo atual. */
  detalhe?: string | null;
}) {
  return (
    <nav aria-label="Passos da publicação" className="-mx-1 overflow-x-auto px-1 pb-1">
      <ol className="flex min-w-max items-center gap-2 text-sm" data-testid="passos">
        {nomes.map((nome, i) => {
          const estado = estados?.[i];
          const feito = i < atual && !estado;
          const eAtual = i === atual;
          const marca = (
            <>
              <span className={cn("tabular flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold transition-colors",
                estado === "erro" ? "bg-destructive/15 text-destructive"
                  : estado === "atencao" ? "bg-warning/15 text-warning"
                  : feito ? "bg-success/15 text-success"
                  : eAtual ? "bg-primary text-primary-foreground ring-4 ring-primary/15" : "bg-muted text-muted-foreground")}
                aria-hidden>
                {estado === "erro" ? <X className="h-3.5 w-3.5" /> : estado === "atencao" ? <AlertTriangle className="h-3.5 w-3.5" />
                  : feito ? <Check className="h-3.5 w-3.5" /> : i + 1}
              </span>
              <span className="flex flex-col leading-tight">
                <span className={eAtual ? "font-semibold text-foreground" : feito ? "text-foreground" : "text-muted-foreground"}>
                  {eAtual && detalhe ? `${nome} · ${detalhe}` : nome}
                </span>
                {estado && (
                  <span className={cn("text-xs", estado === "erro" ? "text-destructive" : "text-warning")}>
                    {estado === "erro" ? "com erro" : "pede atenção"}
                  </span>
                )}
              </span>
              <span className="sr-only">{feito ? " (feito)" : eAtual ? " (atual)" : estado ? "" : " (falta)"}</span>
            </>
          );
          return (
            <li key={nome} className="flex items-center gap-2" aria-current={eAtual ? "step" : undefined} data-estado={estado ?? (feito ? "feito" : eAtual ? "atual" : "falta")}>
              {onIr && !eAtual && (podeIr ? podeIr(i) : true) ? (
                <button type="button" onClick={() => onIr(i)} className="flex items-center gap-2 rounded-md px-1 py-0.5 hover:bg-accent">{marca}</button>
              ) : <span className="flex items-center gap-2 px-1 py-0.5">{marca}</span>}
              {i < nomes.length - 1 && <span className={cn("h-px w-6 sm:w-10", i < atual ? "bg-success/50" : "bg-border")} aria-hidden />}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
