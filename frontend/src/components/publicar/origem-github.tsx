"use client";

import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle, ArrowRight, Check, CheckCircle2, Clock, ExternalLink, FolderGit2, GitBranch, GitCommitHorizontal, Github,
  KeyRound, Lock, PackageSearch, RotateCw, Search, ShieldAlert, Tag, WifiOff, X, XCircle,
} from "lucide-react";

import { TextoParaAIa } from "@/components/publicar/texto-para-a-ia";
import { nomeDaConexao } from "@/components/settings/github-conexoes";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Label, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { problemaDoGithub, TempoEsgotado, type ProblemaDoGithub } from "@/lib/github-erros";
import { daMemoria, guardar } from "@/lib/memoria-da-sessao";
import { promptDeCriacao } from "@/lib/prompt-de-correcao";
import {
  nomeDaPasta,
  prepararDoGithub,
  procurarAutomacoes,
  type AutomacaoNoRepositorio,
  type AutomacoesDoRepositorio,
  type Rascunho,
  type ReferenciaDoGithub,
  type TipoDeReferencia,
} from "@/lib/publicar";
import { cn } from "@/lib/utils";
import type { GithubIntegration, GithubRepository, GithubTag } from "@/types/automation-import";

/*
 * Origem GitHub de Publicar automação. Refeita em 16/12/2026: uma tela só, sem passos intermediários.
 * À esquerda, os repositórios da conexão (busca e recentes); clicou num, à direita já vem o ramo padrão escolhido e o
 * Portal procura cada automation.yaml do commit mais novo dele — enquanto os ramos chegam em paralelo. Trocar o ramo
 * (ou usar uma tag ou um commit) procura de novo; o que já foi lido nesta sessão volta na hora. Marcou as automações,
 * "Conferir" monta um rascunho por automação, todos do mesmo commit, com o andamento de cada uma.
 * Vindo de uma automação (Nova versão), conexão, repositório e ramo já são os dela e, com uma automação só, a
 * conferência começa sozinha. Os passos seguintes (relatório e publicar) ficam na tela de cima.
 */

/** A origem da automação de onde a pessoa veio (aba Técnico › Publicar nova versão). */
export type InicialDoGithub = {
  conexao?: number | null;
  /** "dono/nome". */
  repositorio?: string | null;
  /** O ramo. */
  referencia?: string | null;
  /** A automação: a linha dela vem marcada em "Automações". */
  automacaoId?: number | null;
};

/** 0 conexão, 1 repositório, 2 automações, 3 conferência (o rótulo vai para os passos do alto). */
export const SUBPASSOS_DO_GITHUB = ["Conexão", "Projeto", "Automações", "Conferência"];
type Passo = 0 | 1 | 2 | 3;

const COMMIT = /^[0-9a-f]{40}$/i;
/** Acima disso, a lista de repositórios ganha a busca. */
const COM_BUSCA = 8;
/** Depois disso, a procura avisa que está demorando; depois de LIMITE, desiste e oferece tentar de novo. */
const DEMORANDO_S = 20;
const LIMITE_S = 90;
const RECENTES = "portal.publicar.recentes";

function nomeDaAchada(a: AutomacaoNoRepositorio): string {
  return a.nome || a.chave || nomeDaPasta(a.caminho);
}

function automacoes(n: number): string {
  return `${n} ${n === 1 ? "automação" : "automações"}`;
}

/** Os repositórios abertos por último neste navegador (só "dono/nome", nada sensível). */
function lerRecentes(): string[] {
  try {
    const lidos = JSON.parse(window.localStorage.getItem(RECENTES) ?? "[]") as unknown;
    return Array.isArray(lidos) ? lidos.filter((x): x is string => typeof x === "string").slice(0, 5) : [];
  } catch {
    return [];
  }
}

function lembrarRecente(nome: string) {
  try {
    window.localStorage.setItem(RECENTES, JSON.stringify([nome, ...lerRecentes().filter((x) => x !== nome)].slice(0, 5)));
  } catch {
    /* sem armazenamento: só não lembra */
  }
}

/** Um pedido com prazo: passou de `segundos`, cancela e rejeita com `TempoEsgotado`. */
async function comPrazo<T>(segundos: number, fazer: (signal: AbortSignal) => Promise<T>, externo?: AbortSignal): Promise<T> {
  const controle = new AbortController();
  let esgotou = false;
  const relogio = window.setTimeout(() => { esgotou = true; controle.abort(); }, segundos * 1000);
  const repassar = () => controle.abort();
  externo?.addEventListener("abort", repassar);
  try {
    return await fazer(controle.signal);
  } catch (err) {
    if (esgotou) throw new TempoEsgotado(segundos);
    throw err;
  } finally {
    window.clearTimeout(relogio);
    externo?.removeEventListener("abort", repassar);
  }
}

function cancelado(err: unknown): boolean {
  return err instanceof DOMException && err.name === "AbortError";
}

