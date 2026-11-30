"use client";

import { useState } from "react";
import { Layers } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Sheet } from "@/components/ui/sheet";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { hasPermission, podeGerenciar } from "@/lib/permissions";
import { versaoDoAgentMeta } from "@/lib/status";
import { daquiA, haQuanto } from "@/lib/tempo";
import { formatDateTime } from "@/lib/utils";
import type { CurrentUser } from "@/types/auth";
import {
  CAMINHO_DAS_VERSOES,
  commitCurto,
  lerVersoes,
  pausarVersao,
  promoverVersao,
  quantasMaquinas,
  retomarVersao,
  textoDaRecusa,
  type VersaoDoAgent,
  type VersoesDoAgent,
} from "@/lib/versoes-do-agent";

/** Quantas versões ficam à vista; as mais antigas (fora dos anéis) ficam atrás de "Ver versões anteriores". */
const A_VISTA = 3;

type AcaoNaVersao = "pausar" | "retomar" | "promover";

/** Quem vê as versões: quem vê Agents (`agent.read`) ou gerencia Máquinas. */
export function podeVerAsVersoes(user: CurrentUser | null): boolean {
  return hasPermission(user, "agent.read") || podeGerenciar(user, "maquinas");
}

/**
 * O botão "Versões" (no topo de Agents e no detalhe do Agent): abre o painel com as versões do Portal Biason.
 * Não aparece para quem não pode ver as versões.
 */
export function BotaoDasVersoes({ rotulo = "Versões", variante = "outline" }: { rotulo?: string; variante?: "outline" | "ghost" }) {
  const { user } = useAuth();
  const [aberto, setAberto] = useState(false);
  if (!podeVerAsVersoes(user)) return null;
  return (
    <>
      <Button size="sm" variant={variante} onClick={() => setAberto(true)} aria-haspopup="dialog" data-testid="botao-versoes">
        <Layers className="h-4 w-4" /> {rotulo}
      </Button>
      {aberto && <VersoesDoPortalBiason fechar={() => setAberto(false)} />}
    </>
  );
}

/**
 * O painel das versões do Portal Biason: a versão de cada anel, as versões que vêm no projeto e, para quem gerencia
 * Máquinas, Pausar, Retomar e Promover para todas. Quem só vê Agents vê tudo sem botões.
 */
function VersoesDoPortalBiason({ fechar }: { fechar: () => void }) {
  const { user } = useAuth();
  const gestor = podeGerenciar(user, "maquinas");
  const resposta = useApi<VersoesDoAgent>(CAMINHO_DAS_VERSOES, { pollMs: 30000 });
  const [todas, setTodas] = useState(false);
  const [acao, setAcao] = useState<{ tipo: AcaoNaVersao; versao: VersaoDoAgent } | null>(null);

  const dados = resposta.data ? lerVersoes(resposta.data) : null;
  const versoes = dados?.versoes ?? [];
  const alvos = new Set([dados?.aneis.piloto, dados?.aneis.estavel].filter(Boolean));
  const aVista = versoes.filter((v, i) => i < A_VISTA || alvos.has(v.versao));
  const escondidas = versoes.length - aVista.length;
  const lista = todas ? versoes : aVista;

  return (
    // Com a confirmação aberta, o Esc fecha só ela.
    <Sheet open onClose={() => { if (!acao) fechar(); }} widthClassName="w-full sm:max-w-2xl"
      title="Versões do Portal Biason"
      description={`As máquinas do piloto recebem a versão nova na hora; as outras, depois de ${dados?.promover_depois_horas ?? 24} h sem problema no piloto.`}>
      <div className="space-y-4" id="versoes-do-portal-biason" data-testid="versoes-do-agent">
        {dados && (
          <div className="flex flex-wrap gap-x-6 gap-y-1 text-base" data-testid="aneis">
            <VersaoDoAnel rotulo="Piloto" versao={dados.aneis.piloto} testid="anel-piloto" />
            <VersaoDoAnel rotulo="Todas as máquinas" versao={dados.aneis.estavel} testid="anel-estavel" />
          </div>
        )}

        {resposta.loading && !dados ? (
          <p className="text-base">Carregando…</p>
        ) : resposta.error && !dados ? (
          <p role="alert" className="text-sm text-destructive">Não deu para ler as versões: {resposta.error}</p>
        ) : versoes.length === 0 ? (
          <div className="rounded-lg border border-dashed border-border px-4 py-5 text-center">
            <p className="text-base">Nenhuma versão publicada no projeto.</p>
            <p className="mt-1 text-sm text-muted-foreground">
              Versões novas saem de <span className="tabular">agent\build\montar.ps1 -Publicar</span>.
            </p>
          </div>
        ) : (
          <>
            <ul className="divide-y divide-border rounded-lg border border-border">
              {lista.map((v) => (
                <LinhaDaVersao key={v.versao} v={v} gestor={gestor} agir={(tipo) => setAcao({ tipo, versao: v })} />
              ))}
            </ul>
            {escondidas > 0 && (
              <button type="button" onClick={() => setTodas((x) => !x)} aria-expanded={todas}
                className="text-sm font-medium text-primary hover:underline">
                {todas ? "Esconder versões anteriores" : `Ver versões anteriores (${escondidas})`}
              </button>
            )}
          </>
        )}
      </div>

      {acao && dados && (
        <ConfirmarAcao acao={acao.tipo} versao={acao.versao} horas={dados.promover_depois_horas}
          fechar={() => setAcao(null)}
          feito={(novo) => { resposta.mutate(novo); setAcao(null); }} />
      )}
    </Sheet>
  );
}

