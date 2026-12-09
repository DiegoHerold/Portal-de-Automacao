"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { AlertTriangle, Copy, Pencil, Plus, PlugZap, Settings2, Trash2 } from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { useAvisos } from "@/hooks/use-avisos";
import { apiRequest } from "@/lib/api";
import { copiarTexto } from "@/lib/copiar";
import { horario } from "@/lib/fila";
import {
  alterarMaquina,
  cadastrarMaquina,
  CAMINHO_DAS_MAQUINAS,
  camposDe,
  AMBIENTES,
  descreverHorario,
  GRUPO_MAXIMO,
  grupoEAmbiente,
  mudarIdentidadeDoAgent,
  problemaNosCampos,
  rotuloDoTipo,
  type AcaoNaIdentidade,
  type Ambiente,
  type CamposDaMaquina,
  type ListaDeMaquinas,
  type Maquina,
} from "@/lib/maquinas-api";
import type { BlocoNaLinha, LinhaDoTempo } from "@/lib/painel";
import { podeGerenciar, podeVer } from "@/lib/permissions";
import { agentAdministrativeStatusMeta, agentIdentidadeMeta, identidadeMeta, trocaDeVersaoMeta, workerStatusMeta } from "@/lib/status";
import { haQuanto } from "@/lib/tempo";
import { cn } from "@/lib/utils";
import {
  ANEL_PADRAO,
  CAMINHO_DAS_VERSOES,
  descreverAndamento,
  lerVersoes,
  mudarAnelDaMaquina,
  rotuloDoAnel,
  versoesDaMaquina,
  type Anel,
  type VersaoNaMaquina,
  type VersoesDoAgent,
} from "@/lib/versoes-do-agent";
import { CamposDaMaquinaForm } from "@/components/maquinas/campos-da-maquina";
import { DetalheDaMaquina } from "@/components/maquinas/inventario-da-maquina";
import { PedidosDeCadastro } from "@/components/maquinas/pedidos-de-cadastro";
import { BaixarPortalBiason } from "@/components/agents/instalador-do-agent";
import { ErrorState } from "@/components/shared/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toast";
import type { Automation } from "@/types/automation";

type Instancia = {
  id: string;
  status: "pendente" | "aprovada" | "quarentena" | "revogada";
  automation_id: number;
  automacao: string | null;
  nome_informado: string | null;
  versao: string | null;
  maquina_id: string | null;
  maquina_nome: string | null;
  inscrita_em: string | null;
  ultimo_sinal: string | null;
};

const JANELAS = [
  { rotulo: "3 h", antes: 2, depois: 1 },
  { rotulo: "12 h", antes: 6, depois: 6 },
  { rotulo: "24 h", antes: 12, depois: 12 },
];

const CORES: Record<BlocoNaLinha["tipo"], string> = {
  feito: "bg-primary/70 hover:bg-primary",
  rodando: "bg-success hover:bg-success/90",
  previsto: "bg-nevoa/70 text-titulo hover:bg-nevoa",
};

export function MaquinasView() {
  const { user } = useAuth();
  const gestor = podeGerenciar(user, "maquinas");
  // Inventário (Fase 3): quem vê Máquinas abre o detalhe pelo nome, na linha do tempo ou na tabela do Gerenciar.
  const verDetalhe = podeVer(user, "maquinas");
  const [detalhe, setDetalhe] = useState<{ id: string; nome: string } | null>(null);
  const [janela, setJanela] = useState(JANELAS[1]);
  const [opcoes, setOpcoes] = useState(false);
  const caminho = `/painel/linha-do-tempo?horas_antes=${janela.antes}&horas_depois=${janela.depois}`;
  const linha = useApi<LinhaDoTempo>(caminho, { pollMs: 60000 });
  const aoVivo = useAvisos("/painel/avisos", () => void linha.refetch(), 1500);
  // Cadastro das máquinas (com o Agent de cada uma): só quem gerencia lê.
  const maquinas = useApi<ListaDeMaquinas>(gestor ? CAMINHO_DAS_MAQUINAS : null, { pollMs: 60000 });
  const lista = maquinas.data?.maquinas ?? [];
  // Versão do Portal Biason em cada máquina (Fase 4). Se a leitura falhar, a tabela só não mostra a versão.
  const versoes = useApi<VersoesDoAgent>(gestor ? CAMINHO_DAS_VERSOES : null, { pollMs: 60000 });
  const versaoPorMaquina = useMemo(
    () => new Map(lerVersoes(versoes.data).maquinas.map((v) => [v.maquina_id, v])), [versoes.data]);
  const mudou = () => {
    void linha.refetch();
    void maquinas.refetch();
    void versoes.refetch();
  };

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="eyebrow">Monitorar</p>
          <h1 className="titulo-condensado text-4xl">Máquinas</h1>
        </div>
        <div className="flex flex-wrap items-center gap-3">
          <div className="flex rounded-lg border border-border bg-card p-1" aria-label="Janela da linha do tempo">
            {JANELAS.map((j) => (
              <button key={j.rotulo} onClick={() => setJanela(j)} aria-pressed={janela === j}
                className={cn("rounded-md px-3 py-1.5 text-sm font-medium",
                  janela === j ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}>
                {j.rotulo}
              </button>
            ))}
          </div>
          {gestor && <BaixarPortalBiason />}
          {gestor && (
            <Button variant="outline" onClick={() => setOpcoes((v) => !v)} aria-expanded={opcoes}>
              <Settings2 className="h-4 w-4" /> Gerenciar
            </Button>
          )}
        </div>
      </div>

      {gestor && <PedidosDeCadastro maquinas={lista} mudou={mudou} />}

      {opcoes && gestor && <Gerenciar maquinas={lista} versoes={versaoPorMaquina} erro={maquinas.error} mudou={mudou} abrir={setDetalhe} />}

      {linha.error && !linha.data ? (
        <ErrorState message={linha.error} onRetry={() => void linha.refetch()} />
      ) : !linha.data ? (
        <div className="skeleton h-80 w-full rounded-xl" />
      ) : (
        <Gantt dados={linha.data} aoVivo={aoVivo} abrir={verDetalhe ? setDetalhe : undefined} />
      )}

      {gestor && <Instancias maquinas={lista} />}

      {detalhe && (
        <DetalheDaMaquina maquina={lista.find((m) => m.id === detalhe.id) ?? detalhe} fechar={() => setDetalhe(null)} />
      )}
    </div>
  );
}

