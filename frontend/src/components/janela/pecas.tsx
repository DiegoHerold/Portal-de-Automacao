"use client";

import { useEffect, useRef, useState } from "react";
import { Activity, ChevronRight, MoreHorizontal } from "lucide-react";

import { duracao, horario, relativo } from "@/lib/fila";
import type { ExecucaoAoVivo, JobEsperando } from "@/lib/painel";
import { cn } from "@/lib/utils";
import { BotaoParar, LinhaDaSituacao } from "@/components/painel/controle-da-execucao";

/*
 * Peças da janela da máquina (Fase 5c): tipos do que a API da janela devolve e os componentes que as vistas usam.
 * Cores só por token (docs/design-system.md).
 */

export type AutomacaoDaMaquina = {
  id: number;
  nome: string;
  descricao: string | null;
  pode_executar: boolean;
  pode_controlar: boolean;
  pode_ver_telas_e_logs: boolean;
};

/** Pasta local (Fase 5b): automação de uma pasta desta máquina, sem assinatura; roda só por aqui. */
export type AutomacaoLocal = AutomacaoDaMaquina & {
  pasta: string;
  chave_da_pasta: string;
  /** Fase 5c: a versão de pasta assinada (o Portal pode acionar a pasta nesta máquina), ou null. */
  assinada?: string | null;
  /** Pode assinar a pasta (aprovar a automação). */
  pode_assinar?: boolean;
};

export type Terminada = {
  execucao_id: string;
  automation_id: number;
  status: string;
  inicio: string | null;
  fim: string | null;
  duracao_s: number | null;
};

export type Janela = {
  gerado_em: string;
  maquina: { id: string; nome: string; online: boolean; agent_id: string; executa: boolean };
  automacoes: AutomacaoDaMaquina[];
  locais?: AutomacaoLocal[];
  pode_gerenciar?: boolean;
  rodando: ExecucaoAoVivo[];
  fila: JobEsperando[];
  ultimas?: Terminada[];
};

export type ExecucaoDoHistorico = {
  execucao_id: string;
  automation_id: number;
  automacao: string;
  status: string;
  origem: string;
  pedida_por: string | null;
  inicio: string | null;
  fim: string | null;
  duracao_s: number | null;
  local: boolean;
  jobs: number;
};

export type Historico = {
  resumo: { total: number; concluidas: number; com_falha: number; canceladas: number; rodando: number };
  execucoes: ExecucaoDoHistorico[];
  cursor: string | null;
};

export const SITUACAO: Record<string, { texto: string; cor: string; tom: string }> = {
  succeeded: { texto: "Concluída", cor: "bg-success", tom: "text-success" },
  partially_succeeded: { texto: "Concluída com atenção", cor: "bg-warning", tom: "text-warning" },
  failed: { texto: "Falhou", cor: "bg-destructive", tom: "text-destructive" },
  timed_out: { texto: "Passou do tempo", cor: "bg-destructive", tom: "text-destructive" },
  lost: { texto: "Perdida", cor: "bg-destructive", tom: "text-destructive" },
  cancelled: { texto: "Cancelada", cor: "bg-muted-foreground/50", tom: "text-muted-foreground" },
  running: { texto: "Rodando", cor: "bg-info", tom: "text-info" },
  queued: { texto: "Na fila", cor: "bg-primary/60", tom: "text-primary" },
};

export function situacaoDe(status: string) {
  return SITUACAO[status] ?? { texto: status, cor: "bg-muted-foreground/50", tom: "text-muted-foreground" };
}

export const ORIGEM: Record<string, string> = {
  manual: "Executar",
  local: "Rodar (pasta local)",
  schedule: "Agendamento",
  agendamento: "Agendamento",
  webhook: "Webhook",
  fluxo: "Fluxo",
  pendencia: "Pendência",
  auto_teste: "Auto-teste",
};

