"use client";

import { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  AlertTriangle, Bell, CheckCheck, CheckCircle2, Circle, CircleDot, ListX, MonitorOff, PackageCheck, Settings, Workflow, X, XCircle,
} from "lucide-react";
import type { ReactNode } from "react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { useAvisos } from "@/hooks/use-avisos";
import { apiRequest } from "@/lib/api";
import { ACAO_DO_AVISO, decorrido, type Aviso, type Avisos, type EventoDeAviso } from "@/lib/notificacoes";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";

const PAGINA = 20;

const ICONES: Record<EventoDeAviso, ReactNode> = {
  intervencao: <AlertTriangle className="h-4 w-4 text-warning" />,
  concluida: <CheckCircle2 className="h-4 w-4 text-muted-foreground" />,
  falha: <XCircle className="h-4 w-4 text-destructive" />,
  distribuicao: <PackageCheck className="h-4 w-4 text-muted-foreground" />,
  maquina_indisponivel: <MonitorOff className="h-4 w-4 text-warning" />,
  fila_sem_processamento: <ListX className="h-4 w-4 text-warning" />,
  fluxo: <Workflow className="h-4 w-4 text-muted-foreground" />,
};

/**
 * Sininho no topo (ADR-095): os avisos da pessoa, com Todas/Não lidas, marcar lida ou não lida sem abrir, marcar
 * todas, e carregar mais. Fecha pelo próprio sino, clicando fora, com Esc, ao navegar ou ao abrir um aviso. O
 * contador é só das não lidas e anda na hora (SSE), também quando a pessoa lê em outra aba.
 */
