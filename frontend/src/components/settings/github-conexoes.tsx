"use client";

import { useState } from "react";
import { Github, KeyRound, Power, PowerOff, RefreshCw, Trash2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Label } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { relativo } from "@/lib/fila";
import { conexaoDoGithubMeta } from "@/lib/status";
import { cn, formatDate } from "@/lib/utils";
import type { GithubIntegration } from "@/types/automation-import";

/*
 * Conexões com o GitHub por token fine-grained (09/12/2026, a forma padrão): o token só lê os repositórios escolhidos
 * no GitHub. O Portal guarda o token cifrado e nunca o devolve; ele só vai no corpo do POST/PUT.
 */

const NOVO_TOKEN = "https://github.com/settings/personal-access-tokens/new";

const TIPO: Record<GithubIntegration["auth_kind"], string> = { token: "Token", oauth: "Pelo código", app: "GitHub App" };

export function nomeDaConexao(c: Pick<GithubIntegration, "nome" | "account_login">): string {
  return c.nome?.trim() || c.account_login;
}

function diasAte(iso: string, agora = Date.now()): number {
  return Math.ceil((new Date(iso).getTime() - agora) / 86_400_000);
}

function quantasUsam(n: number): string {
  if (n === 0) return "Nenhuma automação usa";
  return n === 1 ? "1 automação usa" : `${n} automações usam`;
}

/** Passo a passo para criar o token no GitHub e o formulário (nome e token). */
export function ConectarComToken({ onConectada, onCancelar }: { onConectada: (c: GithubIntegration) => void; onCancelar: () => void }) {
  const { token: sessao } = useAuth();
  const [nome, setNome] = useState("");
  const [valor, setValor] = useState("");
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function conectar() {
    if (!sessao) return;
    setSalvando(true);
    setErro(null);
    try {
      const criada = await apiRequest<GithubIntegration>("/integrations/github/token", {
        method: "POST", token: sessao, body: JSON.stringify({ nome: nome.trim(), token: valor.trim() }),
      });
      setValor("");
      onConectada(criada);
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não deu para conectar.");
    } finally {
      setSalvando(false);
    }
  }

  return (
    <div className="space-y-5 rounded-lg border border-border p-5" data-testid="github-token-form">
      <div className="space-y-1">
        <p className="text-base font-medium text-titulo">Conectar com um token do GitHub</p>
        <p className="text-sm text-muted-foreground">
          O token fine-grained só lê os repositórios que você escolher. O Portal guarda o token cifrado e nunca o mostra de novo.
        </p>
      </div>
      <ol className="list-decimal space-y-2 pl-5 text-sm">
        <li>
          Abra{" "}
          <a className="font-medium text-primary underline-offset-2 hover:underline" href={NOVO_TOKEN} target="_blank" rel="noopener noreferrer">
            github.com/settings/personal-access-tokens/new
          </a>.
        </li>
        <li>Em <b>Resource owner</b>, escolha a conta ou a organização dos repositórios.</li>
        <li>Em <b>Expiration</b>, escolha uma validade. O Portal avisa 15 dias antes de vencer.</li>
        <li>Em <b>Repository access</b>, marque <b>Only select repositories</b> e escolha os repositórios das automações.</li>
        <li>Em <b>Repository permissions</b>, dê <b>Contents: Read-only</b>. Nada além disso.</li>
        <li>Clique em <b>Generate token</b>, copie o token (começa com <span className="tabular">github_pat_</span>) e cole aqui.</li>
      </ol>
      <div className="grid gap-4 sm:grid-cols-2">
        <Field>
          <Label htmlFor="github-nome">Nome</Label>
          <Input id="github-nome" value={nome} maxLength={100} onChange={(e) => setNome(e.target.value)} placeholder="Ex.: Automações da Biason" />
        </Field>
        <Field>
          <Label htmlFor="github-token">Token</Label>
          <Input id="github-token" type="password" autoComplete="off" spellCheck={false} value={valor}
            onChange={(e) => setValor(e.target.value)} placeholder="github_pat_…" />
        </Field>
      </div>
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      <div className="flex flex-wrap gap-2">
        <Button onClick={() => void conectar()} disabled={salvando || !nome.trim() || !valor.trim()}>
          {salvando ? <Spinner className="h-4 w-4" /> : <KeyRound className="h-4 w-4" />} Conectar
        </Button>
        <Button variant="ghost" onClick={onCancelar} disabled={salvando}>Cancelar</Button>
      </div>
    </div>
  );
}

type Confirmacao = "desativar" | "apagar" | null;

