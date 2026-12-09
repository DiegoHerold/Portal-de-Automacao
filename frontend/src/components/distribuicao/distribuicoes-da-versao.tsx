"use client";

import Link from "next/link";
import { ChevronRight } from "lucide-react";

import { MetaBadge } from "@/components/ui/status-badge";
import { andamentoDa, contarEstados, telaDaDistribuicao, type DistribuicaoResumo } from "@/lib/distribuicao";
import { situacaoDaDistribuicaoMeta } from "@/lib/status";
import { haQuanto } from "@/lib/tempo";

/** As distribuições recentes de uma versão (GET /distribuicoes?versao_id=), cada uma com o andamento e o link. */
export function DistribuicoesDaVersao({ distribuicoes, automationId }: { distribuicoes: DistribuicaoResumo[]; automationId: number | string }) {
  if (distribuicoes.length === 0) return null;
  return (
    <section className="space-y-3" data-testid="distribuicoes-da-versao">
      <h2 className="titulo-condensado text-xl">Distribuições desta versão</h2>
      <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm">
        {distribuicoes.slice(0, 5).map((d) => {
          const a = andamentoDa(contarEstados(d));
          const meta = situacaoDaDistribuicaoMeta(d.situacao);
          return (
            <li key={String(d.id)}>
              <Link href={telaDaDistribuicao(automationId, d.id)} data-distribuicao={String(d.id)}
                className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3 hover:bg-muted/40">
                <MetaBadge meta={meta} girando={d.situacao === "em_andamento"} />
                <span className="font-semibold tabular-nums text-titulo">{a.prontas} de {a.total} prontas</span>
                {a.problemas > 0 && <span className="text-sm text-destructive">{a.problemas} com problema</span>}
                {a.naFila > 0 && <span className="text-sm text-muted-foreground">{a.naFila} na fila</span>}
                <span className="ml-auto flex items-center gap-1 text-sm text-muted-foreground">
                  {d.criada_por ? `${d.criada_por} · ` : ""}{haQuanto(d.criada_em)}
                  <ChevronRight className="h-4 w-4" aria-hidden />
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
