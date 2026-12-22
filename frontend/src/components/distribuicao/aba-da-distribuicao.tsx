"use client";

import { useCallback, useState } from "react";
import { CheckCircle2, RotateCcw, Send, Trash2, XCircle } from "lucide-react";

import { AcompanharDistribuicao } from "@/components/distribuicao/acompanhar-distribuicao";
import { DistribuirVersao } from "@/components/distribuicao/distribuir-versao";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toast";
import { useAuth } from "@/hooks/use-auth";
import { ErroDaApi } from "@/lib/api";
import {
  descartarRascunho,
  encerrarDistribuicao,
  guardarRascunho,
  rotuloDaAberta,
  tentarDeNovoAsQueFalharam,
  TOM_DA_ABERTA,
  type DistribuicaoAberta,
} from "@/lib/distribuicao";
import { haQuanto } from "@/lib/tempo";

/*
 * A aba temporária "Distribuição" da automação (ADR-095). Existe enquanto há uma distribuição aberta: em
 * configuração (o rascunho guardado no Portal a cada mudança), distribuindo (segue no Portal mesmo com a tela
 * fechada) ou com pendências (máquinas que falharam). Concluída ou encerrada, a aba some.
 */
export function AbaDaDistribuicao({ automationId, dados, recarregar, aoEncerrar }: {
  automationId: string; dados: DistribuicaoAberta; recarregar: () => Promise<unknown>;
  /** A distribuição saiu (descartada ou encerrada): a automação volta para outra aba. */
  aoEncerrar: () => void;
}) {
  const aberta = dados.aberta;
  if (!aberta) return null;
  return (
    <div className="space-y-6" data-testid="aba-distribuicao" data-tipo={aberta.tipo}>
      {aberta.tipo === "configuracao" && dados.rascunho
        ? <EmConfiguracao automationId={automationId} dados={dados} recarregar={recarregar} aoEncerrar={aoEncerrar} />
        : aberta.distribuicao_id && <Acompanhando automationId={automationId} dados={dados} recarregar={recarregar} aoEncerrar={aoEncerrar} />}
    </div>
  );
}

function Faixa({ dados, children, texto }: { dados: DistribuicaoAberta; children?: React.ReactNode; texto: React.ReactNode }) {
  const a = dados.aberta!;
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card px-5 py-4 shadow-sm">
      <div className="min-w-0 space-y-1">
        <p className="flex flex-wrap items-center gap-2">
          <Badge tone={TOM_DA_ABERTA[a.tipo]} data-testid="situacao-da-aberta"><Send className="h-3.5 w-3.5" aria-hidden /> {rotuloDaAberta(a)}</Badge>
          {a.versao && <span className="font-semibold text-titulo">v{a.versao}</span>}
        </p>
        <p className="text-sm text-muted-foreground">{texto}</p>
      </div>
      {children && <div className="flex flex-wrap gap-2">{children}</div>}
    </div>
  );
}