/** Uma conexão: nome, conta, tipo, situação, validade, última conferência e quantas automações usam, com as ações. */
export function LinhaDaConexao({ conexao: c, onMudou }: { conexao: GithubIntegration; onMudou: () => Promise<unknown> | void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [ocupado, setOcupado] = useState<string | null>(null);
  const [trocando, setTrocando] = useState(false);
  const [confirmar, setConfirmar] = useState<Confirmacao>(null);
  const meta = conexaoDoGithubMeta(c.situacao ?? (c.suspended_at ? "desativada" : "ativa"));
  const desativada = c.situacao === "desativada" || (!c.situacao && Boolean(c.suspended_at));
  const usam = c.projetos_vinculados ?? 0;
  const nome = nomeDaConexao(c);

  async function acao(rota: "testar" | "desativar" | "reativar", aviso: string) {
    if (!token) return;
    setOcupado(rota);
    try {
      const r = await apiRequest<GithubIntegration>(`/integrations/github/${c.id}/${rota}`, { method: "POST", token });
      const falhou = rota === "testar" && r.validacao && r.validacao !== "ok";
      toast({ title: falhou ? "A conferência falhou" : aviso, description: rota === "testar" ? r.validacao_mensagem ?? undefined : undefined,
        kind: falhou ? "error" : "success" });
      setConfirmar(null);
      await onMudou();
    } catch (err) {
      toast({ title: "Não deu para concluir", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(null);
    }
  }

  async function apagar() {
    if (!token) return;
    setOcupado("apagar");
    try {
      await apiRequest(`/integrations/github/${c.id}`, { method: "DELETE", token });
      toast({ title: "Conexão apagada", kind: "success" });
      setConfirmar(null);
      await onMudou();
    } catch (err) {
      toast({ title: "Não deu para apagar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(null);
    }
  }

  return (
    <li className="flex flex-col gap-3 px-4 py-4 lg:flex-row lg:items-start lg:justify-between" data-testid={`conexao-${c.id}`}>
      <div className="flex min-w-0 gap-3">
        <span className="flex h-9 w-9 shrink-0 items-center justify-center rounded-full bg-muted">
          <Github className="h-4 w-4" />
        </span>
        <div className="min-w-0 space-y-1">
          <p className="flex flex-wrap items-center gap-2 text-base font-medium text-titulo">
            {nome} <Badge tone={meta.tone} data-testid="situacao-da-conexao">{meta.label}</Badge>
          </p>
          <p className="text-sm text-muted-foreground">
            {c.account_type === "Organization" ? "Organização" : "Conta"} <span className="font-medium text-foreground">{c.account_login}</span>
            {" · "}{TIPO[c.auth_kind] ?? c.auth_kind}
          </p>
          <Validade conexao={c} />
          {c.auth_kind === "token" && (
            <p className={cn("text-sm", c.validacao && c.validacao !== "ok" ? "text-destructive" : "text-muted-foreground")} data-testid="conferencia">
              {c.validada_em ? `Conferida ${relativo(c.validada_em)}` : "Ainda não conferida"}
              {c.validacao_mensagem ? `: ${c.validacao_mensagem}` : ""}
            </p>
          )}
          <p className="text-sm text-muted-foreground" data-testid="usam">
            {quantasUsam(usam)}{usam > 0 && !desativada ? " · para parar, desative em vez de apagar" : ""}
          </p>
        </div>
      </div>
      <div className="flex shrink-0 flex-wrap items-center gap-2">
        {!desativada && (
          <Button size="sm" variant="outline" disabled={ocupado !== null} onClick={() => void acao("testar", "Conexão conferida")}>
            {ocupado === "testar" ? <Spinner className="h-4 w-4" /> : <RefreshCw className="h-4 w-4" />} Testar
          </Button>
        )}
        {c.auth_kind === "token" && (
          <Button size="sm" variant="outline" disabled={ocupado !== null} onClick={() => setTrocando(true)}>
            <KeyRound className="h-4 w-4" /> Trocar token
          </Button>
        )}
        {desativada ? (
          <Button size="sm" variant="outline" disabled={ocupado !== null} onClick={() => void acao("reativar", "Conexão reativada")}>
            {ocupado === "reativar" ? <Spinner className="h-4 w-4" /> : <Power className="h-4 w-4" />} Reativar
          </Button>
        ) : (
          <Button size="sm" variant="ghost" disabled={ocupado !== null} onClick={() => setConfirmar("desativar")}>
            <PowerOff className="h-4 w-4" /> Desativar
          </Button>
        )}
        {usam === 0 && (
          <Button size="icon" variant="ghost" aria-label={`Apagar ${nome}`} disabled={ocupado !== null} onClick={() => setConfirmar("apagar")}>
            <Trash2 className="h-4 w-4" />
          </Button>
        )}
      </div>

      {trocando && <TrocarToken conexao={c} onFechar={() => setTrocando(false)} onTrocado={onMudou} />}

      <Modal open={confirmar === "desativar"} onClose={() => setConfirmar(null)} title={`Desativar ${nome}?`}
        footer={<>
          <Button variant="ghost" onClick={() => setConfirmar(null)}>Cancelar</Button>
          <Button onClick={() => void acao("desativar", "Conexão desativada")} disabled={ocupado !== null} data-testid="confirmar-desativar">
            {ocupado === "desativar" && <Spinner className="h-4 w-4" />} Desativar
          </Button>
        </>}>
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          <li>O Portal deixa de usar esta conexão: não dá para preparar versões novas por ela.</li>
          <li>{usam > 0 ? `${quantasUsam(usam)} esta conexão; as versões já publicadas continuam valendo.` : "Nenhuma automação usa esta conexão."}</li>
          <li>Nada é apagado: <b>Reativar</b> volta a usar o mesmo token.</li>
        </ul>
      </Modal>

      <Modal open={confirmar === "apagar"} onClose={() => setConfirmar(null)} title={`Apagar ${nome}?`}
        footer={<>
          <Button variant="ghost" onClick={() => setConfirmar(null)}>Cancelar</Button>
          <Button variant="destructive" onClick={() => void apagar()} disabled={ocupado !== null} data-testid="confirmar-apagar">
            {ocupado === "apagar" && <Spinner className="h-4 w-4" />} Apagar
          </Button>
        </>}>
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          <li>A conexão e o acesso guardado saem do Portal.</li>
          <li>Para cancelar o token também no GitHub, apague-o em github.com/settings/personal-access-tokens.</li>
        </ul>
      </Modal>
    </li>
  );
}

function Validade({ conexao: c }: { conexao: GithubIntegration }) {
  if (c.auth_kind !== "token") return null;
  if (!c.token_expira_em) return <p className="text-sm text-muted-foreground" data-testid="validade">Sem data de validade</p>;
  const dias = diasAte(c.token_expira_em);
  if (dias <= 0 || c.situacao === "vencida") {
    return <p className="text-sm font-medium text-destructive" data-testid="validade">Venceu em {formatDate(c.token_expira_em)}: troque o token</p>;
  }
  const breve = c.situacao === "vence_em_breve";
  return (
    <p className={cn("text-sm", breve ? "font-medium text-warning" : "text-muted-foreground")} data-testid="validade">
      Vale até {formatDate(c.token_expira_em)}
      {breve ? ` · vence em ${dias === 1 ? "1 dia" : `${dias} dias`}` : ""}
    </p>
  );
}

function TrocarToken({ conexao: c, onFechar, onTrocado }: {
  conexao: GithubIntegration; onFechar: () => void; onTrocado: () => Promise<unknown> | void;
}) {
  const { token: sessao } = useAuth();
  const { toast } = useToast();
  const [valor, setValor] = useState("");
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function trocar() {
    if (!sessao) return;
    setSalvando(true);
    setErro(null);
    try {
      await apiRequest<GithubIntegration>(`/integrations/github/${c.id}/token`, {
        method: "PUT", token: sessao, body: JSON.stringify({ token: valor.trim() }),
      });
      setValor("");
      toast({ title: "Token trocado", description: "As automações ligadas a esta conexão continuam funcionando.", kind: "success" });
      onFechar();
      await onTrocado();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não deu para trocar o token.");
    } finally {
      setSalvando(false);
    }
  }

  return (
    <Modal open onClose={onFechar} title="Trocar o token" description={`${nomeDaConexao(c)} · conta ${c.account_login}`}
      footer={<>
        <Button variant="ghost" onClick={onFechar} disabled={salvando}>Cancelar</Button>
        <Button onClick={() => void trocar()} disabled={salvando || !valor.trim()} data-testid="confirmar-troca">
          {salvando ? <Spinner className="h-4 w-4" /> : <KeyRound className="h-4 w-4" />} Trocar token
        </Button>
      </>}>
      <div className="space-y-4" data-testid="trocar-token">
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          <li>O token novo precisa ser da mesma conta do GitHub (<b>{c.account_login}</b>), com os mesmos repositórios.</li>
          <li>As automações ligadas a esta conexão continuam funcionando; o token antigo deixa de ser usado.</li>
        </ul>
        <Field>
          <Label htmlFor="github-token-novo">Token novo</Label>
          <Input id="github-token-novo" type="password" autoComplete="off" spellCheck={false} value={valor}
            onChange={(e) => setValor(e.target.value)} placeholder="github_pat_…" />
        </Field>
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </Modal>
  );
}
