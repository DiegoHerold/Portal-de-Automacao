import { Check } from "lucide-react";

import { ESPERANDO_ENVIO, type Rascunho } from "@/lib/publicar";
import { cn } from "@/lib/utils";

/** Os passos do alto de Publicar automação: o GitHub é um assistente; a pasta mantém os passos de antes. */
export const PASSOS_DO_GITHUB = ["Conexão", "Repositório", "Ramo", "Automações", "Conferência", "Publicar"];
export const PASSOS_DA_PASTA = ["Origem", "Relatório", "Envio", "Publicar"];

/** Em que passo está um rascunho aberto (o relatório já existe). */
export function passoDoRascunho(r: Rascunho): number {
  if (r.origem === "pasta") {
    if (r.situacao === "com_pendencias") return 1;
    if (ESPERANDO_ENVIO.has(r.situacao)) return 2;
    if (r.situacao === "pronto") return 3;
    return PASSOS_DA_PASTA.length;
  }
  if (r.situacao === "com_pendencias") return 4;
  if (r.situacao === "pronto") return 5;
  return PASSOS_DO_GITHUB.length;
}

export function Passos({ nomes, atual }: { nomes: string[]; atual: number }) {
  return (
    <ol className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm" data-testid="passos" aria-label="Passos da publicação">
      {nomes.map((nome, i) => (
        <li key={nome} className="flex items-center gap-2" aria-current={i === atual ? "step" : undefined}>
          <span className={cn("tabular flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold",
            i < atual ? "bg-success/15 text-success" : i === atual ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}>
            {i < atual ? <Check className="h-3.5 w-3.5" /> : i + 1}
          </span>
          <span className={i === atual ? "font-medium text-foreground" : "text-muted-foreground"}>{nome}</span>
          {i < nomes.length - 1 && <span className="h-px w-6 bg-border" aria-hidden />}
        </li>
      ))}
    </ol>
  );
}
