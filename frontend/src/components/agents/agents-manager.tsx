"use client";

import { useMemo } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { AlertTriangle, Copy, Cpu, Search, Server } from "lucide-react";

import { AgentStatusRow, IdentidadeBadges } from "@/components/agents/agent-status-badges";
import { InstaladorNoPortal } from "@/components/agents/instalador-do-agent";
import { VersoesDoPortalBiason } from "@/components/agents/versoes-do-agent";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { FiltrosEscondidos } from "@/components/shared/filtros-escondidos";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { agentPoolLabel } from "@/lib/agent-policies";
import { copiarTexto } from "@/lib/copiar";
import { AGENT_ADMINISTRATIVE_STATUS, AGENT_IDENTIDADE, WORKER_STATUS } from "@/lib/status";
import { cn, relativeFromNow } from "@/lib/utils";
import type { Agent } from "@/types/agent";

type InstallerConfig = { portal_url?: string; central_api_url: string; central_websocket_url: string };

const POLL = 5000;
const CONECTIVIDADES = ["online", "connecting", "stale", "disconnected", "offline"];
const SITUACOES = ["enabled", "draining", "maintenance", "updating", "disabled"];
const IDENTIDADES = ["aprovada", "quarentena", "revogada"];
const ORDEM_DA_IDENTIDADE: Record<string, number> = { aprovada: 0, quarentena: 1, revogada: 2 };

/** O instalador recebe só o endereço do Portal (sem token nem credencial). */
function enderecoDoPortal(config: InstallerConfig | null | undefined): string {
  return config?.portal_url ?? (config?.central_api_url ?? "").replace(/\/api\/?$/, "");
}

export function AgentsManager() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();

  const agents = useApi<Agent[]>("/agents", { pollMs: POLL });
  const installer = useApi<InstallerConfig>("/workers/installer-config");

  const query = searchParams.get("q") ?? "";
  const connectivity = searchParams.get("connectivity") ?? "";
  const adminStatus = searchParams.get("admin") ?? "";
  const identidade = searchParams.get("identidade") ?? "";

  function setQuery(patch: Record<string, string | null>) {
    const params = new URLSearchParams(searchParams.toString());
    Object.entries(patch).forEach(([key, value]) => {
      if (!value) params.delete(key);
      else params.set(key, value);
    });
    const qs = params.toString();
    router.replace(qs ? `${pathname}?${qs}` : pathname, { scroll: false });
  }

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (agents.data ?? [])
      .filter((agent) => {
        if (connectivity && agent.connectivity_status !== connectivity) return false;
        if (adminStatus && agent.administrative_status !== adminStatus) return false;
        if (identidade && agent.identity_status !== identidade) return false;
        if (!q) return true;
        return agent.name.toLowerCase().includes(q) || agent.hostname.toLowerCase().includes(q) || agent.id.toLowerCase().includes(q);
      })
      .sort((a, b) => (ORDEM_DA_IDENTIDADE[a.identity_status ?? ""] ?? 3) - (ORDEM_DA_IDENTIDADE[b.identity_status ?? ""] ?? 3)
        || a.name.localeCompare(b.name, "pt-BR"));
  }, [agents.data, query, connectivity, adminStatus, identidade]);

  if (agents.error) return <ErrorState message={agents.error} onRetry={agents.refetch} />;

  const nenhum = (agents.data ?? []).length === 0;

  return (
    <div className="space-y-6">
      <EnderecoDoPortal endereco={enderecoDoPortal(installer.data)} carregando={installer.loading} />
      <InstaladorNoPortal />
      <VersoesDoPortalBiason />

      <FiltrosEscondidos ativos={[connectivity, adminStatus, identidade].filter(Boolean).length} className="sm:grid-cols-3">
        <div className="relative">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
          <Input className="pl-9" placeholder="Buscar por nome, hostname ou id" value={query} onChange={(e) => setQuery({ q: e.target.value })}
            aria-label="Buscar Agent" />
        </div>
        <Select value={connectivity} onChange={(e) => setQuery({ connectivity: e.target.value || null })} aria-label="Conexão">
          <option value="">Toda conexão</option>
          {CONECTIVIDADES.map((c) => <option key={c} value={c}>{WORKER_STATUS[c]?.label ?? c}</option>)}
        </Select>
        <Select value={adminStatus} onChange={(e) => setQuery({ admin: e.target.value || null })} aria-label="Situação">
          <option value="">Toda situação</option>
          {SITUACOES.map((s) => <option key={s} value={s}>{AGENT_ADMINISTRATIVE_STATUS[s]?.label ?? s}</option>)}
        </Select>
        <Select value={identidade} onChange={(e) => setQuery({ identidade: e.target.value || null })} aria-label="Identidade">
          <option value="">Toda identidade</option>
          {IDENTIDADES.map((i) => <option key={i} value={i}>{AGENT_IDENTIDADE[i]?.label ?? i}</option>)}
        </Select>
      </FiltrosEscondidos>

      {agents.loading ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {Array.from({ length: 3 }).map((_, i) => (
            <Skeleton key={i} className="h-48 rounded-lg" />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Server}
          title={nenhum ? "Nenhum Agent ainda" : "Nenhum Agent encontrado"}
          description={nenhum
            ? "Instale o Agent na máquina com o endereço do Portal acima. O pedido de cadastro aparece em Máquinas, onde quem gerencia confere o código e aprova."
            : "Ajuste a busca ou os filtros."}
          action={nenhum ? <Button asChild variant="outline"><Link href="/maquinas">Ir para Máquinas</Link></Button> : undefined}
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((agent) => (
            <AgentCard key={agent.id} agent={agent} />
          ))}
        </div>
      )}
    </div>
  );
}

