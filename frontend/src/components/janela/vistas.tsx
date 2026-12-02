"use client";

import { useEffect, useMemo, useState } from "react";
import {
  Activity, AlertTriangle, ArrowLeft, Bot, CheckCircle2, FolderCode, FolderOpen, FolderPlus, History, ListOrdered, Play,
  RefreshCw, Search, ShieldCheck, SquareTerminal, Trash2, X,
} from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { horario, relativo } from "@/lib/fila";
import { cn } from "@/lib/utils";
import { AcompanharExecucao } from "@/components/acompanhar/acompanhar-execucao";
import { useJanela } from "@/components/janela/janela-da-maquina";
import {
  CartaoRodando, LinhaDaExecucao, MenuDeAcoes, Numero, Ponto, Secao, Vazio, situacaoDe,
  type AutomacaoDaMaquina, type ExecucaoDoHistorico, type Historico,
} from "@/components/janela/pecas";
import { Button } from "@/components/ui/button";
import { Tabs } from "@/components/ui/tabs";

/* As vistas da janela da máquina (Fase 5c). Tudo vem de `useJanela()` e da API da janela (só desta máquina). */

function Cabecalho({ eyebrow, titulo, texto, acoes }: { eyebrow: string; titulo: string; texto?: React.ReactNode; acoes?: React.ReactNode }) {
  return (
    <header className="flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0 space-y-1">
        <p className="eyebrow">{eyebrow}</p>
        <h1 className="titulo-condensado text-3xl text-titulo">{titulo}</h1>
        {texto && <p className="text-sm text-muted-foreground">{texto}</p>}
      </div>
      {acoes && <div className="flex flex-wrap gap-2">{acoes}</div>}
    </header>
  );
}

function AvisoDesabilitado() {
  const { data } = useJanela();
  if (data.maquina.executa) return null;
  return (
    <p className="flex items-center gap-2 rounded-xl border border-warning/40 bg-warning/10 px-4 py-3 text-sm text-foreground">
      <AlertTriangle className="h-4 w-4 shrink-0 text-warning" /> O Agent desta máquina não está habilitado no Portal: ela não executa agora.
    </p>
  );
}

/** A fila desta máquina, com Cancelar para quem controla a automação. */
function FilaDaMaquina({ automacao }: { automacao?: number }) {
  const { data, podeControlar, cancelarNaFila } = useJanela();
  const fila = data.fila.filter((j) => automacao === undefined || j.automation_id === automacao);
  if (fila.length === 0) return null;
  return (
    <Secao titulo="Na fila desta máquina">
      <div className="divide-y rounded-xl border bg-card" data-testid="fila">
        {fila.map((j) => (
          <div key={j.job_id} className="flex items-center justify-between gap-3 px-4 py-3 text-sm">
            <span className="flex min-w-0 items-center gap-3">
              <Ponto cor="bg-primary/60" titulo="Na fila" />
              <span className="min-w-0">
                <span className="block truncate font-medium">{automacao === undefined ? j.automacao : j.itens.length ? j.itens.join(", ") : "sem itens"}</span>
                <span className="block truncate text-xs text-muted-foreground">
                  {automacao === undefined && j.itens.length ? `${j.itens.length} item(ns) · ` : ""}
                  {j.inicio_previsto ? `começa perto de ${horario(j.inicio_previsto)}` : "esperando a vez"}
                </span>
              </span>
            </span>
            {j.automation_id != null && podeControlar(j.automation_id) && j.execucao_id && (
              <Button variant="outline" size="sm" onClick={() => void cancelarNaFila(j.execucao_id!, j.automacao ?? "a execução")}
                aria-label={`Cancelar ${j.automacao} na fila`}>
                <X className="h-4 w-4" /> Cancelar
              </Button>
            )}
          </div>
        ))}
      </div>
    </Secao>
  );
}

