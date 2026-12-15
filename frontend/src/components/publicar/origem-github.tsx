"use client";

import Link from "next/link";
import { useEffect, useMemo, useRef, useState } from "react";
import { ArrowLeft, FolderGit2, GitBranch, Github, PackageSearch, RotateCw, Search } from "lucide-react";

import { TextoParaAIa } from "@/components/publicar/texto-para-a-ia";
import { nomeDaConexao } from "@/components/settings/github-conexoes";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { LoadingState } from "@/components/shared/loading-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Label, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs } from "@/components/ui/tabs";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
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
import { conexaoDoGithubMeta } from "@/lib/status";
import { cn } from "@/lib/utils";
import type { GithubIntegration, GithubRepository, GithubTag } from "@/types/automation-import";

/*
 * Origem GitHub de Publicar automação (10/12/2026), um assistente como o "Importar do GitHub" de antes:
 * 0. Conexão (com uma só, segue sozinho) → 1. Repositório (lista clicável) → 2. Ramo (tag ou commit à parte) →
 * 3. Automações (cada automation.yaml do commit; com uma só, segue direto) → 4. Conferência (um rascunho por
 * automação, um de cada vez, todos do mesmo commit). Os passos 5 e 6 (relatório e publicar) ficam na tela de cima.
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

type Passo = 0 | 1 | 2 | 3 | 4;

const COMMIT = /^[0-9a-f]{40}$/i;
const OUTRAS = [
  { value: "tag", label: "Tag" },
  { value: "commit", label: "Commit" },
];
/** Acima disso, a lista de repositórios ganha a busca. */
const COM_BUSCA = 8;

function mensagem(err: unknown, padrao: string): string {
  return err instanceof Error && err.message ? err.message : padrao;
}

function nomeDaAchada(a: AutomacaoNoRepositorio): string {
  return a.nome || a.chave || nomeDaPasta(a.caminho);
}

function automacoes(n: number): string {
  return `${n} ${n === 1 ? "automação" : "automações"}`;
}

