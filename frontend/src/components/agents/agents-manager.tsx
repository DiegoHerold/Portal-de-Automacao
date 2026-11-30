"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Search, Server, Trash2 } from "lucide-react";

import { ApagarAgent } from "@/components/agents/apagar-agent";
import { AdministrativeStatusBadge, ConnectivityBadge, IdentidadeBadges } from "@/components/agents/agent-status-badges";
import { InstaladorNoPortal } from "@/components/agents/instalador-do-agent";
import { podeVerAsVersoes } from "@/components/agents/versoes-do-agent";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { FiltrosEscondidos } from "@/components/shared/filtros-escondidos";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input, Select } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { podeGerenciar } from "@/lib/permissions";
import { AGENT_ADMINISTRATIVE_STATUS, AGENT_IDENTIDADE, WORKER_STATUS, corDoTom, trocaDeVersaoMeta } from "@/lib/status";
import { cn, relativeFromNow } from "@/lib/utils";
import {
  CAMINHO_DAS_VERSOES,
  descreverAndamento,
  lerVersoes,
  versoesDaMaquina,
  type VersaoNaMaquina,
  type VersoesDoAgent,
} from "@/lib/versoes-do-agent";
import type { Agent } from "@/types/agent";

const POLL = 5000;
const CONECTIVIDADES = ["online", "connecting", "stale", "disconnected", "offline"];
const SITUACOES = ["enabled", "draining", "maintenance", "updating", "disabled"];
const IDENTIDADES = ["aprovada", "quarentena", "revogada"];
const ORDEM_DA_IDENTIDADE: Record<string, number> = { aprovada: 0, quarentena: 1, revogada: 2 };

export function AgentsManager() {
  const router = useRouter();
  const pathname = usePathname();
  const searchParams = useSearchParams();
  const { user } = useAuth();
  const gestorDeMaquinas = podeGerenciar(user, "maquinas");

  const agents = useApi<Agent[]>("/agents", { pollMs: POLL });
  // A versão do Portal Biason em cada máquina, com o andamento da troca. Sem ela, o cartão mostra a versão do Agent.
  const versoes = useApi<VersoesDoAgent>(podeVerAsVersoes(user) ? CAMINHO_DAS_VERSOES : null, { pollMs: 30000 });
  const versaoPorMaquina = useMemo(
    () => new Map(lerVersoes(versoes.data).maquinas.map((v) => [v.maquina_id, v])), [versoes.data]);
  const [apagando, setApagando] = useState<Agent | null>(null);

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
      <InstaladorNoPortal />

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
            <Skeleton key={i} className="h-40 rounded-lg" />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Server}
          title={nenhum ? "Nenhum Agent ainda" : "Nenhum Agent encontrado"}
          description={nenhum
            ? "Baixe o instalador acima e instale na máquina. O pedido de cadastro aparece em Máquinas, onde quem gerencia confere o código e aprova."
            : "Ajuste a busca ou os filtros."}
          action={nenhum ? <Button asChild variant="outline"><Link href="/maquinas">Ir para Máquinas</Link></Button> : undefined}
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((agent) => (
            <AgentCard key={agent.id} agent={agent} versao={agent.machine_id ? versaoPorMaquina.get(agent.machine_id) : undefined}
              apagar={gestorDeMaquinas && agent.identity_status === "revogada" ? () => setApagando(agent) : undefined} />
          ))}
        </div>
      )}

      {apagando && (
        <ApagarAgent agent={apagando} fechar={() => setApagando(null)}
          apagado={() => {
            const id = apagando.id;
            setApagando(null);
            agents.mutate((lista) => lista?.filter((a) => a.id !== id) ?? lista);
          }} />
      )}
    </div>
  );
}

/** Um Agent: nome, hostname, conexão, identidade, a versão do Portal Biason e quando foi visto. */
function AgentCard({ agent, versao, apagar }: { agent: Agent; versao?: VersaoNaMaquina; apagar?: () => void }) {
  const aprovado = !agent.identity_status || agent.identity_status === "aprovada";
  return (
    <Card className={cn("flex h-full flex-col gap-3 p-5 transition-colors hover:border-primary/40", agent.identity_status === "revogada" && "opacity-70")}
      data-testid="cartao-do-agent" data-agent={agent.id}>
      <div className="flex items-start justify-between gap-3">
        <Link href={`/workers/${agent.id}`} className="block min-w-0">
          <h3 className="truncate font-display text-xl font-semibold text-titulo hover:text-primary">{agent.name}</h3>
          <p className="tabular mt-0.5 truncate text-sm text-muted-foreground">{agent.hostname}</p>
        </Link>
        {apagar && (
          <Button size="sm" variant="ghost" className="shrink-0 text-destructive" onClick={apagar} aria-label={`Apagar o Agent ${agent.name}`}>
            <Trash2 className="h-4 w-4" /> Apagar
          </Button>
        )}
      </div>

      <div className="flex flex-wrap items-center gap-1.5">
        {aprovado && <ConnectivityBadge status={agent.connectivity_status} />}
        {aprovado && agent.administrative_status !== "enabled" && <AdministrativeStatusBadge status={agent.administrative_status} />}
        <IdentidadeBadges agent={agent} />
      </div>

      <div className="mt-auto space-y-0.5">
        <VersaoNoCartao agent={agent} versao={agent.identity_status === "revogada" ? undefined : versao} />
        <p className="text-sm text-muted-foreground">{agent.last_seen_at ? `Visto ${relativeFromNow(agent.last_seen_at)}` : "Ainda não conectou"}</p>
      </div>
    </Card>
  );
}

/**
 * "Portal Biason 0.2.0 → 0.3.0 · Baixando": a versão da máquina e, quando ela está trocando (ou voltou, ou falhou), o
 * passo da troca. Sem a leitura das versões, a versão que o Agent informou.
 */
function VersaoNoCartao({ agent, versao }: { agent: Agent; versao?: VersaoNaMaquina }) {
  const numeros = versao?.tem_agent ? versoesDaMaquina(versao)
    : agent.current_version ? versoesDaMaquina({ atual: agent.current_version, desejada: agent.desired_version }) : null;
  const estado = versao?.tem_agent ? versao.andamento?.state : null;
  const meta = trocaDeVersaoMeta(estado);
  const passo = estado && estado !== "ok" ? descreverAndamento(versao?.andamento, meta.label) : null;
  if (!numeros && !passo) return null;
  return (
    <p className="text-base" data-testid="versao-no-cartao">
      <span className="text-muted-foreground">Portal Biason</span>
      {numeros && <> <span className="tabular font-medium text-foreground">{numeros}</span></>}
      {passo && <span className={corDoTom(meta.tone)}> · {passo}</span>}
    </p>
  );
}
