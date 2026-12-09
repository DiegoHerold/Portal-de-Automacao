"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { GitBranch, Github } from "lucide-react";

import { nomeDaConexao } from "@/components/settings/github-conexoes";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { LoadingState } from "@/components/shared/loading-state";
import { Button } from "@/components/ui/button";
import { Field, Input, Label, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Tabs } from "@/components/ui/tabs";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import type { Rascunho } from "@/lib/publicar";
import { conexaoDoGithubMeta } from "@/lib/status";
import type { GithubIntegration, GithubRepository, GithubTag } from "@/types/automation-import";

export type TipoDeReferencia = "ramo" | "tag" | "commit";
export type PedidoDoGithub = { conexao_id: number; dono: string; repositorio: string; referencia: string; tipo: TipoDeReferencia };
export type InicialDoGithub = { conexao?: number | null; repositorio?: string | null; referencia?: string | null };

const COMMIT = /^[0-9a-f]{40}$/i;
const TIPOS = [
  { value: "ramo", label: "Ramo" },
  { value: "tag", label: "Tag" },
  { value: "commit", label: "Commit" },
];

/** Pede o rascunho ao Portal: ele baixa o commit exato e monta o relatório (pode levar alguns segundos). */
export async function prepararDoGithub(pedido: PedidoDoGithub, token: string): Promise<Rascunho> {
  return apiRequest<Rascunho>("/publicacao/rascunhos/github", { method: "POST", token, body: JSON.stringify(pedido) });
}