export function dataHora(iso: string | null | undefined): string {
  if (!iso) return "—";
  return new Date(iso).toLocaleString("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
}

export function Ponto({ cor, titulo, className }: { cor: string; titulo: string; className?: string }) {
  return <span className={cn("h-2.5 w-2.5 shrink-0 rounded-full", cor, className)} title={titulo} aria-hidden />;
}

export function Secao({ titulo, acao, children }: { titulo: string; acao?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="space-y-3">
      <div className="flex items-center justify-between gap-2">
        <h2 className="eyebrow">{titulo}</h2>
        {acao}
      </div>
      {children}
    </section>
  );
}

export function Numero({ rotulo, valor, icone: Icone, cor, detalhe, aoClicar }: {
  rotulo: string; valor: number | string; icone: typeof Activity; cor: string; detalhe?: string; aoClicar?: () => void;
}) {
  const Corpo = aoClicar ? "button" : "div";
  return (
    <Corpo type={aoClicar ? "button" : undefined} onClick={aoClicar} data-testid="numero"
      className={cn("rounded-xl border bg-card p-4 text-left", aoClicar && "transition-colors hover:border-primary/40")}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm text-muted-foreground">{rotulo}</span>
        <span className={cn("flex h-8 w-8 items-center justify-center rounded-lg", cor)}><Icone className="h-4 w-4" /></span>
      </div>
      <p className="titulo-condensado mt-2 text-3xl text-titulo">{valor}</p>
      {detalhe && <p className="mt-0.5 text-xs text-muted-foreground">{detalhe}</p>}
    </Corpo>
  );
}

export function Vazio({ icone: Icone, titulo, texto, children }: {
  icone: typeof Activity; titulo: string; texto: string; children?: React.ReactNode;
}) {
  return (
    <div className="flex items-start gap-4 rounded-xl border border-dashed bg-card/60 p-5">
      <span className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary"><Icone className="h-5 w-5" /></span>
      <div className="min-w-0 space-y-1">
        <p className="font-medium text-titulo">{titulo}</p>
        <p className="text-sm text-muted-foreground">{texto}</p>
        {children && <div className="flex flex-wrap gap-2 pt-2">{children}</div>}
      </div>
    </div>
  );
}

/** O que roda agora: etapa, item, progresso, previsão, situação e as últimas linhas do log; abre a execução. */
export function CartaoRodando({ r, podeControlar, mostrarNome, aoMudar, aoAbrir }: {
  r: ExecucaoAoVivo; podeControlar: boolean; mostrarNome: boolean; aoMudar: () => void; aoAbrir: (id: string) => void;
}) {
  const progresso = r.progresso && r.progresso.total > 0 ? Math.min(100, Math.round((r.progresso.atual / r.progresso.total) * 100)) : null;
  return (
    <div className="space-y-3 rounded-xl border border-l-4 border-l-info bg-card p-4" data-testid="rodando">
      <div className="flex items-start justify-between gap-2">
        <button type="button" onClick={() => aoAbrir(r.execucao_id)} className="min-w-0 text-left">
          {mostrarNome && <p className="truncate text-base font-semibold text-titulo hover:underline">{r.automacao}</p>}
          <p className="truncate text-sm text-muted-foreground">
            {r.etapa?.etapa ?? "começando"}{r.item ? ` · ${r.item.rotulo ?? r.item.item}` : ""}
            {r.progresso ? ` · ${r.progresso.atual}/${r.progresso.total}` : ""}
          </p>
        </button>
        <div className="flex shrink-0 items-center gap-2">
          {podeControlar && <BotaoParar execucaoId={r.execucao_id} modo={r.modo} situacao={r.situacao} aoParar={aoMudar} />}
          <button type="button" onClick={() => aoAbrir(r.execucao_id)} aria-label="Abrir a execução"
            className="flex h-9 items-center gap-1 rounded-lg border px-3 text-sm hover:bg-muted">
            Abrir <ChevronRight className="h-4 w-4" />
          </button>
        </div>
      </div>
      {progresso !== null && (
        <div className="h-2 overflow-hidden rounded-full bg-muted" aria-hidden>
          <div className="h-full rounded-full bg-info transition-all" style={{ width: `${progresso}%` }} />
        </div>
      )}
      <LinhaDaSituacao situacao={r.situacao} />
      <p className="text-xs text-muted-foreground">
        há {duracao(r.decorrido_s ?? 0)}{r.termino_previsto ? ` · termina perto de ${horario(r.termino_previsto)}` : ""}
      </p>
      {r.log && r.log.length > 0 && (
        <pre className="max-h-40 overflow-auto rounded-lg bg-sidebar p-3 font-mono text-xs leading-relaxed text-sidebar-foreground" data-testid="log">
          {r.log.map((l) => l.texto ?? "").join("\n")}
        </pre>
      )}
    </div>
  );
}

/** Uma execução terminada (ou no histórico): situação, automação, quando, quanto durou; abre a execução. */
export function LinhaDaExecucao({ id, status, nome, fim, inicio, duracaoS, origem, aoAbrir }: {
  id: string; status: string; nome?: string; fim: string | null; inicio?: string | null; duracaoS: number | null;
  origem?: string; aoAbrir: (id: string) => void;
}) {
  const s = situacaoDe(status);
  return (
    <button type="button" onClick={() => aoAbrir(id)} data-testid="terminada"
      className="grid w-full grid-cols-[auto_minmax(0,1fr)_auto] items-center gap-3 px-4 py-3 text-left text-sm hover:bg-muted/60">
      <Ponto cor={s.cor} titulo={s.texto} />
      <span className="min-w-0">
        <span className="block truncate font-medium text-foreground">{nome ?? s.texto}</span>
        <span className="block truncate text-xs text-muted-foreground">
          <span className={s.tom}>{s.texto}</span>
          {inicio !== undefined ? ` · ${dataHora(inicio)}` : ` · ${relativo(fim)}`}
          {duracaoS != null ? ` · ${duracao(duracaoS)}` : ""}
          {origem ? ` · ${ORIGEM[origem] ?? origem}` : ""}
        </span>
      </span>
      <ChevronRight className="h-4 w-4 text-muted-foreground" />
    </button>
  );
}

/** Menu "…" com as ações menos usadas de uma automação. Fecha ao clicar fora ou com Esc. */
export function MenuDeAcoes({ rotulo, itens }: {
  rotulo: string;
  itens: { texto: string; icone: typeof Activity; acao: () => void; perigo?: boolean; oculto?: boolean }[];
}) {
  const [aberto, setAberto] = useState(false);
  const caixa = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!aberto) return;
    const fora = (e: MouseEvent) => { if (!caixa.current?.contains(e.target as Node)) setAberto(false); };
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setAberto(false); };
    window.addEventListener("mousedown", fora);
    window.addEventListener("keydown", esc);
    return () => { window.removeEventListener("mousedown", fora); window.removeEventListener("keydown", esc); };
  }, [aberto]);
  const visiveis = itens.filter((i) => !i.oculto);
  if (visiveis.length === 0) return null;
  return (
    <div className="relative" ref={caixa}>
      <button type="button" onClick={() => setAberto((a) => !a)} aria-label={rotulo} aria-expanded={aberto}
        className="flex h-9 w-9 items-center justify-center rounded-lg border hover:bg-muted">
        <MoreHorizontal className="h-4 w-4" />
      </button>
      {aberto && (
        <div role="menu" className="absolute right-0 z-20 mt-1 w-64 overflow-hidden rounded-xl border bg-card py-1 shadow-lg">
          {visiveis.map(({ texto, icone: Icone, acao, perigo }) => (
            <button key={texto} type="button" role="menuitem" onClick={() => { setAberto(false); acao(); }}
              className={cn("flex w-full items-center gap-2.5 px-3 py-2 text-left text-sm hover:bg-muted", perigo && "text-destructive")}>
              <Icone className="h-4 w-4" /> {texto}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