function EmConfiguracao({ automationId, dados, recarregar, aoEncerrar }: {
  automationId: string; dados: DistribuicaoAberta; recarregar: () => Promise<unknown>; aoEncerrar: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const rascunho = dados.rascunho!;
  const versaoId = rascunho.versao_id;
  const [salvo, setSalvo] = useState<string | null>(rascunho.atualizado_em);
  const [descartando, setDescartando] = useState(false);

  const guardar = useCallback(async (escolha: { maquinas: string[]; filtros: object; etapa: "escolha" | "confirmacao" }) => {
    try {
      const r = await guardarRascunho(token, automationId, { versao_id: versaoId, ...escolha });
      setSalvo(r.atualizado_em ?? new Date().toISOString());
    } catch (e) {
      // 409: a distribuição já começou (nesta ou noutra sessão); a aba passa a acompanhar.
      if (!(e instanceof ErroDaApi && e.status === 409)) {
        toast({ title: "Não foi possível guardar a escolha", description: e instanceof Error ? e.message : undefined, kind: "error" });
      }
      void recarregar();
    }
  }, [token, automationId, versaoId, toast, recarregar]);

  async function descartar() {
    try {
      await descartarRascunho(token, automationId);
      toast({ title: "Distribuição descartada", kind: "success" });
      aoEncerrar();
      await recarregar();
    } catch (e) {
      toast({ title: "Não foi possível descartar", description: e instanceof Error ? e.message : undefined, kind: "error" });
    }
  }

  return (
    <>
      <Faixa dados={dados} texto={<>As escolhas ficam guardadas: dá para sair e voltar depois.
        {salvo && <span data-testid="rascunho-salvo"> Guardado {haQuanto(salvo)}{rascunho.atualizado_por ? ` por ${rascunho.atualizado_por}` : ""}.</span>}</>}>
        <Button variant="outline" onClick={() => setDescartando(true)} data-testid="descartar-distribuicao">
          <Trash2 className="h-4 w-4" /> Descartar
        </Button>
      </Faixa>
      <DistribuirVersao automationId={automationId} versaoId={String(versaoId)} embutido rascunho={rascunho} guardar={guardar}
        onCriada={() => void recarregar()} />
      {descartando && (
        <Modal open onClose={() => setDescartando(false)} title="Descartar esta distribuição?"
          footer={<>
            <Button variant="ghost" onClick={() => setDescartando(false)}>Voltar</Button>
            <Button variant="destructive" onClick={() => void descartar()} data-testid="confirmar-descartar">Descartar</Button>
          </>}>
          <p>Nada foi enviado às máquinas ainda. As escolhas guardadas somem e a aba Distribuição fecha.</p>
        </Modal>
      )}
    </>
  );
}

function Acompanhando({ automationId, dados, recarregar, aoEncerrar }: {
  automationId: string; dados: DistribuicaoAberta; recarregar: () => Promise<unknown>; aoEncerrar: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const a = dados.aberta!;
  const id = a.distribuicao_id!;
  const [ocupado, setOcupado] = useState(false);
  const [encerrando, setEncerrando] = useState(false);
  // A visão de máquinas relê sozinha; trocar a chave depois de uma ação a faz reler na hora.
  const [versaoDaVista, setVersaoDaVista] = useState(0);

  async function tentar() {
    setOcupado(true);
    try {
      const r = await tentarDeNovoAsQueFalharam(token, id);
      const recusadas = Object.keys(r.recusadas ?? {}).length;
      toast(recusadas
        ? { title: "Algumas não voltaram à fila", description: Object.values(r.recusadas).join(" "), kind: "error" }
        : { title: "As que falharam voltaram à fila", description: "As máquinas que já receberam a versão ficam como estão.", kind: "success" });
      setVersaoDaVista((v) => v + 1);
      await recarregar();
    } catch (e) {
      toast({ title: "Não foi possível tentar de novo", description: e instanceof Error ? e.message : undefined, kind: "error" });
    } finally {
      setOcupado(false);
    }
  }

  async function encerrar() {
    setOcupado(true);
    try {
      await encerrarDistribuicao(token, id);
      toast({ title: "Distribuição encerrada", kind: "success" });
      setEncerrando(false);
      aoEncerrar();
      await recarregar();
    } catch (e) {
      toast({ title: "Não foi possível encerrar", description: e instanceof Error ? e.message : undefined, kind: "error" });
    } finally {
      setOcupado(false);
    }
  }

  const texto = a.tipo === "distribuindo"
    ? <>Segue no Portal mesmo se você sair desta tela.{a.falhas > 0 ? ` ${a.falhas} ${a.falhas === 1 ? "máquina falhou" : "máquinas falharam"} até agora.` : ""}
      {a.desde ? ` Começou ${haQuanto(a.desde)}.` : ""}</>
    : <>{a.prontas} de {a.total} {a.total === 1 ? "máquina recebeu" : "máquinas receberam"} a versão.
      {a.falhas > 0 ? ` ${a.falhas} ${a.falhas === 1 ? "falhou" : "falharam"}.` : ""}
      {a.aguardando > 0 ? ` ${a.aguardando} ${a.aguardando === 1 ? "espera" : "esperam"} configuração.` : ""} Resolva ou encerre para fechar a aba.</>;

  return (
    <>
      <Faixa dados={dados} texto={texto}>
        {a.falhas > 0 && (
          <Button onClick={() => void tentar()} disabled={ocupado} data-testid="tentar-de-novo-as-que-falharam">
            <RotateCcw className="h-4 w-4" /> Tentar de novo as que falharam ({a.falhas})
          </Button>
        )}
        {a.tipo === "pendencias" && (
          <Button variant="outline" onClick={() => setEncerrando(true)} disabled={ocupado} data-testid="encerrar-distribuicao">
            <CheckCircle2 className="h-4 w-4" /> Encerrar
          </Button>
        )}
      </Faixa>
      <AcompanharDistribuicao key={versaoDaVista} automationId={automationId} distribuicaoId={id} embutido />
      {encerrando && (
        <Modal open onClose={() => setEncerrando(false)} title="Encerrar esta distribuição?"
          footer={<>
            <Button variant="ghost" onClick={() => setEncerrando(false)}>Voltar</Button>
            <Button onClick={() => void encerrar()} disabled={ocupado} data-testid="confirmar-encerrar"><XCircle className="h-4 w-4" /> Encerrar</Button>
          </>}>
          <p>As máquinas que não receberam a versão continuam com a que tinham. A aba Distribuição fecha; dá para distribuir de novo depois pela aba Técnico.</p>
        </Modal>
      )}
    </>
  );
}