function VersaoDoAnel({ rotulo, versao, testid }: { rotulo: string; versao: string | null; testid: string }) {
  return (
    <p data-testid={testid}>
      <span className="text-muted-foreground">{rotulo}:</span>{" "}
      {versao ? <span className="tabular font-semibold text-titulo">{versao}</span> : <span className="text-muted-foreground">nenhuma</span>}
    </p>
  );
}

function publicada(iso: string | null): string | null {
  if (!iso) return null;
  const quando = haQuanto(iso);
  return /^\d/.test(quando) ? `publicada em ${quando}` : `publicada ${quando}`;
}

function primeiraMaiuscula(texto: string): string {
  return texto ? texto.charAt(0).toUpperCase() + texto.slice(1) : texto;
}

/** Uma versão: número, situação, quando saiu, commit e quantas máquinas; embaixo, só o que explica a situação. */
function LinhaDaVersao({ v, gestor, agir }: { v: VersaoDoAgent; gestor: boolean; agir: (acao: AcaoNaVersao) => void }) {
  const meta = versaoDoAgentMeta(v.situacao);
  const commit = commitCurto(v.commit);
  const quando = publicada(v.publicado_em);
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 px-4 py-3" data-testid="versao-do-agent" data-versao={v.versao}>
      <div className="min-w-0 space-y-0.5">
        <div className="flex flex-wrap items-center gap-2">
          <span className="tabular text-base font-semibold text-titulo">{v.versao}</span>
          <Badge tone={meta.tone}><meta.icon className="h-3.5 w-3.5" /> {meta.label}</Badge>
        </div>
        <p className="text-sm text-muted-foreground">
          {quando && <span title={formatDateTime(v.publicado_em)}>{quando}</span>}
          {commit && <>{quando && " · "}<span title={v.commit ?? undefined}>commit <span className="tabular">{commit}</span></span></>}
          {(quando || commit) && " · "}
          {v.situacao === "recusada" ? "não vai a nenhuma máquina" : quantasMaquinas(v.maquinas)}
        </p>
        <Explicacao v={v} />
      </div>
      {gestor && v.situacao !== "recusada" && (
        <div className="flex flex-wrap gap-2">
          {v.situacao === "pausada" && <Button size="sm" variant="outline" onClick={() => agir("retomar")}>Retomar</Button>}
          {(v.situacao === "piloto" || v.situacao === "pausada") && (
            <Button size="sm" variant={v.situacao === "piloto" ? "outline" : "ghost"} onClick={() => agir("promover")}>Promover para todas</Button>
          )}
          {(v.situacao === "piloto" || v.situacao === "estavel") && <Button size="sm" variant="ghost" onClick={() => agir("pausar")}>Pausar</Button>}
        </div>
      )}
    </li>
  );
}

