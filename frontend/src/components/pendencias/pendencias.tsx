"use client";

import Link from "next/link";
import { useState } from "react";
import { Check, CheckCircle2, CircleAlert, Hand, Play } from "lucide-react";

import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { PageTitle } from "@/components/shared/page-title";
import { DecisoesDeFluxo } from "@/components/pendencias/decisoes-de-fluxo";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { haQuanto } from "@/lib/tempo";
import { cn, formatDateTime } from "@/lib/utils";

/*
 * Pendências (13/11/2026): itens que pararam esperando uma pessoa (ex.: rubricas a parametrizar).
 * Depois de resolver, alguém aperta "Continuar processo" (no e-mail ou aqui) e entra na Fila uma
 * execução só com esses itens. Vale uma vez: depois, qualquer caminho mostra quem já continuou.
 */

/** A tabela que a automação mandou com a atenção (ex.: rubricas a parametrizar) e as ações por linha. */
type Tabela = { colunas: Array<{ chave: string; titulo: string }>; linhas: Array<Record<string, unknown>> };
type Acao = { id: string; rotulo: string; lista: string; no_grupo: boolean; feitas: number[] };
type Item = { id: string; item: string; rotulo: string | null; motivo: string | null; situacao: "aguardando" | "continuada" | "substituida" | string;
  desde: string; resolvida_em: string | null; resolvida_via: string | null; resolvida_por: string | null; continuacao_execucao_id: string | null;
  tabela?: Tabela; acoes?: Acao[] };
type Resolucao = { situacao: string; resolvida_em: string | null; resolvida_via: string | null; resolvida_por: string | null;
  continuacao_execucao_id: string | null };
type Situacao = { execucao_id: string; automacao: { id: number; nome: string | null }; avisado_em: string | null; itens: Item[];
  aguardando: number; pode_continuar: boolean; resolucao: Resolucao | null };
type Grupo = { execucao_id: string; automacao: { id: number; nome: string | null }; pode_continuar: boolean; desde: string; itens: Item[] };

function textoDaResolucao(r: Resolucao): string {
  if (r.situacao === "substituida") return `O item rodou de novo em outra execução ${haQuanto(r.resolvida_em)}.`;
  const quem = r.resolvida_por ? ` por ${r.resolvida_por}` : "";
  const via = r.resolvida_via === "email" ? " pelo botão do e-mail" : r.resolvida_via === "portal" ? " pelo Portal" : "";
  return `Este processo já foi continuado ${haQuanto(r.resolvida_em)}${quem}${via}.`;
}

function JaContinuado({ resolucao }: { resolucao: Resolucao }) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl border border-border bg-muted/30 p-5" data-testid="ja-continuado">
      <CheckCircle2 className="h-6 w-6 shrink-0 text-success" />
      <div className="min-w-0 flex-1">
        <p className="text-lg font-semibold text-titulo">{textoDaResolucao(resolucao)}</p>
        <p className="text-sm text-muted-foreground">O botão "Continuar processo" vale uma vez: não há nada para continuar de novo.</p>
      </div>
      {resolucao.continuacao_execucao_id && (
        <Button variant="outline" asChild><Link href={`/execucoes/${resolucao.continuacao_execucao_id}`}>Ver a execução</Link></Button>
      )}
    </div>
  );
}

