"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { Bot, History, LayoutDashboard, LogOut } from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { useAvisos } from "@/hooks/use-avisos";
import { apiRequest } from "@/lib/api";
import { naCasca, pedirACasca, type PastaEscolhida, type PastaLigada } from "@/lib/casca";
import { cn } from "@/lib/utils";
import { ExecutarAutomacao } from "@/components/automacao/executar-automacao";
import { PublicarPasta } from "@/components/janela/publicar-pasta";
import type { AutomacaoDaMaquina, AutomacaoLocal, Janela } from "@/components/janela/pecas";
import { DetalheDaAutomacao, ExecucaoAberta, Execucoes, Inicio, ListaDeAutomacoes } from "@/components/janela/vistas";
import { ErrorState } from "@/components/shared/error-state";
import { useToast } from "@/components/ui/toast";

export type { Janela } from "@/components/janela/pecas";

export type Vista =
  | { nome: "inicio" }
  | { nome: "automacoes" }
  | { nome: "automacao"; id: number }
  | { nome: "execucoes" }
  | { nome: "execucao"; id: string };

/** A vista vem do "#" do endereço: a janela só abre a página desta máquina, então as telas dela vivem aqui dentro. */
function lerVista(hash: string): Vista {
  const [nome, valor] = hash.replace(/^#/, "").split("/");
  if (nome === "automacoes") return { nome: "automacoes" };
  if (nome === "automacao" && /^\d+$/.test(valor ?? "")) return { nome: "automacao", id: Number(valor) };
  if (nome === "execucoes") return { nome: "execucoes" };
  if (nome === "execucao" && /^[\w-]{1,80}$/.test(valor ?? "")) return { nome: "execucao", id: valor };
  return { nome: "inicio" };
}

function escreverVista(v: Vista): string {
  return v.nome === "automacao" || v.nome === "execucao" ? `#${v.nome}/${v.id}` : `#${v.nome}`;
}

type Contexto = {
  agentId: string;
  data: Janela;
  refetch: () => Promise<unknown> | void;
  casca: boolean;
  ligadas: Map<number, PastaLigada>;
  ocupado: boolean;
  vista: Vista;
  ir: (v: Vista) => void;
  voltar: () => void;
  primeiroNome: string;
  locais: AutomacaoLocal[];
  local: (id: number) => AutomacaoLocal | undefined;
  todas: AutomacaoDaMaquina[];
  podeControlar: (automationId: number) => boolean;
  executar: (a: AutomacaoDaMaquina, terminal?: boolean) => void;
  apontarPasta: () => Promise<void>;
  atualizarPasta: (l: AutomacaoLocal) => Promise<void>;
  tirarPasta: (l: AutomacaoLocal) => Promise<void>;
  publicar: (l: AutomacaoLocal) => void;
  abrirPasta: (l: AutomacaoLocal) => void;
  cancelarNaFila: (execucaoId: string, nome: string) => Promise<void>;
  assinarPasta: (l: AutomacaoLocal) => Promise<void>;
};

const JanelaContexto = createContext<Contexto | null>(null);

export function useJanela(): Contexto {
  const c = useContext(JanelaContexto);
  if (!c) throw new Error("useJanela fora da janela da máquina");
  return c;
}

function iniciais(nome?: string | null) {
  const partes = (nome ?? "").trim().split(/\s+/).filter(Boolean);
  return ((partes[0]?.[0] ?? "") + (partes.length > 1 ? partes[partes.length - 1][0] : "")).toUpperCase() || "?";
}

/**
 * A janela da máquina (ADR-033, Fase 5c): o aplicativo do Portal Biason na própria máquina. Menu à esquerda (Início,
 * Automações, Execuções) e a vista à direita; tudo só desta máquina, com a sessão da janela (o Portal nega o resto).
 */
export function JanelaDaMaquina({ agentId }: { agentId: string }) {
  const { user, signOut, token } = useAuth();

  /** "Sair" (ADR-044): a janela esquece o lembrete (no Portal e no PC) e volta ao login. */
  async function sair() {
    if (naCasca()) {
      try {
        const guardado = await pedirACasca<{ lembrete: string } | null>("sessao_lembrada");
        if (guardado?.lembrete) {
          await apiRequest("/auth/janela/esquecer", { method: "POST", body: JSON.stringify({ lembrete: guardado.lembrete }) })
            .catch(() => undefined);
        }
        await pedirACasca("esquecer_sessao");
      } catch {
        /* sem lembrete: só sai */
      }
    }
    signOut();
  }
  const { toast } = useToast();
  const { data, error, refetch } = useApi<Janela>(`/janela/${encodeURIComponent(agentId)}`, { pollMs: 15000 });
  useAvisos("/painel/avisos", () => void refetch(), 800);
  const [vista, setVista] = useState<Vista>({ nome: "inicio" });
  const [executando, setExecutando] = useState<{ a: AutomacaoDaMaquina; terminal: boolean } | null>(null);
  const [publicando, setPublicando] = useState<AutomacaoLocal | null>(null);
  const [casca, setCasca] = useState(false);
  const [ligadas, setLigadas] = useState<Map<number, PastaLigada>>(new Map());
  const [ocupado, setOcupado] = useState(false);

  useEffect(() => {
    const ler = () => setVista(lerVista(window.location.hash));
    ler();
    window.addEventListener("hashchange", ler);
    return () => window.removeEventListener("hashchange", ler);
  }, []);
  const ir = useCallback((v: Vista) => {
    const alvo = escreverVista(v);
    if (window.location.hash === alvo) setVista(v);
    else window.location.hash = alvo;
    document.querySelector("main")?.scrollTo({ top: 0 });
  }, []);
  const voltar = useCallback(() => {
    if (window.history.length > 1) window.history.back();
    else ir({ nome: "inicio" });
  }, [ir]);

  const lerLigadas = useCallback(async () => {
    if (!naCasca()) return;
    try {
      const lista = await pedirACasca<PastaLigada[]>("pastas");
      setLigadas(new Map((lista ?? []).map((p) => [p.automation_id, p])));
    } catch {
      /* a janela antiga não tem pastas: segue sem */
    }
  }, []);
  useEffect(() => {
    setCasca(naCasca());
    void lerLigadas();
  }, [lerLigadas]);

  const locais = useMemo(() => data?.locais ?? [], [data]);
  const todas = useMemo(() => [...(data?.automacoes ?? []), ...locais], [data, locais]);

  async function apontarPasta() {
    setOcupado(true);
    try {
      const escolhida = await pedirACasca<PastaEscolhida | null>("escolher_pasta", {}, 600_000);
      if (!escolhida) return;
      const r = await apiRequest<{ automation_id: number; nome: string; nova: boolean }>(
        `/janela/${encodeURIComponent(agentId)}/pastas`,
        { method: "POST", token, body: JSON.stringify({ pasta: escolhida.nome, manifesto: escolhida.manifesto }) });
      await pedirACasca("lembrar_pasta", { selecao: escolhida.selecao, automation_id: r.automation_id });
      toast({ title: r.nova ? `${r.nome}: pasta adicionada` : `${r.nome}: pasta atualizada`, kind: "success" });
      await Promise.all([refetch(), lerLigadas()]);
      ir({ nome: "automacao", id: r.automation_id });
    } catch (err) {
      toast({ title: "Não deu para adicionar a pasta", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(false);
    }
  }

  async function atualizarPasta(local: AutomacaoLocal) {
    setOcupado(true);
    try {
      const lida = await pedirACasca<{ nome: string; manifesto: string }>("ler_pasta", { automation_id: local.id });
      await apiRequest(`/janela/${encodeURIComponent(agentId)}/pastas`,
        { method: "POST", token, body: JSON.stringify({ pasta: lida.nome, manifesto: lida.manifesto }) });
      toast({ title: `${local.nome}: atualizada do automation.yaml`, kind: "success" });
      await refetch();
    } catch (err) {
      toast({ title: "Não deu para atualizar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(false);
    }
  }

  async function tirarPasta(local: AutomacaoLocal) {
    if (!window.confirm(`Tirar ${local.nome} desta máquina? A pasta continua no computador; o histórico fica no Portal.`)) return;
    setOcupado(true);
    try {
      await apiRequest(`/janela/${encodeURIComponent(agentId)}/pastas/${local.id}`, { method: "DELETE", token });
      if (naCasca()) await pedirACasca("esquecer_pasta", { automation_id: local.id }).catch(() => undefined);
      ir({ nome: "automacoes" });
      await Promise.all([refetch(), lerLigadas()]);
    } catch (err) {
      toast({ title: "Não deu para tirar a pasta", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(false);
    }
  }

  async function cancelarNaFila(execucaoId: string, nome: string) {
    if (!window.confirm(`Cancelar ${nome}? Ela sai da fila desta máquina e não roda.`)) return;
    try {
      await apiRequest(`/fila/execucoes/${encodeURIComponent(execucaoId)}/parar`, { method: "POST", token, body: JSON.stringify({ modo: "agora" }) });
      toast({ title: `${nome}: cancelada na fila`, kind: "success" });
      await refetch();
    } catch (err) {
      toast({ title: "Não deu para cancelar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    }
  }

  /**
   * "Assinar esta pasta" (Fase 5c): a janela lê a pasta; o Portal monta o manifesto (cada arquivo e a entrada); a janela
   * confere com a pasta, pede a senha da chave numa caixa dela e assina; o Portal confere a cadeia e publica. A senha nunca
   * passa por aqui.
   */
  async function assinarPasta(local: AutomacaoLocal) {
    setOcupado(true);
    try {
      // ADR-043: na primeira vez (ou perto de vencer), a janela cria a raiz e as chaves com a senha de assinatura e a
      // raiz assina a declaração; o Portal guarda as duas. Depois, a janela só responde "pronto".
      const assinatura = `/janela/${encodeURIComponent(agentId)}/assinatura`;
      const situacao = await apiRequest<Record<string, unknown>>(assinatura, { token });
      const preparo = await pedirACasca<{ pronto?: boolean; raiz_pem?: string; declaracao?: unknown } | null>(
        "preparar_assinatura", { situacao }, 600_000);
      if (!preparo) return; // a pessoa cancelou na caixa da janela
      if (!preparo.pronto) {
        await apiRequest(assinatura, { method: "POST", token, body: JSON.stringify({ raiz_pem: preparo.raiz_pem, declaracao: preparo.declaracao }) });
      }
      const lida = await pedirACasca<{ arquivos: unknown[]; manifesto: string }>("arquivos_da_pasta", { automation_id: local.id });
      const base = `/janela/${encodeURIComponent(agentId)}/pastas/${local.id}/assinatura`;
      const pedido = await apiRequest<{ versao_id: number; versao: string; manifesto: Record<string, unknown>; hash_do_manifesto: string;
        chaves_declaradas: string[] }>(`${base}/pedido`, { method: "POST", token, body: JSON.stringify(lida) });
      const envelope = await pedirACasca<Record<string, unknown> | null>("assinar_pasta", {
        automation_id: local.id, nome: local.nome, manifesto: pedido.manifesto, hash_do_manifesto: pedido.hash_do_manifesto,
        chaves_declaradas: pedido.chaves_declaradas }, 600_000);
      if (!envelope) return; // a pessoa cancelou na caixa da janela
      await apiRequest(base, { method: "POST", token, body: JSON.stringify({ versao_id: pedido.versao_id, envelope }) });
      toast({ title: `${local.nome}: pasta assinada (${pedido.versao})`, kind: "success",
        description: "O Portal já pode mandar esta pasta rodar nesta máquina, enquanto os arquivos forem estes." });
      await refetch();
    } catch (err) {
      toast({ title: "Não deu para assinar a pasta", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(false);
    }
  }

  /** Rodar uma pasta local: a janela mostra a pasta e o comando numa caixa do Windows; só com o "Sim" o Agent aceita. */
  async function confirmarRodar(a: AutomacaoDaMaquina, terminal: boolean): Promise<boolean> {
    const r = await pedirACasca<{ confirmado: boolean } | null>("rodar_pasta", { automation_id: a.id, nome: a.nome, terminal }, 600_000);
    return !!r?.confirmado;
  }

  if (error) return <div className="p-4"><ErrorState message={error} onRetry={() => void refetch()} /></div>;
  if (!data) return <div className="space-y-3 p-4"><div className="skeleton h-10 rounded-lg" /><div className="skeleton h-40 rounded-lg" /></div>;

  const contexto: Contexto = {
    agentId, data, refetch, casca, ligadas, ocupado, vista, ir, voltar, locais, todas,
    primeiroNome: (user?.name ?? "").trim().split(/\s+/)[0] ?? "",
    local: (id) => locais.find((l) => l.id === id),
    podeControlar: (id) => Boolean(todas.find((a) => a.id === id)?.pode_controlar),
    executar: (a, terminal = false) => setExecutando({ a, terminal }),
    apontarPasta, atualizarPasta, tirarPasta, cancelarNaFila, assinarPasta,
    publicar: (l) => setPublicando(l),
    abrirPasta: (l) => void pedirACasca("abrir_pasta", { automation_id: l.id }),
  };

  const menu = [
    { nome: "inicio" as const, texto: "Início", icone: LayoutDashboard, extra: null },
    { nome: "automacoes" as const, texto: "Automações", icone: Bot, extra: todas.length ? String(todas.length) : null },
    { nome: "execucoes" as const, texto: "Execuções", icone: History, extra: data.rodando.length ? String(data.rodando.length) : null },
  ];
  const ativo = vista.nome === "automacao" ? "automacoes" : vista.nome === "execucao" ? "execucoes" : vista.nome;

  return (
    <JanelaContexto.Provider value={contexto}>
      <div className="flex h-screen min-h-0 bg-background" data-testid="janela">
        {/* O menu, no marinho da faixa de cima da janela; no estreito, só os ícones. */}
        <nav className="flex w-16 shrink-0 flex-col bg-sidebar text-sidebar-foreground md:w-56" aria-label="Menu da janela">
          <div className="flex-1 space-y-1 p-2 pt-4 md:p-3 md:pt-5">
            {menu.map(({ nome, texto, icone: Icone, extra }) => (
              <button key={nome} type="button" onClick={() => ir({ nome })} aria-current={ativo === nome ? "page" : undefined}
                title={texto} data-testid={`menu-${nome}`}
                className={cn("relative flex w-full items-center justify-center gap-3 rounded-lg px-3 py-2.5 text-sm font-medium transition-colors md:justify-start",
                  ativo === nome ? "bg-sidebar-accent text-white" : "text-sidebar-foreground/80 hover:bg-sidebar-accent/60 hover:text-white")}>
                {ativo === nome && <span className="absolute inset-y-2 left-0 w-0.5 rounded-full bg-nevoa" aria-hidden />}
                <Icone className="h-5 w-5 shrink-0" />
                <span className="hidden md:inline">{texto}</span>
                {extra && (
                  <span title={nome === "execucoes" ? `${extra} rodando agora` : undefined}
                    className={cn("ml-auto hidden items-center gap-1.5 rounded-full px-2 py-0.5 text-xs md:inline-flex",
                      nome === "execucoes" ? "bg-info text-info-foreground" : "bg-white/10 text-sidebar-foreground")}>
                    {nome === "execucoes" && <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-current" aria-hidden />}
                    {extra}
                  </span>
                )}
              </button>
            ))}
          </div>
          <div className="flex items-center gap-3 border-t border-white/10 p-3">
            <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-nevoa text-xs font-bold text-sidebar" title={user?.name ?? ""}>
              {iniciais(user?.name)}
            </span>
            <span className="hidden min-w-0 flex-1 md:block">
              <span className="block truncate text-sm text-white">{user?.name}</span>
              <span className="block truncate text-xs text-sidebar-foreground/60">{user?.email}</span>
            </span>
            <button type="button" onClick={() => void sair()} aria-label="Sair" title="Sair"
              className="hidden rounded-lg p-2 text-sidebar-foreground/75 hover:bg-sidebar-accent hover:text-white md:block">
              <LogOut className="h-4 w-4" />
            </button>
          </div>
        </nav>

        <main className="min-h-0 flex-1 overflow-y-auto">
          <div className="mx-auto max-w-5xl space-y-7 p-6 md:p-8">
            {vista.nome === "inicio" && <Inicio />}
            {vista.nome === "automacoes" && <ListaDeAutomacoes />}
            {vista.nome === "automacao" && <DetalheDaAutomacao id={vista.id} />}
            {vista.nome === "execucoes" && <Execucoes />}
            {vista.nome === "execucao" && <ExecucaoAberta id={vista.id} />}
          </div>
        </main>

        {publicando && <PublicarPasta automationId={publicando.id} nome={publicando.nome} fechar={() => setPublicando(null)} />}
        {executando && (
          <ExecutarAutomacao id={String(executando.a.id)} nome={executando.a.nome} aberto fechar={() => setExecutando(null)}
            maquinaId={data.maquina.id} pedido={() => void refetch()}
            confirmarLocal={locais.some((l) => l.id === executando.a.id) ? () => confirmarRodar(executando.a, executando.terminal) : undefined} />
        )}
      </div>
    </JanelaContexto.Provider>
  );
}