function Explicacao({ v }: { v: VersaoDoAgent }) {
  if (v.situacao === "recusada") {
    return (
      <p className="text-sm text-destructive" title={v.detalhe ?? undefined} data-testid="motivo-da-recusa">
        {primeiraMaiuscula(textoDaRecusa(v.recusa) || "não passou na conferência")}.
      </p>
    );
  }
  if (v.situacao === "pausada") {
    return (
      <p className="text-sm text-warning" data-testid="motivo-da-pausa">
        {v.motivo_da_pausa ? `Motivo da pausa: ${v.motivo_da_pausa}` : "Pausada: não vai a mais nenhuma máquina até alguém retomar."}
      </p>
    );
  }
  if (v.situacao === "piloto" && v.promocao_automatica_em) {
    const quando = daquiA(v.promocao_automatica_em);
    return (
      <p className="text-sm" title={formatDateTime(v.promocao_automatica_em)} data-testid="promocao-automatica">
        {quando === "já passou" || quando === "—"
          ? "Vai para todas assim que uma máquina do piloto estiver com ela."
          : `Vai para todas ${quando} se nada der errado.`}
      </p>
    );
  }
  return null;
}

type Efeito = { titulo: string; botao: string; feito: string; itens: string[] };

function efeitoDe(acao: AcaoNaVersao, v: VersaoDoAgent, horas: number): Efeito {
  if (acao === "pausar") {
    return {
      titulo: `Pausar a versão ${v.versao}?`,
      botao: "Pausar",
      feito: `Versão ${v.versao} pausada`,
      itens: [
        "Ela sai do piloto e de todas as máquinas: cada anel volta para a versão anterior.",
        "Máquina que já está nela continua nela. O Portal nunca manda voltar de versão.",
        "Para distribuir de novo, use Retomar.",
      ],
    };
  }
  if (acao === "retomar") {
    return {
      titulo: `Retomar a versão ${v.versao}?`,
      botao: "Retomar",
      feito: `Versão ${v.versao} de volta ao piloto`,
      itens: [
        "Ela volta para o piloto agora, e as máquinas do piloto recebem de novo.",
        `As ${horas} h até ir para todas as máquinas recomeçam.`,
      ],
    };
  }
  return {
    titulo: `Promover a versão ${v.versao} para todas?`,
    botao: "Promover para todas",
    feito: `Versão ${v.versao} vai para todas as máquinas`,
    itens: [
      `Ela vai agora para todas as máquinas, sem esperar as ${horas} h do piloto.`,
      ...(v.situacao === "pausada" ? ["Ela sai da pausa."] : []),
      "Cada máquina troca quando ficar livre.",
    ],
  };
}

/** A janela diz o que acontece antes de chamar o Portal; o erro aparece nela, sem fechar. */
function ConfirmarAcao({ acao, versao, horas, fechar, feito }: {
  acao: AcaoNaVersao; versao: VersaoDoAgent; horas: number; fechar: () => void; feito: (novo: VersoesDoAgent) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const efeito = efeitoDe(acao, versao, horas);

  async function confirmar() {
    setEnviando(true);
    setErro(null);
    try {
      const novo = acao === "pausar" ? await pausarVersao(token, versao.versao, motivo)
        : acao === "retomar" ? await retomarVersao(token, versao.versao)
          : await promoverVersao(token, versao.versao);
      toast({ title: efeito.feito, kind: "success" });
      feito(novo);
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Erro na comunicação com o Portal.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={efeito.titulo}
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button onClick={() => void confirmar()} disabled={enviando}>{enviando ? "Enviando…" : efeito.botao}</Button>
      </>}>
      <div className="space-y-4" data-testid="acao-na-versao">
        <ul className="list-disc space-y-1.5 pl-5 text-sm">{efeito.itens.map((t) => <li key={t}>{t}</li>)}</ul>
        {acao === "pausar" && (
          <label className="block space-y-1.5">
            <span className="text-sm font-medium">Motivo <span className="font-normal text-muted-foreground">(opcional, aparece na lista)</span></span>
            <Textarea rows={2} value={motivo} onChange={(e) => setMotivo(e.target.value)} aria-label="Motivo da pausa" maxLength={300} />
          </label>
        )}
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </Modal>
  );
}