export function SinoDeAvisos() {
  const { token } = useAuth();
  const pathname = usePathname();
  const [aberto, setAberto] = useState(false);
  const [soNaoLidas, setSoNaoLidas] = useState(false);
  const [limite, setLimite] = useState(PAGINA);
  const caixa = useRef<HTMLDivElement>(null);
  const avisos = useApi<Avisos>(`/notificacoes?limite=${limite}${soNaoLidas ? "&so_nao_lidas=true" : ""}`, { pollMs: 60000 });
  const aoVivo = useAvisos("/notificacoes/avisos", () => avisos.refetch(), 300);
  const naoLidas = typeof avisos.data?.nao_lidas === "number" ? avisos.data.nao_lidas : 0;
  const lista = Array.isArray(avisos.data?.avisos) ? avisos.data.avisos : [];
  const temMais = Boolean(avisos.data?.cursor) && limite < 100;

  // Voltou a conexão ao vivo: relê (o que chegou enquanto estava fora não se perde).
  const estavaVivo = useRef(aoVivo);
  useEffect(() => {
    if (aoVivo && !estavaVivo.current) void avisos.refetch();
    estavaVivo.current = aoVivo;
  }, [aoVivo, avisos]);

  // Navegou: fecha.
  useEffect(() => setAberto(false), [pathname]);

  useEffect(() => {
    if (!aberto) return;
    const fora = (e: MouseEvent | TouchEvent) => {
      if (caixa.current && !caixa.current.contains(e.target as Node)) setAberto(false);
    };
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") setAberto(false); };
    document.addEventListener("mousedown", fora);
    document.addEventListener("touchstart", fora);
    document.addEventListener("keydown", tecla);
    return () => {
      document.removeEventListener("mousedown", fora);
      document.removeEventListener("touchstart", fora);
      document.removeEventListener("keydown", tecla);
    };
  }, [aberto]);

  async function marcar(lida: boolean, ids?: string[]) {
    await apiRequest(lida ? "/notificacoes/lidas" : "/notificacoes/nao-lidas", {
      method: "POST", token, body: JSON.stringify(ids ? { ids } : {}),
    });
    await avisos.refetch();
  }

  return (
    <div className="relative" ref={caixa}>
      <Button variant="ghost" size="icon" onClick={() => setAberto((v) => !v)} aria-expanded={aberto} aria-haspopup="dialog"
        aria-label={naoLidas ? `Notificações: ${naoLidas} não lidas` : "Notificações"} className="relative">
        <Bell className="h-5 w-5" />
        {naoLidas > 0 && (
          <span className="absolute -right-0.5 -top-0.5 flex h-5 min-w-5 items-center justify-center rounded-full bg-destructive px-1 text-[11px] font-bold leading-none text-white" data-testid="avisos-por-ler">
            {naoLidas > 99 ? "99+" : naoLidas}
          </span>
        )}
      </Button>
      {aberto && (
        <div className="absolute right-0 top-11 z-30 flex max-h-[min(36rem,calc(100vh-5rem))] w-[26rem] max-w-[calc(100vw-1.5rem)] animate-fade-in flex-col overflow-hidden rounded-xl border border-border bg-popover shadow-lg"
          role="dialog" aria-label="Notificações" data-testid="painel-de-avisos">
          <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
            <p className="titulo-condensado text-lg">Notificações</p>
            <div className="flex items-center gap-0.5">
              <Link href="/settings#notificacoes" onClick={() => setAberto(false)} className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                aria-label="Configurar notificações" title="Configurar notificações">
                <Settings className="h-4 w-4" />
              </Link>
              <button type="button" onClick={() => setAberto(false)} className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground"
                aria-label="Fechar" title="Fechar">
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>
          <div className="flex items-center justify-between gap-2 border-b border-border px-3 py-2">
            <div className="flex rounded-md bg-muted p-0.5 text-sm" role="tablist" aria-label="Filtro">
              {([["Todas", false], ["Não lidas", true]] as const).map(([rotulo, valor]) => (
                <button key={rotulo} type="button" role="tab" aria-selected={soNaoLidas === valor}
                  onClick={() => { setSoNaoLidas(valor); setLimite(PAGINA); }}
                  className={cn("rounded px-3 py-1 font-medium", soNaoLidas === valor ? "bg-background text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}>
                  {rotulo}{valor && naoLidas > 0 ? ` (${naoLidas})` : ""}
                </button>
              ))}
            </div>
            <Button variant="ghost" size="sm" disabled={naoLidas === 0} onClick={() => void marcar(true)}>
              <CheckCheck className="h-4 w-4" /> Marcar todas como lidas
            </Button>
          </div>
          <ul className="min-h-0 flex-1 divide-y divide-border overflow-y-auto" data-testid="lista-de-avisos">
            {lista.length === 0 && (
              <li className="flex flex-col items-center gap-2 px-6 py-10 text-center text-sm text-muted-foreground">
                <Bell className="h-8 w-8 opacity-40" />
                {soNaoLidas ? "Nenhuma notificação não lida." : "Nenhuma notificação por aqui."}
              </li>
            )}
            {lista.map((a) => (
              <ItemDoAviso key={a.id} aviso={a} abrir={() => { setAberto(false); if (!a.lida) void marcar(true, [a.id]); }}
                alternar={() => void marcar(!a.lida, [a.id])} />
            ))}
            {temMais && (
              <li className="px-4 py-2 text-center">
                <Button variant="ghost" size="sm" onClick={() => setLimite((l) => Math.min(l + PAGINA, 100))}>Carregar anteriores</Button>
              </li>
            )}
          </ul>
        </div>
      )}
    </div>
  );
}

function ItemDoAviso({ aviso: a, abrir, alternar }: { aviso: Aviso; abrir: () => void; alternar: () => void }) {
  const icone = ICONES[(a.evento ?? "fluxo") as EventoDeAviso] ?? ICONES.fluxo;
  const conteudo = (
    <>
      <p className={cn("text-sm", a.lida ? "font-normal text-foreground/80" : "font-semibold text-titulo")}>{a.titulo}</p>
      <p className={cn("mt-0.5 line-clamp-3 text-sm", a.lida ? "text-muted-foreground" : "text-foreground/85")}>{a.texto}</p>
      <p className="mt-1 flex flex-wrap items-center gap-x-2 text-xs text-muted-foreground">
        <span title={new Date(a.quando).toLocaleString("pt-BR")}>{decorrido(a.quando)}</span>
        {a.situacao_atual && (
          <span className="rounded bg-muted px-1.5 py-0.5 font-medium">
            {a.situacao_atual === "resolvida" ? "Já resolvida" : "Execução já encerrada"}
          </span>
        )}
        {a.link && <span className="font-medium text-primary">{(a.evento && ACAO_DO_AVISO[a.evento]) ?? "Abrir"}</span>}
      </p>
    </>
  );
  return (
    <li className={cn("group flex items-start gap-3 px-4 py-3", !a.lida && "bg-primary/[0.04]")} data-lida={a.lida} data-testid="aviso">
      <span className="mt-0.5 shrink-0">{icone}</span>
      {a.link ? (
        <Link href={a.link} onClick={abrir} className="min-w-0 flex-1 rounded-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
          {conteudo}
        </Link>
      ) : <div className="min-w-0 flex-1">{conteudo}</div>}
      <button type="button" onClick={alternar} className="mt-0.5 shrink-0 rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
        aria-label={a.lida ? "Marcar como não lida" : "Marcar como lida"} title={a.lida ? "Marcar como não lida" : "Marcar como lida"}>
        {a.lida ? <Circle className="h-3.5 w-3.5" /> : <CircleDot className="h-3.5 w-3.5 text-primary" />}
      </button>
    </li>
  );
}
