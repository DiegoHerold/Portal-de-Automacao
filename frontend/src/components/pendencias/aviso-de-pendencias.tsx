"use client";

import Link from "next/link";
import { Hand } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useApi } from "@/hooks/use-api";

/**
 * No alto do Painel (17/12/2026, ADR-080): quantos processos esperam esta pessoa resolver, com o atalho. Só conta as
 * pendências das automações que ela pode executar (as que ela pode continuar); nada esperando, não aparece.
 */
export function AvisoDePendencias() {
  const dados = useApi<{ execucoes: Array<{ execucao_id: string; pode_continuar: boolean; automacao: { nome: string | null }; itens: unknown[] }> }>(
    "/pendencias", { pollMs: 60000 });
  const minhas = (Array.isArray(dados.data?.execucoes) ? dados.data.execucoes : []).filter((e) => e.pode_continuar);
  if (minhas.length === 0) return null;
  const nomes = [...new Set(minhas.map((e) => e.automacao?.nome ?? "Automação"))];
  return (
    <div className="flex flex-wrap items-center gap-4 rounded-xl border border-warning/40 bg-warning/5 p-4" role="status" data-testid="aviso-de-pendencias">
      <Hand className="h-5 w-5 shrink-0 text-warning" aria-hidden />
      <p className="min-w-0 flex-1 text-base">
        <b>{minhas.length === 1 ? "1 processo espera você" : `${minhas.length} processos esperam você`}</b>{" "}
        <span className="text-muted-foreground">({nomes.slice(0, 3).join(", ")}{nomes.length > 3 ? ` e mais ${nomes.length - 3}` : ""})</span>
      </p>
      <Button size="sm" asChild><Link href="/pendencias">Resolver</Link></Button>
    </div>
  );
}