function RodandoAgora({ automacao, vazio = true }: { automacao?: number; vazio?: boolean }) {
  const { data, refetch, podeControlar, ir } = useJanela();
  const rodando = data.rodando.filter((r) => automacao === undefined || r.automation_id === automacao);
  if (rodando.length === 0 && !vazio) return null;
  return (
    <Secao titulo="Rodando agora">
      {rodando.length === 0 ? (
        <Vazio icone={Activity} titulo="Nada rodando nesta máquina" texto="Quando algo rodar aqui, aparece ao vivo, com o progresso, o log e o botão Parar." />
      ) : rodando.map((r) => (
        <CartaoRodando key={r.execucao_id} r={r} mostrarNome={automacao === undefined} aoMudar={() => void refetch()}
          podeControlar={r.automation_id != null && podeControlar(r.automation_id)} aoAbrir={(id) => ir({ nome: "execucao", id })} />
      ))}
    </Secao>
  );
}

export function Inicio() {
  const { agentId, data, todas, primeiroNome, ir, casca, ocupado, apontarPasta } = useJanela();
  const historico = useApi<Historico>(`/janela/${encodeURIComponent(agentId)}/execucoes?dias=30&limite=6`, { pollMs: 30000 });
  const resumo = historico.data?.resumo;
  return (
    <>
      <Cabecalho eyebrow={`Esta máquina · ${data.maquina.nome}`} titulo={primeiroNome ? `Olá, ${primeiroNome}` : "Início"}
        texto={<span className="flex items-center gap-2">
          <Ponto cor={data.maquina.online ? "bg-success" : "bg-muted-foreground/50"} titulo={data.maquina.online ? "Conectada" : "Sem sinal"} />
          {data.maquina.online ? "Conectada ao Portal" : "Sem sinal no Portal"} · só as automações e execuções desta máquina
        </span>} />
      <AvisoDesabilitado />
      <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
        <Numero rotulo="Rodando agora" valor={data.rodando.length} icone={Activity} cor="bg-info/10 text-info" />
        <Numero rotulo="Na fila" valor={data.fila.length} icone={ListOrdered} cor="bg-primary/10 text-primary" />
        <Numero rotulo="Concluídas" valor={resumo?.concluidas ?? "—"} detalhe="últimos 30 dias" icone={CheckCircle2}
          cor="bg-success/10 text-success" aoClicar={() => ir({ nome: "execucoes" })} />
        <Numero rotulo="Com falha" valor={resumo?.com_falha ?? "—"} detalhe="últimos 30 dias" icone={AlertTriangle}
          cor="bg-destructive/10 text-destructive" aoClicar={() => ir({ nome: "execucoes" })} />
      </div>
      {todas.length === 0 && (
        <Vazio icone={Bot} titulo="Ainda não há automações nesta máquina"
          texto="As do Portal aparecem quando uma versão assinada é publicada ou uma instância direta é aprovada aqui. Uma pasta deste computador com automation.yaml entra como pasta local e roda só por quem está na máquina.">
          {data.pode_gerenciar && casca && (
            <Button size="sm" onClick={() => void apontarPasta()} disabled={ocupado}><FolderPlus className="h-4 w-4" /> Adicionar pasta</Button>
          )}
        </Vazio>
      )}
      <RodandoAgora />
      <FilaDaMaquina />
      <Secao titulo="Últimas execuções"
        acao={<button type="button" onClick={() => ir({ nome: "execucoes" })} className="text-sm font-medium text-primary hover:underline">Ver todas</button>}>
        {historico.data && historico.data.execucoes.length === 0 ? (
          <Vazio icone={History} titulo="Nenhuma execução nos últimos 30 dias" texto="Execute uma automação em Automações; ela aparece aqui e em Execuções." />
        ) : (
          <div className="divide-y rounded-xl border bg-card">
            {(historico.data?.execucoes ?? []).map((e) => (
              <LinhaDaExecucao key={e.execucao_id} id={e.execucao_id} status={e.status} nome={e.automacao} fim={e.fim} inicio={e.inicio}
                duracaoS={e.duracao_s} origem={e.origem} aoAbrir={(id) => ir({ nome: "execucao", id })} />
            ))}
            {!historico.data && <div className="skeleton m-3 h-16 rounded-lg" />}
          </div>
        )}
      </Secao>
    </>
  );
}