function EnderecoDoPortal({ endereco, carregando }: { endereco: string; carregando: boolean }) {
  const { toast } = useToast();
  return (
    <Card className="flex flex-col gap-3 p-5 lg:flex-row lg:items-center lg:justify-between" data-testid="endereco-do-portal">
      <div className="min-w-0 space-y-1">
        <p className="text-sm font-semibold text-titulo">Endereço do Portal para instalar o Agent</p>
        <p className="tabular truncate text-base">{carregando ? "Carregando…" : endereco || "—"}</p>
        <p className="text-sm text-muted-foreground">
          O instalador só precisa deste endereço. Depois, a máquina pede cadastro e quem gerencia aprova em{" "}
          <Link href="/maquinas" className="font-medium text-primary hover:underline">Máquinas</Link>, conferindo o código.
        </p>
      </div>
      <Button variant="outline" disabled={carregando || !endereco}
        onClick={async () => { if (await copiarTexto(endereco)) toast({ title: "Endereço copiado", kind: "success" }); }}>
        <Copy className="h-4 w-4" /> Copiar endereço
      </Button>
    </Card>
  );
}

function AgentCard({ agent }: { agent: Agent }) {
  const poolEntries = Object.entries(agent.pools);
  const aprovado = !agent.identity_status || agent.identity_status === "aprovada";
  return (
    <Card className={cn("h-full p-5 transition-colors hover:border-primary/40", agent.identity_status === "revogada" && "opacity-70")}
      data-testid="cartao-do-agent">
      <Link href={`/workers/${agent.id}`} className="block min-w-0">
        <h3 className="truncate font-display text-lg font-semibold hover:text-primary">{agent.name}</h3>
        <p className="tabular mt-0.5 truncate text-sm text-muted-foreground">{agent.hostname}</p>
      </Link>

      {aprovado ? <AgentStatusRow agent={agent} className="mt-3" /> : null}
      <IdentidadeBadges agent={agent} className="mt-2" />

      {agent.identity_status === "aprovada" && !agent.machine_id && (
        <div className="mt-3 flex items-start gap-1.5 rounded-md bg-warning/10 px-2 py-1.5 text-sm text-warning">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>Sem máquina: não recebe trabalho.</span>
        </div>
      )}

      {aprovado && agent.alerts.length > 0 && (
        <div className="mt-3 flex items-start gap-1.5 rounded-md bg-warning/10 px-2 py-1.5 text-sm text-warning">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span className="truncate">{agent.alerts.join(", ")}</span>
        </div>
      )}

      {aprovado && poolEntries.length > 0 && (
        <div className="mt-4 space-y-2">
          {poolEntries.map(([poolType, pool]) => {
            const pct = pool.effective_total > 0 ? Math.min(100, ((pool.used + pool.reserved) / pool.effective_total) * 100) : 0;
            return (
              <div key={poolType} className="space-y-1">
                <div className="flex items-center justify-between text-sm text-muted-foreground">
                  <span className="inline-flex items-center gap-1.5">
                    <Cpu className="h-3.5 w-3.5" /> {agentPoolLabel(poolType)}
                  </span>
                  <span className="tabular font-medium text-foreground">
                    {pool.used + pool.reserved}/{pool.effective_total}
                  </span>
                </div>
                <div className="h-1.5 overflow-hidden rounded-full bg-muted">
                  <div className={pct >= 100 ? "h-full rounded-full bg-destructive" : "h-full rounded-full bg-primary"} style={{ width: `${pct}%` }} />
                </div>
              </div>
            );
          })}
        </div>
      )}

      <div className="mt-4 text-sm text-muted-foreground">Visto {relativeFromNow(agent.last_seen_at)}</div>
      {agent.current_version && (
        <div className="tabular mt-1 text-sm text-muted-foreground">
          Agent {agent.current_version}
          {agent.desired_version && agent.desired_version !== agent.current_version ? ` → ${agent.desired_version}` : ""}
        </div>
      )}
    </Card>
  );
}
