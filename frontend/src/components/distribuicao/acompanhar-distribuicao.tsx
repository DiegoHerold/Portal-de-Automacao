"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { AlertTriangle, ChevronDown, History, ListChecks, RotateCcw, ShieldCheck, XCircle } from "lucide-react";

import { ImplantacaoDaMaquina, OQueFazer } from "@/components/distribuicao/implantacao-da-maquina";
import { MotivosDaMaquina } from "@/components/distribuicao/motivos";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { MetaBadge } from "@/components/ui/status-badge";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import {
  andamentoDa,
  caminhoDaDistribuicao,
  comMaiuscula,
  camposQueFaltam,
  segredosQueFaltam,
  cancelarAFila,
  contarEstados,
  DETALHE_DO_ESTADO,
  ESTADOS_ANDANDO,
  ESTADOS_PARA_TENTAR_DE_NOVO,
  GRUPOS_DO_ANDAMENTO,
  ordenarParaAcompanhar,
  porQue,
  telaDeDistribuir,
  tentarDeNovo,
  type Distribuicao,
  type MaquinaNaDistribuicao,
} from "@/lib/distribuicao";
import { caminhoDaConfiguracao, type ConfiguracaoDaAutomacao } from "@/lib/configuracao";
import { horario } from "@/lib/fila";
import { duracaoEmMs, nomeDaEtapa, nomeNoHistorico, O_QUE_A_ETAPA_FAZ, telaDaConfiguracao, telaDosRequisitos } from "@/lib/implantacao";
import { podeGerenciar } from "@/lib/permissions";
import { corDoTom, estadoNaDistribuicaoMeta, situacaoDaDistribuicaoMeta, situacaoDaEtapaMeta } from "@/lib/status";
import { haQuanto } from "@/lib/tempo";
import { cn } from "@/lib/utils";

/*
 * Acompanhar uma distribuição (Fase 3, 09/12/2026): uma linha por máquina, com o estado, a barra de progresso enquanto
 * baixa, por que está esperando, o erro ou o que falta, e o histórico. Relê a cada 5 s enquanto está em andamento.
 * Fase 4 (10/12/2026): a visão consolidada no topo (concluídas, em andamento, aguardando intervenção, falharam, na fila,
 * só com a contagem do Portal), a etapa de cada máquina, "Testando" e "Aguardando configuração" (com o link para a aba
 * Configuração) e, ao abrir a máquina, a linha do tempo da implantação com os testes de prontidão.
 */

const RELER_MS = 5000;

export function AcompanharDistribuicao({ automationId, distribuicaoId, embutido = false, extraDaMaquina }: {
  automationId: string; distribuicaoId: string; /** No assistente de publicação: sem o título da página. */ embutido?: boolean;
  /** O que mais mostrar na linha de cada máquina (no assistente: os dados daquela máquina). */
  extraDaMaquina?: (machineId: string) => React.ReactNode;
}) {
  const { user } = useAuth();
  const gestor = podeGerenciar(user, "maquinas");
  const [andando, setAndando] = useState(true);
  const dist = useApi<Distribuicao>(gestor ? caminhoDaDistribuicao(distribuicaoId) : null, { pollMs: andando ? RELER_MS : undefined });
  const d = dist.data;
  const emAndamento = d?.situacao === "em_andamento";
  // Relê a cada 5 s só enquanto está em andamento (concluída, com problemas ou cancelada não muda sozinha).
  useEffect(() => { if (d) setAndando(d.situacao === "em_andamento"); }, [d]);

  if (!user) return <Skeleton className="h-96 rounded-xl" />;
  if (!gestor) {
    return (
      <EmptyState icon={ShieldCheck} title="Só quem gerencia máquinas acompanha a distribuição"
        description="Peça a um administrador o papel com Máquinas em Gerenciar." />
    );
  }
  if (dist.error && !d) return <ErrorState message={dist.error} onRetry={() => void dist.refetch()} />;
  if (!d) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-16 w-96 rounded-lg" />
        <Skeleton className="h-36 rounded-xl" />
        <Skeleton className="h-80 rounded-xl" />
      </div>
    );
  }
  return <VistaDaDistribuicao d={d} automationId={automationId} emAndamento={emAndamento} trocar={(nova) => dist.mutate(nova)} embutido={embutido}
    extraDaMaquina={extraDaMaquina} />;
}