/** Origem "GitHub": conexão, repositório e o ramo, a tag ou o commit. */
export function OrigemGithub({ inicial, onPreparado }: { inicial?: InicialDoGithub; onPreparado: (r: Rascunho) => void }) {
  const { token } = useAuth();
  const conexoes = useApi<GithubIntegration[]>("/integrations/github");
  const ativas = useMemo(() => (conexoes.data ?? []).filter((c) => c.situacao !== "desativada" && !c.suspended_at), [conexoes.data]);
  const [conexao, setConexao] = useState<number | null>(null);
  const [repos, setRepos] = useState<GithubRepository[] | null>(null);
  const [repo, setRepo] = useState("");
  const [tipo, setTipo] = useState<TipoDeReferencia>("ramo");
  const [ramos, setRamos] = useState<string[] | null>(null);
  const [tags, setTags] = useState<GithubTag[] | null>(null);
  const [referencia, setReferencia] = useState("");
  const [commit, setCommit] = useState("");
  const [carregando, setCarregando] = useState<string | null>(null);
  const [erroDaLista, setErroDaLista] = useState<string | null>(null);
  const [preparando, setPreparando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  // A primeira conexão (ou a da automação, vindo da aba Técnico).
  useEffect(() => {
    if (conexao !== null || ativas.length === 0) return;
    const daAutomacao = ativas.find((c) => c.id === inicial?.conexao);
    setConexao((daAutomacao ?? ativas[0]).id);
  }, [ativas, conexao, inicial?.conexao]);

  useEffect(() => {
    if (!token || conexao === null) return;
    let vivo = true;
    setRepos(null);
    setRepo("");
    setErroDaLista(null);
    setCarregando("Carregando os repositórios…");
    apiRequest<GithubRepository[]>(`/integrations/github/${conexao}/repositories`, { token })
      .then((lista) => {
        if (!vivo) return;
        setRepos(lista);
        const daAutomacao = lista.find((r) => r.full_name === inicial?.repositorio);
        setRepo(daAutomacao?.full_name ?? (lista.length === 1 ? lista[0].full_name : ""));
      })
      .catch((err) => vivo && setErroDaLista(err instanceof Error ? err.message : "Não deu para listar os repositórios."))
      .finally(() => vivo && setCarregando(null));
    return () => {
      vivo = false;
    };
  }, [token, conexao, inicial?.repositorio]);

  const escolhido = repos?.find((r) => r.full_name === repo) ?? null;

  // Ramos (e tags, quando a pessoa escolhe Tag) do repositório.
  useEffect(() => {
    if (!token || conexao === null || !escolhido) return;
    let vivo = true;
    const base = `/integrations/github/${conexao}/repositories/${encodeURIComponent(escolhido.owner)}/${encodeURIComponent(escolhido.name)}`;
    setErroDaLista(null);
    if (tipo === "ramo") {
      setRamos(null);
      setCarregando("Carregando os ramos…");
      apiRequest<string[]>(`${base}/branches`, { token })
        .then((lista) => {
          if (!vivo) return;
          setRamos(lista);
          const preferido = [inicial?.referencia, escolhido.default_branch].find((r) => r && lista.includes(r));
          setReferencia(preferido ?? lista[0] ?? "");
        })
        .catch((err) => vivo && setErroDaLista(err instanceof Error ? err.message : "Não deu para listar os ramos."))
        .finally(() => vivo && setCarregando(null));
    } else if (tipo === "tag") {
      setTags(null);
      setCarregando("Carregando as tags…");
      apiRequest<GithubTag[]>(`${base}/tags`, { token })
        .then((lista) => {
          if (!vivo) return;
          setTags(lista);
          setReferencia(lista[0]?.nome ?? "");
        })
        .catch((err) => vivo && setErroDaLista(err instanceof Error ? err.message : "Não deu para listar as tags."))
        .finally(() => vivo && setCarregando(null));
    }
    return () => {
      vivo = false;
    };
  }, [token, conexao, escolhido, tipo, inicial?.referencia]);

  const ref = tipo === "commit" ? commit.trim().toLowerCase() : referencia;
  const commitInvalido = tipo === "commit" && commit.trim() !== "" && !COMMIT.test(commit.trim());
  const pode = conexao !== null && escolhido !== null && Boolean(ref) && !commitInvalido && !preparando;

  async function preparar() {
    if (!token || !pode || !escolhido || conexao === null) return;
    setPreparando(true);
    setErro(null);
    try {
      onPreparado(await prepararDoGithub({ conexao_id: conexao, dono: escolhido.owner, repositorio: escolhido.name, referencia: ref, tipo }, token));
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não deu para preparar.");
    } finally {
      setPreparando(false);
    }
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

  return (
    <div className="space-y-5" data-testid="origem-github">
      <div className="grid gap-4 md:grid-cols-2">
        <Field>
          <Label htmlFor="pub-conexao">Conexão</Label>
          <Select id="pub-conexao" value={conexao ?? ""} onChange={(e) => setConexao(Number(e.target.value))}>
            {ativas.map((c) => {
              const situacao = c.situacao && c.situacao !== "ativa" ? ` (${conexaoDoGithubMeta(c.situacao).label.toLowerCase()})` : "";
              return <option key={c.id} value={c.id}>{nomeDaConexao(c)} · {c.account_login}{situacao}</option>;
            })}
          </Select>
        </Field>
        <Field>
          <Label htmlFor="pub-repositorio">Repositório</Label>
          <Select id="pub-repositorio" value={repo} disabled={!repos} onChange={(e) => setRepo(e.target.value)}>
            <option value="">{repos ? (repos.length ? "Escolha o repositório" : "Nenhum repositório com acesso") : "…"}</option>
            {(repos ?? []).map((r) => <option key={r.id} value={r.full_name}>{r.full_name}{r.private ? " (privado)" : ""}</option>)}
          </Select>
        </Field>
      </div>

      <Field>
        <Label>Referência</Label>
        <div className="flex flex-col gap-3 md:flex-row md:items-center">
          <Tabs items={TIPOS} value={tipo} onValueChange={(v) => { setTipo(v as TipoDeReferencia); setErro(null); }} />
          {tipo === "commit" ? (
            <Input aria-label="Commit" className="tabular md:max-w-md" value={commit} onChange={(e) => setCommit(e.target.value)}
              placeholder="Hash completo do commit (40 caracteres)" spellCheck={false} />
          ) : tipo === "ramo" ? (
            <Select aria-label="Ramo" className="md:max-w-xs" value={referencia} disabled={!ramos || !escolhido} onChange={(e) => setReferencia(e.target.value)}>
              {!ramos && <option value="">{escolhido ? "…" : "Escolha o repositório"}</option>}
              {(ramos ?? []).map((r) => <option key={r} value={r}>{r}</option>)}
            </Select>
          ) : (
            <Select aria-label="Tag" className="md:max-w-xs" value={referencia} disabled={!tags || !escolhido} onChange={(e) => setReferencia(e.target.value)}>
              {!tags && <option value="">{escolhido ? "…" : "Escolha o repositório"}</option>}
              {tags?.length === 0 && <option value="">Nenhuma tag</option>}
              {(tags ?? []).map((t) => <option key={t.nome} value={t.nome}>{t.nome} · {t.commit.slice(0, 7)}</option>)}
            </Select>
          )}
        </div>
        {commitInvalido && <p className="text-sm text-destructive">Use o hash completo do commit: 40 caracteres de 0 a 9 e a a f.</p>}
      </Field>

      {carregando && <p className="text-sm text-muted-foreground" aria-live="polite">{carregando}</p>}
      {erroDaLista && <p role="alert" className="text-sm text-destructive">{erroDaLista}</p>}

      <div className="flex flex-wrap items-center gap-3">
        <Button onClick={() => void preparar()} disabled={!pode} data-testid="preparar-github">
          <GitBranch className="h-4 w-4" /> Preparar
        </Button>
        <p className="text-sm text-muted-foreground">O Portal baixa exatamente esse commit e monta o relatório.</p>
      </div>
      {preparando && <LoadingState label="Baixando o commit e montando o relatório… pode levar alguns segundos." />}
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
    </div>
  );
}
