"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Hand, Monitor, Square } from "lucide-react";

import { ImagemDoPasso } from "@/components/acompanhar/imagem-do-passo";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest, ErroDaApi } from "@/lib/api";
import { haQuanto } from "@/lib/tempo";

/*
 * ADR-094 (22/12/2026): a automação espera uma pessoa na máquina agora (ex.: CAPTCHA no gov.br). Aparece aqui na hora,
 * com o print, o que fazer, a máquina e quanto falta para a execução ser encerrada. Some sozinha quando alguém
 * resolve na máquina, quando a execução termina ou quando o prazo acaba. Relida a cada 5 s, à parte do resto da página
 * (que não se atualiza sozinha, para não perder o que está sendo preenchido nos formulários).
 */

export type EsperaPorPessoa = {
  id: string;
  execucao_id: string;
  automacao: { id: number; nome: string | null };
  maquina: string | null;
  item: string | null;
  item_rotulo: string | null;
  motivo: string;
  orientacao: string | null;
  prazo_s: number;
  desde: string;
  vence_em: string;
  imagem_id: string | null;
  pode_parar: boolean;
};

/** "9:41" até o prazo (minutos:segundos); "0:00" quando passou. */
export function faltam(venceEm: string, agora: number): string {
  const s = Math.max(0, Math.floor((new Date(venceEm).getTime() - agora) / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

function useAgora(): number {
  const [agora, setAgora] = useState(() => Date.now());
  useEffect(() => {
    const t = window.setInterval(() => setAgora(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, []);
  return agora;
}

function Cartao({ e, agora, depois }: { e: EsperaPorPessoa; agora: number; depois: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [parando, setParando] = useState(false);
  const restante = faltam(e.vence_em, agora);
  const acabando = new Date(e.vence_em).getTime() - agora < 120_000;
  async function parar() {
    setParando(true);
    try {
      await apiRequest(`/fila/execucoes/${encodeURIComponent(e.execucao_id)}/parar`, {
        method: "POST", token, body: JSON.stringify({ modo: "agora", motivo: `Parada em Pendências: ${e.motivo}`.slice(0, 300) }) });
      toast({ title: "Execução parada", kind: "success" });
      depois();
    } catch (erro) {
      toast({ title: "Não deu para parar", description: erro instanceof ErroDaApi ? erro.message : String(erro), kind: "error" });
    } finally {
      setParando(false);
    }
  }
  return (
    <article className="grid gap-4 rounded-xl border-2 border-warning/60 bg-warning/5 p-5 md:grid-cols-[minmax(0,1fr)_280px]" data-espera={e.id}>
      <div className="min-w-0 space-y-3">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
          <h3 className="text-xl font-semibold text-titulo">{e.automacao.nome ?? "Automação"}</h3>
          <span className="text-sm text-muted-foreground">{haQuanto(e.desde) === "agora" ? "pediu agora" : `esperando ${haQuanto(e.desde)}`}</span>
        </div>
        <p className="text-lg"><b>{e.motivo}</b></p>
        {e.orientacao && <p className="text-base">{e.orientacao}</p>}
        <p className="flex flex-wrap items-center gap-x-4 gap-y-1 text-sm text-muted-foreground">
          {e.maquina && <span className="inline-flex items-center gap-1.5"><Monitor className="h-4 w-4" /> Na máquina <b className="text-foreground">{e.maquina}</b></span>}
          {e.item && <span>Item {e.item_rotulo ?? e.item}</span>}
          <Link href={`/execucoes/${e.execucao_id}`} className="text-primary hover:underline">ver execução</Link>
        </p>
        <div className={acabando ? "text-destructive" : "text-warning"}>
          <span className="text-3xl font-semibold tabular-nums" data-testid="tempo-restante">{restante}</span>{" "}
          <span className="text-sm">para resolver. Depois disso a execução é encerrada.</span>
        </div>
        {e.pode_parar && (
          <Button size="sm" variant="outline" disabled={parando} onClick={() => void parar()}>
            <Square className="h-4 w-4" /> Parar a execução agora
          </Button>
        )}
      </div>
      {e.imagem_id ? (
        <ImagemDoPasso execucao={e.execucao_id} imagem={e.imagem_id} tamanho="media" alt={`Tela: ${e.motivo}`}
          className="w-full rounded-lg border border-border" />
      ) : null}
    </article>
  );
}

/** O bloco do topo de Pendências: o que espera uma pessoa na máquina neste momento. Sem nada esperando, não aparece. */
export function EsperandoAgora() {
  const dados = useApi<{ agora: EsperaPorPessoa[] }>("/pendencias/agora", { pollMs: 5000 });
  const agora = useAgora();
  const lista = Array.isArray(dados.data?.agora) ? dados.data.agora : [];
  if (lista.length === 0) return null;
  return (
    <section className="space-y-3" data-testid="esperando-agora" aria-live="polite">
      <h2 className="flex items-center gap-2 text-lg font-semibold text-titulo">
        <Hand className="h-5 w-5 text-warning" /> Esperando você agora, na máquina
      </h2>
      {lista.map((e) => <Cartao key={e.id} e={e} agora={agora} depois={dados.refetch} />)}
    </section>
  );
}
