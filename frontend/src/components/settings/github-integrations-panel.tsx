"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Check, Copy, ExternalLink, Github, Trash2 } from "lucide-react";

import { SectionCard } from "@/components/shared/section-card";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import type { GithubCodigo, GithubConferencia, GithubIntegration, GithubOauthConfig } from "@/types/automation-import";

/*
 * Conectar o GitHub pelo código (04/12/2026, OAuth device flow): o Portal pede um código ao GitHub, a
 * pessoa digita em github.com/login/device e esta tela confere sozinha no ritmo que o GitHub manda.
 * Sem Client ID no servidor, o primeiro passo é registrar um OAuth App uma vez e colar o Client ID aqui.
 */

const NOVO_OAUTH_APP = "https://github.com/settings/applications/new";

type Etapa = { tipo: "lista" } | { tipo: "client_id" } | { tipo: "codigo"; codigo: GithubCodigo } | { tipo: "fim"; motivo: "vencido" | "negado" };

export function GithubIntegrationsPanel() {
  const { token } = useAuth();
  const { toast } = useToast();
  const router = useRouter();
  const searchParams = useSearchParams();
  const integrations = useApi<GithubIntegration[]>("/integrations/github");
  const oauth = useApi<GithubOauthConfig>("/integrations/github/oauth");
  const [etapa, setEtapa] = useState<Etapa>({ tipo: "lista" });
  const [pedindo, setPedindo] = useState(false);

  // Volta do caminho antigo (instalação do GitHub App).
  useEffect(() => {
    const status = searchParams.get("github");
    if (!status) return;
    if (status === "connected") {
      toast({ title: "GitHub conectado", kind: "success" });
      void integrations.refetch();
    } else if (status === "error") {
      toast({ title: "Não deu para conectar o GitHub", description: searchParams.get("reason") ?? undefined, kind: "error" });
    }
    router.replace("/settings/integrations");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [searchParams]);

  /** ``jaTemClientId``: acabou de salvar o Client ID (os dados da tela ainda não recarregaram). */
  async function conectar(jaTemClientId = false) {
    if (!token) return;
    if (!jaTemClientId && !oauth.data?.configurado) {
      setEtapa({ tipo: "client_id" });
      return;
    }
    setPedindo(true);
    try {
      const codigo = await apiRequest<GithubCodigo>("/integrations/github/device/inicio", { method: "POST", token });
      setEtapa({ tipo: "codigo", codigo });
    } catch (err) {
      toast({ title: "Não deu para pedir o código", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setPedindo(false);
    }
  }

  async function conectado(conta?: string) {
    toast({ title: "GitHub conectado", description: conta ? `Conta ${conta}.` : undefined, kind: "success" });
    setEtapa({ tipo: "lista" });
    await integrations.refetch();
  }

  async function disconnect(integration: GithubIntegration) {
    if (!token) return;
    if (!window.confirm(`Desconectar a conta GitHub "${integration.account_login}"?`)) return;
    try {
      await apiRequest(`/integrations/github/${integration.id}`, { method: "DELETE", token });
      toast({ title: "Conta desconectada", kind: "success" });
      await integrations.refetch();
    } catch (err) {
      toast({ title: "Não deu para desconectar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    }
  }

  const lista = integrations.data ?? [];

  return (
    <SectionCard title="GitHub" description="Contas usadas para importar automações dos repositórios.">
      {etapa.tipo === "client_id" ? (
        <RegistrarClientId
          onSalvo={async () => {
            await oauth.refetch();
            await conectar(true);
          }}
          onCancelar={() => setEtapa({ tipo: "lista" })}
        />
      ) : etapa.tipo === "codigo" ? (
        <DigitarCodigo
          codigo={etapa.codigo}
          onConectado={conectado}
          onFim={(motivo) => setEtapa({ tipo: "fim", motivo })}
          onCancelar={() => setEtapa({ tipo: "lista" })}
        />
      ) : etapa.tipo === "fim" ? (
        <div className="space-y-3 rounded-lg border border-border p-5" data-testid="github-fim">
          <p className="text-base font-medium">
            {etapa.motivo === "vencido" ? "O código venceu antes da confirmação." : "A autorização foi recusada no GitHub."}
          </p>
          <div className="flex gap-2">
            <Button onClick={() => void conectar()} disabled={pedindo}>
              {pedindo ? <Spinner className="h-4 w-4" /> : <Github className="h-4 w-4" />} Pedir outro código
            </Button>
            <Button variant="ghost" onClick={() => setEtapa({ tipo: "lista" })}>
              Voltar
            </Button>
          </div>
        </div>
      ) : integrations.error ? (
        <ErrorState message={integrations.error} onRetry={integrations.refetch} />
      ) : integrations.loading || oauth.loading ? (
        <Skeleton className="h-24 rounded-lg" />
      ) : lista.length === 0 ? (
        <EmptyState
          icon={Github}
          title="Nenhuma conta conectada"
          description="Entre com a sua conta do GitHub para importar automações dos repositórios."
          action={
            <Button onClick={() => void conectar()} disabled={pedindo}>
              {pedindo ? <Spinner className="h-4 w-4" /> : <Github className="h-4 w-4" />} Conectar GitHub
            </Button>
          }
        />
      ) : (
        <div className="space-y-3">
          <ul className="divide-y divide-border rounded-lg border border-border">
            {lista.map((i) => (
              <li key={i.id} className="flex items-center justify-between gap-3 px-4 py-3">
                <div className="flex items-center gap-3">
                  <span className="flex h-9 w-9 items-center justify-center rounded-full bg-muted">
                    <Github className="h-4 w-4" />
                  </span>
                  <div>
                    <p className="text-base font-medium">{i.account_login}</p>
                    <p className="text-sm text-muted-foreground">
                      {i.account_type === "Organization" ? "Organização" : "Conta"} ·{" "}
                      {i.auth_kind === "oauth" ? "entrou pelo código" : "GitHub App"}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <Badge tone={i.suspended_at ? "warning" : "success"}>{i.suspended_at ? "Suspensa" : "Ativa"}</Badge>
                  <Button variant="ghost" size="icon" aria-label={`Desconectar ${i.account_login}`} onClick={() => disconnect(i)}>
                    <Trash2 className="h-4 w-4" />
                  </Button>
                </div>
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap gap-2">
            <Button variant="outline" size="sm" onClick={() => void conectar()} disabled={pedindo}>
              {pedindo ? <Spinner className="h-4 w-4" /> : <Github className="h-4 w-4" />} Conectar outra conta
            </Button>
            {oauth.data?.origem === "portal" && (
              <Button variant="ghost" size="sm" onClick={() => setEtapa({ tipo: "client_id" })}>
                Trocar o Client ID
              </Button>
            )}
          </div>
        </div>
      )}
    </SectionCard>
  );
}

function DigitarCodigo({
  codigo,
  onConectado,
  onFim,
  onCancelar,
}: {
  codigo: GithubCodigo;
  onConectado: (conta?: string) => void;
  onFim: (motivo: "vencido" | "negado") => void;
  onCancelar: () => void;
}) {
  const { token } = useAuth();
  const [copiado, setCopiado] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const ativo = useRef(true);

  useEffect(() => {
    ativo.current = true;
    let espera: ReturnType<typeof setTimeout> | undefined;
    async function conferir(intervalo: number) {
      if (!ativo.current || !token) return;
      try {
        const r = await apiRequest<GithubConferencia>(`/integrations/github/device/${codigo.id}/conferir`, { method: "POST", token });
        if (!ativo.current) return;
        setErro(null);
        if (r.situacao === "conectado") return onConectado(r.conta);
        if (r.situacao === "vencido" || r.situacao === "negado") return onFim(r.situacao);
        espera = setTimeout(() => void conferir(r.interval), r.interval * 1000);
      } catch (err) {
        if (!ativo.current) return;
        setErro(err instanceof Error ? err.message : "Falha ao conferir.");
        espera = setTimeout(() => void conferir(intervalo), (intervalo + 5) * 1000);
      }
    }
    espera = setTimeout(() => void conferir(codigo.interval), codigo.interval * 1000);
    return () => {
      ativo.current = false;
      if (espera) clearTimeout(espera);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [codigo.id, token]);

  const valeAte = new Date(codigo.expira_em).toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });

  return (
    <div className="space-y-5 rounded-lg border border-border p-5" data-testid="github-codigo">
      <div className="space-y-1">
        <p className="text-base font-medium">Digite este código no GitHub</p>
        <p className="text-sm text-muted-foreground">Abra a página do GitHub, entre com a sua conta e autorize. Esta tela atualiza sozinha.</p>
      </div>
      <p className="tabular select-all text-4xl font-semibold tracking-[0.3em]" data-testid="github-user-code">
        {codigo.user_code}
      </p>
      <div className="flex flex-wrap gap-2">
        <Button asChild>
          <a href={codigo.verification_uri} target="_blank" rel="noopener noreferrer">
            <ExternalLink className="h-4 w-4" /> Abrir o GitHub
          </a>
        </Button>
        <Button
          variant="outline"
          onClick={() => {
            void navigator.clipboard.writeText(codigo.user_code).then(() => setCopiado(true)).catch(() => undefined);
          }}
        >
          {copiado ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {copiado ? "Copiado" : "Copiar código"}
        </Button>
        <Button variant="ghost" onClick={onCancelar}>
          Cancelar
        </Button>
      </div>
      <p className="flex items-center gap-2 text-sm text-muted-foreground">
        <Spinner className="h-4 w-4" /> Esperando a confirmação · o código vale até <span className="tabular">{valeAte}</span>
      </p>
      {erro && <p className="text-sm text-destructive">{erro}</p>}
    </div>
  );
}

function RegistrarClientId({ onSalvo, onCancelar }: { onSalvo: () => void; onCancelar: () => void }) {
  const { token } = useAuth();
  const [valor, setValor] = useState("");
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function salvar() {
    if (!token) return;
    setSalvando(true);
    setErro(null);
    try {
      await apiRequest("/integrations/github/oauth", { method: "PUT", token, body: JSON.stringify({ client_id: valor.trim() }) });
      onSalvo();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não deu para salvar.");
    } finally {
      setSalvando(false);
    }
  }

  return (
    <div className="space-y-5 rounded-lg border border-border p-5" data-testid="github-client-id">
      <div className="space-y-1">
        <p className="text-base font-medium">Antes, registre o Portal no GitHub (uma vez só)</p>
        <p className="text-sm text-muted-foreground">
          O GitHub só deixa entrar por um aplicativo registrado. Depois disso, qualquer pessoa conecta só com um código.
        </p>
      </div>
      <ol className="list-decimal space-y-2 pl-5 text-sm">
        <li>
          Abra{" "}
          <a className="font-medium text-primary underline-offset-2 hover:underline" href={NOVO_OAUTH_APP} target="_blank" rel="noopener noreferrer">
            github.com/settings/applications/new
          </a>{" "}
          (para a organização: Settings da organização › Developer settings › OAuth Apps).
        </li>
        <li>
          Nome: <b>Portal de Automações Biason</b>. Homepage URL: o endereço do Portal. Authorization callback URL:{" "}
          <span className="tabular">http://localhost</span> (não é usado).
        </li>
        <li>
          Clique em <b>Register application</b>, marque <b>Enable Device Flow</b> e salve.
        </li>
        <li>Copie o <b>Client ID</b> e cole aqui. Não precisa gerar segredo.</li>
      </ol>
      <div className="flex flex-wrap gap-2">
        <Input
          className="max-w-xs"
          placeholder="Client ID (ex.: Ov23li...)"
          value={valor}
          onChange={(e) => setValor(e.target.value)}
          aria-label="Client ID do OAuth App"
        />
        <Button onClick={salvar} disabled={salvando || valor.trim().length < 8}>
          {salvando && <Spinner className="h-4 w-4" />} Salvar
        </Button>
        <Button variant="ghost" onClick={onCancelar}>
          Cancelar
        </Button>
      </div>
      {erro && <p className="text-sm text-destructive">{erro}</p>}
    </div>
  );
}
