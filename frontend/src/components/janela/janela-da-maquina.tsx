"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { LogOut, Play, Search } from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { useAvisos } from "@/hooks/use-avisos";
import { duracao, horario } from "@/lib/fila";
import type { ExecucaoAoVivo, JobEsperando } from "@/lib/painel";
import { cn } from "@/lib/utils";
import { ExecutarAutomacao } from "@/components/automacao/executar-automacao";
import { BotaoParar, LinhaDaSituacao } from "@/components/painel/controle-da-execucao";
import { ErrorState } from "@/components/shared/error-state";
import { Button } from "@/components/ui/button";

/** A sessão da janela vale 15 minutos sem uso (ADR-033): depois, sai e pede o login de novo. */
const OCIOSO_MS = 15 * 60 * 1000;

type AutomacaoDaMaquina = {
  id: number;
  nome: string;
  descricao: string | null;
  pode_executar: boolean;
  pode_controlar: boolean;
  pode_ver_telas_e_logs: boolean;
};

export type Janela = {
  gerado_em: string;
  maquina: { id: string; nome: string; online: boolean; agent_id: string; executa: boolean };
  automacoes: AutomacaoDaMaquina[];
  rodando: ExecucaoAoVivo[];
  fila: JobEsperando[];
};

function useSairQuandoOcioso() {
  const { signOut } = useAuth();
  const ultimo = useRef(Date.now());
  useEffect(() => {
    const mexeu = () => { ultimo.current = Date.now(); };
    const eventos = ["pointerdown", "keydown", "wheel"] as const;
    eventos.forEach((e) => window.addEventListener(e, mexeu, { passive: true }));
    const relogio = window.setInterval(() => {
      if (Date.now() - ultimo.current > OCIOSO_MS) signOut();
    }, 30_000);
    return () => {
      eventos.forEach((e) => window.removeEventListener(e, mexeu));
      window.clearInterval(relogio);
    };
  }, [signOut]);
}

/**
 * A janela da máquina (ADR-033): o que a pessoa vê, dispara e controla **nesta máquina**, numa página estreita que o
 * Portal Biason abre na própria máquina. Tudo é pedido ao Portal com o login e as permissões dela.
 */