/** Segundos desde `desde`, de um em um (só enquanto `desde` vale). */
function useSegundos(desde: number | null): number {
  const [agora, setAgora] = useState(() => Date.now());
  useEffect(() => {
    if (desde == null) return;
    setAgora(Date.now());
    const id = window.setInterval(() => setAgora(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [desde]);
  return desde == null ? 0 : Math.max(0, Math.floor((agora - desde) / 1000));
}

type Lista<T> = { dados: T | null; erro: ProblemaDoGithub | null };
type Procura = { chave: string; pedido: ReferenciaDoGithub; achadas: AutomacoesDoRepositorio | null; erro: ProblemaDoGithub | null; desde: number };
type Conferencia = { lista: AutomacaoNoRepositorio[]; estados: Array<"esperando" | "conferindo" | "ok" | "falhou">; falhas: string[]; atual: number | null };

export function OrigemGithub({ inicial, onPasso, onPreparados }: {
  inicial?: InicialDoGithub;
  onPasso: (passo: number) => void;
  /** Os rascunhos conferidos (na ordem escolhida) e o motivo de cada um que não deu para conferir. */
  onPreparados: (rascunhos: Rascunho[], falhas: string[]) => void;
}) {
  const { token } = useAuth();
  const conexoes = useApi<GithubIntegration[]>("/integrations/github");
  const ativas = useMemo(() => (conexoes.data ?? []).filter((c) => c.situacao !== "desativada" && !c.suspended_at), [conexoes.data]);
  const [conexao, setConexao] = useState<GithubIntegration | null>(null);
  const [repos, setRepos] = useState<Lista<GithubRepository[]>>({ dados: null, erro: null });
  const [atualizandoRepos, setAtualizandoRepos] = useState(false);
  const [busca, setBusca] = useState("");
  const [recentes, setRecentes] = useState<string[]>([]);
  const [repo, setRepo] = useState<GithubRepository | null>(null);
  const [ramos, setRamos] = useState<Lista<string[]>>({ dados: null, erro: null });
  const [tipo, setTipo] = useState<TipoDeReferencia>("ramo");
  const [ramo, setRamo] = useState("");
  const [tags, setTags] = useState<Lista<GithubTag[]>>({ dados: null, erro: null });
  const [tag, setTag] = useState("");
  const [commitDigitado, setCommitDigitado] = useState("");
  const [procura, setProcura] = useState<Procura | null>(null);
  const [marcadas, setMarcadas] = useState<Set<string>>(new Set());
  const [conferencia, setConferencia] = useState<Conferencia | null>(null);
  // Cada escolha nova invalida as respostas que ainda vão chegar das anteriores (e cancela o pedido delas).
  const geracao = useRef(0);
  const pedidoDaProcura = useRef<AbortController | null>(null);
  // O repositório escolhido agora: a lista de ramos que chega de outro é descartada.
  const repoAtual = useRef<string | null>(null);
  // O que o assistente escolhe sozinho (uma conexão só, o repositório da automação) só vale na primeira vez.
  const sozinho = useRef({ conexao: false, repositorio: false });

  const passo: Passo = conferencia ? 3 : repo ? 2 : conexao ? 1 : 0;
  useEffect(() => onPasso(passo), [passo, onPasso]);
  useEffect(() => setRecentes(lerRecentes()), []);
  useEffect(() => () => pedidoDaProcura.current?.abort(), []);

  const base = (c: GithubIntegration, r: GithubRepository) =>
    `/integrations/github/${c.id}/repositories/${encodeURIComponent(r.owner)}/${encodeURIComponent(r.name)}`;

  /** Uma lista do GitHub: o que a sessão já tem aparece na hora; a resposta nova substitui por trás. */
  const lerLista = useCallback(async <T,>(caminho: string, atualizar: boolean, guardarEm: (l: Lista<T>) => void,
    vale: () => boolean, padrao: string): Promise<T | null> => {
    if (!token) return null;
    const guardada = atualizar ? undefined : daMemoria<T>(caminho);
    if (guardada !== undefined) guardarEm({ dados: guardada, erro: null });
    try {
      const lida = await comPrazo(LIMITE_S, (signal) => apiRequest<T>(`${caminho}${atualizar ? "?atualizar=1" : ""}`, { token, signal }));
      guardar(caminho, lida);
      if (vale()) guardarEm({ dados: lida, erro: null });
      return lida;
    } catch (err) {
      if (vale() && guardada === undefined) guardarEm({ dados: null, erro: problemaDoGithub(err, padrao) });
      return guardada ?? null;
    }
  }, [token]);

  async function escolherConexao(c: GithubIntegration, atualizar = false) {
    // "Atualizar" a lista não mexe no que está escolhido nem na procura em andamento.
    const minha = atualizar ? geracao.current : ++geracao.current;
    setConexao(c);
    if (!atualizar) {
      pedidoDaProcura.current?.abort();
      repoAtual.current = null;
      setRepos({ dados: null, erro: null });
      setRepo(null);
      setProcura(null);
      setBusca("");
    }
    setAtualizandoRepos(true);
    const lista = await lerLista<GithubRepository[]>(`/integrations/github/${c.id}/repositories`, atualizar, setRepos,
      () => minha === geracao.current || atualizar, "Não deu para listar os repositórios.");
    setAtualizandoRepos(false);
    if (!lista || atualizar || sozinho.current.repositorio || minha !== geracao.current) return;
    sozinho.current.repositorio = true;
    const daAutomacao = lista.find((r) => r.full_name === inicial?.repositorio);
    const alvo = daAutomacao ?? (lista.length === 1 ? lista[0] : undefined);
    // Vindo de uma automação (Nova versão), repositório e ramo já são os dela: procura e, com uma só, confere direto.
    if (alvo) void escolherRepositorio(alvo, c, Boolean(daAutomacao));
  }

  function escolherRepositorio(r: GithubRepository, c: GithubIntegration | null = conexao, conferirSozinho = false) {
    if (!c) return;
    repoAtual.current = r.full_name;
    lembrarRecente(r.full_name);
    setRecentes(lerRecentes());
    setRepo(r);
    setTipo("ramo");
    setTags({ dados: null, erro: null });
    setTag("");
    setCommitDigitado("");
    setRamos({ dados: null, erro: null });
    const daAutomacao = r.full_name === inicial?.repositorio ? inicial?.referencia : null;
    const inicialDoRamo = daAutomacao || r.default_branch;
    setRamo(inicialDoRamo);
    // Ao mesmo tempo: a procura no ramo padrão (ou no da automação) e a lista de ramos para trocar.
    void procurarEm(c, r, inicialDoRamo, "ramo", { conferirSozinho });
    void lerLista<string[]>(`${base(c, r)}/branches`, false, setRamos, () => repoAtual.current === r.full_name,
      "Não deu para listar os ramos.");
  }

  // Uma conexão só (ou a da automação de onde a pessoa veio): segue sozinho para os repositórios.
  useEffect(() => {
    if (sozinho.current.conexao || !token || ativas.length === 0) return;
    const daAutomacao = ativas.find((c) => c.id === inicial?.conexao);
    if (!daAutomacao && ativas.length > 1) return;
    sozinho.current.conexao = true;
    void escolherConexao(daAutomacao ?? ativas[0]);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [ativas, token, inicial?.conexao]);

  // As tags, só quando a pessoa pede "tag".
  useEffect(() => {
    if (!conexao || !repo || tipo !== "tag" || tags.dados !== null || tags.erro) return;
    let vivo = true;
    void lerLista<GithubTag[]>(`${base(conexao, repo)}/tags`, false, setTags, () => vivo, "Não deu para listar as tags.")
      .then((lista) => {
        if (!vivo || !lista?.length) return;
        setTag((atual) => atual || lista[0].nome);
      });
    return () => { vivo = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [conexao, repo, tipo, tags.dados, tags.erro]);

  const commitLimpo = commitDigitado.trim().toLowerCase();
  const commitInvalido = tipo === "commit" && commitLimpo !== "" && !COMMIT.test(commitLimpo);
  const referencia = tipo === "ramo" ? ramo : tipo === "tag" ? tag : COMMIT.test(commitLimpo) ? commitLimpo : "";

  async function procurarEm(c: GithubIntegration, r: GithubRepository, ref: string, t: TipoDeReferencia,
    { atualizar = false, conferirSozinho = false }: { atualizar?: boolean; conferirSozinho?: boolean } = {}) {
    if (!token || !ref) return;
    const minha = ++geracao.current;
    pedidoDaProcura.current?.abort();
    const pedido: ReferenciaDoGithub = { conexao_id: c.id, dono: r.owner, repositorio: r.name, referencia: ref, tipo: t };
    const chave = `procura|${c.id}|${r.full_name}|${t}|${ref}`;
    const guardada = atualizar ? undefined : daMemoria<AutomacoesDoRepositorio>(chave);
    setConferencia(null);
    if (guardada) {
      setProcura({ chave, pedido, achadas: guardada, erro: null, desde: Date.now() });
      escolherAsMarcadas(guardada);
      return;
    }
    setProcura({ chave, pedido, achadas: null, erro: null, desde: Date.now() });
    const controle = new AbortController();
    pedidoDaProcura.current = controle;
    try {
      const achado = await comPrazo(LIMITE_S, (signal) => procurarAutomacoes(pedido, token, { atualizar, signal }), controle.signal);
      if (minha !== geracao.current) return;
      guardar(chave, achado);
      setProcura({ chave, pedido, achadas: achado, erro: null, desde: Date.now() });
      const validas = escolherAsMarcadas(achado);
      // Vindo de uma automação, com uma automação só no commit: nada a escolher, confere direto.
      if (conferirSozinho && achado.automacoes.length === 1 && validas.length === 1) void conferir(validas, pedido, achado.commit);
    } catch (err) {
      if (minha !== geracao.current || cancelado(err)) return;
      setProcura({ chave, pedido, achadas: null, erro: problemaDoGithub(err, "Não deu para procurar as automações."), desde: Date.now() });
    }
  }

  /** As que já vêm marcadas: a da automação de onde a pessoa veio ou, com uma só válida, ela. */
  function escolherAsMarcadas(achado: AutomacoesDoRepositorio): AutomacaoNoRepositorio[] {
    const validas = achado.automacoes.filter((a) => !a.erro);
    const daAutomacao = inicial?.automacaoId != null ? validas.find((a) => a.automacao_existente?.id === inicial.automacaoId) : undefined;
    setMarcadas(new Set(daAutomacao ? [daAutomacao.caminho] : validas.length === 1 ? [validas[0].caminho] : []));
    return validas;
  }

  function procurarAgora(atualizar = false) {
    if (!conexao || !repo || !referencia || commitInvalido) return;
    void procurarEm(conexao, repo, referencia, tipo, { atualizar });
  }

  // Trocou o ramo ou a tag: procura de novo (o que a sessão já leu volta na hora). Commit: quando o hash fica completo.
  // Sem versão válida (commit vazio ou incompleto), o resultado de antes sai da tela: ele era de outra versão.
  const ultimaPedida = useRef<string>("");
  useEffect(() => {
    if (!conexao || !repo) return;
    if (!referencia || commitInvalido) {
      geracao.current += 1;
      pedidoDaProcura.current?.abort();
      ultimaPedida.current = "";
      setProcura(null);
      return;
    }
    const chave = `${repo.full_name}|${tipo}|${referencia}`;
    if (procura?.chave.endsWith(`|${chave}`) || ultimaPedida.current === chave) return;
    const espera = tipo === "commit" ? 350 : 0;
    const id = window.setTimeout(() => {
      ultimaPedida.current = chave;
      void procurarEm(conexao, repo, referencia, tipo);
    }, espera);
    return () => window.clearTimeout(id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [tipo, referencia, commitInvalido]);

  /** Um rascunho por automação, um de cada vez, todos presos ao commit lido. */
  async function conferir(lista: AutomacaoNoRepositorio[], pedido: ReferenciaDoGithub, commit: string) {
    if (!token || lista.length === 0) return;
    const minha = ++geracao.current;
    const estados: Conferencia["estados"] = lista.map(() => "esperando");
    const feitos: Rascunho[] = [];
    const falhas: string[] = [];
    setConferencia({ lista, estados: [...estados], falhas: [], atual: 0 });
    for (let i = 0; i < lista.length; i += 1) {
      const a = lista[i];
      estados[i] = "conferindo";
      setConferencia({ lista, estados: [...estados], falhas: [...falhas], atual: i });
      try {
        feitos.push(await prepararDoGithub({ ...pedido, caminho: a.caminho, ...(COMMIT.test(commit) ? { commit } : {}) }, token));
        estados[i] = "ok";
      } catch (err) {
        estados[i] = "falhou";
        falhas.push(`${nomeDaAchada(a)}: ${problemaDoGithub(err, "não deu para conferir.").mensagem}`);
      }
      if (minha !== geracao.current) return;
      setConferencia({ lista, estados: [...estados], falhas: [...falhas], atual: i });
    }
    if (feitos.length > 0) {
      onPreparados(feitos, falhas);
      return;
    }
    setConferencia({ lista, estados: [...estados], falhas, atual: null });
  }

  function voltarDaConferencia() {
    geracao.current += 1;
    setConferencia(null);
  }

  if (conexoes.error && !conexoes.data) return <ErrorState message={conexoes.error} onRetry={conexoes.refetch} />;
  if (conexoes.loading) return <EsqueletoDaOrigem />;
  if (ativas.length === 0) {
    return (
      <EmptyState icon={Github} title="Nenhuma conexão com o GitHub"
        description="Conecte com um token fine-grained em Configurações › Integrações e volte aqui."
        action={<Button asChild><Link href="/settings/integrations">Conectar o GitHub</Link></Button>} />
    );
  }

  if (conferencia && procura) {
    return (
      <div data-testid="origem-github" data-passo={passo} className="animar-entrada">
        <AndamentoDaConferencia conferencia={conferencia} procura={procura}
          onDeNovo={() => void conferir(conferencia.lista, procura.pedido, procura.achadas?.commit ?? "")}
          onVoltar={voltarDaConferencia} />
      </div>
    );
  }

  return (
    <div className="space-y-4" data-testid="origem-github" data-passo={passo}>
      {ativas.length > 1 && (
        <div className="flex flex-wrap items-center gap-2" data-testid="lista-de-conexoes">
          <span className="text-sm text-muted-foreground">Conexão:</span>
          {ativas.map((c) => (
            <button key={c.id} type="button" onClick={() => void escolherConexao(c)} aria-pressed={conexao?.id === c.id}
              className={cn("flex items-center gap-2 rounded-full border px-3 py-1.5 text-sm transition-colors",
                conexao?.id === c.id ? "border-primary bg-primary/5 font-medium text-foreground" : "border-border text-muted-foreground hover:border-primary/50 hover:text-foreground")}>
              <Github className="h-4 w-4" /> {nomeDaConexao(c)} <span className="text-xs text-muted-foreground">({c.account_login})</span>
            </button>
          ))}
        </div>
      )}

      {!conexao ? (
        <p className="rounded-lg border border-dashed border-border p-6 text-center text-base text-muted-foreground">
          Escolha a conexão com o GitHub acima: o Portal lista os repositórios que ela alcança.
        </p>
      ) : (
        <div className="grid gap-4 lg:grid-cols-[minmax(17rem,24rem)_minmax(0,1fr)]">
          <Repositorios repos={repos} atualizando={atualizandoRepos} busca={busca} onBusca={setBusca} recentes={recentes}
            escolhido={repo?.full_name ?? null} daAutomacao={inicial?.repositorio ?? null}
            onEscolher={(r) => { geracao.current += 1; escolherRepositorio(r); }}
            onAtualizar={() => void escolherConexao(conexao, true)} />

          <section className="min-w-0 rounded-lg border border-border bg-background/40" aria-label="Versão e automações" data-testid="painel-das-automacoes">
            {!repo ? (
              <div className="flex h-full min-h-[16rem] flex-col items-center justify-center gap-3 p-8 text-center">
                <span className="flex h-12 w-12 items-center justify-center rounded-full bg-primary/10 text-primary"><FolderGit2 className="h-6 w-6" /></span>
                <p className="max-w-sm text-base text-muted-foreground">
                  Escolha um repositório. O Portal já lê o ramo padrão e mostra as automações que encontrar.
                </p>
              </div>
            ) : (
              <div className="space-y-4 p-4 sm:p-5">
                <CabecalhoDoRepositorio repo={repo} />
                <EscolhaDaVersao repo={repo} tipo={tipo} onTipo={setTipo} ramos={ramos} ramo={ramo} onRamo={setRamo}
                  tags={tags} tag={tag} onTag={setTag} commit={commitDigitado} onCommit={setCommitDigitado} commitInvalido={commitInvalido}
                  procurando={Boolean(procura && !procura.achadas && !procura.erro)} podeAtualizar={Boolean(referencia) && !commitInvalido}
                  onAtualizar={() => procurarAgora(true)} />
                <ResultadoDaProcura procura={procura} repositorio={repo.full_name} marcadas={marcadas} onMarcar={setMarcadas}
                  onDeNovo={() => procurarAgora(true)}
                  onCancelar={() => { geracao.current += 1; pedidoDaProcura.current?.abort(); setProcura(null); }}
                  onConferir={(lista) => procura?.achadas && void conferir(lista, procura.pedido, procura.achadas.commit)} />
              </div>
            )}
          </section>
        </div>
      )}
    </div>
  );
}

function EsqueletoDaOrigem() {
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(17rem,24rem)_minmax(0,1fr)]" aria-busy="true" aria-label="Carregando as conexões com o GitHub">
      <div className="space-y-3 rounded-lg border border-border p-3">
        <Skeleton className="h-9 w-full" />
        {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-11 w-full" />)}
      </div>
      <div className="space-y-3 rounded-lg border border-border p-5">
        <Skeleton className="h-6 w-1/2" />
        <Skeleton className="h-10 w-72" />
        <Skeleton className="h-20 w-full" />
      </div>
    </div>
  );
}

function Repositorios({ repos, atualizando, busca, onBusca, recentes, escolhido, daAutomacao, onEscolher, onAtualizar }: {
  repos: Lista<GithubRepository[]>;
  atualizando: boolean;
  busca: string;
  onBusca: (texto: string) => void;
  recentes: string[];
  escolhido: string | null;
  daAutomacao: string | null;
  onEscolher: (r: GithubRepository) => void;
  onAtualizar: () => void;
}) {
  const lista = repos.dados;
  const termo = busca.trim().toLowerCase();
  const vistos = useMemo(() => {
    if (!lista) return [];
    const filtrados = termo ? lista.filter((r) => r.full_name.toLowerCase().includes(termo)) : lista;
    if (termo) return filtrados;
    // Sem busca: os recentes primeiro (na ordem de uso), depois o resto em ordem alfabética.
    const ordemRecente = new Map(recentes.map((nome, i) => [nome, i]));
    return [...filtrados].sort((a, b) => (ordemRecente.get(a.full_name) ?? 99) - (ordemRecente.get(b.full_name) ?? 99));
  }, [lista, termo, recentes]);
  const recentesNaLista = new Set(lista && !termo ? recentes.filter((nome) => lista.some((r) => r.full_name === nome)) : []);

  return (
    <section className="flex min-w-0 flex-col rounded-lg border border-border lg:self-start" aria-label="Repositórios">
      <header className="flex items-center justify-between gap-2 border-b border-border px-3 py-2.5">
        <h3 className="text-sm font-semibold text-foreground">
          Repositórios{lista ? <span className="tabular ml-1.5 font-normal text-muted-foreground">{lista.length}</span> : null}
        </h3>
        <button type="button" onClick={onAtualizar} disabled={atualizando} title="Ler a lista de novo no GitHub"
          className="flex items-center gap-1.5 rounded-md px-2 py-1 text-xs text-muted-foreground hover:bg-accent hover:text-foreground disabled:opacity-60"
          data-testid="atualizar-repositorios">
          <RotateCw className={cn("h-3.5 w-3.5", atualizando && "animate-spin motion-reduce:animate-none")} /> {atualizando ? "Lendo…" : "Atualizar"}
        </button>
      </header>
      {repos.erro && !lista ? (
        <div className="p-3"><ProblemaNoGithub problema={repos.erro} onDeNovo={onAtualizar} compacto /></div>
      ) : lista === null ? (
        <div className="space-y-2 p-3" aria-busy="true" aria-label="Carregando repositórios">
          <p className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner className="h-3.5 w-3.5" /> Carregando os repositórios do GitHub…</p>
          {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-10 w-full" />)}
        </div>
      ) : lista.length === 0 ? (
        <EmptyState icon={FolderGit2} title="Nenhum repositório com acesso"
          description="O token desta conexão não alcança nenhum repositório. No GitHub, escolha os repositórios das automações no token."
          action={<Button variant="outline" onClick={onAtualizar}><RotateCw className="h-4 w-4" /> Atualizar</Button>} />
      ) : (
        <>
          {lista.length > COM_BUSCA && (
            <div className="relative border-b border-border p-2">
              <Search className="pointer-events-none absolute left-5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Input aria-label="Buscar repositório" placeholder="Buscar repositório" className="h-9 pl-9 pr-8" value={busca}
                onChange={(e) => onBusca(e.target.value)} autoFocus={!escolhido} />
              {busca && (
                <button type="button" onClick={() => onBusca("")} aria-label="Limpar a busca"
                  className="absolute right-4 top-1/2 -translate-y-1/2 rounded p-0.5 text-muted-foreground hover:text-foreground">
                  <X className="h-3.5 w-3.5" />
                </button>
              )}
            </div>
          )}
          {vistos.length === 0 ? (
            <p className="p-4 text-sm text-muted-foreground">Nenhum repositório com &quot;{busca.trim()}&quot;.</p>
          ) : (
            <ul className="max-h-[28rem] divide-y divide-border overflow-y-auto" data-testid="lista-de-repositorios">
              {vistos.map((r) => {
                const ativo = r.full_name === escolhido;
                return (
                  <li key={r.id}>
                    <button type="button" onClick={() => onEscolher(r)} data-testid="repositorio" aria-current={ativo ? "true" : undefined}
                      className={cn("flex w-full items-center justify-between gap-2 px-3 py-2.5 text-left transition-colors",
                        ativo ? "bg-primary/10" : "hover:bg-accent")}>
                      <span className="flex min-w-0 items-center gap-2.5">
                        {ativo ? <Check className="h-4 w-4 shrink-0 text-primary" /> : r.private
                          ? <Lock className="h-4 w-4 shrink-0 text-muted-foreground" /> : <FolderGit2 className="h-4 w-4 shrink-0 text-muted-foreground" />}
                        <span className="min-w-0">
                          <span className={cn("block truncate text-sm", ativo ? "font-semibold text-foreground" : "font-medium text-foreground")}>{r.name}</span>
                          <span className="block truncate text-xs text-muted-foreground">{r.owner}</span>
                        </span>
                      </span>
                      <span className="flex shrink-0 items-center gap-1.5">
                        {r.full_name === daAutomacao && <Badge tone="info">desta automação</Badge>}
                        {recentesNaLista.has(r.full_name) && r.full_name !== daAutomacao && <span className="text-xs text-muted-foreground" title="Aberto há pouco">recente</span>}
                        {r.private && <Badge tone="neutral">privado</Badge>}
                      </span>
                    </button>
                  </li>
                );
              })}
            </ul>
          )}
        </>
      )}
    </section>
  );
}

function CabecalhoDoRepositorio({ repo }: { repo: GithubRepository }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-2">
      <div className="min-w-0">
        <p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">{repo.owner}</p>
        <h3 className="titulo-condensado truncate text-xl">{repo.name}</h3>
      </div>
      <a href={`https://github.com/${repo.full_name}`} target="_blank" rel="noreferrer noopener"
        className="flex items-center gap-1 text-sm text-muted-foreground hover:text-foreground">
        Abrir no GitHub <ExternalLink className="h-3.5 w-3.5" />
      </a>
    </div>
  );
}

const TIPOS: { value: TipoDeReferencia; label: string; icone: typeof GitBranch }[] = [
  { value: "ramo", label: "Ramo", icone: GitBranch },
  { value: "tag", label: "Tag", icone: Tag },
  { value: "commit", label: "Commit", icone: GitCommitHorizontal },
];

function EscolhaDaVersao({ repo, tipo, onTipo, ramos, ramo, onRamo, tags, tag, onTag, commit, onCommit, commitInvalido, procurando,
  podeAtualizar, onAtualizar }: {
  repo: GithubRepository;
  tipo: TipoDeReferencia;
  onTipo: (t: TipoDeReferencia) => void;
  ramos: Lista<string[]>;
  ramo: string;
  onRamo: (r: string) => void;
  tags: Lista<GithubTag[]>;
  tag: string;
  onTag: (t: string) => void;
  commit: string;
  onCommit: (c: string) => void;
  commitInvalido: boolean;
  procurando: boolean;
  podeAtualizar: boolean;
  onAtualizar: () => void;
}) {
  // Enquanto os ramos chegam, o padrão já aparece escolhido (a procura nele já começou).
  const opcoesDeRamo = ramos.dados ?? [ramo];
  return (
    <div className="space-y-2 rounded-lg border border-border bg-card p-3" data-testid="escolha-da-versao">
      <div className="flex flex-wrap items-end gap-3">
        {tipo === "ramo" && (
          <div className="min-w-[14rem] flex-1 space-y-1">
            <Label htmlFor="pub-ramo" className="flex items-center gap-1.5"><GitBranch className="h-3.5 w-3.5" /> Ramo</Label>
            <Select id="pub-ramo" value={ramo} onChange={(e) => onRamo(e.target.value)} disabled={ramos.dados === null && !ramos.erro}>
              {opcoesDeRamo.map((r) => <option key={r} value={r}>{r}{r === repo.default_branch ? " (padrão)" : ""}</option>)}
            </Select>
          </div>
        )}
        {tipo === "tag" && (
          <div className="min-w-[14rem] flex-1 space-y-1">
            <Label htmlFor="pub-tag" className="flex items-center gap-1.5"><Tag className="h-3.5 w-3.5" /> Tag</Label>
            {tags.erro ? <p role="alert" className="text-sm text-destructive">{tags.erro.mensagem}</p> : tags.dados === null ? <Skeleton className="h-10 rounded-md" /> : (
              <Select id="pub-tag" value={tag} onChange={(e) => onTag(e.target.value)} disabled={tags.dados.length === 0}>
                {tags.dados.length === 0 && <option value="">Nenhuma tag neste repositório</option>}
                {tags.dados.map((t) => <option key={t.nome} value={t.nome}>{t.nome} · {t.commit.slice(0, 7)}</option>)}
              </Select>
            )}
          </div>
        )}
        {tipo === "commit" && (
          <div className="min-w-[18rem] flex-1 space-y-1">
            <Label htmlFor="pub-commit" className="flex items-center gap-1.5"><GitCommitHorizontal className="h-3.5 w-3.5" /> Commit</Label>
            <Input id="pub-commit" className="tabular" value={commit} onChange={(e) => onCommit(e.target.value)}
              placeholder="Hash completo do commit (40 caracteres)" spellCheck={false} aria-invalid={commitInvalido || undefined} />
          </div>
        )}
        <div className="inline-flex items-center gap-1 rounded-lg bg-muted p-1" role="group" aria-label="De onde ler a versão">
          {TIPOS.map((t) => (
            <button key={t.value} type="button" aria-pressed={tipo === t.value} onClick={() => onTipo(t.value)}
              data-testid={t.value === "ramo" ? "usar-ramo" : t.value === "tag" ? "usar-tag" : "usar-commit"}
              className={cn("flex items-center gap-1.5 rounded-md px-2.5 py-1.5 text-sm font-medium transition-colors",
                tipo === t.value ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}>
              <t.icone className="h-3.5 w-3.5" /> {t.label}
            </button>
          ))}
        </div>
        <Button variant="outline" size="md" onClick={onAtualizar} disabled={!podeAtualizar || procurando} title="Ler de novo o commit mais novo (depois de um push)"
          data-testid="procurar-automacoes">
          <RotateCw className={cn("h-4 w-4", procurando && "animate-spin motion-reduce:animate-none")} /> Ler de novo
        </Button>
      </div>
      {commitInvalido ? (
        <p className="text-sm text-destructive">Use o hash completo do commit: 40 caracteres de 0 a 9 e a a f.</p>
      ) : ramos.erro && tipo === "ramo" ? (
        <p className="text-sm text-warning">Não deu para listar os outros ramos ({ramos.erro.mensagem}); o padrão continua valendo.</p>
      ) : (
        <p className="text-sm text-muted-foreground">
          {tipo === "ramo" ? "O Portal lê o commit mais novo do ramo. O ramo padrão já vem escolhido; troque se a versão estiver em outro."
            : tipo === "tag" ? "A tag aponta para um commit fixo: bom para publicar uma versão já marcada."
            : "Cole o hash de um commit exato para publicar aquele ponto do histórico."}
        </p>
      )}
    </div>
  );
}

function ResultadoDaProcura({ procura, repositorio, marcadas, onMarcar, onDeNovo, onCancelar, onConferir }: {
  procura: Procura | null;
  repositorio: string;
  marcadas: Set<string>;
  onMarcar: (marcadas: Set<string>) => void;
  onDeNovo: () => void;
  onCancelar: () => void;
  onConferir: (lista: AutomacaoNoRepositorio[]) => void;
}) {
  const segundos = useSegundos(procura && !procura.achadas && !procura.erro ? procura.desde : null);
  if (!procura) {
    return <p className="text-sm text-muted-foreground">Escolha a versão acima para o Portal procurar as automações.</p>;
  }
  const ref = procura.pedido.tipo === "commit" ? procura.pedido.referencia.slice(0, 7) : procura.pedido.referencia;
  if (procura.erro) return <ProblemaNoGithub problema={procura.erro} onDeNovo={onDeNovo} />;
  if (!procura.achadas) {
    return (
      <div className="space-y-3" aria-live="polite" aria-busy="true" data-testid="procurando-automacoes">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1 text-sm">
          <span className="flex items-center gap-2 font-medium text-foreground">
            <Spinner className="h-4 w-4" /> Procurando cada automation.yaml em {repositorio} @ {ref}…
          </span>
          {segundos >= 2 && <span className="tabular text-muted-foreground">{segundos} s</span>}
        </div>
        <p className="text-sm text-muted-foreground">
          O Portal lê o commit mais novo de <b>{ref}</b>, a lista de arquivos dele e cada automation.yaml. Nada é baixado além disso.
        </p>
        {segundos >= DEMORANDO_S && (
          <div className="flex flex-wrap items-center gap-3 rounded-md border border-warning/40 bg-warning/5 p-3 text-sm" role="status">
            <Clock className="h-4 w-4 text-warning" />
            <span>Está demorando mais que o normal. O GitHub pode estar lento, ou o repositório é muito grande.</span>
            <span className="flex gap-2">
              <Button size="sm" variant="outline" onClick={onDeNovo}><RotateCw className="h-4 w-4" /> Tentar de novo</Button>
              <Button size="sm" variant="ghost" onClick={onCancelar}>Cancelar</Button>
            </span>
          </div>
        )}
        <div className="space-y-2">
          {Array.from({ length: 2 }).map((_, i) => (
            <div key={i} className="flex items-start gap-3 rounded-lg border border-border p-4">
              <Skeleton className="mt-0.5 h-4 w-4" />
              <div className="flex-1 space-y-2"><Skeleton className="h-4 w-48" /><Skeleton className="h-3 w-64" /></div>
            </div>
          ))}
        </div>
      </div>
    );
  }
  if (procura.achadas.automacoes.length === 0) {
    return <NenhumaAchada procurada={procura.pedido} repositorio={repositorio} achadas={procura.achadas} onDeNovo={onDeNovo} />;
  }
  return <Escolha achadas={procura.achadas} marcadas={marcadas} onMarcar={onMarcar} onConferir={onConferir} />;
}

function Escolha({ achadas, marcadas, onMarcar, onConferir }: {
  achadas: AutomacoesDoRepositorio;
  marcadas: Set<string>;
  onMarcar: (marcadas: Set<string>) => void;
  onConferir: (lista: AutomacaoNoRepositorio[]) => void;
}) {
  const validas = achadas.automacoes.filter((a) => !a.erro);
  const escolhidas = validas.filter((a) => marcadas.has(a.caminho));
  function alternar(caminho: string) {
    const novas = new Set(marcadas);
    if (novas.has(caminho)) novas.delete(caminho);
    else novas.add(caminho);
    onMarcar(novas);
  }
  const todas = validas.length > 1 && escolhidas.length === validas.length;
  return (
    <div className="animar-entrada space-y-3" data-testid="escolha-de-automacoes">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h4 className="text-base font-semibold text-foreground">
            {achadas.automacoes.length === 1 ? "1 automação encontrada" : `${achadas.automacoes.length} automações encontradas`}
          </h4>
          <p className="text-sm text-muted-foreground">
            No commit <span className="tabular">{achadas.commit.slice(0, 7)}</span>. {validas.length > 1 ? "Marque as que quer publicar: cada uma ganha o seu relatório." : "Confira e siga para a análise."}
          </p>
        </div>
        {validas.length > 1 && (
          <button type="button" className="text-sm font-medium text-primary underline-offset-4 hover:underline"
            onClick={() => onMarcar(new Set(todas ? [] : validas.map((a) => a.caminho)))}>
            {todas ? "Desmarcar todas" : "Marcar todas"}
          </button>
        )}
      </div>
      <ul className="grid gap-2 xl:grid-cols-2">
        {achadas.automacoes.map((a) => {
          const desabilitada = Boolean(a.erro);
          const marcada = !desabilitada && marcadas.has(a.caminho);
          const existente = a.automacao_existente;
          return (
            <li key={a.caminho || "(raiz)"} data-testid="automacao-achada"
              className={cn("rounded-lg border bg-card p-4 transition-colors", marcada ? "border-primary bg-primary/5 ring-1 ring-primary/30" : "border-border",
                desabilitada ? "opacity-80" : "hover:border-primary/50")}>
              <label className={cn("flex items-start gap-3", desabilitada ? "cursor-not-allowed" : "cursor-pointer")}>
                <input type="checkbox" className="mt-1 h-4 w-4 accent-primary" checked={marcada} disabled={desabilitada}
                  onChange={() => alternar(a.caminho)} aria-label={nomeDaAchada(a)} />
                <span className="min-w-0 flex-1 space-y-1">
                  <span className="flex flex-wrap items-center gap-2">
                    <span className="text-base font-medium text-foreground">{a.nome || nomeDaPasta(a.caminho)}</span>
                    {a.versao && <span className="tabular rounded-md border border-border px-1.5 py-0.5 text-xs">v{a.versao}</span>}
                  </span>
                  <span className="tabular block truncate text-sm text-muted-foreground">
                    {[a.chave, `pasta ${nomeDaPasta(a.caminho)}`].filter(Boolean).join(" · ")}
                  </span>
                  {existente && (existente.arquivada ? (
                    <span className="block text-sm text-warning">Apagada do catálogo — publicar traz de volta</span>
                  ) : (
                    <span className="block text-sm text-muted-foreground">Já no catálogo: {existente.nome} · publicar cria uma versão nova</span>
                  ))}
                  {a.erro && <span className="flex items-start gap-1.5 text-sm text-destructive"><XCircle className="mt-0.5 h-4 w-4 shrink-0" />{a.erro}</span>}
                </span>
              </label>
            </li>
          );
        })}
      </ul>
      {achadas.truncado && (
        <p className="text-sm text-muted-foreground" data-testid="repositorio-truncado">
          O Portal leu só parte do repositório (grande demais ou com mais de 50 automações): pode haver outra automação fora desta lista.
        </p>
      )}
      <div className="sticky bottom-0 -mx-4 flex flex-wrap items-center gap-3 border-t border-border bg-card/95 px-4 pt-3 pb-1 backdrop-blur sm:-mx-5 sm:px-5">
        <Button size="lg" onClick={() => onConferir(escolhidas)} disabled={escolhidas.length === 0} data-testid="conferir-automacoes">
          <ArrowRight className="h-4 w-4" /> {escolhidas.length === 0 ? "Marque ao menos uma"
            : escolhidas.length === 1 ? `Conferir ${nomeDaAchada(escolhidas[0])}` : `Conferir ${automacoes(escolhidas.length)}`}
        </Button>
        <p className="text-sm text-muted-foreground">O Portal baixa este commit e mostra o que entra no pacote, o que fica fora e as pendências.</p>
      </div>
    </div>
  );
}

function AndamentoDaConferencia({ conferencia, procura, onDeNovo, onVoltar }: {
  conferencia: Conferencia;
  procura: Procura;
  onDeNovo: () => void;
  onVoltar: () => void;
}) {
  const { lista, estados, falhas, atual } = conferencia;
  const prontas = estados.filter((e) => e === "ok" || e === "falhou").length;
  const terminou = atual === null;
  const nome = atual !== null ? nomeDaAchada(lista[atual]) : "";
  const ref = procura.pedido.tipo === "commit" ? procura.pedido.referencia.slice(0, 7) : procura.pedido.referencia;
  return (
    <div className="space-y-4" data-testid="conferencia">
      <div>
        <h3 className="titulo-condensado text-xl">{terminou ? "Não deu para conferir" : "Conferindo"}</h3>
        <p className="text-sm text-muted-foreground">
          {procura.pedido.dono}/{procura.pedido.repositorio} @ {ref} · commit <span className="tabular">{procura.achadas?.commit.slice(0, 7)}</span>
        </p>
      </div>
      {!terminou && (
        <div className="space-y-2" aria-live="polite">
          <p className="flex items-center gap-2 text-base font-medium text-foreground">
            <Spinner className="h-4 w-4" />
            {lista.length > 1 ? `Conferindo ${atual! + 1} de ${lista.length}: ${nome}…` : `Conferindo ${nome}…`}
            <span className="font-normal text-muted-foreground"> o Portal baixa o commit e monta o relatório.</span>
          </p>
          {lista.length > 1 && (
            <div className="h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={lista.length} aria-valuenow={prontas}
              aria-label={`${prontas} de ${lista.length} conferidas`}>
              <div className="h-full rounded-full bg-primary transition-[width] duration-500" style={{ width: `${(prontas / lista.length) * 100}%` }} />
            </div>
          )}
        </div>
      )}
      <ul className="divide-y divide-border rounded-lg border border-border">
        {lista.map((a, i) => {
          const estado = estados[i];
          return (
            <li key={a.caminho || "(raiz)"} className="flex items-center gap-3 px-4 py-3" data-estado={estado}>
              {estado === "ok" ? <CheckCircle2 className="h-5 w-5 text-success" /> : estado === "falhou" ? <XCircle className="h-5 w-5 text-destructive" />
                : estado === "conferindo" ? <Spinner className="h-5 w-5" /> : <span className="h-5 w-5 rounded-full border-2 border-border" />}
              <span className="min-w-0 flex-1">
                <span className="block truncate text-base text-foreground">{nomeDaAchada(a)}</span>
                <span className="block text-sm text-muted-foreground">
                  {estado === "ok" ? "Relatório pronto" : estado === "falhou" ? "Não deu para conferir" : estado === "conferindo" ? "Baixando o commit e montando o relatório…" : "Na espera"}
                </span>
              </span>
            </li>
          );
        })}
      </ul>
      {terminou && (
        <div className="space-y-3" role="alert" data-testid="erro-da-conferencia">
          <ul className="list-disc space-y-1 pl-5 text-sm text-destructive">{falhas.map((f) => <li key={f}>{f}</li>)}</ul>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" onClick={onDeNovo}><RotateCw className="h-4 w-4" /> Tentar de novo</Button>
            <Button variant="ghost" onClick={onVoltar}>Voltar às automações</Button>
          </div>
        </div>
      )}
    </div>
  );
}

const ICONES_DO_PROBLEMA = {
  token_recusado: KeyRound, sem_acesso: ShieldAlert, limite: Clock, indisponivel: WifiOff, vazio: PackageSearch,
  grande_demais: AlertTriangle, desativada: AlertTriangle, demorou: Clock, outro: AlertTriangle,
} as const;

/** Uma consulta ao GitHub que não deu certo: o que aconteceu, o que fazer e tentar de novo sem recomeçar. */
function ProblemaNoGithub({ problema, onDeNovo, compacto = false }: { problema: ProblemaDoGithub; onDeNovo: () => void; compacto?: boolean }) {
  const Icone = ICONES_DO_PROBLEMA[problema.tipo];
  return (
    <div role="alert" data-testid="problema-no-github" data-tipo={problema.tipo}
      className={cn("animar-entrada flex gap-3 rounded-lg border p-4", problema.tipo === "limite" || problema.tipo === "demorou"
        ? "border-warning/40 bg-warning/5" : "border-destructive/30 bg-destructive/5")}>
      <Icone className={cn("mt-0.5 h-5 w-5 shrink-0", problema.tipo === "limite" || problema.tipo === "demorou" ? "text-warning" : "text-destructive")} />
      <div className="min-w-0 space-y-2">
        <p className="text-base font-medium text-foreground">{problema.titulo}</p>
        <p className="text-sm text-foreground/90">{problema.mensagem}</p>
        <div className={cn("flex flex-wrap gap-2", compacto && "pt-1")}>
          <Button size="sm" variant="outline" onClick={onDeNovo}><RotateCw className="h-4 w-4" /> Tentar de novo</Button>
          {(problema.tipo === "token_recusado" || problema.tipo === "sem_acesso" || problema.tipo === "desativada") && (
            <Button size="sm" variant="ghost" asChild><Link href="/settings/integrations">Abrir Integrações</Link></Button>
          )}
        </div>
      </div>
    </div>
  );
}

function NenhumaAchada({ procurada, repositorio, achadas, onDeNovo }: {
  procurada: ReferenciaDoGithub;
  repositorio: string;
  achadas: AutomacoesDoRepositorio;
  onDeNovo: () => void;
}) {
  const texto = promptDeCriacao({ repositorio, referencia: procurada.referencia, tipo: procurada.tipo, commit: achadas.commit || null });
  return (
    <div className="animar-entrada space-y-4" data-testid="nenhuma-automacao">
      <EmptyState icon={PackageSearch} title="Nenhum automation.yaml neste commit"
        description={`O Portal procurou em todas as pastas do commit ${achadas.commit.slice(0, 7)} de ${repositorio} e não achou o automation.yaml, que diz o que a automação é e como ela roda.`}
        action={<Button variant="outline" onClick={onDeNovo}><RotateCw className="h-4 w-4" /> Procurar de novo</Button>} />
      {achadas.truncado && (
        <p className="text-sm text-muted-foreground" data-testid="repositorio-truncado">
          O Portal leu só parte do repositório (grande demais): o automation.yaml pode estar fora do que foi lido.
        </p>
      )}
      <TextoParaAIa titulo="Texto para criar a automação com a IA" texto={texto}
        descricao="Copie e cole na IA que edita o código: ela leva o repositório ao padrão do Portal."
        rodape={<p className="border-t border-border pt-4 text-sm">Depois do push, clique em <b>Procurar de novo</b>.</p>} />
    </div>
  );
}