/** O selo: do Portal (assinada), pasta local assinada (o Portal pode acionar aqui) ou pasta local sem assinatura. */
function SeloDaAutomacao({ local }: { local?: { assinada?: string | null } }) {
  if (!local) return <span className="rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success">assinada</span>;
  if (local.assinada) {
    return (
      <span className="rounded-full bg-success/10 px-2 py-0.5 text-xs font-medium text-success" data-testid="pasta-assinada"
        title="O Portal pode mandar esta pasta rodar nesta máquina, enquanto os arquivos forem os assinados">
        pasta local · assinada {local.assinada}
      </span>
    );
  }
  return <span className="rounded-full border border-warning/40 bg-warning/10 px-2 py-0.5 text-xs font-medium text-foreground">pasta local · sem assinatura</span>;
}

/** A linha da última execução de uma automação nesta máquina (ou o que roda agora). */
function UltimaDe({ a }: { a: AutomacaoDaMaquina }) {
  const { data } = useJanela();
  const r = data.rodando.find((x) => x.automation_id === a.id);
  if (r) {
    return <span className="flex items-center gap-1.5 text-info"><Ponto cor="bg-info" titulo="Rodando" /> rodando{r.progresso ? ` · ${r.progresso.atual}/${r.progresso.total}` : ""}</span>;
  }
  const u = (data.ultimas ?? []).find((x) => x.automation_id === a.id);
  if (!u) return <span className="text-muted-foreground">Ainda não rodou aqui</span>;
  const s = situacaoDe(u.status);
  return <span className="flex items-center gap-1.5"><Ponto cor={s.cor} titulo={s.texto} /><span className={s.tom}>{s.texto}</span> <span className="text-muted-foreground">{relativo(u.fim)}</span></span>;
}

/** O botão principal e o menu "…" de uma automação (na lista e no detalhe). */
function AcoesDaAutomacao({ a, grande = false }: { a: AutomacaoDaMaquina; grande?: boolean }) {
  const { data, casca, ligadas, ocupado, local: localDe, executar, apontarPasta, atualizarPasta, tirarPasta, abrirPasta, assinarPasta, ir } = useJanela();
  const local = localDe(a.id);
  const ligada = local ? ligadas.get(local.id) : undefined;
  const podeRodar = a.pode_executar && data.maquina.executa && (!local || (casca && ligada?.existe));
  const gerencia = Boolean(data.pode_gerenciar);
  return (
    <div className="flex shrink-0 items-center gap-2">
      {podeRodar && (
        <Button size={grande ? "lg" : "sm"} onClick={() => executar(a)}
          aria-label={local ? `Rodar ${a.nome} nesta máquina` : `Executar ${a.nome} nesta máquina`}>
          <Play className="h-4 w-4" /> {local ? "Rodar" : "Executar"}
        </Button>
      )}
      {local && casca && !ligada?.existe && gerencia && (
        <Button size="sm" variant="outline" onClick={() => void apontarPasta()} disabled={ocupado}><FolderPlus className="h-4 w-4" /> Apontar a pasta</Button>
      )}
      <MenuDeAcoes rotulo={`Mais ações de ${a.nome}`} itens={[
        { texto: "Rodar num terminal", icone: SquareTerminal, acao: () => executar(a, true), oculto: !local || !podeRodar },
        { texto: "Abrir a pasta", icone: FolderOpen, acao: () => local && abrirPasta(local), oculto: !local || !casca || !ligada?.existe },
        { texto: "Atualizar do automation.yaml", icone: RefreshCw, acao: () => local && void atualizarPasta(local), oculto: !local || !casca || !gerencia || !ligada?.existe },
        // "Publicar esta pasta" (Importar .zip do Catálogo) saiu da janela: a sessão dela é só desta máquina e não cria
        // automações. Para o Portal acionar a pasta, a etapa 4 da Fase 5c traz "Assinar esta pasta".
        { texto: local?.assinada ? "Assinar de novo (versão nova)" : "Assinar esta pasta", icone: ShieldCheck,
          acao: () => local && void assinarPasta(local), oculto: !local || !casca || !ligada?.existe || !local.pode_assinar },
        { texto: "Ver as execuções", icone: History, acao: () => ir({ nome: "automacao", id: a.id }) },
        { texto: "Tirar desta máquina", icone: Trash2, acao: () => local && void tirarPasta(local), oculto: !local || !gerencia, perigo: true },
      ]} />
    </div>
  );
}