export function JanelaDaMaquina({ agentId }: { agentId: string }) {
  const { user, signOut } = useAuth();
  const { data, error, refetch } = useApi<Janela>(`/janela/${encodeURIComponent(agentId)}`, { pollMs: 15000 });
  useAvisos("/painel/avisos", () => void refetch(), 800);
  useSairQuandoOcioso();
  const [busca, setBusca] = useState("");
  const [executar, setExecutar] = useState<AutomacaoDaMaquina | null>(null);
  const campoDeBusca = useRef<HTMLInputElement>(null);

  useEffect(() => {
    function atalho(e: KeyboardEvent) {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        campoDeBusca.current?.focus();
      }
    }
    window.addEventListener("keydown", atalho);
    return () => window.removeEventListener("keydown", atalho);
  }, []);

  const automacoes = useMemo(() => {
    const termo = busca.trim().toLowerCase();
    const todas = data?.automacoes ?? [];
    return termo ? todas.filter((a) => a.nome.toLowerCase().includes(termo)) : todas;
  }, [data, busca]);

  if (error) return <div className="p-4"><ErrorState message={error} onRetry={() => void refetch()} /></div>;
  if (!data) return <div className="space-y-3 p-4"><div className="skeleton h-10 rounded-lg" /><div className="skeleton h-40 rounded-lg" /></div>;

  const rodandoPorAutomacao = new Map(data.rodando.map((r) => [r.automation_id, r]));
  return (
    <div className="mx-auto flex min-h-screen max-w-xl flex-col gap-5 px-4 py-4" data-testid="janela">
      <header className="flex items-center justify-between gap-3">
        <div className="min-w-0">
          <p className="flex items-center gap-2 text-lg font-semibold">
            <span className={cn("h-2.5 w-2.5 shrink-0 rounded-full", data.maquina.online ? "bg-emerald-500" : "bg-zinc-400")} aria-hidden />
            <span className="truncate">{data.maquina.nome}</span>
          </p>
          <p className="truncate text-sm text-muted-foreground">{user?.name}</p>
        </div>
        <Button variant="ghost" size="sm" onClick={signOut} aria-label="Sair"><LogOut className="h-4 w-4" /> Sair</Button>
      </header>

      {!data.maquina.executa && (
        <p className="rounded-lg border border-amber-300 bg-amber-50 px-3 py-2 text-sm text-amber-900 dark:border-amber-800 dark:bg-amber-950 dark:text-amber-100">
          O Agent desta máquina não está habilitado no Portal: ela não executa agora.
        </p>
      )}

      <section aria-labelledby="rodando" className="space-y-2">
        <h2 id="rodando" className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Rodando agora</h2>
        {data.rodando.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nada rodando nesta máquina.</p>
        ) : data.rodando.map((r) => (
          <div key={r.execucao_id} className="space-y-1.5 rounded-xl border p-3" data-testid="rodando">
            <div className="flex items-start justify-between gap-2">
              <div className="min-w-0">
                <p className="truncate text-base font-medium">{r.automacao}</p>
                <p className="truncate text-sm text-muted-foreground">
                  {r.etapa?.etapa ?? "começando"}{r.item ? ` · ${r.item.rotulo ?? r.item.item}` : ""}
                  {r.progresso ? ` · ${r.progresso.atual}/${r.progresso.total}` : ""}
                </p>
              </div>
              {data.automacoes.find((a) => a.id === r.automation_id)?.pode_controlar && (
                <BotaoParar execucaoId={r.execucao_id} modo={r.modo} situacao={r.situacao} aoParar={() => void refetch()} />
              )}
            </div>
            <LinhaDaSituacao situacao={r.situacao} />
            <p className="text-xs text-muted-foreground">
              há {duracao(r.decorrido_s ?? 0)}{r.termino_previsto ? ` · termina perto de ${horario(r.termino_previsto)}` : ""}
              {" · "}<Link href={`/execucoes/${r.execucao_id}`} className="underline">Acompanhar</Link>
            </p>
          </div>
        ))}
      </section>

      {data.fila.length > 0 && (
        <section aria-labelledby="fila" className="space-y-2">
          <h2 id="fila" className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Na fila desta máquina</h2>
          {data.fila.map((j) => (
            <p key={j.job_id} className="flex justify-between gap-2 rounded-lg border px-3 py-2 text-sm">
              <span className="truncate">{j.automacao}</span>
              <span className="shrink-0 text-muted-foreground">{j.inicio_previsto ? `perto de ${horario(j.inicio_previsto)}` : "esperando"}</span>
            </p>
          ))}
        </section>
      )}

      <section aria-labelledby="automacoes" className="space-y-2">
        <h2 id="automacoes" className="text-sm font-semibold uppercase tracking-wide text-muted-foreground">Automações desta máquina</h2>
        <label className="flex items-center gap-2 rounded-lg border px-3 py-2">
          <Search className="h-4 w-4 text-muted-foreground" aria-hidden />
          <input ref={campoDeBusca} value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar (Ctrl+K)"
            className="w-full bg-transparent text-sm outline-none" aria-label="Buscar automação" />
        </label>
        {data.automacoes.length === 0 ? (
          <p className="text-sm text-muted-foreground">Você não tem automações liberadas nesta máquina.</p>
        ) : (
          <ul className="divide-y rounded-xl border">
            {automacoes.map((a) => {
              const rodando = rodandoPorAutomacao.get(a.id);
              return (
                <li key={a.id} className="flex items-center justify-between gap-3 px-3 py-2" data-testid="automacao-da-maquina">
                  <span className="flex min-w-0 items-center gap-2">
                    <span className={cn("h-2 w-2 shrink-0 rounded-full", rodando ? "bg-sky-500" : "bg-zinc-300 dark:bg-zinc-600")} aria-hidden />
                    <span className="truncate text-sm">{a.nome}</span>
                  </span>
                  {a.pode_executar && data.maquina.executa && (
                    <Button size="sm" variant="outline" className="h-8 shrink-0 px-2.5" onClick={() => setExecutar(a)}
                      aria-label={`Executar ${a.nome} nesta máquina`}>
                      <Play className="h-3.5 w-3.5" /> Executar
                    </Button>
                  )}
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {executar && (
        <ExecutarAutomacao id={String(executar.id)} nome={executar.nome} aberto fechar={() => setExecutar(null)}
          maquinaId={data.maquina.id} pedido={() => void refetch()} />
      )}
    </div>
  );
}
