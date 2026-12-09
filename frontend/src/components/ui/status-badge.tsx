import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import {
  automationVersionStatusMeta,
  jobStatusMeta,
  priorityMeta,
  runtimeVersionStatusMeta,
  secretStatusMeta,
  serviceAccountStatusMeta,
  webhookStatusMeta,
  workerStatusMeta,
  type StatusMeta,
} from "@/lib/status";

export function StatusBadge({ status, className }: { status?: string | null; className?: string }) {
  const meta = jobStatusMeta(status);
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} className={className}>
      <Icon className={cn("h-3.5 w-3.5", status === "running" && "animate-spin")} />
      {meta.label}
    </Badge>
  );
}

export function WorkerStatusBadge({ status, className }: { status?: string | null; className?: string }) {
  const meta = workerStatusMeta(status);
  return (
    <Badge tone={meta.tone} className={className}>
      <span className={cn("h-2 w-2 rounded-full", meta.dot, status !== "offline" && "animate-pulse-dot")} />
      {meta.label}
    </Badge>
  );
}

export function PriorityBadge({ priority, className }: { priority?: string | null; className?: string }) {
  const meta = priorityMeta(priority);
  return (
    <Badge tone={meta.tone} className={className}>
      {meta.label}
    </Badge>
  );
}

export function WebhookStatusBadge({ status, className }: { status?: string | null; className?: string }) {
  const meta = webhookStatusMeta(status);
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} className={className}>
      <Icon className="h-3.5 w-3.5" />
      {meta.label}
    </Badge>
  );
}

export function AutomationVersionStatusBadge({ status, className }: { status?: string | null; className?: string }) {
  const meta = automationVersionStatusMeta(status);
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} className={className}>
      <Icon className="h-3.5 w-3.5" />
      {meta.label}
    </Badge>
  );
}

export function RuntimeVersionStatusBadge({ status, className }: { status?: string | null; className?: string }) {
  const meta = runtimeVersionStatusMeta(status);
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} className={className}>
      <Icon className="h-3.5 w-3.5" />
      {meta.label}
    </Badge>
  );
}

export function SecretStatusBadge({ status, className }: { status?: string | null; className?: string }) {
  const meta = secretStatusMeta(status);
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} className={className}>
      <Icon className="h-3.5 w-3.5" />
      {meta.label}
    </Badge>
  );
}

export function ServiceAccountStatusBadge({ account, className }: { account: { status?: string | null; expires_at?: string | null; revoked_at?: string | null }; className?: string }) {
  const meta = serviceAccountStatusMeta(account.status, account.expires_at, account.revoked_at);
  const Icon = meta.icon;
  return <Badge tone={meta.tone} className={className}><Icon className="h-3.5 w-3.5" />{meta.label}</Badge>;
}

export function StatusDot({ status, className }: { status?: string | null; className?: string }) {
  const meta = jobStatusMeta(status);
  return <span className={cn("inline-block h-2.5 w-2.5 rounded-full", meta.dot, className)} />;
}

/** Selo de qualquer status já resolvido em ``lib/status.ts`` (ex.: ``classeDeCompatibilidadeMeta(classe)``). */
export function MetaBadge({ meta, girando = false, className, ...resto }: {
  meta: StatusMeta; girando?: boolean; className?: string; "data-testid"?: string; title?: string;
}) {
  const Icon = meta.icon;
  return (
    <Badge tone={meta.tone} className={className} title={resto.title ?? meta.description} data-testid={resto["data-testid"]}>
      <Icon className={cn("h-3.5 w-3.5", girando && "animate-spin")} aria-hidden />
      {meta.label}
    </Badge>
  );
}
