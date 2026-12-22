"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";

import { ErrorState } from "@/components/shared/error-state";
import { Skeleton } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest, ErroDaApi } from "@/lib/api";
import { caminhoDaAberta, guardarRascunho, telaDaAbaDeDistribuicao, type DistribuicaoAberta } from "@/lib/distribuicao";

/*
 * "Distribuir" (ADR-095): guarda no Portal o começo da distribuição (a versão e as máquinas já marcadas) e abre a aba
 * temporária "Distribuição" da automação. Se a automação já distribui, só abre a aba, que mostra a que está andando.
 * Se já havia um rascunho da mesma versão, as escolhas dele ficam.
 */
export function ComecarDistribuicao({ automationId, versaoId, maquinas = [] }: { automationId: string; versaoId: string; maquinas?: string[] }) {
  const { token } = useAuth();
  const router = useRouter();
  const [erro, setErro] = useState<string | null>(null);
  const [tentativa, setTentativa] = useState(0);
  const foi = useRef(false);

  useEffect(() => {
    if (!token || foi.current) return;
    foi.current = true;
    const versao = Number(versaoId);
    void (async () => {
      try {
        const atual = await apiRequest<DistribuicaoAberta>(caminhoDaAberta(automationId), { token });
        if (atual.aberta?.tipo === "distribuindo") { router.replace(telaDaAbaDeDistribuicao(automationId)); return; }
        const mesma = atual.rascunho && atual.rascunho.versao_id === versao ? atual.rascunho : null;
        await guardarRascunho(token, automationId, {
          versao_id: versao,
          maquinas: [...new Set([...(mesma?.maquinas ?? []), ...maquinas])],
          filtros: mesma?.filtros ?? {},
          etapa: "escolha",
        });
        router.replace(telaDaAbaDeDistribuicao(automationId));
      } catch (e) {
        if (e instanceof ErroDaApi && e.status === 409) { router.replace(telaDaAbaDeDistribuicao(automationId)); return; }
        foi.current = false;
        setErro(e instanceof Error ? e.message : "Não foi possível começar a distribuição.");
      }
    })();
  }, [token, automationId, versaoId, maquinas, router, tentativa]);

  if (erro) return <ErrorState message={erro} onRetry={() => { setErro(null); setTentativa((t) => t + 1); }} />;
  return <Skeleton className="h-96 rounded-xl" data-testid="comecando-distribuicao" />;
}