function VistaDaDistribuicao({ d, automationId, emAndamento, trocar, embutido = false, extraDaMaquina }: {
  d: Distribuicao; automationId: string; emAndamento: boolean; trocar: (d: Distribuicao) => void; embutido?: boolean;
  extraDaMaquina?: (machineId: string) => React.ReactNode;
}) {
  const [cancelando, setCancelando] = useState(false);
  const contagem = contarEstados(d);
  const a = andamentoDa(contagem);
  const situacao = situacaoDaDistribuicaoMeta(d.situacao);
  const idDaAutomacao = d.versao?.automation_id ?? automationId;
  const maquinas = ordenarParaAcompanhar(d.maquinas ?? []);
  const enviadas = a.andando;
  // Os nomes dos campos que faltam (a máquina manda só a chave): lidos uma vez, só quando alguma espera configuração.
  const esperaConfiguracao = maquinas.some((m) => m.estado === "aguardando_configuracao");
  const config = useApi<ConfiguracaoDaAutomacao>(esperaConfiguracao ? caminhoDaConfiguracao(idDaAutomacao) : null);
  const campos = config.data?.campos ?? [];
  const rotuloDoCampo = (chave: string) => campos.find((c) => c.chave === chave)?.rotulo ?? chave;

  return (
    <div className="space-y-8" data-testid="distribuicao" data-situacao={d.situacao}>
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="space-y-1.5">
          {!embutido && <p className="eyebrow"><Link href={`/automations/${idDaAutomacao}#tecnico`} className="hover:underline">{d.versao?.automacao ?? "Automação"}</Link></p>}
          {embutido
            ? <h3 className="titulo-condensado text-xl">Implantação nas máquinas</h3>
            : <h1 className="titulo-condensado text-4xl">Distribuição de v{d.versao?.versao}</h1>}
          <p className="text-base text-muted-foreground">
            {d.criada_por ? `${d.criada_por} criou ` : "Criada "}às {horario(d.criada_em)} ({haQuanto(d.criada_em)})
            {d.versao?.id && <> · <Link href={telaDeDistribuir(idDaAutomacao, d.versao.id)} className="text-primary hover:underline">distribuir de novo</Link></>}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <MetaBadge meta={situacao} girando={emAndamento} data-testid="situacao" className="px-3 py-1 text-sm" />
          {emAndamento && a.naFila > 0 && (
            <Button variant="outline" onClick={() => setCancelando(true)} data-testid="cancelar-fila">
              <XCircle className="h-4 w-4" /> Cancelar a fila
            </Button>
          )}
        </div>
      </div>

      <Andamento d={d} contagem={contagem} emAndamento={emAndamento} maquinas={maquinas} />

      <section className="space-y-3">
        <h2 className="titulo-condensado text-2xl">Máquinas</h2>
        {maquinas.length === 0 ? (
          <p className="rounded-xl border border-dashed border-border px-6 py-10 text-center text-muted-foreground">Nenhuma máquina nesta distribuição.</p>
        ) : (
          <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm" data-testid="maquinas-da-distribuicao">
            {maquinas.map((m) => (
              <LinhaDaMaquina key={String(m.id)} m={m} distribuicaoId={d.id} limite={d.limite_simultaneas} trocar={trocar}
                automationId={idDaAutomacao} emAndamento={emAndamento} rotuloDoCampo={rotuloDoCampo} extra={extraDaMaquina?.(m.maquina_id)} />
            ))}
          </ul>
        )}
      </section>

      {cancelando && (
        <CancelarAFila d={d} naFila={a.naFila} enviadas={enviadas} fechar={() => setCancelando(false)}
          feito={(nova) => { trocar(nova); setCancelando(false); }} />
      )}
    </div>
  );
}