function ListaDeItens({ itens, execucaoId, mudou }: { itens: Item[]; execucaoId: string; mudou: () => Promise<unknown> }) {
  return (
    <ul className="divide-y divide-border rounded-xl border border-border bg-card" data-testid="itens-da-pendencia">
      {itens.map((i) => (
        <li key={i.id} className="space-y-3 px-4 py-3" data-item={i.item}>
          <div className="flex items-start gap-3">
            {i.situacao === "aguardando" ? <Hand className="mt-0.5 h-5 w-5 shrink-0 text-warning" /> : <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" />}
            <div className="min-w-0 flex-1">
              <p className="font-medium">{i.rotulo ?? i.item} <span className="font-mono text-xs text-muted-foreground">{i.rotulo ? i.item : ""}</span></p>
              <p className="text-sm text-muted-foreground">{i.motivo ?? "precisa de uma pessoa"}</p>
            </div>
            <Badge tone={i.situacao === "aguardando" ? "warning" : "success"}>
              {i.situacao === "aguardando" ? "aguardando" : i.situacao === "substituida" ? "rodou de novo" : "continuado"}
            </Badge>
          </div>
          {i.tabela && i.tabela.linhas.length > 0 && (
            <TabelaDaAtencao item={i} tabela={i.tabela} execucaoId={execucaoId} mudou={mudou}
              acoes={i.situacao === "aguardando" ? i.acoes ?? [] : []} />
          )}
        </li>
      ))}
    </ul>
  );
}

/** As linhas que a automação mandou (ex.: rubricas a parametrizar) e, para quem edita itens, a ação
 *  de cada linha (ex.: "Ignorar"), que grava a linha no cadastro do item. Depois é só continuar. */
function TabelaDaAtencao({ item, tabela, acoes, execucaoId, mudou }: {
  item: Item; tabela: Tabela; acoes: Acao[]; execucaoId: string; mudou: () => Promise<unknown>;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [ocupado, setOcupado] = useState<string | null>(null);

  async function fazer(acao: Acao, linhas?: number[]) {
    const marca = `${acao.id}:${linhas?.join(",") ?? "todas"}`;
    setOcupado(marca);
    try {
      const r = await apiRequest<{ acrescentados: number; ja_estavam: number }>(
        `/pendencias/execucoes/${execucaoId}/itens/${encodeURIComponent(item.item)}/acoes/${encodeURIComponent(acao.id)}`,
        { token, method: "POST", body: JSON.stringify(linhas ? { linhas } : {}) });
      toast({ title: r.acrescentados === 1 ? "1 linha gravada no cadastro" : `${r.acrescentados} linhas gravadas no cadastro`,
        description: "Quando terminar, continue o processo.", kind: "success" });
    } catch (err) {
      toast({ title: "Não foi possível gravar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(null);
      await mudou();
    }
  }

  return (
    <div className="ml-8 space-y-2" data-testid="tabela-da-atencao">
      {acoes.map((a) => {
        const faltam = tabela.linhas.length - a.feitas.length;
        return faltam > 1 ? (
          <div key={a.id} className="flex justify-end">
            <Button size="sm" variant="outline" disabled={ocupado !== null} onClick={() => void fazer(a)}>
              {a.rotulo} todas ({faltam})
            </Button>
          </div>
        ) : null;
      })}
      <div className="max-h-80 overflow-auto rounded-lg border border-border">
        <table className="w-full text-sm">
          <thead className="sticky top-0 bg-muted text-left text-xs font-bold uppercase tracking-[0.12em] text-muted-foreground">
            <tr>
              {tabela.colunas.map((c) => <th key={c.chave} className="px-3 py-2">{c.titulo}</th>)}
              {acoes.length > 0 && <th className="px-3 py-2" />}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {tabela.linhas.map((linha, n) => (
              <tr key={n}>
                {tabela.colunas.map((c, k) => (
                  <td key={c.chave} className={cn("px-3 py-2", k === 0 && "tabular font-medium text-titulo")}>{String(linha[c.chave] ?? "")}</td>
                ))}
                {acoes.length > 0 && (
                  <td className="px-3 py-1.5 text-right">
                    <div className="flex justify-end gap-2">
                      {acoes.map((a) => a.feitas.includes(n) ? (
                        <span key={a.id} className="inline-flex items-center gap-1 text-sm text-success"><Check className="h-4 w-4" /> no cadastro</span>
                      ) : (
                        <Button key={a.id} size="sm" variant="outline" disabled={ocupado !== null} onClick={() => void fazer(a, [n])}>
                          {ocupado === `${a.id}:${n}` ? "Gravando..." : a.rotulo}
                        </Button>
                      ))}
                    </div>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function useContinuar(aoTerminar: () => Promise<unknown>) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [ocupado, setOcupado] = useState(false);
  const [feito, setFeito] = useState<{ execucao_id: string; itens: string[] } | null>(null);

  async function continuar(caminho: string, corpo?: unknown) {
    setOcupado(true);
    try {
      const r = await apiRequest<{ execucao_id: string; itens: string[] }>(caminho, { token, method: "POST",
        body: corpo === undefined ? undefined : JSON.stringify(corpo) });
      setFeito(r);
      toast({ title: "Processo continuado: entrou na fila", kind: "success" });
    } catch (err) {
      toast({ title: "Não foi possível continuar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(false);
      await aoTerminar();
    }
  }
  return { continuar, ocupado, feito };
}

function Continuado({ feito }: { feito: { execucao_id: string; itens: string[] } }) {
  return (
    <div className="flex flex-wrap items-center gap-3 rounded-xl border border-success/30 bg-success/5 p-5" data-testid="continuado">
      <CheckCircle2 className="h-6 w-6 shrink-0 text-success" />
      <p className="min-w-0 flex-1 text-lg font-semibold text-titulo">
        Processo continuado: {feito.itens.length} {feito.itens.length === 1 ? "item entrou" : "itens entraram"} na fila.
      </p>
      <Button asChild><Link href={`/execucoes/${feito.execucao_id}`}>Acompanhar</Link></Button>
    </div>
  );
}

/** Onde o botão "Continuar processo" do e-mail leva (com login). */
export function PaginaDoAviso({ avisoId }: { avisoId: string }) {
  const dados = useApi<Situacao>(`/pendencias/avisos/${avisoId}`);
  const { continuar, ocupado, feito } = useContinuar(dados.refetch);
  const s = dados.data;
  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageTitle eyebrow="Pendência" title={s ? `${s.automacao.nome ?? "Automação"} precisa de você` : "Pendência"}
        description={s?.avisado_em ? `Aviso enviado ${haQuanto(s.avisado_em)} (${formatDateTime(s.avisado_em)}).` : undefined} />
      {dados.error ? <ErrorState message={dados.error} onRetry={dados.refetch} /> : !s ? <div className="skeleton h-48 rounded-xl" /> : (
        <>
          {feito ? <Continuado feito={feito} /> : s.resolucao && !s.aguardando ? <JaContinuado resolucao={s.resolucao} /> : (
            <div className="flex flex-wrap items-center gap-4 rounded-xl border border-warning/40 bg-warning/5 p-5">
              <CircleAlert className="h-6 w-6 shrink-0 text-warning" />
              <p className="min-w-0 flex-1 text-base">
                Resolveu o que faltava? Continue o processo: {s.aguardando === 1 ? "o item entra" : `os ${s.aguardando} itens entram`} na fila de novo.
              </p>
              {s.pode_continuar ? (
                <Button size="lg" disabled={ocupado} onClick={() => void continuar(`/pendencias/avisos/${avisoId}/continuar`)}>
                  <Play className="h-5 w-5" /> {ocupado ? "Continuando..." : "Continuar processo"}
                </Button>
              ) : <p className="text-sm text-muted-foreground">Você não pode executar esta automação: peça a quem pode.</p>}
            </div>
          )}
          <ListaDeItens itens={s.itens} execucaoId={s.execucao_id} mudou={dados.refetch} />
          <p className="text-sm text-muted-foreground">
            <Link href={`/execucoes/${s.execucao_id}`} className="text-primary hover:underline">Ver a execução que parou</Link>
          </p>
        </>
      )}
    </div>
  );
}

/** Todas as pendências aguardando, por execução. */
export function PaginaDePendencias() {
  const dados = useApi<{ execucoes: Grupo[] }>("/pendencias");
  const { continuar, ocupado, feito } = useContinuar(dados.refetch);
  const grupos = Array.isArray(dados.data?.execucoes) ? dados.data.execucoes : [];
  return (
    <div className="space-y-6">
      <PageTitle eyebrow="Monitorar" title="Pendências"
        description="Itens que pararam esperando uma pessoa. Depois de resolver, continue o processo: só esses itens entram na fila." />
      {feito && <Continuado feito={feito} />}
      <DecisoesDeFluxo />
      {dados.error ? <ErrorState message={dados.error} onRetry={dados.refetch} /> : !dados.data ? <div className="skeleton h-48 rounded-xl" /> :
        grupos.length === 0 ? <EmptyState icon={CheckCircle2} title="Nenhum item aguardando" description="Quando um item parar esperando uma pessoa, ele aparece aqui." /> : (
          <div className="space-y-4" data-testid="lista-de-pendencias">
            {grupos.map((g) => (
              <section key={g.execucao_id} className="space-y-3 rounded-xl border border-border bg-card p-5 shadow-sm" data-execucao={g.execucao_id}>
                <div className="flex flex-wrap items-center justify-between gap-3">
                  <div>
                    <h2 className="text-lg font-semibold text-titulo">{g.automacao.nome ?? "Automação"}</h2>
                    <p className="text-sm text-muted-foreground">
                      {g.itens.length} {g.itens.length === 1 ? "item aguardando" : "itens aguardando"} · desde {haQuanto(g.desde)} ·{" "}
                      <Link href={`/execucoes/${g.execucao_id}`} className="text-primary hover:underline">ver execução</Link>
                    </p>
                  </div>
                  {g.pode_continuar && (
                    <Button disabled={ocupado} onClick={() => void continuar(`/pendencias/execucoes/${g.execucao_id}/continuar`, {})}>
                      <Play className="h-4 w-4" /> Continuar processo
                    </Button>
                  )}
                </div>
                <ListaDeItens itens={g.itens} execucaoId={g.execucao_id} mudou={dados.refetch} />
              </section>
            ))}
          </div>
        )}
    </div>
  );
}

/** Na tela da execução: os itens aguardando e o botão. */
export function PendenciasDaExecucao({ execucaoId }: { execucaoId: string }) {
  const dados = useApi<Situacao>(`/pendencias/execucoes/${execucaoId}`);
  const { continuar, ocupado, feito } = useContinuar(dados.refetch);
  const s = dados.data;
  if (feito) return <Continuado feito={feito} />;
  if (!s || !Array.isArray(s.itens) || !s.aguardando) return null;
  return (
    <div className={cn("flex flex-wrap items-center gap-4 rounded-xl border border-warning/40 bg-warning/5 p-4")} data-testid="pendencias-da-execucao">
      <Hand className="h-5 w-5 shrink-0 text-warning" />
      <p className="min-w-0 flex-1">
        <b>{s.aguardando} {s.aguardando === 1 ? "item aguardando" : "itens aguardando"} uma pessoa</b>{" "}
        <span className="text-muted-foreground">({s.itens.filter((i) => i.situacao === "aguardando").map((i) => i.rotulo ?? i.item).join(", ")})</span>
      </p>
      {s.pode_continuar && (
        <Button size="sm" disabled={ocupado} onClick={() => void continuar(`/pendencias/execucoes/${execucaoId}/continuar`, {})}>
          <Play className="h-4 w-4" /> Continuar processo
        </Button>
      )}
    </div>
  );
}
