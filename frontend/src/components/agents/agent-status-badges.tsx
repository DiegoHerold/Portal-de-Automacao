import { Badge } from "@/components/ui/badge";
import { WorkerStatusBadge } from "@/components/ui/status-badge";
import { agentAdministrativeStatusMeta, agentHealthStatusMeta, agentIdentidadeMeta, agentOccupancyStatusMeta, identidadeMeta } from "@/lib/status";
import { cn } from "@/lib/utils";
import type { Agent } from "@/types/agent";

/** connectivity_status reaproveita workerStatusMeta (mesmos valores: connecting/online/stale/disconnected/offline). */
export function ConnectivityBadge({ status, className }: { status: Agent["connectivity_status"]; className?: string }) {
  return <WorkerStatusBadge status={status} className={className} />;
}

export function AdministrativeStatusBadge({ status, className }: { status: Agent["administrative_status"]; className?: string }) {
  const meta = agentAdministrativeStatusMeta(status);
  return (
    <Badge tone={meta.tone} className={className}>
      {meta.label}
    </Badge>
  );
}

export function HealthStatusBadge({ status, className }: { status: Agent["health_status"]; className?: string }) {
  const meta = agentHealthStatusMeta(status);
  return (
    <Badge tone={meta.tone} className={className}>
      {meta.label}
    </Badge>
  );
}

export function OccupancyStatusBadge({ status, className }: { status: Agent["occupancy_status"]; className?: string }) {
  const meta = agentOccupancyStatusMeta(status);
  return (
    <Badge tone={meta.tone} className={className}>
      {meta.label}
    </Badge>
  );
}

/** Combinação compacta das 4 dimensões de status, usada nos cards da lista. */
export function AgentStatusRow({ agent, className }: { agent: Agent; className?: string }) {
  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", className)}>
      <ConnectivityBadge status={agent.connectivity_status} />
      <AdministrativeStatusBadge status={agent.administrative_status} />
      {agent.health_status !== "healthy" && <HealthStatusBadge status={agent.health_status} />}
      {agent.occupancy_status !== "idle" && <OccupancyStatusBadge status={agent.occupancy_status} />}
    </div>
  );
}

/**
 * Identidade do cadastro com aprovação: "Em quarentena" ou "Revogado" quando não está aprovado, e o
 * selo "TPM (declarado)" / "Identidade fraca" enquanto a identidade vale.
 */
export function IdentidadeBadges({ agent, className }: { agent: Agent; className?: string }) {
  const situacao = agentIdentidadeMeta(agent.identity_status);
  const forca = identidadeMeta(agent.identity_strength);
  const mostraSituacao = !!agent.identity_status && agent.identity_status !== "aprovada";
  const mostraForca = !!agent.identity_strength && agent.identity_status !== "revogada";
  if (!mostraSituacao && !mostraForca) return null;
  return (
    <div className={cn("flex flex-wrap items-center gap-1.5", className)}>
      {mostraSituacao && <Badge tone={situacao.tone}><situacao.icon className="h-3.5 w-3.5" /> {situacao.label}</Badge>}
      {mostraForca && <Badge tone={forca.tone} title={forca.description}><forca.icon className="h-3.5 w-3.5" /> {forca.label}</Badge>}
    </div>
  );
}
