"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { AlertTriangle, Ban, Check, CheckCircle2, CircleAlert, Hand, Play, Save, Search } from "lucide-react";

import {
  CabecalhoDoFormulario, CampoDaLinha, linhaResolvida, type ErrosDoItem, type Formulario, type RespostasDoItem, type Valor,
} from "@/components/pendencias/formulario-da-pendencia";

import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { PageTitle } from "@/components/shared/page-title";
import { DecisoesDeFluxo } from "@/components/pendencias/decisoes-de-fluxo";
import { EsperandoAgora } from "@/components/pendencias/esperando-agora";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest, ErroDaApi } from "@/lib/api";
import { haQuanto } from "@/lib/tempo";
import { cn, formatDateTime } from "@/lib/utils";

/*
 * Pendências (13/11/2026): itens que pararam esperando uma pessoa (ex.: rubricas a parametrizar).
 * Depois de resolver, alguém aperta "Continuar processo" (no e-mail ou aqui) e entra na Fila uma
 * execução só com esses itens. Vale uma vez: depois, qualquer caminho mostra quem já continuou.
 * ADR-080 (17/12/2026): a automação pode mandar um formulário (o que preencher em cada linha, com as opções dela); a
 * tela o desenha, guarda o rascunho (Salvar), confere e continua (Continuar processo) ou encerra (Cancelar).
 */

/** A tabela que a automação mandou com a atenção (ex.: rubricas a parametrizar) e as ações por linha. */
type Tabela = { colunas: Array<{ chave: string; titulo: string }>; linhas: Array<Record<string, unknown>> };
type Acao = { id: string; rotulo: string; lista: string; no_grupo: boolean; feitas: number[] };
type Item = { id: string; item: string; rotulo: string | null; motivo: string | null; situacao: "aguardando" | "continuada" | "substituida" | string;
  desde: string; resolvida_em: string | null; resolvida_via: string | null; resolvida_por: string | null; continuacao_execucao_id: string | null;
  tabela?: Tabela; acoes?: Acao[];
  /** A automação ofereceu ações (ex.: Ignorar), mas não estão disponíveis para esta pessoa: o porquê e o que fazer. */
  acoes_indisponiveis?: string;
  /** ADR-080: o que a pessoa preenche em cada linha, e o rascunho guardado. */
  formulario?: Formulario; respostas?: RespostasDoItem; respostas_por?: string | null; respostas_em?: string | null;
  motivo_do_cancelamento?: string | null };
type Resolucao = { situacao: string; resolvida_em: string | null; resolvida_via: string | null; resolvida_por: string | null;
  continuacao_execucao_id: string | null };
type Situacao = { execucao_id: string; automacao: { id: number; nome: string | null }; avisado_em: string | null; itens: Item[];
  aguardando: number; pode_continuar: boolean; pode_cancelar?: boolean; resolucao: Resolucao | null };
type Grupo = { execucao_id: string; automacao: { id: number; nome: string | null }; pode_continuar: boolean; pode_cancelar?: boolean;
  desde: string; itens: Item[] };

/** As respostas em edição nesta tela: o rascunho guardado, o que a pessoa mudou e os erros do Portal, por item. */
type Edicao = {
  respostas: (item: Item) => RespostasDoItem;
  erros: Record<string, ErrosDoItem>;
  mudou: boolean;
  trocar: (item: Item, linhas: number[], campo: string, valor: Valor) => void;
};

