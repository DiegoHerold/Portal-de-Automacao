"use client";

import { useState } from "react";
import { AlertTriangle, Check, X } from "lucide-react";

import { AprovarAgent } from "@/components/maquinas/aprovar-agent";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { CAMINHO_DOS_PEDIDOS, recusarCadastro, type ListaDePedidos, type Maquina, type PedidoDeCadastro } from "@/lib/maquinas-api";
import { identidadeMeta } from "@/lib/status";
import { daquiA, haQuanto } from "@/lib/tempo";

/**
 * Pedidos de cadastro de Agents esperando aprovação. Só para quem gerencia máquinas (quem chama
 * este componente já conferiu); some quando não há pedido.
 */
export function PedidosDeCadastro({ maquinas, mudou }: { maquinas: Maquina[]; mudou: () => void }) {
  const { toast } = useToast();
  const lista = useApi<ListaDePedidos>(CAMINHO_DOS_PEDIDOS, { pollMs: 15000 });
  const [aprovando, setAprovando] = useState<PedidoDeCadastro | null>(null);
  const [recusando, setRecusando] = useState<PedidoDeCadastro | null>(null);
  const pedidos = (lista.data?.cadastros ?? []).filter((p) => p.status === "pendente");

  if (lista.error && !lista.data) {
    return (
      <p role="alert" className="flex items-center gap-2 rounded-xl border border-warning/40 bg-warning/10 px-5 py-3 text-sm">
        <AlertTriangle className="h-4 w-4 shrink-0 text-warning" />
        Não deu para ler os pedidos de cadastro de Agents: {lista.error}
        <Button size="sm" variant="ghost" onClick={() => void lista.refetch()}>Tentar de novo</Button>
      </p>
    );
  }
  if (pedidos.length === 0) return null;

  return (
    <section className="space-y-3" data-testid="pedidos-de-cadastro">
      <div>
        <h2 className="titulo-condensado text-2xl">Pedidos de cadastro <span className="tabular text-muted-foreground">({pedidos.length})</span></h2>
        <p className="text-base text-muted-foreground">Máquinas que instalaram o Agent e esperam aprovação. Confira o código na tela da máquina antes de aprovar.</p>
      </div>
      <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm">
        {pedidos.map((p) => {
          const selo = identidadeMeta(p.identidade);
          return (
            <li key={p.id} data-testid="pedido-de-cadastro" data-pedido={p.nome_maquina}
              className="flex flex-wrap items-center justify-between gap-x-8 gap-y-4 px-5 py-4">
              <div className="min-w-0 space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <p className="text-xl font-semibold text-titulo">{p.nome_maquina}</p>
                  <Badge tone={selo.tone} title={selo.description}><selo.icon className="h-3.5 w-3.5" /> {selo.label}</Badge>
                  {p.maquina_anterior && (
                    <Badge tone="info" title={`Esta máquina já esteve no Portal como ${p.maquina_anterior.nome} e pediu o cadastro de novo.`}>
                      Cadastro de novo
                    </Badge>
                  )}
                  {p.nome_repetido && p.maquina_anterior?.nome.trim().toLowerCase() !== p.nome_maquina.trim().toLowerCase() && (
                    <Badge tone="warning" title="Já existe uma máquina, um Agent ou outro pedido com este nome. Confira se é a mesma máquina.">
                      Nome repetido
                    </Badge>
                  )}
                </div>
                <p className="text-sm text-muted-foreground">
                  {[p.hostname, p.versao && `Agent ${p.versao}`, p.ip && `IP ${p.ip}`, p.pedido_em && `pediu ${haQuanto(p.pedido_em)}`,
                    p.expira_em && `vence ${daquiA(p.expira_em)}`].filter(Boolean).join(" · ")}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-6">
                <div className="text-right">
                  <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Código de conferência</p>
                  <p className="tabular text-2xl font-semibold tracking-[0.15em] text-titulo" data-testid="codigo-de-conferencia">{p.codigo_conferencia}</p>
                </div>
                <div className="flex gap-2">
                  <Button variant="ghost" onClick={() => setRecusando(p)} aria-label={`Recusar ${p.nome_maquina}`}>
                    <X className="h-4 w-4" /> Recusar
                  </Button>
                  <Button onClick={() => setAprovando(p)} aria-label={`Aprovar ${p.nome_maquina}`}>
                    <Check className="h-4 w-4" /> Aprovar
                  </Button>
                </div>
              </div>
            </li>
          );
        })}
      </ul>

      {aprovando && (
        <AprovarAgent pedido={aprovando} maquinas={maquinas} fechar={() => setAprovando(null)}
          conflito={() => { void lista.refetch(); mudou(); }}
          aprovado={(r) => {
            setAprovando(null);
            toast({ title: `Agent aprovado na máquina ${r.maquina.nome}`, description: "Ele conecta sozinho na próxima tentativa.", kind: "success" });
            void lista.refetch();
            mudou();
          }} />
      )}
      {recusando && (
        <RecusarPedido pedido={recusando} fechar={() => setRecusando(null)}
          recusado={() => {
            toast({ title: `Pedido de ${recusando.nome_maquina} recusado`, kind: "success" });
            setRecusando(null);
            void lista.refetch();
          }} />
      )}
    </section>
  );
}

function RecusarPedido({ pedido, fechar, recusado }: { pedido: PedidoDeCadastro; fechar: () => void; recusado: () => void }) {
  const { token } = useAuth();
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function recusar() {
    setEnviando(true);
    setErro(null);
    try {
      await recusarCadastro(token, pedido.id, motivo);
      recusado();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Erro na comunicação com o Portal.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={`Recusar o pedido de ${pedido.nome_maquina}?`}
      description="A máquina não entra no Portal. Para tentar de novo, alguém nela usa Pedir cadastro de novo na janela do Portal Biason."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button variant="destructive" onClick={() => void recusar()} disabled={enviando}>{enviando ? "Recusando…" : "Recusar pedido"}</Button>
      </>}>
      <div className="space-y-3" data-testid="recusar-pedido">
        <label className="block space-y-1.5">
          <span className="text-sm font-medium">Motivo <span className="font-normal text-muted-foreground">(opcional, fica na auditoria)</span></span>
          <Textarea rows={2} value={motivo} onChange={(e) => setMotivo(e.target.value)} aria-label="Motivo da recusa" maxLength={500} />
        </label>
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </Modal>
  );
}
