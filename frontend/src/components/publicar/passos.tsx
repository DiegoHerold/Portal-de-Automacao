import { Check } from "lucide-react";

import { ESPERANDO_ENVIO, type Rascunho } from "@/lib/publicar";
import { cn } from "@/lib/utils";

/**
 * Os passos do alto de Publicar automação (12/12/2026): Repositório e Análise (ou os da pasta) até a versão entrar no
 * catálogo; depois, os que a versão pede (ENV e segredos, Dados, Revisão, Publicação e implantação).
 */
export const PASSOS_DO_GITHUB = ["Repositório", "Análise"];
export const PASSOS_DA_PASTA = ["Origem", "Relatório", "Envio"];
export const PASSOS_DEPOIS = ["ENV e segredos", "Dados", "Revisão", "Publicação e implantação"];

/** Em que passo está um rascunho aberto (o relatório já existe). */
export function passoDoRascunho(r: Rascunho): number {
  if (r.origem === "pasta") {
    if (r.situacao === "com_pendencias") return 1;
    return ESPERANDO_ENVIO.has(r.situacao) || r.situacao === "pronto" ? 2 : PASSOS_DA_PASTA.length;
  }
  return r.situacao === "com_pendencias" || r.situacao === "pronto" ? 1 : PASSOS_DO_GITHUB.length;
}

export function Passos({ nomes, atual, onIr, podeIr }: {
  nomes: string[]; atual: number; onIr?: (indice: number) => void; podeIr?: (indice: number) => boolean;
}) {
  return (
    <ol className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm" data-testid="passos" aria-label="Passos da publicação">
      {nomes.map((nome, i) => {
        const marca = (
          <>
            <span className={cn("tabular flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold",
              i < atual ? "bg-success/15 text-success" : i === atual ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}>
              {i < atual ? <Check className="h-3.5 w-3.5" /> : i + 1}
            </span>
            <span className={i === atual ? "font-medium text-foreground" : "text-muted-foreground"}>{nome}</span>
          </>
        );
        return (
          <li key={nome} className="flex items-center gap-2" aria-current={i === atual ? "step" : undefined}>
            {onIr && i !== atual && (podeIr ? podeIr(i) : true) ? (
              <button type="button" onClick={() => onIr(i)} className="flex items-center gap-2 rounded-md hover:underline">{marca}</button>
            ) : marca}
            {i < nomes.length - 1 && <span className="h-px w-6 bg-border" aria-hidden />}
          </li>
        );
      })}
    </ol>
  );
}
