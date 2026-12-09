"use client";

import { AlertTriangle } from "lucide-react";

import type { MotivoDaPrevia } from "@/lib/distribuicao";
import { corDoTom, situacaoDoRequisitoMeta } from "@/lib/status";
import { cn } from "@/lib/utils";

/** Um motivo da prévia: o ícone e o rótulo da situação, o requisito e o detalhe. */
export function LinhaDoMotivo({ motivo, className }: { motivo: MotivoDaPrevia; className?: string }) {
  const meta = situacaoDoRequisitoMeta(motivo.situacao);
  const Icone = meta.icon;
  return (
    <li className={cn("flex items-start gap-2 text-sm", className)} data-situacao={motivo.situacao}>
      <Icone className={cn("mt-0.5 h-4 w-4 shrink-0", corDoTom(meta.tone))} aria-hidden />
      <span>
        <span className={cn("font-medium", corDoTom(meta.tone))}>{meta.label}</span>
        <span className="text-foreground"> · {motivo.requisito}</span>
        {motivo.detalhe && <span className="text-muted-foreground">: {motivo.detalhe}</span>}
      </span>
    </li>
  );
}

export function ListaDeMotivos({ motivos, className }: { motivos: MotivoDaPrevia[]; className?: string }) {
  if (motivos.length === 0) return null;
  return (
    <ul className={cn("space-y-1.5", className)} data-testid="motivos">
      {motivos.map((m, i) => <LinhaDoMotivo key={`${m.requisito}-${i}`} motivo={m} />)}
    </ul>
  );
}

/** O que a máquina disse que falta (``nao_atende``/``bloqueada`` numa distribuição): sem situação, só o aviso. */
export function MotivosDaMaquina({ motivos, tom = "warning" }: { motivos: Array<{ requisito: string; detalhe: string }>; tom?: "warning" | "destructive" }) {
  if (motivos.length === 0) return null;
  return (
    <ul className="space-y-1.5" data-testid="motivos">
      {motivos.map((m, i) => (
        <li key={`${m.requisito}-${i}`} className="flex items-start gap-2 text-sm">
          <AlertTriangle className={cn("mt-0.5 h-4 w-4 shrink-0", tom === "warning" ? "text-warning" : "text-destructive")} aria-hidden />
          <span><span className="font-medium text-foreground">{m.requisito}</span>{m.detalhe && <span className="text-muted-foreground">: {m.detalhe}</span>}</span>
        </li>
      ))}
    </ul>
  );
}