function useEdicao(execucaoId: string, itens: Item[], depois: () => Promise<unknown>) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [mudadas, setMudadas] = useState<Record<string, RespostasDoItem>>({});
  const [erros, setErros] = useState<Record<string, ErrosDoItem>>({});
  const [salvando, setSalvando] = useState(false);
  const comFormulario = itens.filter((i) => i.formulario?.campos.length && i.situacao === "aguardando");
  const respostas = useCallback((i: Item) => mudadas[i.item] ?? i.respostas ?? {}, [mudadas]);
  const mudou = Object.keys(mudadas).length > 0;

  // Sair da página com respostas não salvas: o navegador pergunta.
  useEffect(() => {
    if (!mudou) return;
    const avisar = (e: BeforeUnloadEvent) => { e.preventDefault(); e.returnValue = ""; };
    window.addEventListener("beforeunload", avisar);
    return () => window.removeEventListener("beforeunload", avisar);
  }, [mudou]);

  function trocar(item: Item, linhas: number[], campo: string, valor: Valor) {
    setMudadas((atuais) => {
      const dele: RespostasDoItem = { ...(atuais[item.item] ?? item.respostas ?? {}) };
      for (const n of linhas) dele[String(n)] = { ...(dele[String(n)] ?? {}), [campo]: valor };
      return { ...atuais, [item.item]: dele };
    });
    setErros((atuais) => {
      if (!atuais[item.item]) return atuais;
      const dele = { ...atuais[item.item] };
      for (const n of linhas) {
        const resto = Object.fromEntries(Object.entries(dele[String(n)] ?? {}).filter(([k]) => k !== campo));
        if (Object.keys(resto).length) dele[String(n)] = resto;
        else delete dele[String(n)];
      }
      return { ...atuais, [item.item]: dele };
    });
  }

  /** O que vai para o Portal: sem os campos vazios. */
  function enviar(i: Item): RespostasDoItem {
    const saida: RespostasDoItem = {};
    for (const [linha, valores] of Object.entries(respostas(i))) {
      const cheios = Object.fromEntries(Object.entries(valores).filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && !v.length)));
      if (Object.keys(cheios).length) saida[linha] = cheios;
    }
    return saida;
  }

  function errosDoPortal(err: unknown): boolean {
    const doErro = err instanceof ErroDaApi ? (err.dados?.error as { details?: { erros?: Record<string, ErrosDoItem> } } | undefined) : undefined;
    const detalhes = doErro?.details?.erros;
    if (!detalhes) return false;
    setErros(detalhes);
    const linhas = Object.values(detalhes).reduce((n, e) => n + Object.keys(e).length, 0);
    toast({ title: "Falta corrigir", kind: "error",
      description: `${linhas} ${linhas === 1 ? "linha precisa" : "linhas precisam"} de atenção: veja os campos marcados.` });
    return true;
  }

  async function salvar() {
    setSalvando(true);
    try {
      for (const i of comFormulario.filter((x) => mudadas[x.item])) {
        await apiRequest(`/pendencias/execucoes/${execucaoId}/itens/${encodeURIComponent(i.item)}/respostas`,
          { token, method: "PUT", body: JSON.stringify({ respostas: enviar(i) }) });
      }
      setMudadas({});
      setErros({});
      toast({ title: "Rascunho salvo", description: "Nada foi gravado no cadastro nem entrou na fila ainda.", kind: "success" });
      await depois();
    } catch (err) {
      if (!errosDoPortal(err)) toast({ title: "Não foi possível salvar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setSalvando(false);
    }
  }

  function corpoDeContinuar() {
    return comFormulario.length ? { respostas: Object.fromEntries(comFormulario.map((i) => [i.item, enviar(i)])) } : {};
  }

  const edicao: Edicao = { respostas, erros, mudou, trocar };
  return { edicao, salvar, salvando, corpoDeContinuar, errosDoPortal, temFormulario: comFormulario.length > 0,
    limpar: () => { setMudadas({}); setErros({}); } };
}

function textoDaResolucao(r: Resolucao): string {
  if (r.situacao === "cancelada") return `Cancelada ${haQuanto(r.resolvida_em)}${r.resolvida_por ? ` por ${r.resolvida_por}` : ""}: os itens não voltaram para a fila.`;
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
        {resolucao.situacao !== "cancelada" && (
          <p className="text-sm text-muted-foreground">O botão "Continuar processo" vale uma vez: não há nada para continuar de novo.</p>
        )}
      </div>
      {resolucao.continuacao_execucao_id && (
        <Button variant="outline" asChild><Link href={`/execucoes/${resolucao.continuacao_execucao_id}`}>Ver a execução</Link></Button>
      )}
    </div>
  );
}