/**
 * O número grande (prontas de quantas), a barra por grupo e a visão consolidada: concluídas, em andamento, aguardando
 * intervenção, falharam e na fila, com os estados de cada grupo embaixo. Tudo da contagem do Portal.
 */
function Andamento({ d, contagem, emAndamento, maquinas }: {
  d: Distribuicao; contagem: Record<string, number>; emAndamento: boolean; maquinas: MaquinaNaDistribuicao[];
}) {
  const a = andamentoDa(contagem);
  const pct = (n: number) => (a.total ? (n / a.total) * 100 : 0);
  const partes = [
    ...GRUPOS_DO_ANDAMENTO.map((g) => ({ n: a[g.chave], cor: g.cor, rotulo: g.rotulo })),
    { n: a.canceladas, cor: "bg-muted-foreground/20", rotulo: "Canceladas" },
  ];
  // Offline: só as que ainda têm o que fazer (a pronta e a cancelada não esperam nada da máquina).
  const offline = maquinas.filter((m) => !m.online && m.estado !== "pronta" && m.estado !== "cancelada").length;
  return (
    <section className="space-y-5 rounded-xl border border-border bg-card p-5 shadow-sm" data-testid="andamento">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <p className="titulo-condensado text-4xl text-titulo" data-testid="prontas-de">
          <span className="tabular-nums">{a.prontas}</span> de <span className="tabular-nums">{a.total}</span>
          <span className="ml-2 font-sans text-base font-normal text-muted-foreground">{a.total === 1 ? "máquina pronta" : "máquinas prontas"}</span>
        </p>
        <p className="text-sm text-muted-foreground">
          {offline > 0 && <><span data-testid="offline">{offline === 1 ? "1 máquina offline" : `${offline} máquinas offline`}</span> · </>}
          <span data-testid="relendo">{emAndamento ? "Relendo a cada 5 s" : `Terminou${a.problemas ? ` com ${a.problemas} problema(s)` : ""}`}</span>
        </p>
      </div>
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-muted" role="img"
        aria-label={`${a.prontas} concluídas, ${a.andando} em andamento, ${a.intervencao} aguardando intervenção, ${a.falhas} falharam, ${a.naFila} na fila`}
        data-testid="barra-geral">
        {partes.filter((p) => p.n > 0).map((p) => <span key={p.rotulo} className={cn("h-full", p.cor)} style={{ width: `${pct(p.n)}%` }} />)}
      </div>
      <dl className="grid grid-cols-2 gap-x-6 gap-y-4 sm:grid-cols-3 lg:grid-cols-5" data-testid="consolidado">
        {GRUPOS_DO_ANDAMENTO.map((g) => {
          const n = a[g.chave];
          const detalhe = g.estados.length > 1 && n > 0
            ? g.estados.filter((e) => (contagem[e] ?? 0) > 0).map((e) => `${contagem[e]} ${estadoNaDistribuicaoMeta(e).label.toLowerCase()}`)
            : [];
          return (
            <div key={g.chave} className="min-w-0" data-grupo={g.chave}>
              <dt className="flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-muted-foreground">
                <span className={cn("h-2.5 w-2.5 shrink-0 rounded-full", g.cor)} aria-hidden /> {g.rotulo}
              </dt>
              <dd className={cn("titulo-condensado text-3xl tabular-nums", n > 0 ? "text-titulo" : "text-muted-foreground")} data-testid="numero">{n}</dd>
              {detalhe.length > 0 && <dd className="text-sm text-muted-foreground" data-testid="detalhe-do-grupo">{detalhe.join(" · ")}</dd>}
            </div>
          );
        })}
      </dl>
      {a.canceladas > 0 && (
        <p className="text-sm text-muted-foreground" data-testid="canceladas">
          {a.canceladas === 1 ? "1 máquina saiu da fila (cancelada)." : `${a.canceladas} máquinas saíram da fila (canceladas).`}
        </p>
      )}
      {emAndamento && a.naFila > 0 && (
        <p className="text-sm text-muted-foreground" data-testid="limite">
          Até <b className="tabular-nums text-foreground">{d.limite_simultaneas}</b> máquinas baixam ou preparam ao mesmo tempo, no Portal todo.
          As da fila entram quando abre vaga ou quando a máquina volta.
        </p>
      )}
    </section>
  );
}