export function ListaDeAutomacoes() {
  const { data, todas, locais, casca, ocupado, apontarPasta, ir, ligadas } = useJanela();
  const [busca, setBusca] = useState("");
  const [filtro, setFiltro] = useState("todas");
  const doPortal = data.automacoes;
  const lista = useMemo(() => {
    const base = filtro === "portal" ? doPortal : filtro === "locais" ? locais : todas;
    const termo = busca.trim().toLowerCase();
    return termo ? base.filter((a) => `${a.nome} ${a.descricao ?? ""}`.toLowerCase().includes(termo)) : base;
  }, [busca, filtro, doPortal, locais, todas]);
  return (
    <>
      <Cabecalho eyebrow="Automações" titulo="Automações desta máquina"
        texto="As do Portal (assinadas) rodam pelo Executar; as pastas deste computador, pelo Rodar, só por quem está aqui."
        acoes={data.pode_gerenciar && casca ? (
          <Button onClick={() => void apontarPasta()} disabled={ocupado} data-testid="adicionar-pasta"><FolderPlus className="h-4 w-4" /> Adicionar pasta</Button>
        ) : undefined} />
      <AvisoDesabilitado />
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex min-w-64 flex-1 items-center gap-2 rounded-lg border bg-card px-3 py-2">
          <Search className="h-4 w-4 text-muted-foreground" aria-hidden />
          <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar automação" aria-label="Buscar automação"
            className="w-full bg-transparent text-sm outline-none" />
        </label>
        <Tabs value={filtro} onValueChange={setFiltro} items={[
          { value: "todas", label: "Todas", count: todas.length },
          { value: "portal", label: "Do Portal", count: doPortal.length },
          { value: "locais", label: "Pastas locais", count: locais.length },
        ]} />
      </div>
      {lista.length === 0 ? (
        <Vazio icone={Bot} titulo={busca ? "Nada com esse nome" : "Nenhuma automação aqui"}
          texto={filtro === "locais" ? "Adicione uma pasta deste computador com automation.yaml." : "Você não tem automações liberadas nesta máquina."} />
      ) : (
        <div className="grid gap-3">
          {lista.map((a) => {
            const local = locais.find((l) => l.id === a.id);
            const semPasta = local && casca && !ligadas.get(local.id)?.existe;
            return (
              <article key={a.id} data-testid={local ? "pasta-local" : "automacao-da-maquina"}
                className="flex flex-wrap items-center gap-4 rounded-xl border bg-card p-4 transition-colors hover:border-primary/40">
                <button type="button" onClick={() => ir({ nome: "automacao", id: a.id })} className="flex min-w-0 flex-1 items-center gap-4 text-left">
                  <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-xl bg-primary/10 text-primary">
                    {local ? <FolderCode className="h-5 w-5" /> : <Bot className="h-5 w-5" />}
                  </span>
                  <span className="min-w-0 space-y-1">
                    <span className="flex flex-wrap items-center gap-2">
                      <span className="truncate text-base font-semibold text-titulo">{a.nome}</span>
                      <SeloDaAutomacao local={local} />
                    </span>
                    <span className="block truncate text-sm text-muted-foreground">
                      {semPasta ? <span className="text-warning">pasta não ligada nesta conta</span> : local ? local.pasta : a.descricao ?? "Sem descrição."}
                    </span>
                    <span className="block text-xs"><UltimaDe a={a} /></span>
                  </span>
                </button>
                <AcoesDaAutomacao a={a} />
              </article>
            );
          })}
        </div>
      )}
    </>
  );
}