export function OrigemGithub({ inicial, onPasso, onPreparados }: {
  inicial?: InicialDoGithub;
  onPasso: (passo: number) => void;
  /** Os rascunhos conferidos (na ordem escolhida) e o motivo de cada um que não deu para conferir. */
  onPreparados: (rascunhos: Rascunho[], falhas: string[]) => void;
}) {
  const { token } = useAuth();
  const conexoes = useApi<GithubIntegration[]>("/integrations/github");
  const ativas = useMemo(() => (conexoes.data ?? []).filter((c) => c.situacao !== "desativada" && !c.suspended_at), [conexoes.data]);
  const [passo, setPasso] = useState<Passo>(0);
  const [conexao, setConexao] = useState<GithubIntegration | null>(null);
  const [repos, setRepos] = useState<GithubRepository[] | null>(null);
  const [erroRepos, setErroRepos] = useState<string | null>(null);
  const [busca, setBusca] = useState("");
  const [repo, setRepo] = useState<GithubRepository | null>(null);
  const [ramos, setRamos] = useState<string[] | null>(null);
  const [ramo, setRamo] = useState("");
  const [erroRamos, setErroRamos] = useState<string | null>(null);
  const [outra, setOutra] = useState(false);
  const [tipoOutra, setTipoOutra] = useState<"tag" | "commit">("tag");
  const [tags, setTags] = useState<GithubTag[] | null>(null);
  const [tag, setTag] = useState("");
  const [erroTags, setErroTags] = useState<string | null>(null);
  const [commitDigitado, setCommitDigitado] = useState("");
  const [procurada, setProcurada] = useState<ReferenciaDoGithub | null>(null);
  const [achadas, setAchadas] = useState<AutomacoesDoRepositorio | null>(null);
  const [erroProcura, setErroProcura] = useState<string | null>(null);
  const [marcadas, setMarcadas] = useState<Set<string>>(new Set());
  const [escolhidas, setEscolhidas] = useState<AutomacaoNoRepositorio[]>([]);
  const [conferindo, setConferindo] = useState<{ indice: number; total: number; nome: string } | null>(null);
  const [erroConferencia, setErroConferencia] = useState<string[] | null>(null);
  // Cada escolha nova invalida as respostas que ainda vão chegar das anteriores.
  const geracao = useRef(0);
  // O que o assistente escolhe sozinho (uma conexão só, o repositório da automação) só vale na primeira vez.
  const sozinho = useRef({ conexao: false, repositorio: false });

  useEffect(() => onPasso(passo), [passo, onPasso]);

  const base = (c: GithubIntegration, r: GithubRepository) =>
    `/integrations/github/${c.id}/repositories/${encodeURIComponent(r.owner)}/${encodeURIComponent(r.name)}`;

  async function escolherConexao(c: GithubIntegration) {
    if (!token) return;
    const minha = ++geracao.current;
    setConexao(c);
    setRepos(null);
    setRepo(null);
    setErroRepos(null);
    setBusca("");
    setPasso(1);
    try {
      const lista = await apiRequest<GithubRepository[]>(`/integrations/github/${c.id}/repositories`, { token });
      if (minha !== geracao.current) return;
      setRepos(lista);
      if (!sozinho.current.repositorio) {
        sozinho.current.repositorio = true;
        const daAutomacao = lista.find((r) => r.full_name === inicial?.repositorio);
        const alvo = daAutomacao ?? (lista.length === 1 ? lista[0] : undefined);
        // Vindo de uma automação (Nova versão), repositório e ramo já são os dela: procura direto.
        if (alvo) void escolherRepositorio(alvo, c, Boolean(daAutomacao));
      }
    } catch (err) {
      if (minha === geracao.current) setErroRepos(mensagem(err, "Não deu para listar os repositórios."));
    }
  }

  async function escolherRepositorio(r: GithubRepository, c: GithubIntegration | null = conexao, procurarSozinho = false) {
    if (!token || !c) return;
    const minha = ++geracao.current;
    setRepo(r);
    setRamos(null);
    setErroRamos(null);
    setOutra(false);
    setTags(null);
    setTag("");
    setErroTags(null);
    setCommitDigitado("");
    setPasso(2);
    try {
      const lista = await apiRequest<string[]>(`${base(c, r)}/branches`, { token });
      if (minha !== geracao.current) return;
      setRamos(lista);
      const daAutomacao = r.full_name === inicial?.repositorio ? inicial?.referencia : null;
      const escolhido = [daAutomacao, r.default_branch].find((x) => x && lista.includes(x)) ?? lista[0] ?? "";
      setRamo(escolhido);
      if (procurarSozinho && escolhido) void procurarEm(c, r, escolhido, "ramo");
    } catch (err) {
      if (minha === geracao.current) setErroRamos(mensagem(err, "Não deu para listar os ramos."));
    }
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

  // As tags, só quando a pessoa pede "Usar uma tag".
  useEffect(() => {
    if (!token || !conexao || !repo || !outra || tipoOutra !== "tag" || tags !== null) return;
    let vivo = true;
    setErroTags(null);
    apiRequest<GithubTag[]>(`${base(conexao, repo)}/tags`, { token })
      .then((lista) => {
        if (!vivo) return;
        setTags(lista);
        setTag(lista[0]?.nome ?? "");
      })
      .catch((err) => vivo && setErroTags(mensagem(err, "Não deu para listar as tags.")));
    return () => {
      vivo = false;
    };
  }, [token, conexao, repo, outra, tipoOutra, tags]);

  const tipo: TipoDeReferencia = outra ? tipoOutra : "ramo";
  const commitLimpo = commitDigitado.trim().toLowerCase();
  const commitInvalido = tipo === "commit" && commitLimpo !== "" && !COMMIT.test(commitLimpo);
  const referencia = tipo === "ramo" ? ramo : tipo === "tag" ? tag : COMMIT.test(commitLimpo) ? commitLimpo : "";
  const podeProcurar = Boolean(conexao && repo && referencia) && !commitInvalido;

  async function procurar() {
    if (!conexao || !repo || !podeProcurar) return;
    await procurarEm(conexao, repo, referencia, tipo);
  }

  async function procurarEm(c: GithubIntegration, r: GithubRepository, ref: string, t: TipoDeReferencia) {
    if (!token) return;
    const minha = ++geracao.current;
    const pedido: ReferenciaDoGithub = { conexao_id: c.id, dono: r.owner, repositorio: r.name, referencia: ref, tipo: t };
    setProcurada(pedido);
    setAchadas(null);
    setErroProcura(null);
    setErroConferencia(null);
    setPasso(3);
    try {
      const achado = await procurarAutomacoes(pedido, token);
      if (minha !== geracao.current) return;
      setAchadas(achado);
      const validas = achado.automacoes.filter((a) => !a.erro);
      // Uma automação só, sem erro: o caso comum (um repositório = uma automação). Nada a escolher.
      if (achado.automacoes.length === 1 && validas.length === 1) {
        void conferir(validas, pedido, achado.commit);
        return;
      }
      const daAutomacao = inicial?.automacaoId != null ? validas.find((a) => a.automacao_existente?.id === inicial.automacaoId) : undefined;
      setMarcadas(new Set(daAutomacao ? [daAutomacao.caminho] : []));
    } catch (err) {
      if (minha === geracao.current) setErroProcura(mensagem(err, "Não deu para procurar as automações."));
    }
  }

  /** Um rascunho por automação, um de cada vez, todos presos ao commit lido em "Automações". */
  async function conferir(lista: AutomacaoNoRepositorio[], pedido: ReferenciaDoGithub, commit: string) {
    if (!token || lista.length === 0) return;
    const minha = ++geracao.current;
    setEscolhidas(lista);
    setErroConferencia(null);
    setPasso(4);
    const feitos: Rascunho[] = [];
    const falhas: string[] = [];
    for (let i = 0; i < lista.length; i += 1) {
      const a = lista[i];
      setConferindo({ indice: i, total: lista.length, nome: nomeDaAchada(a) });
      try {
        feitos.push(await prepararDoGithub({ ...pedido, caminho: a.caminho, ...(COMMIT.test(commit) ? { commit } : {}) }, token));
      } catch (err) {
        falhas.push(`${nomeDaAchada(a)}: ${mensagem(err, "não deu para conferir.")}`);
      }
      if (minha !== geracao.current) return;
    }
    setConferindo(null);
    if (feitos.length > 0) {
      onPreparados(feitos, falhas);
      return;
    }
    setErroConferencia(falhas);
  }

  function voltar(para: Passo) {
    geracao.current += 1;
    setConferindo(null);
    setPasso(para);
  }

  if (conexoes.error) return <ErrorState message={conexoes.error} onRetry={conexoes.refetch} />;
  if (conexoes.loading) return <Skeleton className="h-40 rounded-lg" />;
  if (ativas.length === 0) {
    return (
      <EmptyState icon={Github} title="Nenhuma conexão com o GitHub"
        description="Conecte com um token fine-grained em Configurações › Integrações e volte aqui."
        action={<Button asChild><Link href="/settings/integrations">Conectar o GitHub</Link></Button>} />
    );
  }

  const comReferencia = repo ? `${repo.full_name} @ ${procurada?.referencia && procurada.tipo === "commit" ? procurada.referencia.slice(0, 7) : procurada?.referencia ?? referencia}` : "";

  return (
    <div className="space-y-5" data-testid="origem-github" data-passo={passo}>
      {passo === 0 && (
        <div className="space-y-3">
          <Pergunta titulo="Qual conexão com o GitHub?" />
          <ul className="divide-y divide-border rounded-lg border border-border" data-testid="lista-de-conexoes">
            {ativas.map((c) => (
              <li key={c.id}>
                <button type="button" onClick={() => void escolherConexao(c)}
                  className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-accent">
                  <span className="min-w-0">
                    <span className="block truncate text-base font-medium text-foreground">{nomeDaConexao(c)}</span>
                    <span className="block text-sm text-muted-foreground">conta {c.account_login}</span>
                  </span>
                  {c.situacao && c.situacao !== "ativa" && <Badge tone={conexaoDoGithubMeta(c.situacao).tone}>{conexaoDoGithubMeta(c.situacao).label}</Badge>}
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {passo === 1 && conexao && (
        <div className="space-y-3">
          {ativas.length > 1 && <Voltar onClick={() => voltar(0)} rotulo={`${nomeDaConexao(conexao)} · trocar a conexão`} />}
          <Pergunta titulo="Qual repositório?" />
          <Repositorios repos={repos} erro={erroRepos} busca={busca} onBusca={setBusca} daAutomacao={inicial?.repositorio ?? null}
            onEscolher={(r) => void escolherRepositorio(r)} onDeNovo={() => void escolherConexao(conexao)} />
        </div>
      )}

      {passo === 2 && repo && (
        <div className="space-y-4">
          <Voltar onClick={() => voltar(1)} rotulo={repo.full_name} />
          <Pergunta titulo={outra ? "Qual tag ou commit?" : "Qual ramo?"} />
          {erroRamos ? (
            <p role="alert" className="text-sm text-destructive">{erroRamos}</p>
          ) : !outra ? (
            <Field className="max-w-md">
              <Label htmlFor="pub-ramo">Ramo</Label>
              {ramos === null ? <Skeleton className="h-10 rounded-md" /> : ramos.length === 0 ? (
                <p className="text-sm text-muted-foreground">Este repositório não tem nenhum ramo.</p>
              ) : (
                <Select id="pub-ramo" value={ramo} onChange={(e) => setRamo(e.target.value)}>
                  {ramos.map((r) => <option key={r} value={r}>{r}{r === repo.default_branch ? " (padrão)" : ""}</option>)}
                </Select>
              )}
            </Field>
          ) : (
            <div className="space-y-3">
              <Tabs items={OUTRAS} value={tipoOutra} onValueChange={(v) => setTipoOutra(v as "tag" | "commit")} />
              {tipoOutra === "tag" ? (
                <Field className="max-w-md">
                  <Label htmlFor="pub-tag">Tag</Label>
                  {erroTags ? <p role="alert" className="text-sm text-destructive">{erroTags}</p> : tags === null ? <Skeleton className="h-10 rounded-md" /> : (
                    <Select id="pub-tag" value={tag} onChange={(e) => setTag(e.target.value)} disabled={tags.length === 0}>
                      {tags.length === 0 && <option value="">Nenhuma tag</option>}
                      {tags.map((t) => <option key={t.nome} value={t.nome}>{t.nome} · {t.commit.slice(0, 7)}</option>)}
                    </Select>
                  )}
                </Field>
              ) : (
                <Field className="max-w-xl">
                  <Label htmlFor="pub-commit">Commit</Label>
                  <Input id="pub-commit" className="tabular" value={commitDigitado} onChange={(e) => setCommitDigitado(e.target.value)}
                    placeholder="Hash completo do commit (40 caracteres)" spellCheck={false} />
                  {commitInvalido && <p className="text-sm text-destructive">Use o hash completo do commit: 40 caracteres de 0 a 9 e a a f.</p>}
                </Field>
              )}
            </div>
          )}
          <button type="button" className="text-sm font-medium text-primary underline-offset-4 hover:underline" data-testid="usar-tag-ou-commit"
            onClick={() => setOutra((v) => !v)}>
            {outra ? "Usar um ramo" : "Usar uma tag ou um commit"}
          </button>
          <div className="flex flex-wrap items-center gap-3 border-t border-border pt-4">
            <Button size="lg" onClick={() => void procurar()} disabled={!podeProcurar} data-testid="procurar-automacoes">
              <PackageSearch className="h-4 w-4" /> Procurar automações
            </Button>
            <p className="text-sm text-muted-foreground">
              {tipo === "ramo" ? "O Portal lê o commit mais novo do ramo e acha cada automation.yaml." : "O Portal lê esse commit e acha cada automation.yaml."}
            </p>
          </div>
        </div>
      )}

      {passo === 3 && repo && procurada && (
        <div className="space-y-4">
          <Voltar onClick={() => voltar(2)} rotulo={comReferencia} />
          {erroProcura ? (
            <div className="space-y-3">
              <p role="alert" className="text-base text-destructive">{erroProcura}</p>
              <Button variant="outline" onClick={() => void procurar()}><RotateCw className="h-4 w-4" /> Tentar de novo</Button>
            </div>
          ) : !achadas ? (
            <LoadingState label={`Procurando cada automation.yaml em ${comReferencia}…`} />
          ) : achadas.automacoes.length === 0 ? (
            <NenhumaAchada procurada={procurada} repositorio={repo.full_name} achadas={achadas} onDeNovo={() => void procurar()} />
          ) : (
            <Escolha achadas={achadas} marcadas={marcadas} onMarcar={setMarcadas}
              onConferir={(lista) => void conferir(lista, procurada, achadas.commit)} />
          )}
        </div>
      )}

      {passo === 4 && procurada && (
        <div className="space-y-4">
          {conferindo ? (
            <LoadingState label={conferindo.total > 1
              ? `Conferindo ${conferindo.indice + 1} de ${conferindo.total}: ${conferindo.nome}… o Portal baixa o commit e monta o relatório.`
              : `Conferindo ${conferindo.nome}… o Portal baixa o commit e monta o relatório.`} />
          ) : erroConferencia ? (
            <div className="space-y-3" role="alert" data-testid="erro-da-conferencia">
              <p className="text-base font-medium text-destructive">Não deu para conferir.</p>
              <ul className="list-disc space-y-1 pl-5 text-sm text-destructive">{erroConferencia.map((f) => <li key={f}>{f}</li>)}</ul>
              <div className="flex flex-wrap gap-2">
                <Button variant="outline" onClick={() => void conferir(escolhidas, procurada, achadas?.commit ?? "")}><RotateCw className="h-4 w-4" /> Tentar de novo</Button>
                <Button variant="ghost" onClick={() => voltar(3)}>Voltar às automações</Button>
              </div>
            </div>
          ) : (
            <LoadingState label="Abrindo o relatório…" />
          )}
        </div>
      )}
    </div>
  );
}

function Pergunta({ titulo }: { titulo: string }) {
  return <h3 className="titulo-condensado text-xl">{titulo}</h3>;
}

function Voltar({ onClick, rotulo }: { onClick: () => void; rotulo: string }) {
  return (
    <button type="button" onClick={onClick} className="flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground" data-testid="voltar-no-assistente">
      <ArrowLeft className="h-4 w-4" /> {rotulo}
    </button>
  );
}

function Repositorios({ repos, erro, busca, onBusca, daAutomacao, onEscolher, onDeNovo }: {
  repos: GithubRepository[] | null;
  erro: string | null;
  busca: string;
  onBusca: (texto: string) => void;
  daAutomacao: string | null;
  onEscolher: (r: GithubRepository) => void;
  onDeNovo: () => void;
}) {
  if (erro) {
    return (
      <div className="space-y-3">
        <p role="alert" className="text-sm text-destructive">{erro}</p>
        <Button variant="outline" size="sm" onClick={onDeNovo}><RotateCw className="h-4 w-4" /> Tentar de novo</Button>
      </div>
    );
  }
  if (repos === null) return <Skeleton className="h-56 rounded-lg" />;
  if (repos.length === 0) {
    return (
      <EmptyState icon={FolderGit2} title="Nenhum repositório com acesso"
        description="O token desta conexão não alcança nenhum repositório. Confira o acesso em Configurações › Integrações."
        action={<Button variant="outline" onClick={onDeNovo}><RotateCw className="h-4 w-4" /> Atualizar</Button>} />
    );
  }
  const termo = busca.trim().toLowerCase();
  const vistos = termo ? repos.filter((r) => r.full_name.toLowerCase().includes(termo)) : repos;
  return (
    <div className="space-y-3">
      {repos.length > COM_BUSCA && (
        <div className="relative max-w-md">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input aria-label="Buscar repositório" placeholder="Buscar repositório" className="pl-9" value={busca} onChange={(e) => onBusca(e.target.value)} />
        </div>
      )}
      {vistos.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nenhum repositório com &quot;{busca.trim()}&quot;.</p>
      ) : (
        <ul className="max-h-[26rem] divide-y divide-border overflow-y-auto rounded-lg border border-border" data-testid="lista-de-repositorios">
          {vistos.map((r) => (
            <li key={r.id}>
              <button type="button" onClick={() => onEscolher(r)} data-testid="repositorio"
                className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left hover:bg-accent">
                <span className="flex min-w-0 items-center gap-2.5">
                  <FolderGit2 className="h-4 w-4 shrink-0 text-muted-foreground" />
                  <span className="truncate text-base font-medium text-foreground">{r.full_name}</span>
                </span>
                <span className="flex shrink-0 items-center gap-2">
                  {r.full_name === daAutomacao && <Badge tone="info">desta automação</Badge>}
                  {r.private && <Badge tone="neutral">privado</Badge>}
                </span>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Escolha({ achadas, marcadas, onMarcar, onConferir }: {
  achadas: AutomacoesDoRepositorio;
  marcadas: Set<string>;
  onMarcar: (marcadas: Set<string>) => void;
  onConferir: (lista: AutomacaoNoRepositorio[]) => void;
}) {
  const escolhidas = achadas.automacoes.filter((a) => !a.erro && marcadas.has(a.caminho));
  function alternar(caminho: string) {
    const novas = new Set(marcadas);
    if (novas.has(caminho)) novas.delete(caminho);
    else novas.add(caminho);
    onMarcar(novas);
  }
  return (
    <div className="space-y-4" data-testid="escolha-de-automacoes">
      <div>
        <Pergunta titulo="Quais automações publicar?" />
        <p className="mt-0.5 text-sm text-muted-foreground">
          O Portal achou {automacoes(achadas.automacoes.length)} no commit <span className="tabular">{achadas.commit.slice(0, 7)}</span>.
          Marque as que quer conferir: cada uma ganha o seu relatório.
        </p>
      </div>
      <ul className="space-y-2">
        {achadas.automacoes.map((a) => {
          const desabilitada = Boolean(a.erro);
          const marcada = !desabilitada && marcadas.has(a.caminho);
          const existente = a.automacao_existente;
          return (
            <li key={a.caminho || "(raiz)"} data-testid="automacao-achada"
              className={cn("rounded-lg border p-4 transition-colors", marcada ? "border-primary bg-primary/5" : "border-border",
                desabilitada ? "opacity-80" : "hover:border-primary/50")}>
              <label className={cn("flex items-start gap-3", desabilitada ? "cursor-not-allowed" : "cursor-pointer")}>
                <input type="checkbox" className="mt-1 h-4 w-4 accent-primary" checked={marcada} disabled={desabilitada}
                  onChange={() => alternar(a.caminho)} aria-label={nomeDaAchada(a)} />
                <span className="min-w-0 flex-1 space-y-1">
                  <span className="block text-base font-medium text-foreground">{a.nome || nomeDaPasta(a.caminho)}</span>
                  <span className="tabular block text-sm text-muted-foreground">
                    {[a.chave, a.versao ? `v${a.versao}` : null, `pasta ${nomeDaPasta(a.caminho)}`].filter(Boolean).join(" · ")}
                  </span>
                  {existente && (existente.arquivada ? (
                    <span className="block text-sm text-warning">Apagada do catálogo — publicar traz de volta</span>
                  ) : (
                    <span className="block text-sm text-muted-foreground">Já no catálogo: {existente.nome}</span>
                  ))}
                  {a.erro && <span className="block text-sm text-destructive">{a.erro}</span>}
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
      <div className="border-t border-border pt-4">
        <Button size="lg" onClick={() => onConferir(escolhidas)} disabled={escolhidas.length === 0} data-testid="conferir-automacoes">
          <GitBranch className="h-4 w-4" /> {escolhidas.length ? `Conferir ${automacoes(escolhidas.length)}` : "Marque ao menos uma"}
        </Button>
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
    <div className="space-y-4" data-testid="nenhuma-automacao">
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