const SITUACAO_DO_ITEM: Record<string, { rotulo: string; tom: "warning" | "success" | "neutral" }> = {
  aguardando: { rotulo: "aguardando", tom: "warning" }, continuada: { rotulo: "continuado", tom: "success" },
  substituida: { rotulo: "rodou de novo", tom: "success" }, cancelada: { rotulo: "cancelado", tom: "neutral" },
};

function ListaDeItens({ itens, execucaoId, mudou, edicao }: {
  itens: Item[]; execucaoId: string; mudou: () => Promise<unknown>; edicao?: Edicao;
}) {
  return (
    <ul className="divide-y divide-border rounded-xl border border-border bg-card" data-testid="itens-da-pendencia">
      {itens.map((i) => {
        const situacao = SITUACAO_DO_ITEM[i.situacao] ?? { rotulo: i.situacao, tom: "neutral" as const };
        const ativa = i.situacao === "aguardando";
        const linhas = i.tabela?.linhas ?? [];
        const ignoradas = new Set((i.acoes ?? []).flatMap((a) => a.feitas));
        const resolvidas = i.formulario?.campos.length && edicao
          ? linhas.filter((_, n) => linhaResolvida(i.formulario!, edicao.respostas(i), n, ignoradas.has(n))).length : 0;
        return (
          <li key={i.id} className="space-y-3 px-4 py-3" data-item={i.item}>
            <div className="flex items-start gap-3">
              {ativa ? <Hand className="mt-0.5 h-5 w-5 shrink-0 text-warning" /> : i.situacao === "cancelada"
                ? <Ban className="mt-0.5 h-5 w-5 shrink-0 text-muted-foreground" /> : <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" />}
              <div className="min-w-0 flex-1">
                <p className="font-medium">{i.rotulo ?? i.item} <span className="font-mono text-xs text-muted-foreground">{i.rotulo ? i.item : ""}</span></p>
                <p className="text-sm text-muted-foreground">{i.motivo ?? "precisa de uma pessoa"}</p>
                {i.situacao === "cancelada" && i.motivo_do_cancelamento && <p className="text-sm">Motivo: {i.motivo_do_cancelamento}</p>}
              </div>
              <Badge tone={situacao.tom}>{situacao.rotulo}</Badge>
            </div>
            {ativa && i.formulario && edicao && <CabecalhoDoFormulario f={i.formulario} resolvidas={resolvidas} total={linhas.length} />}
            {ativa && i.acoes_indisponiveis && (
              <p className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm" role="status"
                data-testid="acoes-indisponiveis">
                <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden /> <span>{i.acoes_indisponiveis}</span>
              </p>
            )}
            {i.tabela && linhas.length > 0 && (
              <TabelaDaAtencao item={i} tabela={i.tabela} execucaoId={execucaoId} mudou={mudou}
                acoes={ativa ? i.acoes ?? [] : []} edicao={ativa ? edicao : undefined} />
            )}
            {ativa && i.respostas_em && !edicao?.mudou && (
              <p className="text-xs text-muted-foreground" data-testid="rascunho-salvo">
                Rascunho salvo {haQuanto(i.respostas_em)}{i.respostas_por ? ` por ${i.respostas_por}` : ""}.
              </p>
            )}
          </li>
        );
      })}
    </ul>
  );
}

/** As linhas que a automação mandou (ex.: rubricas a parametrizar) e, para quem edita itens, a ação
 *  de cada linha (ex.: "Ignorar"), que grava a linha no cadastro do item. Depois é só continuar. */
function TabelaDaAtencao({ item, tabela, acoes, execucaoId, mudou, edicao }: {
  item: Item; tabela: Tabela; acoes: Acao[]; execucaoId: string; mudou: () => Promise<unknown>; edicao?: Edicao;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [marcadas, setMarcadas] = useState<Set<number>>(new Set());
  const [busca, setBusca] = useState("");
  const [soOQueFalta, setSoOQueFalta] = useState(false);
  const campos = edicao && item.formulario ? item.formulario.campos : [];
  const ignoradas = useMemo(() => new Set(acoes.flatMap((a) => a.feitas)), [acoes]);
  const respostas = edicao?.respostas(item) ?? {};
  const erros = edicao?.erros[item.item] ?? {};
  const muitas = tabela.linhas.length > 10;
  const lote = acoes.length > 0 && tabela.linhas.length > 1;
  const nomeDaLinha = (linha: Record<string, unknown>, n: number) => String(linha[tabela.colunas[0]?.chave ?? ""] ?? n + 1);

  const termo = busca.trim().toLowerCase();
  const visiveis = tabela.linhas.map((linha, n) => ({ linha, n })).filter(({ linha, n }) =>
    (!termo || tabela.colunas.some((c) => String(linha[c.chave] ?? "").toLowerCase().includes(termo)))
    && (!soOQueFalta || !item.formulario || !linhaResolvida(item.formulario, respostas, n, ignoradas.has(n)) || Boolean(erros[String(n)])));
  const selecionaveis = visiveis.filter(({ n }) => !acoes.every((a) => a.feitas.includes(n)));

  async function fazer(acao: Acao, linhas?: number[]) {
    const marca = `${acao.id}:${linhas?.length === 1 ? linhas[0] : linhas ? "lote" : "todas"}`;
    setOcupado(marca);
    try {
      const r = await apiRequest<{ acrescentados: number; ja_estavam: number }>(
        `/pendencias/execucoes/${execucaoId}/itens/${encodeURIComponent(item.item)}/acoes/${encodeURIComponent(acao.id)}`,
        { token, method: "POST", body: JSON.stringify(linhas ? { linhas } : {}) });
      toast({ title: r.acrescentados === 1 ? "1 linha gravada no cadastro" : `${r.acrescentados} linhas gravadas no cadastro`,
        description: "Quando terminar, continue o processo.", kind: "success" });
      setMarcadas(new Set());
    } catch (err) {
      toast({ title: "Não foi possível gravar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(null);
      await mudou();
    }
  }

  return (
    <div className="space-y-2 sm:ml-8" data-testid="tabela-da-atencao">
      {(muitas || lote || campos.length > 0) && (
        <div className="flex flex-wrap items-center gap-2">
          {muitas && (
            <div className="relative min-w-[12rem] flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <Input className="h-9 pl-8" value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar nas linhas" aria-label="Buscar nas linhas" />
            </div>
          )}
          {campos.length > 0 && tabela.linhas.length > 1 && (
            <label className="flex items-center gap-1.5 text-sm">
              <input type="checkbox" className="h-4 w-4 accent-primary" checked={soOQueFalta} onChange={(e) => setSoOQueFalta(e.target.checked)} /> Só o que falta
            </label>
          )}
          <span className="flex-1" />
          {acoes.map((a) => {
            const faltam = tabela.linhas.length - a.feitas.length;
            const escolhidas = [...marcadas].filter((n) => !a.feitas.includes(n));
            if (escolhidas.length > 0) {
              return (
                <Button key={a.id} size="sm" variant="outline" disabled={ocupado !== null} onClick={() => void fazer(a, escolhidas)} data-testid={`lote-${a.id}`}>
                  {a.rotulo} {escolhidas.length} {escolhidas.length === 1 ? "marcada" : "marcadas"}
                </Button>
              );
            }
            return faltam > 1 ? (
              <Button key={a.id} size="sm" variant="outline" disabled={ocupado !== null} onClick={() => void fazer(a)}>
                {a.rotulo} todas ({faltam})
              </Button>
            ) : null;
          })}
        </div>
      )}
      <div className={cn("overflow-auto rounded-lg border border-border", campos.length ? "max-h-[36rem]" : "max-h-80")}>
        <table className="w-full text-sm">
          <thead className="sticky top-0 z-10 bg-muted text-left text-xs font-bold uppercase tracking-[0.12em] text-muted-foreground">
            <tr>
              {lote && (
                <th className="w-8 px-3 py-2">
                  <input type="checkbox" aria-label="Marcar todas as linhas" className="h-4 w-4 accent-primary"
                    checked={selecionaveis.length > 0 && selecionaveis.every(({ n }) => marcadas.has(n))}
                    onChange={(e) => setMarcadas(new Set(e.target.checked ? selecionaveis.map(({ n }) => n) : []))} />
                </th>
              )}
              {tabela.colunas.map((c) => <th key={c.chave} className="px-3 py-2">{c.titulo}</th>)}
              {campos.map((c) => <th key={c.chave} className="px-3 py-2">{c.titulo}{c.obrigatorio ? <span className="text-destructive"> *</span> : null}</th>)}
              {acoes.length > 0 && <th className="px-3 py-2" />}
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {visiveis.map(({ linha, n }) => {
              const ignorada = ignoradas.has(n);
              const resolvida = campos.length > 0 && item.formulario ? linhaResolvida(item.formulario, respostas, n, ignorada) : false;
              const erro = erros[String(n)];
              return (
                <tr key={n} data-linha={n} data-resolvida={campos.length ? (resolvida ? "sim" : "nao") : undefined}
                  className={cn(erro ? "bg-destructive/5" : resolvida && "bg-success/5")}>
                  {lote && (
                    <td className="px-3 py-2">
                      <input type="checkbox" className="h-4 w-4 accent-primary" checked={marcadas.has(n)} disabled={acoes.every((a) => a.feitas.includes(n))}
                        aria-label={`Marcar ${nomeDaLinha(linha, n)}`}
                        onChange={(e) => setMarcadas((a) => {
                          const b = new Set(a);
                          if (e.target.checked) b.add(n);
                          else b.delete(n);
                          return b;
                        })} />
                    </td>
                  )}
                  {tabela.colunas.map((c, k) => (
                    <td key={c.chave} className={cn("px-3 py-2", k === 0 && "tabular font-medium text-titulo")}>{String(linha[c.chave] ?? "")}</td>
                  ))}
                  {campos.map((c) => (
                    <td key={c.chave} className="px-3 py-2 align-top">
                      <CampoDaLinha campo={c} valor={respostas[String(n)]?.[c.chave]} erro={erro?.[c.chave]} desabilitado={ignorada}
                        sugestao={c.sugestao_de ? linha[c.sugestao_de] : undefined} rotulo={`${c.titulo}: ${nomeDaLinha(linha, n)}`}
                        onValor={(v) => edicao?.trocar(item, [n], c.chave, v)} />
                    </td>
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
              );
            })}
            {visiveis.length === 0 && (
              <tr>
                <td className="px-3 py-3 text-muted-foreground" colSpan={tabela.colunas.length + campos.length + 2}>
                  {soOQueFalta ? "Nada falta nestas linhas." : "Nada com essa busca."}
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function useContinuar(aoTerminar: () => Promise<unknown>, errosDoPortal?: (err: unknown) => boolean) {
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
      await aoTerminar();
    } catch (err) {
      // Faltou preencher: os campos ficam marcados e nada do que a pessoa digitou se perde.
      if (errosDoPortal?.(err)) return;
      toast({ title: "Não foi possível continuar", description: err instanceof Error ? err.message : undefined, kind: "error" });
      await aoTerminar();
    } finally {
      setOcupado(false);
    }
  }
  return { continuar, ocupado, feito };
}

/** Cancelar, Salvar (rascunho) e Continuar processo, sempre no mesmo lugar. */
function BotoesDaPendencia({ execucaoId, itens, podeContinuar, podeCancelar, caminhoDeContinuar, depois, aoContinuar, children }: {
  execucaoId: string; itens: Item[]; podeContinuar: boolean; podeCancelar: boolean; caminhoDeContinuar: string;
  depois: () => Promise<unknown>; aoContinuar?: (feito: { execucao_id: string; itens: string[] }) => void;
  children: (edicao: Edicao, feito: { execucao_id: string; itens: string[] } | null) => React.ReactNode;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const { edicao, salvar, salvando, corpoDeContinuar, errosDoPortal, temFormulario, limpar } = useEdicao(execucaoId, itens, depois);
  const { continuar, ocupado, feito } = useContinuar(async () => { limpar(); await depois(); }, errosDoPortal);
  const avisar = useRef(aoContinuar);
  avisar.current = aoContinuar;
  useEffect(() => { if (feito) avisar.current?.(feito); }, [feito]);
  const [cancelando, setCancelando] = useState(false);
  const [motivo, setMotivo] = useState("");
  const [enviando, setEnviando] = useState(false);
  const gravadas = itens.some((i) => (i.acoes ?? []).some((a) => a.feitas.length > 0));

  async function cancelar() {
    setEnviando(true);
    try {
      await apiRequest(`/pendencias/execucoes/${execucaoId}/cancelar`, { token, method: "POST", body: JSON.stringify({ motivo }) });
      toast({ title: "Pendência cancelada", description: "Os itens não voltam para a fila.", kind: "success" });
      setCancelando(false);
      setMotivo("");
      limpar();
      await depois();
    } catch (err) {
      toast({ title: "Não foi possível cancelar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setEnviando(false);
    }
  }

  return (
    <>
      {children(edicao, feito)}
      {!feito && (podeContinuar || podeCancelar) && (
        <div className="flex flex-wrap items-center gap-2" data-testid="botoes-da-pendencia">
          {podeCancelar && (
            <Button variant="ghost" onClick={() => setCancelando(true)} disabled={ocupado || salvando} data-testid="cancelar-pendencia">
              <Ban className="h-4 w-4" /> Cancelar
            </Button>
          )}
          <span className="flex-1" />
          {temFormulario && podeContinuar && (
            <Button variant="outline" onClick={() => void salvar()} disabled={!edicao.mudou || salvando || ocupado} data-testid="salvar-rascunho">
              {salvando ? <Spinner className="h-4 w-4" /> : <Save className="h-4 w-4" />} Salvar
            </Button>
          )}
          {podeContinuar && (
            <Button disabled={ocupado || salvando} onClick={() => void continuar(caminhoDeContinuar, corpoDeContinuar())} data-testid="continuar-processo">
              {ocupado ? <Spinner className="h-4 w-4" /> : <Play className="h-4 w-4" />} {ocupado ? "Continuando..." : "Continuar processo"}
            </Button>
          )}
        </div>
      )}
      <Modal open={cancelando} onClose={() => setCancelando(false)} title="Cancelar esta pendência?"
        description="Os itens não voltam para a fila. Fica registrado quem cancelou, quando e por quê."
        footer={<>
          <Button variant="ghost" onClick={() => setCancelando(false)} disabled={enviando}>Voltar</Button>
          <Button variant="destructive" onClick={() => void cancelar()} disabled={enviando || !motivo.trim()} data-testid="confirmar-cancelamento">
            {enviando && <Spinner className="h-4 w-4" />} Cancelar a pendência
          </Button>
        </>}>
        <div className="space-y-3">
          {gravadas && <p className="text-sm">O que já foi gravado no cadastro (ex.: itens ignorados) continua lá: cancelar não desfaz.</p>}
          <label className="block space-y-1 text-sm">Motivo
            <Textarea rows={3} value={motivo} onChange={(e) => setMotivo(e.target.value)} placeholder="Ex.: a folha foi refeita" data-testid="motivo-do-cancelamento" />
          </label>
        </div>
      </Modal>
    </>
  );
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

/** Onde o botão "Resolver pendência" do e-mail leva (com login). */
export function PaginaDoAviso({ avisoId }: { avisoId: string }) {
  const dados = useApi<Situacao>(`/pendencias/avisos/${avisoId}`);
  const s = dados.data;
  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <PageTitle eyebrow="Pendência" title={s ? `${s.automacao.nome ?? "Automação"} precisa de você` : "Pendência"}
        description={s?.avisado_em ? `Aviso enviado ${haQuanto(s.avisado_em)} (${formatDateTime(s.avisado_em)}).` : undefined} />
      {dados.error && !s ? <ErrorState message={dados.error} onRetry={dados.refetch} /> : !s ? <div className="skeleton h-48 rounded-xl" /> : (
        <BotoesDaPendencia execucaoId={s.execucao_id} itens={s.itens} podeContinuar={s.pode_continuar} podeCancelar={Boolean(s.pode_cancelar)}
          caminhoDeContinuar={`/pendencias/avisos/${avisoId}/continuar`} depois={dados.refetch}>
          {(edicao, feito) => (
            <>
              {feito ? <Continuado feito={feito} /> : s.resolucao && !s.aguardando ? <JaContinuado resolucao={s.resolucao} /> : (
                <div className="flex flex-wrap items-center gap-4 rounded-xl border border-warning/40 bg-warning/5 p-5">
                  <CircleAlert className="h-6 w-6 shrink-0 text-warning" />
                  <p className="min-w-0 flex-1 text-base">
                    Resolveu o que faltava? Continue o processo: {s.aguardando === 1 ? "o item entra" : `os ${s.aguardando} itens entram`} na fila de novo.
                    {!s.pode_continuar && <span className="block text-sm text-muted-foreground">Você não pode executar esta automação: peça a quem pode.</span>}
                  </p>
                </div>
              )}
              <ListaDeItens itens={s.itens} execucaoId={s.execucao_id} mudou={dados.refetch} edicao={edicao} />
              <p className="text-sm text-muted-foreground">
                <Link href={`/execucoes/${s.execucao_id}`} className="text-primary hover:underline">Ver a execução que parou</Link>
              </p>
            </>
          )}
        </BotoesDaPendencia>
      )}
    </div>
  );
}

/** Todas as pendências aguardando, por execução. */
export function PaginaDePendencias() {
  const dados = useApi<{ execucoes: Grupo[] }>("/pendencias");
  const grupos = Array.isArray(dados.data?.execucoes) ? dados.data.execucoes : [];
  // Continuada, a pendência sai da lista: o aviso com o link da execução nova fica no alto.
  const [continuada, setContinuada] = useState<{ execucao_id: string; itens: string[] } | null>(null);
  return (
    <div className="space-y-6">
      <PageTitle eyebrow="Monitorar" title="Pendências"
        description="Itens que pararam esperando uma pessoa. Resolva o que a automação pediu e continue: só esses itens voltam para a fila." />
      {continuada && <Continuado feito={continuada} />}
      <EsperandoAgora />
      <DecisoesDeFluxo />
      {dados.error ? <ErrorState message={dados.error} onRetry={dados.refetch} /> : !dados.data ? <div className="skeleton h-48 rounded-xl" /> :
        grupos.length === 0 ? <EmptyState icon={CheckCircle2} title="Nenhum item aguardando" description="Quando um item parar esperando uma pessoa, ele aparece aqui." /> : (
          <div className="space-y-4" data-testid="lista-de-pendencias">
            {grupos.map((g) => (
              <section key={g.execucao_id} className="space-y-3 rounded-xl border border-border bg-card p-5 shadow-sm" data-execucao={g.execucao_id}>
                <div>
                  <h2 className="text-lg font-semibold text-titulo">{g.automacao.nome ?? "Automação"}</h2>
                  <p className="text-sm text-muted-foreground">
                    {g.itens.length} {g.itens.length === 1 ? "item aguardando" : "itens aguardando"} · desde {haQuanto(g.desde)} ·{" "}
                    <Link href={`/execucoes/${g.execucao_id}`} className="text-primary hover:underline">ver execução</Link>
                  </p>
                </div>
                <BotoesDaPendencia execucaoId={g.execucao_id} itens={g.itens} podeContinuar={g.pode_continuar} podeCancelar={Boolean(g.pode_cancelar)}
                  caminhoDeContinuar={`/pendencias/execucoes/${g.execucao_id}/continuar`} depois={dados.refetch} aoContinuar={setContinuada}>
                  {(edicao) => <ListaDeItens itens={g.itens} execucaoId={g.execucao_id} mudou={dados.refetch} edicao={edicao} />}
                </BotoesDaPendencia>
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
      {s.itens.some((i) => i.situacao === "aguardando" && i.formulario?.campos.length) ? (
        <Button size="sm" asChild><Link href="/pendencias">Resolver pendência</Link></Button>
      ) : s.pode_continuar && (
        <Button size="sm" disabled={ocupado} onClick={() => void continuar(`/pendencias/execucoes/${execucaoId}/continuar`, {})}>
          <Play className="h-4 w-4" /> Continuar processo
        </Button>
      )}
    </div>
  );
}