/** A lista do histórico (desta automação ou da máquina), com "Carregar mais". */
function useHistorico(filtros: string) {
  const { agentId } = useJanela();
  const { token } = useAuth();
  const base = `/janela/${encodeURIComponent(agentId)}/execucoes?${filtros}`;
  const primeira = useApi<Historico>(base, { pollMs: 30000 });
  const [mais, setMais] = useState<ExecucaoDoHistorico[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [carregando, setCarregando] = useState(false);
  useEffect(() => { setMais([]); setCursor(null); }, [base]);
  const proximo = cursor ?? primeira.data?.cursor ?? null;
  async function carregarMais() {
    if (!proximo) return;
    setCarregando(true);
    try {
      const r = await apiRequest<Historico>(`${base}&antes=${encodeURIComponent(proximo)}`, { token });
      setMais((m) => [...m, ...r.execucoes]);
      setCursor(r.cursor ?? "");
    } finally {
      setCarregando(false);
    }
  }
  return {
    resumo: primeira.data?.resumo,
    execucoes: primeira.data ? [...primeira.data.execucoes, ...mais] : null,
    temMais: Boolean(proximo) && cursor !== "",
    carregarMais, carregando,
  };
}

function ListaDoHistorico({ filtros, mostrarNome = true }: { filtros: string; mostrarNome?: boolean }) {
  const { ir } = useJanela();
  const h = useHistorico(filtros);
  if (!h.execucoes) return <div className="skeleton h-40 rounded-xl" />;
  if (h.execucoes.length === 0) {
    return <Vazio icone={History} titulo="Nenhuma execução" texto="Nada rodou nesta máquina com esse filtro." />;
  }
  return (
    <div className="space-y-3">
      <div className="divide-y rounded-xl border bg-card" data-testid="historico">
        {h.execucoes.map((e) => (
          <LinhaDaExecucao key={e.execucao_id} id={e.execucao_id} status={e.status} nome={mostrarNome ? e.automacao : undefined}
            fim={e.fim} inicio={e.inicio} duracaoS={e.duracao_s} origem={e.origem} aoAbrir={(id) => ir({ nome: "execucao", id })} />
        ))}
      </div>
      {h.temMais && (
        <Button variant="outline" onClick={() => void h.carregarMais()} disabled={h.carregando}>{h.carregando ? "Carregando…" : "Carregar mais"}</Button>
      )}
    </div>
  );
}

export function DetalheDaAutomacao({ id }: { id: number }) {
  const { todas, local: localDe, casca, ligadas, ir } = useJanela();
  const a = todas.find((x) => x.id === id);
  if (!a) {
    return <Vazio icone={Bot} titulo="Esta automação não está nesta máquina" texto="Ela pode ter sido tirada daqui ou você não tem acesso a ela.">
      <Button size="sm" variant="outline" onClick={() => ir({ nome: "automacoes" })}>Ver as automações</Button>
    </Vazio>;
  }
  const local = localDe(a.id);
  const ligada = local ? ligadas.get(local.id) : undefined;
  return (
    <>
      <button type="button" onClick={() => ir({ nome: "automacoes" })} className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-4 w-4" /> Automações
      </button>
      <header className="flex flex-wrap items-start justify-between gap-4 rounded-2xl border bg-card p-5">
        <div className="flex min-w-0 items-start gap-4">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-xl bg-primary text-primary-foreground">
            {local ? <FolderCode className="h-6 w-6" /> : <Bot className="h-6 w-6" />}
          </span>
          <div className="min-w-0 space-y-1">
            <p className="eyebrow">{local ? "Pasta local" : "Do Portal"}</p>
            <h1 className="titulo-condensado text-2xl text-titulo">{a.nome}</h1>
            {local && (
              <p className="flex flex-wrap items-center gap-2 text-sm text-muted-foreground">
                <SeloDaAutomacao local={local} />
                <span className="truncate font-mono text-xs" data-testid="caminho-da-pasta">
                  {ligada?.caminho ?? (casca ? "pasta não ligada nesta conta" : local.pasta)}
                </span>
              </p>
            )}
            {a.descricao && <p className="text-sm text-muted-foreground">{a.descricao}</p>}
            <p className="text-xs"><UltimaDe a={a} /></p>
          </div>
        </div>
        <AcoesDaAutomacao a={a} grande />
      </header>
      <RodandoAgora automacao={a.id} vazio={false} />
      <FilaDaMaquina automacao={a.id} />
      <Secao titulo="Execuções nesta máquina">
        <ListaDoHistorico filtros={`automacao=${a.id}&dias=365&limite=20`} mostrarNome={false} />
      </Secao>
    </>
  );
}

const PERIODOS = [{ dias: 7, texto: "7 dias" }, { dias: 30, texto: "30 dias" }, { dias: 90, texto: "90 dias" }, { dias: 365, texto: "1 ano" }];

export function Execucoes() {
  const { agentId, todas } = useJanela();
  const [situacao, setSituacao] = useState("todas");
  const [dias, setDias] = useState(30);
  const [automacao, setAutomacao] = useState("");
  const resumo = useApi<Historico>(`/janela/${encodeURIComponent(agentId)}/execucoes?dias=${dias}&limite=1`, { pollMs: 30000 }).data?.resumo;
  const filtros = `dias=${dias}&limite=30${situacao !== "todas" ? `&situacao=${situacao}` : ""}${automacao ? `&automacao=${automacao}` : ""}`;
  return (
    <>
      <Cabecalho eyebrow="Execuções" titulo="Execuções nesta máquina"
        texto="Tudo o que rodou aqui, com as etapas, os logs e as telas de cada execução." />
      <div className="flex flex-wrap items-center gap-3">
        <Tabs value={situacao} onValueChange={setSituacao} items={[
          { value: "todas", label: "Todas", count: resumo?.total },
          { value: "concluidas", label: "Concluídas", count: resumo?.concluidas },
          { value: "com_falha", label: "Com falha", count: resumo?.com_falha },
          { value: "canceladas", label: "Canceladas", count: resumo?.canceladas },
        ]} />
        <select value={dias} onChange={(e) => setDias(Number(e.target.value))} aria-label="Período"
          className="rounded-lg border bg-card px-3 py-2 text-sm">
          {PERIODOS.map((p) => <option key={p.dias} value={p.dias}>Últimos {p.texto}</option>)}
        </select>
        <select value={automacao} onChange={(e) => setAutomacao(e.target.value)} aria-label="Automação"
          className="min-w-48 rounded-lg border bg-card px-3 py-2 text-sm">
          <option value="">Todas as automações</option>
          {todas.map((a) => <option key={a.id} value={a.id}>{a.nome}</option>)}
        </select>
      </div>
      <ListaDoHistorico filtros={filtros} />
    </>
  );
}

export function ExecucaoAberta({ id }: { id: string }) {
  const { ir, voltar } = useJanela();
  return (
    <>
      <button type="button" onClick={voltar} className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        <ArrowLeft className="h-4 w-4" /> Voltar
      </button>
      <AcompanharExecucao key={id} id={id} naJanela={{ abrir: (outra) => ir({ nome: "execucao", id: outra }) }} />
    </>
  );
}