/** Largura de uma hora na linha do tempo: janela longa rola na horizontal em vez de espremer. */
const HORA_REM = 5;

function rotuloDoDia(iso: string, agora: Date): string {
  const d = new Date(iso);
  const dia = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const dias = Math.round((dia(d) - dia(agora)) / 86_400_000);
  if (dias === 0) return "hoje";
  if (dias === 1) return "amanhã";
  if (dias === -1) return "ontem";
  return d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
}

function Gantt({ dados, aoVivo, abrir }: { dados: LinhaDoTempo; aoVivo: boolean; abrir?: (m: { id: string; nome: string }) => void }) {
  const rolagem = useRef<HTMLDivElement>(null);
  const horas = Math.max((Date.parse(dados.fim) - Date.parse(dados.inicio)) / 3_600_000, 1);

  // Ao abrir (ou trocar a janela), deixa o "agora" a um terço da área visível.
  useEffect(() => {
    const caixa = rolagem.current;
    const linhaAgora = caixa?.querySelector<HTMLElement>("[data-agora]");
    if (!caixa || !linhaAgora) return;
    const desvio = linhaAgora.getBoundingClientRect().left - caixa.getBoundingClientRect().left;
    caixa.scrollLeft += desvio - caixa.clientWidth / 3;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [horas, dados.maquinas.length]);

  if (dados.maquinas.length === 0) {
    return <p className="rounded-xl border border-dashed border-border px-6 py-12 text-center text-muted-foreground">Nenhuma máquina cadastrada.</p>;
  }
  const agora = new Date(dados.agora);
  const marcas = dados.marcas.map((m, i) => {
    const dia = new Date(m.quando).toDateString();
    const virou = i > 0 && dia !== new Date(dados.marcas[i - 1].quando).toDateString();
    return { ...m, hora: new Date(m.quando).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" }), dia: virou ? rotuloDoDia(m.quando, agora) : null };
  });
  const trilhoRem = horas * HORA_REM;
  // janela curta ocupa a largura toda; longa passa da tela e rola
  const colunas = { gridTemplateColumns: `10rem minmax(${trilhoRem}rem, 1fr)` };
  return (
    <section className="rounded-xl border border-border bg-card shadow-sm" data-testid="linha-do-tempo">
      <div className="flex flex-wrap items-center justify-between gap-3 px-5 pt-5 text-sm text-muted-foreground">
        <span className="flex items-center gap-4">
          <Legenda cor="bg-primary/70" texto="Concluído" />
          <Legenda cor="bg-success" texto="Rodando" />
          <Legenda cor="bg-nevoa/70" texto="Previsto" />
        </span>
        <span>{aoVivo ? "Atualiza sozinha" : "Relendo a cada minuto"}</span>
      </div>
      <div ref={rolagem} className="overflow-x-auto pb-4 pt-3" data-testid="linha-do-tempo-rolagem">
        <div className="grid gap-x-4 pr-5" style={colunas}>
          <div className="sticky left-0 z-20 bg-card" />
          <div className="relative mb-2 h-10 border-b border-border text-xs text-muted-foreground">
            {marcas.map((m) => (
              <span key={m.quando} className="tabular absolute bottom-1 -translate-x-1/2 whitespace-nowrap text-center" style={{ left: `${m.posicao}%` }}>
                {m.dia && <span className="block font-sans text-xs font-semibold uppercase tracking-wider text-primary">{m.dia}</span>}
                {m.hora}
              </span>
            ))}
          </div>
          {dados.maquinas.map((m) => (
            <div key={m.maquina_id} className="contents">
              {abrir ? (
                <button type="button" onClick={() => abrir({ id: m.maquina_id, nome: m.nome })} title={`${m.nome}: ver o inventário`}
                  className="sticky left-0 z-20 truncate bg-card py-3 pl-5 text-left font-semibold text-titulo hover:text-primary hover:underline">{m.nome}</button>
              ) : (
                <p className="sticky left-0 z-20 truncate bg-card py-3 pl-5 font-semibold text-titulo" title={m.nome}>{m.nome}</p>
              )}
              <div className="relative my-2 h-10 rounded-md bg-muted">
                {marcas.map((marca) => (
                  <span key={marca.quando} className={cn("absolute inset-y-0 w-px", marca.dia ? "bg-primary/40" : "bg-border")} style={{ left: `${marca.posicao}%` }} />
                ))}
                <span data-agora className="absolute inset-y-[-0.5rem] z-10 w-0.5 bg-destructive" style={{ left: `${dados.agora_posicao}%` }} title="Agora" />
                {m.blocos.map((b, i) => (
                  <BlocoDesenhado key={`${b.job_id}-${b.tipo}-${i}`} b={b} trilhoRem={trilhoRem} />
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

function BlocoDesenhado({ b, trilhoRem }: { b: BlocoNaLinha; trilhoRem: number }) {
  const titulo = [
    b.automacao ?? "Job de outra automação",
    b.itens.length ? `itens ${b.itens.slice(0, 5).join(", ")}${b.itens.length > 5 ? "…" : ""}` : null,
    `${horario(b.inicio)} → ${b.fim ? horario(b.fim) : b.tipo === "rodando" ? "sem previsão" : "sem previsão de término"}`,
  ].filter(Boolean).join(" · ");
  const classe = cn("absolute inset-y-1 flex items-center overflow-hidden rounded px-2 text-xs font-medium text-white transition-colors",
    CORES[b.tipo], !b.fim_conhecido && "border-2 border-dashed border-white/70");
  const estilo = { left: `${b.esquerda}%`, width: `${b.largura}%` };
  const texto = (b.largura / 100) * trilhoRem > 4 ? <span className="truncate">{b.automacao ?? "Ocupada"}</span> : null;
  return b.execucao_id ? (
    <Link href={`/execucoes/${b.execucao_id}`} className={classe} style={estilo} title={titulo}>{texto}</Link>
  ) : (
    <span className={classe} style={estilo} title={titulo}>{texto}</span>
  );
}

function Legenda({ cor, texto }: { cor: string; texto: string }) {
  return (
    <span className="flex items-center gap-1.5">
      <span className={cn("h-3 w-5 rounded-sm", cor)} />
      {texto}
    </span>
  );
}

type Vinculos = {
  maquina: { id: string; nome: string };
  automacoes: Array<{ instancia_id: string; automation_id: number; automacao: string | null; situacao: string }>;
  agents: Array<{ id: string; nome: string }>;
  fila: number;
  rodando: number;
};

function Gerenciar({ maquinas, versoes, erro, mudou, abrir }: {
  maquinas: Maquina[]; versoes: Map<string, VersaoNaMaquina>; erro: string | null; mudou: () => void;
  abrir: (m: { id: string; nome: string }) => void;
}) {
  const [apagando, setApagando] = useState<Maquina | null>(null);
  const [editando, setEditando] = useState<Maquina | "nova" | null>(null);
  const [identidade, setIdentidade] = useState<{ maquina: Maquina; acao: AcaoNaIdentidade } | null>(null);

  return (
    <section className="space-y-8 rounded-xl border border-border bg-card p-5 shadow-sm">
      <div className="space-y-3" data-testid="maquinas-cadastradas">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="titulo-condensado text-xl">Máquinas cadastradas</h2>
            <p className="text-sm text-muted-foreground">O Agent entra pelos pedidos de cadastro. Máquina sem Agent também serve para automações diretas.</p>
          </div>
          <Button onClick={() => setEditando("nova")}>
            <Plus className="h-4 w-4" /> Cadastrar máquina
          </Button>
        </div>
        {erro && maquinas.length === 0 ? (
          <p role="alert" className="text-sm text-destructive">Não deu para ler as máquinas: {erro}</p>
        ) : maquinas.length === 0 ? (
          <p className="text-sm text-muted-foreground">Nenhuma máquina cadastrada.</p>
        ) : (
          <div className="overflow-x-auto rounded-lg border border-border">
            <table className="w-full min-w-[760px] text-sm">
              <thead className="border-b border-border bg-muted/30 text-left text-xs uppercase tracking-wider text-muted-foreground">
                <tr><th className="px-4 py-3">Máquina</th><th className="px-4 py-3">Tipo</th><th className="px-4 py-3">Agent</th><th className="px-4 py-3" /></tr>
              </thead>
              <tbody>
                {maquinas.map((m) => (
                  <tr key={m.id} data-maquina={m.nome} className="border-b border-border align-top last:border-0">
                    <td className="px-4 py-3">
                      <button type="button" onClick={() => abrir(m)} title={`${m.nome}: ver o inventário`}
                        className="text-left text-base font-semibold text-titulo hover:text-primary hover:underline">{m.nome}</button>
                      <p className="text-sm text-muted-foreground" data-testid="grupo-e-ambiente">{grupoEAmbiente(m)}</p>
                      {m.status && m.status !== "ativa" && <p className="text-sm text-muted-foreground">{m.status}</p>}
                    </td>
                    <td className="px-4 py-3">
                      <p className="font-medium">{rotuloDoTipo(m.tipo)}</p>
                      {m.tipo === "pc_funcionario" && <p className="text-muted-foreground">Pessoa: {descreverHorario(m.horario_da_pessoa)}</p>}
                      {m.simultaneas_segundo_plano != null && <p className="text-muted-foreground">Até {m.simultaneas_segundo_plano} em segundo plano</p>}
                      {(m.anel ?? versoes.get(m.id)?.anel) && (
                        <p className="text-muted-foreground" title="Anel de atualização do Portal Biason">Anel: {rotuloDoAnel(m.anel ?? versoes.get(m.id)?.anel)}</p>
                      )}
                    </td>
                    <td className="px-4 py-3">
                      <AgentNaMaquina maquina={m} versao={versoes.get(m.id)} acao={(acao) => setIdentidade({ maquina: m, acao })} />
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-1">
                        <button type="button" aria-label={`Editar ${m.nome}`} title="Editar" onClick={() => setEditando(m)}
                          className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground">
                          <Pencil className="h-4 w-4" />
                        </button>
                        <button type="button" aria-label={`Apagar ${m.nome}`} title="Apagar" onClick={() => setApagando(m)}
                          className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-destructive">
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      <ConectarAutomacaoDireta maquinas={maquinas} />

      {editando && (
        <EditarMaquina maquina={editando === "nova" ? null : editando} fechar={() => setEditando(null)}
          anelAtual={editando === "nova" ? undefined : editando.anel ?? versoes.get(editando.id)?.anel}
          salva={() => { setEditando(null); mudou(); }} />
      )}
      {identidade && (
        <MudarIdentidade maquina={identidade.maquina} acao={identidade.acao} fechar={() => setIdentidade(null)}
          feito={() => { setIdentidade(null); mudou(); }} />
      )}
      {apagando && (
        <ApagarMaquina maquina={apagando} fechar={() => setApagando(null)}
          apagada={() => { setApagando(null); mudou(); }} />
      )}
    </section>
  );
}

const COR_DO_TOM: Record<string, string> = {
  success: "text-success",
  info: "text-info",
  warning: "text-warning",
  destructive: "text-destructive",
};

/** "Portal Biason 0.2.0 → 0.3.0 · Baixando": a versão que a máquina tem, a que vai receber e o andamento da troca. */
function VersaoNaMaquinaLinha({ versao }: { versao: VersaoNaMaquina }) {
  const versoes = versoesDaMaquina(versao);
  const andamento = versao.andamento;
  const meta = trocaDeVersaoMeta(andamento?.state);
  const texto = descreverAndamento(andamento, meta.label);
  if (!versoes && !texto) return null;
  return (
    <p data-testid="versao-na-maquina">
      <span className="text-muted-foreground">Portal Biason</span>
      {versoes && <> <span className="tabular font-medium text-foreground">{versoes}</span></>}
      {texto && <span className={COR_DO_TOM[meta.tone] ?? "text-muted-foreground"}> · {texto}</span>}
    </p>
  );
}

/** O Agent ligado à máquina: situação, identidade, versão, último sinal e as ações sobre ele. */
function AgentNaMaquina({ maquina, versao, acao }: { maquina: Maquina; versao?: VersaoNaMaquina; acao: (acao: AcaoNaIdentidade) => void }) {
  const a = maquina.agent;
  if (!a) return <p className="text-muted-foreground">Sem Agent</p>;
  const situacao = agentIdentidadeMeta(a.identidade);
  const forca = identidadeMeta(a.forca);
  const conexao = workerStatusMeta(a.conectividade);
  const administrativo = agentAdministrativeStatusMeta(a.situacao);
  // Com a versão do Portal Biason à vista, a linha de baixo não repete "Agent x.y.z".
  const comVersao = !!versao?.tem_agent && a.identidade !== "revogada";
  return (
    <div className="space-y-1.5" data-testid="agent-da-maquina">
      <div className="flex flex-wrap items-center gap-1.5">
        {a.identidade === "aprovada" ? <Badge tone={conexao.tone}>{conexao.label}</Badge> : <Badge tone={situacao.tone}>{situacao.label}</Badge>}
        {a.identidade === "aprovada" && a.situacao && a.situacao !== "enabled" && <Badge tone={administrativo.tone}>{administrativo.label}</Badge>}
        {a.identidade !== "revogada" && <Badge tone={forca.tone} title={forca.description}><forca.icon className="h-3.5 w-3.5" /> {forca.label}</Badge>}
      </div>
      <p className="text-muted-foreground">
        {[a.hostname ?? a.nome, !comVersao && a.versao && `Agent ${a.versao}`, a.ultimo_sinal ? `último sinal ${haQuanto(a.ultimo_sinal)}` : "ainda não conectou"]
          .filter(Boolean).join(" · ")}
      </p>
      {comVersao && versao && <VersaoNaMaquinaLinha versao={versao} />}
      {a.identidade !== "revogada" && (
        <div className="flex flex-wrap gap-1">
          {a.identidade === "aprovada" && (
            <Button size="sm" variant="outline" onClick={() => acao("quarentena")} aria-label={`Quarentena do Agent de ${maquina.nome}`}>Quarentena</Button>
          )}
          {a.identidade === "quarentena" && (
            <Button size="sm" variant="outline" onClick={() => acao("reaprovar")} aria-label={`Aprovar de novo o Agent de ${maquina.nome}`}>Aprovar de novo</Button>
          )}
          <Button size="sm" variant="ghost" className="text-destructive" onClick={() => acao("revogar")} aria-label={`Revogar o Agent de ${maquina.nome}`}>Revogar</Button>
        </div>
      )}
    </div>
  );
}

const EFEITOS: Record<AcaoNaIdentidade, { titulo: string; botao: string; itens: string[]; motivo: boolean }> = {
  quarentena: {
    titulo: "Pôr em quarentena o Agent de",
    botao: "Pôr em quarentena",
    motivo: true,
    itens: [
      "A conexão do Agent cai na hora e ele para de receber trabalho.",
      "Se algo estiver rodando nele, a execução perde o contato e aparece como job perdido na Fila.",
      "Para voltar, use Aprovar de novo: ele volta nesta mesma máquina, sem cadastro novo.",
    ],
  },
  revogar: {
    titulo: "Revogar o Agent de",
    botao: "Revogar",
    motivo: true,
    itens: [
      "A conexão do Agent cai na hora e esta identidade nunca mais entra: revogar é definitivo.",
      "Se algo estiver rodando nele, a execução perde o contato e aparece como job perdido na Fila.",
      "A máquina continua cadastrada, sem Agent. Para voltar, a máquina pede um cadastro novo e você aprova aqui.",
    ],
  },
  reaprovar: {
    titulo: "Aprovar de novo o Agent de",
    botao: "Aprovar de novo",
    motivo: false,
    itens: [
      "O Agent volta a conectar e a receber trabalho nesta máquina.",
      "Se ele foi para a quarentena sozinho, o Portal viu duas máquinas com a mesma identidade (por exemplo, cópia de disco). Confira antes.",
    ],
  },
};

/** Quarentena, revogar e aprovar de novo: a janela diz o que acontece antes de chamar a API. */
function MudarIdentidade({ maquina, acao, fechar, feito }: { maquina: Maquina; acao: AcaoNaIdentidade; fechar: () => void; feito: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const efeito = EFEITOS[acao];

  async function confirmar() {
    if (!maquina.agent) return;
    setEnviando(true);
    setErro(null);
    try {
      await mudarIdentidadeDoAgent(token, maquina.agent.id, acao, motivo);
      toast({ title: acao === "quarentena" ? `Agent de ${maquina.nome} em quarentena` : acao === "revogar" ? `Agent de ${maquina.nome} revogado`
        : `Agent de ${maquina.nome} aprovado de novo`, kind: "success" });
      feito();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Erro na comunicação com o Portal.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={`${efeito.titulo} ${maquina.nome}?`}
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button variant={acao === "revogar" ? "destructive" : "primary"} onClick={() => void confirmar()} disabled={enviando}>
          {enviando ? "Enviando…" : efeito.botao}
        </Button>
      </>}>
      <div className="space-y-4" data-testid="mudar-identidade">
        <ul className="list-disc space-y-1.5 pl-5 text-sm">{efeito.itens.map((t) => <li key={t}>{t}</li>)}</ul>
        {efeito.motivo && (
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">Motivo <span className="font-normal text-muted-foreground">(opcional, fica na auditoria)</span></span>
            <Textarea rows={2} value={motivo} onChange={(e) => setMotivo(e.target.value)} aria-label="Motivo" maxLength={500} />
          </label>
        )}
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </Modal>
  );
}

/**
 * Cadastrar (maquina = null) ou editar: nome, tipo, horário da pessoa e limite em segundo plano. Ao editar, também
 * o anel de atualização, salvo à parte (PUT /maquinas/{id}/anel) e só quando muda.
 */
function EditarMaquina({ maquina, anelAtual, fechar, salva }: {
  maquina: Maquina | null; anelAtual?: Anel; fechar: () => void; salva: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [nome, setNome] = useState(maquina?.nome ?? "");
  const [campos, setCampos] = useState<CamposDaMaquina>(camposDe(maquina));
  const [anel, setAnel] = useState<Anel>(anelAtual ?? ANEL_PADRAO);
  // Grupo e ambiente (Fase 3, só ao editar): vão no PATCH só quando mudam.
  const [grupo, setGrupo] = useState(maquina?.grupo ?? "");
  const [ambiente, setAmbiente] = useState<Ambiente>(maquina?.ambiente ?? "producao");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const nomeLimpo = nome.trim();
  const problema = problemaNosCampos(campos) ?? (grupo.trim().length > GRUPO_MAXIMO ? `Grupo: até ${GRUPO_MAXIMO} caracteres.` : null);

  async function salvar() {
    setEnviando(true);
    setErro(null);
    try {
      if (maquina) {
        const extras: { grupo?: string | null; ambiente?: Ambiente } = {};
        if (grupo.trim() !== (maquina.grupo ?? "")) extras.grupo = grupo.trim() || null;
        if (ambiente !== (maquina.ambiente ?? "producao")) extras.ambiente = ambiente;
        await alterarMaquina(token, maquina.id, nomeLimpo, campos, extras);
        if (anel !== (anelAtual ?? ANEL_PADRAO)) await mudarAnelDaMaquina(token, maquina.id, anel);
      } else await cadastrarMaquina(token, nomeLimpo, campos);
      toast({ title: maquina ? `Máquina ${nomeLimpo} salva` : `Máquina ${nomeLimpo} cadastrada`, kind: "success" });
      salva();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Erro na comunicação com o Portal.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} className="max-w-2xl" title={maquina ? `Editar ${maquina.nome}` : "Cadastrar máquina"}
      description={maquina ? "Vale para os próximos trabalhos; o que está rodando continua." : "Máquina sem Agent também entra aqui; depois você aprova nela as automações diretas."}
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button onClick={() => void salvar()} disabled={enviando || nomeLimpo.length < 2 || nomeLimpo.length > 120 || !!problema}>
          {enviando ? "Salvando…" : maquina ? "Salvar" : "Cadastrar"}
        </Button>
      </>}>
      <div className="space-y-5" data-testid="editar-maquina">
        <label className="block space-y-1.5">
          <span className="text-sm font-semibold text-titulo">Nome</span>
          <Input value={nome} onChange={(e) => setNome(e.target.value)} placeholder="Nome, como MAQ194" aria-label="Nome da máquina" />
        </label>
        {maquina && (
          <div className="grid gap-4 sm:grid-cols-2" data-testid="grupo-e-ambiente-da-maquina">
            <label className="block space-y-1.5">
              <span className="text-sm font-semibold text-titulo">Grupo <span className="font-normal text-muted-foreground">(opcional)</span></span>
              <Input value={grupo} onChange={(e) => setGrupo(e.target.value)} maxLength={GRUPO_MAXIMO} placeholder="Ex.: Fiscal, Folha"
                aria-label="Grupo da máquina" />
              <span className="block text-sm text-muted-foreground">Serve para filtrar ao distribuir uma versão.</span>
            </label>
            <fieldset className="space-y-1.5">
              <legend className="text-sm font-semibold text-titulo">Ambiente</legend>
              <div className="flex rounded-lg border border-border bg-card p-1">
                {AMBIENTES.map((a) => (
                  <button key={a.ambiente} type="button" onClick={() => setAmbiente(a.ambiente)} aria-pressed={ambiente === a.ambiente}
                    className={cn("flex-1 rounded-md px-3 py-1.5 text-sm font-medium",
                      ambiente === a.ambiente ? "bg-primary text-primary-foreground" : "text-muted-foreground hover:text-foreground")}>
                    {a.nome}
                  </button>
                ))}
              </div>
            </fieldset>
          </div>
        )}
        <CamposDaMaquinaForm valor={campos} onChange={setCampos} {...(maquina ? { anel, onAnel: setAnel } : {})} />
        {problema && <p className="text-sm text-warning">{problema}</p>}
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </Modal>
  );
}

/** Código de uso único para uma automação em modo direto se inscrever pela máquina. */
function ConectarAutomacaoDireta({ maquinas }: { maquinas: Maquina[] }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const automacoes = useApi<Automation[]>("/automations");
  const [automacao, setAutomacao] = useState("");
  const [naMaquina, setNaMaquina] = useState("");
  const [codigo, setCodigo] = useState<{ codigo: string; expira_em: string; maquina_id?: string | null } | null>(null);

  async function gerarCodigo() {
    try {
      setCodigo(await apiRequest(`/automations/${automacao}/instancias-diretas/codigos`,
        { method: "POST", token, body: JSON.stringify(naMaquina ? { maquina_id: naMaquina } : {}) }));
    } catch (err) {
      toast({ title: "Não foi possível gerar o código", description: err instanceof Error ? err.message : undefined, kind: "error" });
    }
  }

  return (
    <div className="space-y-3">
      <p className="font-semibold text-titulo">Conectar uma automação direta</p>
      <p className="text-sm text-muted-foreground">Gera um código de uso único, válido por 30 minutos, para a automação se
        inscrever pela máquina. Escolhendo a máquina, a inscrição já entra aprovada nela.</p>
      <div className="flex flex-wrap gap-2">
        <select value={automacao} onChange={(e) => setAutomacao(e.target.value)}
          className="h-11 min-w-[12rem] flex-1 rounded-md border border-input bg-background px-3" aria-label="Automação">
          <option value="">Escolha a automação…</option>
          {(automacoes.data ?? []).map((a) => (
            <option key={a.id} value={a.id}>{a.name}</option>
          ))}
        </select>
        <select value={naMaquina} onChange={(e) => setNaMaquina(e.target.value)}
          className="h-11 min-w-[12rem] flex-1 rounded-md border border-input bg-background px-3" aria-label="Máquina do código">
          <option value="">Aprovar depois</option>
          {maquinas.filter((m) => m.status === "ativa").map((m) => (
            <option key={m.id} value={m.id}>Já aprovar em {m.nome}</option>
          ))}
        </select>
        <Button onClick={() => void gerarCodigo()} disabled={!automacao}>
          <PlugZap className="h-4 w-4" /> Gerar código
        </Button>
      </div>
      <Modal open={codigo !== null} onClose={() => setCodigo(null)} title="Código de inscrição"
        description="Aparece só agora. Use na máquina, no comando de inscrição do SDK.">
        {codigo && (
          <div className="space-y-3 text-center">
            <p className="titulo-condensado select-all text-4xl tracking-widest text-titulo">{codigo.codigo}</p>
            <p className="text-sm text-muted-foreground">Vale até {horario(codigo.expira_em)} e só uma vez.
              {codigo.maquina_id ? " A inscrição já entra aprovada na máquina escolhida." : " Depois aprove a inscrição aqui embaixo."}</p>
            <Button variant="outline" onClick={() => void copiarTexto(codigo.codigo)}>
              <Copy className="h-4 w-4" /> Copiar
            </Button>
          </div>
        )}
      </Modal>
    </div>
  );
}

/** Confirmação de apagar: mostra o que depende da máquina antes; com execução rodando, não deixa. */
function ApagarMaquina({ maquina, fechar, apagada }: { maquina: { id: string; nome: string }; fechar: () => void; apagada: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const vinculos = useApi<Vinculos>(`/maquinas/${maquina.id}/vinculos`);
  const [apagando, setApagando] = useState(false);
  const v = vinculos.data;
  const temVinculo = !!v && (v.automacoes.length > 0 || v.agents.length > 0 || v.fila > 0);

  async function apagar() {
    setApagando(true);
    try {
      await apiRequest(`/maquinas/${maquina.id}${temVinculo ? "?confirmar=true" : ""}`, { method: "DELETE", token });
      toast({ title: `Máquina ${maquina.nome} apagada`, kind: "success" });
      apagada();
    } catch (err) {
      toast({ title: "Não foi possível apagar", description: err instanceof Error ? err.message : undefined, kind: "error" });
      void vinculos.refetch();
    } finally {
      setApagando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={`Apagar ${maquina.nome}`} className="max-w-xl"
      description="A máquina sai do cadastro, das telas e da fila. O histórico das execuções que rodaram nela continua com o nome."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button variant="destructive" onClick={() => void apagar()} disabled={!v || v.rodando > 0 || apagando}>
          {apagando ? "Apagando…" : temVinculo ? "Apagar mesmo assim" : "Apagar"}
        </Button>
      </>}>
      <div className="space-y-4" data-testid="apagar-maquina">
        {!v ? <div className="skeleton h-24 rounded-lg" /> : v.rodando > 0 ? (
          <p role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm">
            {v.rodando} execução(ões) rodando nesta máquina agora. Espere terminar (ou pare a execução) para apagar.
          </p>
        ) : !temVinculo ? (
          <p className="text-sm">Nenhuma automação, Agent ou pedido da fila depende desta máquina.</p>
        ) : (
          <>
            <p role="alert" className="flex items-start gap-2 rounded-md border border-warning/40 bg-warning/10 p-3 text-sm">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
              <span>Isto depende desta máquina. Veja abaixo o que acontece com cada item ao apagar.
                {v.automacoes.length > 0 && " As automações voltam a esperar aprovação em Automações diretas, onde você escolhe outra máquina."}</span>
            </p>
            {v.automacoes.length > 0 && (
              <div>
                <p className="text-sm font-medium">Automações ({v.automacoes.length})</p>
                <ul className="mt-1 list-disc pl-5 text-sm">
                  {v.automacoes.map((a) => <li key={a.instancia_id}>{a.automacao ?? `Automação ${a.automation_id}`} <span className="text-muted-foreground">({a.situacao})</span></li>)}
                </ul>
              </div>
            )}
            {v.agents.length > 0 && (
              <div>
                <p className="text-sm font-medium">Agents ({v.agents.length})</p>
                <ul className="mt-1 list-disc pl-5 text-sm">{v.agents.map((a) => <li key={a.id}>{a.nome}</li>)}</ul>
                <p className="mt-1 text-sm text-muted-foreground">O Agent é <strong>revogado</strong> e a conexão dele cai na hora.
                  Para usar aquele PC de novo, aprove o cadastro novo que a máquina pedir.</p>
              </div>
            )}
            {v.fila > 0 && (
              <p className="text-sm"><span className="font-medium">Na fila:</span> {v.fila} pedido(s) marcados para rodar só nesta
                máquina. Passam a poder rodar em qualquer máquina que sirva.</p>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}

const SITUACAO: Record<Instancia["status"], { texto: string; cor: string }> = {
  pendente: { texto: "Aguardando aprovação", cor: "text-warning" },
  aprovada: { texto: "Aprovada", cor: "text-success" },
  quarentena: { texto: "Em quarentena", cor: "text-warning" },
  revogada: { texto: "Revogada", cor: "text-muted-foreground" },
};

function Instancias({ maquinas }: { maquinas: Maquina[] }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const lista = useApi<{ instancias: Instancia[] }>("/instancias-diretas");
  const [escolhida, setEscolhida] = useState<Record<string, string>>({});
  const instancias = lista.data?.instancias ?? [];
  if (instancias.length === 0) return null;

  async function decidir(i: Instancia, acao: "aprovar" | "quarentena" | "revogar") {
    try {
      await apiRequest(`/instancias-diretas/${i.id}/${acao}`, { method: "POST", token,
        body: JSON.stringify(acao === "aprovar" ? { maquina_id: escolhida[i.id] } : {}) });
      toast({ title: acao === "aprovar" ? "Instância aprovada" : acao === "quarentena" ? "Em quarentena" : "Instância revogada", kind: "success" });
      await lista.refetch();
    } catch (err) {
      toast({ title: "Não foi possível", description: err instanceof Error ? err.message : undefined, kind: "error" });
    }
  }

  return (
    <section className="space-y-3">
      <h2 className="titulo-condensado text-2xl">Automações diretas</h2>
      <div className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm">
        {instancias.map((i) => (
          <div key={i.id} className="flex flex-wrap items-center justify-between gap-4 px-5 py-4">
            <div className="min-w-0">
              <p className="font-semibold text-titulo">{i.automacao ?? "Automação"} <span className="font-normal text-muted-foreground">· {i.maquina_nome ?? i.nome_informado ?? "máquina não escolhida"}</span></p>
              <p className={cn("text-sm", SITUACAO[i.status].cor)}>
                {SITUACAO[i.status].texto}
                {i.ultimo_sinal && <span className="text-muted-foreground"> · último sinal {horario(i.ultimo_sinal)}</span>}
              </p>
            </div>
            {i.status !== "revogada" && (
              <div className="flex flex-wrap items-center gap-2">
                {(i.status === "pendente" || i.status === "quarentena") && (
                  <>
                    <select value={escolhida[i.id] ?? ""} onChange={(e) => setEscolhida((p) => ({ ...p, [i.id]: e.target.value }))}
                      className="h-10 rounded-md border border-input bg-background px-3" aria-label="Máquina da instância">
                      <option value="">Em qual máquina?</option>
                      {maquinas.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
                    </select>
                    <Button size="sm" onClick={() => void decidir(i, "aprovar")} disabled={!escolhida[i.id]}>Aprovar</Button>
                  </>
                )}
                {i.status === "aprovada" && (
                  <Button size="sm" variant="outline" onClick={() => void decidir(i, "quarentena")}>Quarentena</Button>
                )}
                <Button size="sm" variant="ghost" className="text-destructive" onClick={() => void decidir(i, "revogar")}>Revogar</Button>
              </div>
            )}
          </div>
        ))}
      </div>
    </section>
  );
}
