"use client";

import { useEffect, useState } from "react";

import { ErrorState } from "@/components/shared/error-state";
import { SkeletonText } from "@/components/ui/skeleton";
import { MetaBadge } from "@/components/ui/status-badge";
import { useApi } from "@/hooks/use-api";
import { horario } from "@/lib/fila";
import { caminhoDasImplantacoesDaMaquina, nomeDaEtapa, type ImplantacaoNaMaquina } from "@/lib/implantacao";
import { situacaoDaImplantacaoMeta } from "@/lib/status";
import { haQuanto } from "@/lib/tempo";

/*
 * Implantações da máquina (Fase 4, 10/12/2026): cada automação que o Portal Biason dela está implantando ou implantou,
 * com a versão, a situação, a etapa atual e quando mudou (GET /maquinas/{id}/implantacoes, ``maquinas.ver``). Relê a
 * cada 15 s enquanto alguma está em andamento. O detalhe das etapas e dos testes fica na distribuição.
 */

const RELER_MS = 15000;

type Resposta = ImplantacaoNaMaquina[] | { implantacoes?: ImplantacaoNaMaquina[] };

export function ImplantacoesDaMaquina({ maquinaId }: { maquinaId: string }) {
  const [andando, setAndando] = useState(false);
  const r = useApi<Resposta>(caminhoDasImplantacoesDaMaquina(maquinaId), { pollMs: andando ? RELER_MS : undefined });
  const implantacoes = lista(r.data);
  // Relê só enquanto alguma está em andamento (como a tela da distribuição).
  useEffect(() => { setAndando((lista(r.data) ?? []).some((i) => i.situacao === "em_andamento")); }, [r.data]);

  return (
    <section className="space-y-3" data-testid="implantacoes">
      <h3 className="titulo-condensado text-2xl">Implantações</h3>
      {r.error && !implantacoes ? <ErrorState message={r.error} onRetry={() => void r.refetch()} />
        : !implantacoes ? <SkeletonText lines={3} />
        : implantacoes.length === 0 ? (
          <p className="text-base text-muted-foreground" data-testid="sem-implantacoes">Nenhuma automação foi implantada nesta máquina ainda.</p>
        ) : (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {[...implantacoes].sort((a, b) => a.chave.localeCompare(b.chave, "pt-BR")).map((i) => {
              const meta = situacaoDaImplantacaoMeta(i.situacao);
              return (
                <li key={`${i.chave}-${i.versao}`} className="flex flex-wrap items-center gap-x-4 gap-y-1.5 px-4 py-3"
                  data-implantacao={i.chave} data-situacao={i.situacao}>
                  <span className="min-w-[10rem]">
                    <span className="font-mono text-base font-medium text-titulo">{i.chave}</span>
                    <span className="ml-2 tabular text-muted-foreground">v{i.versao}</span>
                  </span>
                  <MetaBadge meta={meta} girando={i.situacao === "em_andamento"} data-testid="situacao" />
                  {i.etapa_atual && i.situacao !== "disponivel" && (
                    <span className="text-sm text-muted-foreground" data-testid="etapa">
                      {i.situacao === "em_andamento" ? "Etapa" : "Parou em"}: {nomeDaEtapa(i.etapa_atual)}
                    </span>
                  )}
                  {i.atualizada_em && (
                    <span className="ml-auto text-sm text-muted-foreground" title={horario(i.atualizada_em)}>{haQuanto(i.atualizada_em)}</span>
                  )}
                </li>
              );
            })}
          </ul>
        )}
    </section>
  );
}

/** A rota responde a lista; aceita também ``{implantacoes: [...]}``. */
function lista(dados: Resposta | null): ImplantacaoNaMaquina[] | null {
  if (!dados) return null;
  return Array.isArray(dados) ? dados : dados.implantacoes ?? [];
}