/** A etapa da implantação na linha: onde está andando, ou onde parou. Pronta e cancelada não mostram. */
function etapaNaLinha(m: MaquinaNaDistribuicao): string | null {
  if (!m.etapa || m.estado === "pronta" || m.estado === "cancelada" || m.estado === "na_fila") return null;
  const parou = m.estado === "falhou" || m.estado === "nao_atende" || m.estado === "bloqueada" || m.estado === "aguardando_configuracao";
  return `${parou ? "Parou em" : "Etapa"}: ${nomeDaEtapa(m.etapa)}`;
}

function LinhaDaMaquina({ m, distribuicaoId, limite, trocar, automationId, emAndamento, rotuloDoCampo, extra }: {
  m: MaquinaNaDistribuicao; distribuicaoId: string | number; limite: number; trocar: (d: Distribuicao) => void;
  automationId: string | number; emAndamento: boolean; rotuloDoCampo: (chave: string) => string; extra?: React.ReactNode;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [historico, setHistorico] = useState(false);
  const [implantacao, setImplantacao] = useState(false);
  const [tentando, setTentando] = useState(false);
  const meta = estadoNaDistribuicaoMeta(m.estado);
  const andando = ESTADOS_ANDANDO.has(m.estado) && m.estado !== "enviada";
  const motivo = porQue(m, limite);
  const progresso = m.estado === "baixando" && m.progresso != null ? Math.max(0, Math.min(100, m.progresso)) : null;
  const etapa = etapaNaLinha(m);
  const faltando = m.estado === "aguardando_configuracao" ? camposQueFaltam(m.motivos) : [];
  const segredosFaltando = m.estado === "aguardando_configuracao" ? segredosQueFaltam(m.motivos) : [];

  async function tentar() {
    setTentando(true);
    try {
      trocar(await tentarDeNovo(token, distribuicaoId, m.maquina_id));
      toast({ title: `${m.nome} voltou para a fila`, kind: "success" });
    } catch (e) {
      toast({ title: `Não deu para tentar de novo em ${m.nome}`, description: e instanceof Error ? e.message : undefined, kind: "error" });
    } finally {
      setTentando(false);
    }
  }

  return (
    <li className="space-y-2 px-5 py-4" data-maquina={m.nome} data-estado={m.estado}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="flex min-w-[10rem] items-center gap-2">
          <span className={cn("h-2 w-2 rounded-full", m.online ? "bg-success" : "bg-muted-foreground")} title={m.online ? "Online" : "Offline"} aria-hidden />
          <span className="text-lg font-semibold text-titulo">{m.nome}</span>
          {!m.online && <span className="text-sm text-muted-foreground">offline</span>}
        </p>
        <MetaBadge meta={meta} girando={andando && m.estado !== "baixando"} data-testid="estado" />
        {etapa && <span className="text-sm text-muted-foreground" data-testid="etapa">{etapa}</span>}
        {progresso != null && (
          <div className="flex min-w-[12rem] flex-1 items-center gap-3" data-testid="progresso">
            <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={100}
              aria-valuenow={progresso} aria-label={`Baixando ${m.nome}`}>
              <div className="h-full rounded-full bg-info transition-all" style={{ width: `${progresso}%` }} />
            </div>
            <span className="titulo-condensado text-xl tabular-nums text-titulo">{progresso}%</span>
          </div>
        )}
        <span className="ml-auto text-sm text-muted-foreground" data-testid="tempos">{tempos(m)}</span>
        {ESTADOS_PARA_TENTAR_DE_NOVO.has(m.estado) && (
          <Button size="sm" variant="outline" onClick={() => void tentar()} disabled={tentando} aria-label={`Tentar de novo em ${m.nome}`}>
            <RotateCcw className="h-4 w-4" /> Tentar de novo
          </Button>
        )}
      </div>
      {motivo && <p className={cn("text-sm", m.estado === "falhou" ? "text-destructive" : "text-muted-foreground")}
        data-testid="por-que">{motivo}</p>}
      {extra}
      {m.estado === "falhou" && m.erro_explicado?.o_que_fazer && <OQueFazer erro={m.erro_explicado} />}
      {(m.estado === "nao_atende" || m.estado === "bloqueada") && (
        <MotivosDaMaquina motivos={m.motivos ?? []} tom={m.estado === "bloqueada" ? "destructive" : "warning"} />
      )}
      {faltando.length > 0 && (
        <p className="flex flex-wrap items-start gap-x-2 gap-y-1 text-sm" data-testid="configuracao-faltando">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
          <span><span className="font-medium text-foreground">Falta configurar:</span> {faltando.map(rotuloDoCampo).join(", ")}.</span>
          <Link href={telaDaConfiguracao(automationId)} className="font-medium text-primary hover:underline">Abrir a configuração</Link>
        </p>
      )}
      {segredosFaltando.length > 0 && (
        <p className="flex flex-wrap items-start gap-x-2 gap-y-1 text-sm" data-testid="requisitos-faltando">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
          <span><span className="font-medium text-foreground">Falta preencher no Portal:</span> {segredosFaltando.join(", ")}.</span>
          <Link href={telaDosRequisitos(automationId)} className="font-medium text-primary hover:underline">Abrir os requisitos</Link>
        </p>
      )}
      <div className="flex flex-wrap gap-x-5 gap-y-1">
        <button type="button" onClick={() => setImplantacao((v) => !v)} aria-expanded={implantacao} aria-label={`Implantação em ${m.nome}`}
          className="flex items-center gap-1 text-sm font-medium text-primary hover:underline">
          <ListChecks className="h-4 w-4" aria-hidden /> Implantação
          <ChevronDown className={cn("h-4 w-4 transition-transform", implantacao && "rotate-180")} aria-hidden />
        </button>
        {(m.historico ?? []).length > 0 && (
          <button type="button" onClick={() => setHistorico((v) => !v)} aria-expanded={historico}
            className="flex items-center gap-1 text-sm font-medium text-primary hover:underline">
            <History className="h-4 w-4" aria-hidden /> Histórico ({m.historico.length})
            <ChevronDown className={cn("h-4 w-4 transition-transform", historico && "rotate-180")} aria-hidden />
          </button>
        )}
      </div>
      {implantacao && (
        <ImplantacaoDaMaquina distribuicaoId={distribuicaoId} maquina={m} automationId={automationId}
          relerMs={emAndamento ? RELER_MS : undefined} rotuloDoCampo={rotuloDoCampo} />
      )}
      {historico && (
        <HistoricoDaMaquina m={m} />
      )}
    </li>
  );
}

/** O que a máquina fez, um passo por linha: a hora, o passo, quanto levou, o detalhe e, nos testes, os que não aprovaram. */
function HistoricoDaMaquina({ m }: { m: MaquinaNaDistribuicao }) {
  return (
    <ol className="mt-2 space-y-3 border-l-2 border-border pl-4" data-testid="historico">
      {m.historico.map((h, i) => {
        // Só o último passo pode estar andando: a máquina faz um de cada vez.
        const andando = h.situacao === "em_andamento" && i === m.historico.length - 1 && ESTADOS_ANDANDO.has(m.estado);
        const situacao = h.situacao === "em_andamento" && !andando ? "concluida" : h.situacao;
        const meta = h.etapa ? situacaoDaEtapaMeta(situacao) : estadoNaDistribuicaoMeta(h.estado);
        const duracao = andando ? haQuanto(h.em) : duracaoEmMs(h.duracao_ms);
        const detalhe = h.detalhe ?? (h.etapa ? (andando ? O_QUE_A_ETAPA_FAZ[h.etapa] : null) : DETALHE_DO_ESTADO[h.estado]);
        return (
          <li key={`${h.em}-${i}`} className="relative text-sm" data-etapa={h.etapa ?? undefined} data-situacao={situacao ?? undefined}>
            <span className={cn("absolute -left-[1.4rem] top-1.5 h-2.5 w-2.5 rounded-full", meta.dot, andando && "animate-pulse")} aria-hidden />
            <div className="flex gap-2">
              <span className="tabular shrink-0 text-muted-foreground">{horario(h.em)}</span>
              <div className="min-w-0 flex-1">
                <p className="flex flex-wrap items-baseline gap-x-2">
                  <span className={cn("font-medium", corDoTom(meta.tone))}>{h.etapa ? nomeNoHistorico(h.etapa, situacao) : meta.label}</span>
                  {duracao && <span className="tabular-nums text-muted-foreground" data-testid="duracao">{duracao}</span>}
                </p>
                {detalhe && <p className="break-words text-muted-foreground" data-testid="detalhe-do-passo">{comMaiuscula(detalhe)}</p>}
                {(h.itens ?? []).length > 0 && (
                  <ul className="mt-1 list-disc space-y-0.5 pl-5" data-testid="testes-do-passo">
                    {(h.itens ?? []).map((t) => <li key={t} className="break-words">{t}</li>)}
                  </ul>
                )}
              </div>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

function tempos(m: MaquinaNaDistribuicao): string {
  if (m.terminado_em) return `${m.iniciado_em ? `começou ${horario(m.iniciado_em)} · ` : ""}terminou ${horario(m.terminado_em)}`;
  if (m.iniciado_em) return `começou ${horario(m.iniciado_em)}${m.atualizado_em ? ` · atualizado ${haQuanto(m.atualizado_em)}` : ""}`;
  return m.atualizado_em ? `atualizado ${haQuanto(m.atualizado_em)}` : "";
}

/** A confirmação de cancelar: diz quem sai da fila e quem continua, antes de chamar a API. */
function CancelarAFila({ d, naFila, enviadas, fechar, feito }: {
  d: Distribuicao; naFila: number; enviadas: number; fechar: () => void; feito: (d: Distribuicao) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function confirmar() {
    setEnviando(true);
    setErro(null);
    try {
      feito(await cancelarAFila(token, d.id));
      toast({ title: "Fila cancelada", description: enviadas ? `As ${enviadas} já enviadas continuam.` : undefined, kind: "success" });
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível cancelar a fila.");
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title="Cancelar a fila desta distribuição?"
      footer={<>
        <Button variant="ghost" onClick={fechar}>Voltar</Button>
        <Button variant="destructive" onClick={() => void confirmar()} disabled={enviando} data-testid="confirmar-cancelar">
          {enviando ? "Cancelando…" : "Cancelar a fila"}
        </Button>
      </>}>
      <div className="space-y-3" data-testid="cancelar-a-fila">
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          <li>As <b className="tabular-nums">{naFila}</b> máquina(s) que ainda estão na fila saem dela e ficam como <b>Cancelada</b>.</li>
          <li>{enviadas > 0
            ? <>As <b className="tabular-nums">{enviadas}</b> já enviadas continuam: baixam, conferem e preparam até o fim.</>
            : "Nenhuma máquina foi enviada ainda: nada continua."}</li>
          <li>As prontas continuam prontas. Para mandar a versão às canceladas depois, comece outra distribuição.</li>
        </ul>
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </Modal>
  );
}
