"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Ban, Play, Trash2 } from "lucide-react";

import { ApagarAgent } from "@/components/agents/apagar-agent";
import { AdministrativeStatusBadge, ConnectivityBadge, IdentidadeBadges } from "@/components/agents/agent-status-badges";
import { BotaoDasVersoes, podeVerAsVersoes } from "@/components/agents/versoes-do-agent";
import { ErrorState } from "@/components/shared/error-state";
import { SectionCard } from "@/components/shared/section-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { disableAgent, enableAgent } from "@/lib/agent-api";
import { ErroDaApi, apiRequest } from "@/lib/api";
import { horario } from "@/lib/fila";
import { hasPermission, podeGerenciar } from "@/lib/permissions";
import { agentIdentidadeMeta, automacaoNaMaquinaMeta, corDoTom, identidadeMeta, trocaDeVersaoMeta } from "@/lib/status";
import { haQuanto } from "@/lib/tempo";
import { cn, formatDateTime } from "@/lib/utils";
import {
  CAMINHO_DAS_VERSOES,
  descreverAndamento,
  lerVersoes,
  rotuloDoAnel,
  versoesDaMaquina,
  type VersaoNaMaquina,
  type VersoesDoAgent,
} from "@/lib/versoes-do-agent";
import type { Agent, AgentInstance } from "@/types/agent";

/*
 * Detalhe do Agent (o Portal Biason de uma máquina), numa página só: o estado no topo com Desabilitar/Habilitar (e
 * Apagar, quando revogado), a versão com o anel e a troca em andamento, as automações da máquina, a identidade e as
 * últimas conexões. Quarentena e Revogar ficam em Máquinas.
 */

type Janela = "desabilitar" | "habilitar" | "apagar";

/** Conectividade em que a conexão aberta mais recente ainda vale ("conectado agora"). */
const CONECTADO = new Set(["online", "stale", "connecting"]);

