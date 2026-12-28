"use client";

import { AlertTriangle, CheckCircle2, CircleSlash, XCircle } from "lucide-react";
import type { ReactNode } from "react";

import type { LinhaDeLog } from "@/lib/acompanhar";
import type { ExecucaoAoVivo } from "@/lib/painel";
import { cn } from "@/lib/utils";

type Tom = "sucesso" | "erro" | "aviso" | "neutro" | "comum";

const TONS: Record<Tom, string> = {
  sucesso: "bg-success/10 font-medium text-success",
  erro: "bg-destructive/10 font-medium text-destructive",
  aviso: "bg-warning/15 font-medium text-warning",
  neutro: "text-muted-foreground",
  comum: "text-foreground/85",
};

const ICONES: Partial<Record<Tom, ReactNode>> = {
  sucesso: <CheckCircle2 className="h-4 w-4 shrink-0" />,
  erro: <XCircle className="h-4 w-4 shrink-0" />,
  aviso: <AlertTriangle className="h-4 w-4 shrink-0" />,
};

/** O tom de cada linha: marcos e problemas em cor; o resto, texto simples. */
export function tomDaLinha(l: LinhaDeLog): Tom {
  if (l.nivel === "marco") {
    if (l.situacao === "ok") return "sucesso";
    if (l.situacao === "erro") return "erro";
    if (l.situacao === "atencao" || l.situacao === "interrompida") return "aviso";
    return "neutro";
  }
  if (l.nivel === "erro") return "erro";
  if (l.nivel === "aviso") return "aviso";
  if (l.nivel === "passo") return "neutro";
  return "comum";
}

/** "[Arquivos] Simplificado: PDF 67/79" vira a etiqueta "Arquivos" e o texto "Simplificado: PDF 67/79". */
/** O que a situação do item diz, quando não é "deu certo" (o ícone verde já diz isso). */
const RESULTADO_DO_ITEM: Record<string, string> = { erro: "com erro", atencao: "precisa de uma pessoa", cancelado: "cancelado", ignorado: "pulado" };

/** Etapa concluída de um item que deu certo repete o "item concluído" logo depois: fica fora do Painel. */
function repetida(l: LinhaDeLog): boolean {
  return l.nivel === "marco" && l.marco === "etapa.concluida" && !!l.item && l.situacao === "ok";
}

export function separarEtiqueta(texto: string): { etiqueta: string | null; texto: string } {
  const m = /^\s*\[([^\]]{1,30})\]\s*(.*)$/s.exec(texto);
  return m ? { etiqueta: m[1].trim(), texto: m[2] } : { etiqueta: null, texto };
}

/**
 * As últimas linhas do log no Painel, para entender de relance: uma linha por acontecimento, em letra normal,
 * marcos (etapa ou item concluído, item com erro, precisa de uma pessoa) destacados em cor e, com várias janelas,
 * o número da janela do item em cada linha.
 */
export function LogDoPainel({ e, className }: { e: ExecucaoAoVivo; className?: string }) {
  const linhas = (e.log ?? []).filter((l) => l.texto && !repetida(l));
  const janelas = (e.janelas ?? []).length > 1 ? e.janelas ?? [] : [];
  const numeroDoItem = new Map(janelas.filter((j) => j.item).map((j) => [j.item as string, j.numero]));
  const rotuloDoItem = new Map([
    ...e.itens.map((i) => [i.chave, i.rotulo ?? i.chave] as const),
    ...janelas.filter((j) => j.item).map((j) => [j.item as string, j.rotulo ?? (j.item as string)] as const),
  ]);
  if (linhas.length === 0) return <p className={cn("text-sm text-muted-foreground", className)}>Sem log ainda.</p>;
  return (
    <ol className={cn("flex flex-col gap-0.5 text-sm", className)} data-testid="log-do-painel">
      {linhas.map((l) => {
        const tom = tomDaLinha(l);
        const { etiqueta, texto } = separarEtiqueta(l.texto ?? "");
        const numero = l.item ? numeroDoItem.get(l.item) : undefined;
        const rotulo = l.item ? rotuloDoItem.get(l.item) ?? l.item : null;
        // Item concluído: o nome da empresa numa linha só (28/12/2026); o resumo fica no texto ao passar o mouse.
        const doItem = l.nivel === "marco" && l.marco === "item.concluido" && rotulo;
        const resultado = doItem ? RESULTADO_DO_ITEM[l.situacao ?? ""] : undefined;
        return (
          <li key={l.id} data-tom={tom} title={[rotulo, l.texto].filter(Boolean).join(" · ")}
            className={cn("flex min-w-0 items-center gap-2 rounded px-2 py-0.5 leading-6", TONS[tom])}>
            {numero != null ? (
              <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded bg-foreground/10 text-xs font-semibold text-foreground"
                aria-label={`Janela ${numero}`}>{numero}</span>
            ) : janelas.length > 0 && <span className="w-5 shrink-0" aria-hidden />}
            {ICONES[tom] ?? (l.nivel === "marco" ? <CircleSlash className="h-4 w-4 shrink-0" /> : null)}
            {etiqueta && <span className="shrink-0 rounded bg-foreground/10 px-1.5 text-xs font-medium text-muted-foreground">{etiqueta}</span>}
            {doItem ? (
              // Com erro ou precisando de uma pessoa: o motivo numa linha menor, embaixo do nome.
              <span className="min-w-0 flex-1">
                <span className="block truncate">{rotulo}</span>
                {resultado && <span className="block truncate text-xs font-normal leading-4">{texto.replace(/^Item /, "")}</span>}
              </span>
            ) : (
              <>
                <span className="min-w-0 truncate">{texto}</span>
                {l.nivel === "marco" && rotulo && numero == null && e.itens.length !== 1 && (
                  <span className="ml-auto max-w-[45%] shrink-0 truncate pl-2 text-xs font-normal opacity-80">{rotulo}</span>
                )}
              </>
            )}
          </li>
        );
      })}
    </ol>
  );
}