export function AgentDetail({ id }: { id: string }) {
  const router = useRouter();
  const { user } = useAuth();
  // Cada botão só com a permissão dele (o backend confere de novo em cada rota).
  const podeLigar = hasPermission(user, "agent.manage");
  const podeDesligar = hasPermission(user, "agent.disable");
  const gestorDeMaquinas = podeGerenciar(user, "maquinas");
  const [janela, setJanela] = useState<Janela | null>(null);

  const agent = useApi<Agent>(`/agents/${id}`, { pollMs: 5000 });
  const instancias = useApi<AgentInstance[]>(`/agents/${id}/instances`, { pollMs: 15000 });
  const versoes = useApi<VersoesDoAgent>(podeVerAsVersoes(user) ? CAMINHO_DAS_VERSOES : null, { pollMs: 30000 });

  const a = agent.data;
  const revogado = a?.identity_status === "revogada";
  const maquinaId = a ? a.identidade?.maquina_id ?? a.machine_id ?? null : null;
  // As automações da máquina: só quem gerencia Máquinas lê (403 nos outros, e a seção some).
  const automacoes = useAutomacoesDaMaquina(gestorDeMaquinas && !revogado ? maquinaId : null);

  if (agent.error && !a) return <ErrorState message={agent.error} onRetry={agent.refetch} />;
  if (!a) return <Skeleton className="h-64 rounded-lg" />;

  const identidadeValida = !a.identity_status || a.identity_status === "aprovada";
  const conectado = CONECTADO.has(a.connectivity_status);
  const aberta = conectado ? instancias.data?.[0] : undefined;
  const conectadoDesde = aberta && !aberta.disconnected_at ? aberta.connected_at ?? aberta.process_started_at : null;
  const versaoDaMaquina = maquinaId && !revogado ? lerVersoes(versoes.data).maquinas.find((v) => v.maquina_id === maquinaId) : undefined;
  const mostraAutomacoes = !!maquinaId && gestorDeMaquinas && !revogado && !automacoes.proibido;
  const linkMaquinas = gestorDeMaquinas
    ? <Link href="/maquinas" className="font-medium text-primary hover:underline">Máquinas</Link> : "Máquinas";

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="min-w-0 space-y-2">
          <p className="eyebrow"><Link href="/workers" className="hover:underline">Agents</Link></p>
          <h1 className="titulo-condensado break-words text-4xl">{a.name}</h1>
          <p className="tabular text-base text-muted-foreground">{a.hostname}</p>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-2" data-testid="estado-do-agent">
            {identidadeValida && <ConnectivityBadge status={a.connectivity_status} />}
            {identidadeValida && a.administrative_status !== "enabled" && <AdministrativeStatusBadge status={a.administrative_status} />}
            <IdentidadeBadges agent={a} />
            <span className="text-base text-muted-foreground">
              {[a.last_seen_at ? `último sinal ${haQuanto(a.last_seen_at)}` : "ainda não conectou",
                conectadoDesde ? `conectado desde ${horario(conectadoDesde)}` : null].filter(Boolean).join(" · ")}
            </span>
          </div>
          <p className="text-sm text-muted-foreground" data-testid="nota-de-maquinas">
            {a.identity_status === "quarentena"
              ? <>Em quarentena: não conecta até ser aprovado de novo em {linkMaquinas}.</>
              : revogado
                ? <>Revogado: não conecta mais. Para usar a máquina de novo, abra a janela do Portal Biason nela, clique em Pedir
                  cadastro de novo e aprove o código novo em {linkMaquinas}.</>
                : a.administrative_status === "disabled"
                  ? <>Desabilitado: o Agent não recebe trabalho e espera até alguém clicar em Habilitar. Quarentena e Revogar
                    ficam em {linkMaquinas}.</>
                  : <>Quarentena e Revogar ficam em {linkMaquinas}.</>}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2" data-testid="acoes-do-agent">
          {identidadeValida && a.administrative_status === "disabled" && podeLigar && (
            <Button variant="outline" onClick={() => setJanela("habilitar")}><Play className="h-4 w-4" /> Habilitar</Button>
          )}
          {identidadeValida && a.administrative_status !== "disabled" && podeDesligar && (
            <Button variant="outline" className="text-destructive" onClick={() => setJanela("desabilitar")}><Ban className="h-4 w-4" /> Desabilitar</Button>
          )}
          {revogado && gestorDeMaquinas && (
            <Button variant="destructive" onClick={() => setJanela("apagar")}><Trash2 className="h-4 w-4" /> Apagar</Button>
          )}
        </div>
      </div>

      <div className="grid items-start gap-6 lg:grid-cols-2">
        <BlocoVersao agent={a} versao={versaoDaMaquina} />
        {mostraAutomacoes && <AutomacoesDaMaquina estado={automacoes} />}
        <BlocoIdentidade agent={a} />
        <UltimasConexoes instancias={instancias} conectado={conectado} />
      </div>

      {(janela === "desabilitar" || janela === "habilitar") && (
        <MudarSituacao agent={a} acao={janela} fechar={() => setJanela(null)}
          feito={() => { setJanela(null); void agent.refetch(); }} />
      )}
      {janela === "apagar" && (
        <ApagarAgent agent={a} fechar={() => setJanela(null)} apagado={() => router.push("/workers")} />
      )}
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ Versão

/** A versão do Portal Biason: o número (atual → desejada ao trocar), o passo da troca e o anel da máquina. */
function BlocoVersao({ agent, versao }: { agent: Agent; versao?: VersaoNaMaquina }) {
  const daMaquina = !!versao?.tem_agent;
  const numeros = daMaquina ? versoesDaMaquina(versao)
    : agent.current_version ? versoesDaMaquina({ atual: agent.current_version, desejada: agent.desired_version }) : null;
  const estado = daMaquina ? versao.andamento?.state : null;
  const meta = trocaDeVersaoMeta(estado);
  const passo = estado ? descreverAndamento(versao?.andamento, meta.label) : null;
  return (
    <SectionCard title="Versão" actions={<BotaoDasVersoes rotulo="Ver as versões" variante="ghost" />} data-testid="bloco-versao">
      <div className="space-y-2">
        <p className="text-base">
          <span className="text-muted-foreground">Portal Biason</span>{" "}
          <span className="tabular text-2xl font-semibold text-titulo" data-testid="numero-da-versao">{numeros ?? "—"}</span>
        </p>
        {passo && <p className={cn("text-base font-medium", corDoTom(meta.tone))} data-testid="passo-da-troca">{passo}</p>}
        {daMaquina && (
          <p className="text-base" data-testid="anel-do-agent">
            <span className="text-muted-foreground">Anel:</span> <span className="font-medium">{rotuloDoAnel(versao.anel)}</span>
            <span className="text-sm text-muted-foreground"> · muda ao editar a máquina, em Máquinas</span>
          </p>
        )}
      </div>
    </SectionCard>
  );
}

// ------------------------------------------------------------------------------------------------ Automações

type AutomacaoNaMaquina = { instancia_id: string; automation_id: number; automacao: string | null; situacao: string };
type EstadoDasAutomacoes = { dados: AutomacaoNaMaquina[] | null; erro: string | null; proibido: boolean };

/** GET /maquinas/{id}/vinculos (a cada minuto). 403 marca ``proibido`` e para de pedir. */
function useAutomacoesDaMaquina(maquinaId: string | null): EstadoDasAutomacoes {
  const { token } = useAuth();
  const [estado, setEstado] = useState<EstadoDasAutomacoes>({ dados: null, erro: null, proibido: false });

  useEffect(() => {
    setEstado({ dados: null, erro: null, proibido: false });
    if (!token || !maquinaId) return;
    let vivo = true;
    let relogio: ReturnType<typeof setInterval> | undefined;
    async function ler() {
      try {
        const v = await apiRequest<{ automacoes: AutomacaoNaMaquina[] }>(`/maquinas/${maquinaId}/vinculos`, { token });
        if (vivo) setEstado({ dados: v.automacoes ?? [], erro: null, proibido: false });
      } catch (err) {
        if (!vivo) return;
        if (err instanceof ErroDaApi && err.status === 403) {
          clearInterval(relogio);
          setEstado({ dados: null, erro: null, proibido: true });
        } else setEstado((e) => ({ ...e, erro: err instanceof Error ? err.message : "Erro na comunicação com o Portal." }));
      }
    }
    void ler();
    relogio = setInterval(() => void ler(), 60000);
    return () => {
      vivo = false;
      clearInterval(relogio);
    };
  }, [token, maquinaId]);

  return estado;
}

function AutomacoesDaMaquina({ estado }: { estado: EstadoDasAutomacoes }) {
  const lista = estado.dados;
  return (
    <SectionCard title="Automações nesta máquina">
      <div data-testid="automacoes-da-maquina">
        {estado.erro && !lista ? (
          <p role="alert" className="text-sm text-destructive">Não deu para ler as automações: {estado.erro}</p>
        ) : !lista ? (
          <Skeleton className="h-16 rounded-lg" />
        ) : lista.length === 0 ? (
          <p className="text-base text-muted-foreground">Nenhuma automação nesta máquina ainda.</p>
        ) : (
          <ul className="divide-y divide-border">
            {lista.map((x) => {
              const meta = automacaoNaMaquinaMeta(x.situacao);
              return (
                <li key={x.instancia_id} className="flex flex-wrap items-center justify-between gap-3 py-3 first:pt-0 last:pb-0"
                  data-testid="automacao-na-maquina">
                  <Link href={`/automations/${x.automation_id}`} className="min-w-0 truncate text-base font-semibold text-titulo hover:text-primary">
                    {x.automacao ?? `Automação ${x.automation_id}`}
                  </Link>
                  <Badge tone={meta.tone}><meta.icon className="h-3.5 w-3.5" /> {meta.label}</Badge>
                </li>
              );
            })}
          </ul>
        )}
      </div>
    </SectionCard>
  );
}

// ------------------------------------------------------------------------------------------------ Identidade

const MOTIVOS_DA_IDENTIDADE: Record<string, string> = {
  maquina_apagada: "A máquina foi apagada.",
  registro_antigo: "Cadastro antigo, de antes da aprovação no Portal.",
};

/** A identidade do cadastro: situação com as datas e o motivo, a chave (TPM ou fraca) e a máquina. */
function BlocoIdentidade({ agent }: { agent: Agent }) {
  const situacao = agentIdentidadeMeta(agent.identity_status);
  const forca = identidadeMeta(agent.identity_strength);
  const d = agent.identidade;
  const datas = [
    d?.aprovado_em && `aprovado em ${formatDateTime(d.aprovado_em)}`,
    agent.identity_status === "quarentena" && d?.em_quarentena_desde && `em quarentena desde ${formatDateTime(d.em_quarentena_desde)}`,
    d?.revogado_em && `revogado em ${formatDateTime(d.revogado_em)}`,
  ].filter(Boolean).join(" · ");
  return (
    <SectionCard title="Identidade">
      <dl className="space-y-4 text-base" data-testid="bloco-identidade">
        <Item rotulo="Situação">
          <Badge tone={situacao.tone}><situacao.icon className="h-3.5 w-3.5" /> {agent.identity_status ? situacao.label : "Sem cadastro"}</Badge>
          {datas && <span className="tabular ml-2 text-sm text-muted-foreground">{datas}</span>}
          {d?.motivo && agent.identity_status !== "aprovada" && (
            <p className="mt-1 text-sm">Motivo: {MOTIVOS_DA_IDENTIDADE[d.motivo] ?? d.motivo}</p>
          )}
        </Item>
        <Item rotulo="Chave">
          {agent.identity_strength ? (
            <>
              <Badge tone={forca.tone}><forca.icon className="h-3.5 w-3.5" /> {forca.label}</Badge>
              <p className="mt-1 text-sm text-muted-foreground">{forca.description}</p>
            </>
          ) : <span className="text-muted-foreground">Não informada (Agent do registro antigo).</span>}
        </Item>
        <Item rotulo="Máquina">{d?.maquina_nome ?? agent.machine_id ?? <span className="text-muted-foreground">Sem máquina</span>}</Item>
      </dl>
    </SectionCard>
  );
}

function Item({ rotulo, children }: { rotulo: string; children: React.ReactNode }) {
  return (
    <div>
      <dt className="text-xs uppercase tracking-wide text-muted-foreground">{rotulo}</dt>
      <dd className="mt-1">{children}</dd>
    </div>
  );
}

// ------------------------------------------------------------------------------------------------ Conexões

/** Quantas conexões ficam à vista; as outras atrás de "Ver todas". */
const CONEXOES_A_VISTA = 5;

/** Por que a conexão acabou; ``null`` quando o fim já diz tudo (a conexão fechou). Código desconhecido vem como veio. */
const FIM_DA_CONEXAO: Record<string, string | null> = {
  websocket_closed: null,
  replaced_by_new_instance: "trocada por uma conexão nova",
  session_expired: "a sessão venceu",
  disabled: "Agent desabilitado",
  quarantined: "Agent em quarentena",
  revoked: "Agent revogado",
};

function fimDaConexao(motivo: string | null): string | null {
  if (!motivo) return null;
  return motivo in FIM_DA_CONEXAO ? FIM_DA_CONEXAO[motivo] : motivo;
}

function UltimasConexoes({ instancias, conectado }: {
  instancias: { data: AgentInstance[] | null; error: string | null }; conectado: boolean;
}) {
  const [todas, setTodas] = useState(false);
  const lista = instancias.data ?? [];
  const mostradas = todas ? lista : lista.slice(0, CONEXOES_A_VISTA);
  return (
    <SectionCard title="Últimas conexões">
      <div className="space-y-3" data-testid="ultimas-conexoes">
        {instancias.error && !instancias.data ? (
          <p role="alert" className="text-sm text-destructive">Não deu para ler as conexões: {instancias.error}</p>
        ) : !instancias.data ? (
          <Skeleton className="h-16 rounded-lg" />
        ) : lista.length === 0 ? (
          <p className="text-base text-muted-foreground">Nenhuma conexão ainda.</p>
        ) : (
          <>
            <ul className="divide-y divide-border">
              {mostradas.map((i, n) => {
                const motivo = fimDaConexao(i.shutdown_reason);
                return (
                  <li key={i.id} className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 py-3 first:pt-0 last:pb-0" data-testid="conexao">
                    <span className="tabular text-base">
                      {horario(i.connected_at ?? i.process_started_at)} →{" "}
                      {i.disconnected_at ? horario(i.disconnected_at)
                        : n === 0 && conectado ? <span className="font-medium text-success">conectado agora</span>
                          : <span className="text-muted-foreground">fim não registrado</span>}
                    </span>
                    <span className="text-sm text-muted-foreground">
                      {[i.agent_version && `Portal Biason ${i.agent_version}`, motivo].filter(Boolean).join(" · ")}
                    </span>
                  </li>
                );
              })}
            </ul>
            {lista.length > CONEXOES_A_VISTA && (
              <button type="button" onClick={() => setTodas((x) => !x)} aria-expanded={todas}
                className="text-sm font-medium text-primary hover:underline">
                {todas ? "Ver só as últimas" : `Ver todas (${lista.length})`}
              </button>
            )}
          </>
        )}
      </div>
    </SectionCard>
  );
}

// ------------------------------------------------------------------------------------------------ Desabilitar / Habilitar

/** A janela diz o que acontece antes de chamar o Portal; o erro aparece nela, sem fechar. */
function MudarSituacao({ agent, acao, fechar, feito }: {
  agent: Agent; acao: "desabilitar" | "habilitar"; fechar: () => void; feito: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const desabilitar = acao === "desabilitar";

  async function confirmar() {
    if (!token) {
      setErro("Sessão expirada. Entre de novo.");
      return;
    }
    setEnviando(true);
    setErro(null);
    try {
      if (desabilitar) await disableAgent(token, agent.id, motivo.trim() || undefined);
      else await enableAgent(token, agent.id);
      toast({ title: desabilitar ? `Agent ${agent.name} desabilitado` : `Agent ${agent.name} habilitado`, kind: "success" });
      feito();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Erro na comunicação com o Portal.");
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={desabilitar ? `Desabilitar o Agent ${agent.name}?` : `Habilitar o Agent ${agent.name}?`}
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button variant={desabilitar ? "destructive" : "primary"} onClick={() => void confirmar()} disabled={enviando}>
          {enviando ? "Enviando…" : desabilitar ? "Desabilitar" : "Habilitar"}
        </Button>
      </>}>
      <div className="space-y-4" data-testid="mudar-situacao">
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          {desabilitar ? (
            <>
              <li>A conexão dele cai na hora e ele para de receber trabalho.</li>
              <li>Para voltar, use Habilitar.</li>
            </>
          ) : <li>Ele volta a conectar e a receber trabalho nesta máquina.</li>}
        </ul>
        {desabilitar && (
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">Motivo <span className="font-normal text-muted-foreground">(opcional, fica na auditoria)</span></span>
            <Textarea rows={2} value={motivo} onChange={(e) => setMotivo(e.target.value)} aria-label="Motivo" maxLength={300} />
          </label>
        )}
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </Modal>
  );
}
