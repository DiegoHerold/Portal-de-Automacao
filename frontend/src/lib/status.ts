import {
  AlarmClockOff,
  AlertTriangle,
  CircleDashed,
  CircleHelp,
  Download,
  Send,
  WifiOff,
  Wrench,
  Clock,
  FlaskConical,
  Hourglass,
  Loader,
  CheckCircle2,
  XCircle,
  Ban,
  Circle,
  PauseCircle,
  Recycle,
  SkipForward,
  SlidersHorizontal,
  ShieldAlert,
  ShieldCheck,
  Undo2,
  type LucideIcon,
} from "lucide-react";

type Tone = "neutral" | "primary" | "success" | "warning" | "info" | "destructive" | "outline";

export type StatusMeta = {
  label: string;
  tone: Tone;
  icon: LucideIcon;
  dot: string;
  /** Usado pela legenda (schedule-status-legend.tsx) — nao obrigatorio para os demais mapas. */
  description?: string;
  /** Ordem de exibicao na legenda/agrupamentos — nao obrigatorio. */
  order?: number;
};

/** Job / execution lifecycle statuses. */
export const JOB_STATUS: Record<string, StatusMeta> = {
  pending: { label: "Pendente", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground" },
  created: { label: "Criada", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground" },
  ready: { label: "Pronta", tone: "warning", icon: Clock, dot: "bg-warning" },
  queued: { label: "Na fila", tone: "warning", icon: Clock, dot: "bg-warning" },
  offered: { label: "Ofertada", tone: "warning", icon: Clock, dot: "bg-warning" },
  accepted: { label: "Aceita", tone: "info", icon: CheckCircle2, dot: "bg-info" },
  committed: { label: "Commit", tone: "info", icon: Loader, dot: "bg-info" },
  preparing: { label: "Preparando", tone: "info", icon: Loader, dot: "bg-info" },
  running: { label: "Executando", tone: "info", icon: Loader, dot: "bg-info" },
  cancelling: { label: "Cancelando", tone: "warning", icon: Clock, dot: "bg-warning" },
  cancel_requested: { label: "Cancelamento solicitado", tone: "warning", icon: Clock, dot: "bg-warning" },
  success: { label: "Sucesso", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  succeeded: { label: "Sucesso", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  failed: { label: "Falha", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  rejected: { label: "Rejeitada", tone: "warning", icon: Ban, dot: "bg-warning" },
  expired: { label: "Expirada", tone: "warning", icon: Clock, dot: "bg-warning" },
  lost: { label: "Perdida", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  cancelled: { label: "Cancelado", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
  timed_out: { label: "Timeout", tone: "warning", icon: Clock, dot: "bg-warning" },
  active: { label: "Ativo", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  suspect: { label: "Suspeito", tone: "warning", icon: Clock, dot: "bg-warning" },
  revoked: { label: "Revogado", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
  completed: { label: "Concluido", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  blocked: { label: "Bloqueado", tone: "warning", icon: Clock, dot: "bg-warning" },
  skipped: { label: "Ignorado", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground" },
  partially_succeeded: { label: "Parcialmente concluído", tone: "warning", icon: CheckCircle2, dot: "bg-warning" },
};

export function jobStatusMeta(status?: string | null): StatusMeta {
  return (status && JOB_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

export const EXECUTION_WAITING_STATUSES = new Set(["created", "pending", "ready", "queued"]);
export const EXECUTION_RUNNING_STATUSES = new Set(["offered", "accepted", "committed", "preparing", "running"]);
export const EXECUTION_CANCELLING_STATUSES = new Set(["cancelling", "cancel_requested"]);
export const EXECUTION_SUCCESS_STATUSES = new Set(["success", "succeeded", "completed", "partially_succeeded"]);
export const EXECUTION_FAILURE_STATUSES = new Set(["failed", "timed_out", "lost", "rejected", "expired"]);
export const EXECUTION_CANCELLED_STATUSES = new Set(["cancelled"]);

export function executionLifecycleStatus(execution: { execution_status?: string | null; status?: string | null }): string {
  return execution.execution_status ?? execution.status ?? "pending";
}

export function isExecutionWaitingStatus(status?: string | null): boolean {
  return Boolean(status && EXECUTION_WAITING_STATUSES.has(status));
}

export function isExecutionRunningStatus(status?: string | null): boolean {
  return Boolean(status && EXECUTION_RUNNING_STATUSES.has(status));
}

export function isExecutionCancellingStatus(status?: string | null): boolean {
  return Boolean(status && EXECUTION_CANCELLING_STATUSES.has(status));
}

export function isExecutionActiveStatus(status?: string | null): boolean {
  return isExecutionWaitingStatus(status) || isExecutionRunningStatus(status) || isExecutionCancellingStatus(status);
}

export function isExecutionSuccessStatus(status?: string | null): boolean {
  return Boolean(status && EXECUTION_SUCCESS_STATUSES.has(status));
}

export function isExecutionFailureStatus(status?: string | null): boolean {
  return Boolean(status && EXECUTION_FAILURE_STATUSES.has(status));
}

export function isExecutionCancelledStatus(status?: string | null): boolean {
  return Boolean(status && EXECUTION_CANCELLED_STATUSES.has(status));
}

export function isExecutionTerminalStatus(status?: string | null): boolean {
  return isExecutionSuccessStatus(status) || isExecutionFailureStatus(status) || isExecutionCancelledStatus(status);
}

/** Worker statuses. */
export const WORKER_STATUS: Record<string, StatusMeta> = {
  online: { label: "Online", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  busy: { label: "Ocupado", tone: "info", icon: Loader, dot: "bg-info" },
  connecting: { label: "Conectando", tone: "info", icon: Loader, dot: "bg-info" },
  stale: { label: "Atrasado", tone: "warning", icon: Clock, dot: "bg-warning" },
  disconnected: { label: "Desconectado", tone: "warning", icon: CircleDashed, dot: "bg-warning" },
  offline: { label: "Offline", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" },
  disabled: { label: "Desabilitado", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
  maintenance: { label: "Manutencao", tone: "warning", icon: Clock, dot: "bg-warning" },
};

export function workerStatusMeta(status?: string | null): StatusMeta {
  return (status && WORKER_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** Queue priorities. */
export const PRIORITY: Record<string, { label: string; tone: Tone; rank: number }> = {
  critical: { label: "Crítica", tone: "destructive", rank: 0 },
  high: { label: "Alta", tone: "warning", rank: 1 },
  normal: { label: "Normal", tone: "info", rank: 2 },
  low: { label: "Baixa", tone: "neutral", rank: 3 },
};

export function priorityMeta(priority?: string | null) {
  return (priority && PRIORITY[priority]) || { label: priority || "—", tone: "neutral" as Tone, rank: 9 };
}

/**
 * backend/modules/orchestration stores priority as a plain int score (not a
 * label) — mirrors the same scale the legacy Job dispatcher used
 * (app/services/job_dispatcher_service.py::_priority_to_int) so existing
 * dispatch behavior/sort order is preserved.
 */
export function priorityLabelFromScore(score?: number | null): string {
  if (score == null) return "normal";
  if (score >= 100) return "critical";
  if (score >= 50) return "high";
  if (score >= 0) return "normal";
  return "low";
}

export function priorityScoreFromLabel(label: string): number {
  switch (label) {
    case "critical":
      return 100;
    case "high":
      return 50;
    case "low":
      return -10;
    default:
      return 0;
  }
}

/** Schedule calendar occurrence statuses (upcoming/missed are calendar-only; the rest mirror JOB_STATUS). */
export const OCCURRENCE_STATUS: Record<string, StatusMeta> = {
  upcoming: { label: "Agendado", tone: "outline", icon: Clock, dot: "bg-muted-foreground" },
  missed: { label: "Não executado", tone: "warning", icon: CircleDashed, dot: "bg-warning" },
  queued: { label: "Na fila", tone: "warning", icon: Clock, dot: "bg-warning" },
  running: { label: "Executando", tone: "info", icon: Loader, dot: "bg-info" },
  success: { label: "Sucesso", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  failed: { label: "Falha", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  cancelled: { label: "Cancelado", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
};

export function occurrenceStatusMeta(status?: string | null): StatusMeta {
  return (
    (status && OCCURRENCE_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" }
  );
}

/** Ciclo de vida do próprio Schedule (config) — ver backend .../application/use_cases.py (Enable/Pause/Disable/Archive). */
export const SCHEDULE_STATUS: Record<string, StatusMeta> = {
  active: { label: "Ativo", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  paused: { label: "Pausado", tone: "warning", icon: Clock, dot: "bg-warning" },
  disabled: { label: "Desabilitado", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
  archived: { label: "Arquivado", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
  completed: { label: "Concluído", tone: "info", icon: CheckCircle2, dot: "bg-info" },
};

export function scheduleStatusMeta(status?: string | null): StatusMeta {
  return (status && SCHEDULE_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/**
 * Agent (backend/modules/fleet/domain/agent.py) tem 4 dimensões de status independentes.
 * `connectivity_status` reaproveita WORKER_STATUS/workerStatusMeta (mesmos valores:
 * connecting/online/stale/disconnected/offline). As outras 3 são só do domínio Agent.
 */
export const AGENT_ADMINISTRATIVE_STATUS: Record<string, StatusMeta> = {
  pending_registration: { label: "Aguardando registro", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground" },
  enabled: { label: "Habilitado", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  draining: { label: "Drenando", tone: "warning", icon: Clock, dot: "bg-warning" },
  maintenance: { label: "Manutenção", tone: "warning", icon: Clock, dot: "bg-warning" },
  updating: { label: "Atualizando", tone: "info", icon: Loader, dot: "bg-info" },
  disabled: { label: "Desabilitado", tone: "destructive", icon: Ban, dot: "bg-destructive" },
};

export function agentAdministrativeStatusMeta(status?: string | null): StatusMeta {
  return (status && AGENT_ADMINISTRATIVE_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

export const AGENT_HEALTH_STATUS: Record<string, StatusMeta> = {
  healthy: { label: "Saudável", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  degraded: { label: "Degradado", tone: "warning", icon: Clock, dot: "bg-warning" },
  error: { label: "Erro", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
};

export function agentHealthStatusMeta(status?: string | null): StatusMeta {
  return (status && AGENT_HEALTH_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

export const AGENT_OCCUPANCY_STATUS: Record<string, StatusMeta> = {
  idle: { label: "Ocioso", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" },
  busy: { label: "Ocupado", tone: "info", icon: Loader, dot: "bg-info" },
  saturated: { label: "Saturado", tone: "warning", icon: Clock, dot: "bg-warning" },
};

export function agentOccupancyStatusMeta(status?: string | null): StatusMeta {
  return (status && AGENT_OCCUPANCY_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/**
 * Situação da identidade do Agent (agents.identity_status, cadastro com aprovação em Máquinas).
 * Só a aprovada conecta e recebe trabalho; a quarentena volta com "Aprovar de novo"; revogado é
 * definitivo (a máquina pede um cadastro novo). Agents do registro antigo aparecem como revogados.
 */
export const AGENT_IDENTIDADE: Record<string, StatusMeta> = {
  aprovada: { label: "Aprovado", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  quarentena: { label: "Em quarentena", tone: "warning", icon: PauseCircle, dot: "bg-warning" },
  revogada: { label: "Revogado", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
};

export function agentIdentidadeMeta(status?: string | null): StatusMeta {
  return (status && AGENT_IDENTIDADE[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/**
 * Selo da força da identidade (agents.identity_strength; no pedido, `identidade`). "Forte" quer
 * dizer que a máquina declarou TPM: o Portal não tem como provar, por isso "(declarado)".
 */
export const IDENTIDADE_DA_MAQUINA: Record<string, StatusMeta> = {
  forte: { label: "TPM (declarado)", tone: "info", icon: ShieldCheck, dot: "bg-info",
    description: "A máquina declarou que guarda a chave no TPM: a chave não sai dela." },
  fraca: { label: "Identidade fraca", tone: "warning", icon: ShieldAlert, dot: "bg-warning",
    description: "Sem TPM: a chave fica no disco e pode ser copiada para outra máquina." },
};

export function identidadeMeta(forca?: string | null): StatusMeta {
  return (forca && IDENTIDADE_DA_MAQUINA[forca]) || { label: "Identidade desconhecida", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/**
 * Situação de uma versão do Portal Biason (GET /agents/versoes). "estavel" é o anel "Todas" na tela; a recusada
 * não passou na conferência e não vai a nenhuma máquina.
 */
export const VERSAO_DO_AGENT: Record<string, StatusMeta> = {
  piloto: { label: "No piloto", tone: "info", icon: FlaskConical, dot: "bg-info" },
  estavel: { label: "Em todas", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  pausada: { label: "Pausada", tone: "warning", icon: PauseCircle, dot: "bg-warning" },
  recusada: { label: "Recusada", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
};

export function versaoDoAgentMeta(situacao?: string | null): StatusMeta {
  return (situacao && VERSAO_DO_AGENT[situacao]) || { label: situacao || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** Andamento da troca de versão que a máquina conta (``andamento.state`` do item ``agent``). */
export const TROCA_DE_VERSAO: Record<string, StatusMeta> = {
  ok: { label: "Em dia", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  baixando: { label: "Baixando", tone: "info", icon: Loader, dot: "bg-info" },
  verificando: { label: "Conferindo a assinatura", tone: "info", icon: Loader, dot: "bg-info" },
  preparando: { label: "Preparando", tone: "info", icon: Loader, dot: "bg-info" },
  aguardando_maquina_livre: { label: "Esperando a máquina ficar livre", tone: "neutral", icon: Hourglass, dot: "bg-muted-foreground" },
  aplicando: { label: "Trocando de versão", tone: "info", icon: Loader, dot: "bg-info" },
  em_observacao: { label: "Em observação", tone: "info", icon: Clock, dot: "bg-info" },
  voltou_para_anterior: { label: "Voltou para a anterior", tone: "warning", icon: Undo2, dot: "bg-warning" },
  falhou: { label: "Falhou", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
};

export function trocaDeVersaoMeta(estado?: string | null): StatusMeta {
  return (estado && TROCA_DE_VERSAO[estado]) || { label: estado || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** A cor de texto de um tom, para o status escrito sem selo (ex.: "· Baixando" depois da versão). */
const COR_DO_TOM: Record<string, string> = {
  success: "text-success",
  info: "text-info",
  warning: "text-warning",
  destructive: "text-destructive",
};

export function corDoTom(tone: Tone): string {
  return COR_DO_TOM[tone] ?? "text-muted-foreground";
}

/** Situação de uma automação ligada a uma máquina (instância direta; ``situacao`` de GET /maquinas/{id}/vinculos). */
export const AUTOMACAO_NA_MAQUINA: Record<string, StatusMeta> = {
  pendente: { label: "Aguardando aprovação", tone: "warning", icon: Hourglass, dot: "bg-warning" },
  aprovada: { label: "Aprovada", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  quarentena: { label: "Em quarentena", tone: "warning", icon: PauseCircle, dot: "bg-warning" },
  revogada: { label: "Revogada", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
};

export function automacaoNaMaquinaMeta(situacao?: string | null): StatusMeta {
  return (situacao && AUTOMACAO_NA_MAQUINA[situacao]) || { label: situacao || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** Incoming webhook lifecycle/status labels. */
export const WEBHOOK_STATUS: Record<string, StatusMeta> = {
  active: { label: "Ativo", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  inactive: { label: "Inativo", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
  invalid: { label: "Invalido", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  legacy: { label: "Legado", tone: "warning", icon: Clock, dot: "bg-warning" },
};

export function webhookStatusMeta(status?: string | null): StatusMeta {
  return (status && WEBHOOK_STATUS[status]) || { label: status || "-", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** Execution source/type labels used by /executions filters and detail views. */
export const EXECUTION_ORIGIN_LABELS: Record<string, string> = {
  manual: "Manual",
  trigger: "Trigger",
  webhook: "Webhook",
  schedule: "Agenda",
  scheduled: "Agenda",
  flow: "Fluxo",
  flow_node: "No de Fluxo",
};

export function executionOriginLabel(origin?: string | null): string {
  return (origin && EXECUTION_ORIGIN_LABELS[origin]) || origin || "-";
}

export const EXECUTION_TYPE_LABELS: Record<string, string> = {
  automation: "Automacao",
  flow: "Fluxo",
};

export function executionTypeLabel(type?: string | null): string {
  return (type && EXECUTION_TYPE_LABELS[type]) || type || "Execucao";
}

/** Flow (o "container" do fluxo) status. */
export const FLOW_STATUS: Record<string, StatusMeta> = {
  draft: { label: "Rascunho", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground" },
  active: { label: "Ativo", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  disabled: { label: "Desativado", tone: "warning", icon: Ban, dot: "bg-warning" },
  archived: { label: "Arquivado", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
};

export function flowStatusMeta(status?: string | null): StatusMeta {
  return (status && FLOW_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** FlowVersion lifecycle (draft -> published -> deprecated/blocked). */
export const FLOW_VERSION_STATUS: Record<string, StatusMeta> = {
  draft: { label: "Rascunho", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground" },
  published: { label: "Publicada", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  deprecated: { label: "Depreciada", tone: "warning", icon: Clock, dot: "bg-warning" },
  blocked: { label: "Bloqueada", tone: "destructive", icon: Ban, dot: "bg-destructive" },
};

export function flowVersionStatusMeta(status?: string | null): StatusMeta {
  return (
    (status && FLOW_VERSION_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" }
  );
}

/** AutomationVersion lifecycle (draft/validating -> published -> deprecated/blocked). */
export const AUTOMATION_VERSION_STATUS: Record<string, StatusMeta> = {
  draft: { label: "Rascunho", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground" },
  validating: { label: "Validando", tone: "info", icon: Loader, dot: "bg-info" },
  ready: { label: "Pronta", tone: "info", icon: CheckCircle2, dot: "bg-info" },
  invalid: { label: "Invalida", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  published: { label: "Publicada", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  deprecated: { label: "Depreciada", tone: "warning", icon: Clock, dot: "bg-warning" },
  blocked: { label: "Bloqueada", tone: "destructive", icon: Ban, dot: "bg-destructive" },
};

export function automationVersionStatusMeta(status?: string | null): StatusMeta {
  return (
    (status && AUTOMATION_VERSION_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" }
  );
}

/** RuntimeVersion lifecycle mirrors AutomationVersion in Catalog. */
export const RUNTIME_VERSION_STATUS: Record<string, StatusMeta> = {
  draft: { label: "Rascunho", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground" },
  validating: { label: "Validando", tone: "info", icon: Loader, dot: "bg-info" },
  published: { label: "Publicada", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  deprecated: { label: "Depreciada", tone: "warning", icon: Clock, dot: "bg-warning" },
  blocked: { label: "Bloqueada", tone: "destructive", icon: Ban, dot: "bg-destructive" },
};

export function runtimeVersionStatusMeta(status?: string | null): StatusMeta {
  return (
    (status && RUNTIME_VERSION_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" }
  );
}

/** Secret lifecycle states emitted by Governance. Expiration is version metadata, not a secret status. */
export const SECRET_STATUS: Record<string, StatusMeta> = {
  active: { label: "Ativo", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  disabled: { label: "Desabilitado", tone: "warning", icon: Ban, dot: "bg-warning" },
  revoked: { label: "Revogado", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  archived: { label: "Arquivado", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" },
};

/** Service-account presentation state. Revocation takes precedence over expiration. */
export function serviceAccountStatusMeta(
  status?: string | null,
  expiresAt?: string | null,
  revokedAt?: string | null,
): StatusMeta {
  if (revokedAt || status === "revoked") return { label: "Revogada", tone: "destructive", icon: XCircle, dot: "bg-destructive" };
  if (expiresAt && new Date(expiresAt).getTime() < Date.now()) return { label: "Expirada", tone: "warning", icon: Clock, dot: "bg-warning" };
  if (status === "disabled") return { label: "Desabilitada", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" };
  if (status === "archived") return { label: "Arquivada", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
  return { label: "Ativa", tone: "success", icon: CheckCircle2, dot: "bg-success" };
}

export function secretStatusMeta(status?: string | null): StatusMeta {
  return (status && SECRET_STATUS[status]) || { label: status || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** Conexão com o GitHub (``situacao`` de GET /integrations/github; 09/12/2026). */
export const CONEXAO_DO_GITHUB: Record<string, StatusMeta> = {
  ativa: { label: "Ativa", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  vence_em_breve: { label: "Vence em breve", tone: "warning", icon: Hourglass, dot: "bg-warning" },
  vencida: { label: "Vencida", tone: "destructive", icon: AlarmClockOff, dot: "bg-destructive" },
  falhou: { label: "Falhou", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  desativada: { label: "Desativada", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
};

export function conexaoDoGithubMeta(situacao?: string | null): StatusMeta {
  return (situacao && CONEXAO_DO_GITHUB[situacao]) || { label: situacao || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** Rascunho de publicação (Publicar automação; ``situacao`` de /publicacao/rascunhos/{id}). */
export const RASCUNHO_DE_PUBLICACAO: Record<string, StatusMeta> = {
  aguardando_envio: { label: "Aguardando envio", tone: "info", icon: Clock, dot: "bg-info" },
  enviando: { label: "Enviando", tone: "info", icon: Loader, dot: "bg-info" },
  pronto: { label: "Pronto para publicar", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  com_pendencias: { label: "Com pendências", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  publicado: { label: "Publicado", tone: "success", icon: ShieldCheck, dot: "bg-success" },
  descartado: { label: "Descartado", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
};

export function rascunhoDePublicacaoMeta(situacao?: string | null): StatusMeta {
  return (situacao && RASCUNHO_DE_PUBLICACAO[situacao]) || { label: situacao || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/*
 * Distribuição (Fase 3, 09/12/2026): a classe de cada máquina antes de distribuir (GET /distribuicoes/previa), a
 * situação de cada motivo, o estado de cada máquina numa distribuição e a situação da distribuição.
 * As regras ficam no backend (backend/modules/fleet/domain/compatibilidade.py); aqui só o rótulo, o tom e o ícone.
 */
export const CLASSE_DE_COMPATIBILIDADE: Record<string, StatusMeta> = {
  compativel: { label: "Compatível", tone: "success", icon: CheckCircle2, dot: "bg-success", order: 1,
    description: "Tem tudo o que a versão pede." },
  compativel_com_instalacao: { label: "Compatível com instalação", tone: "info", icon: Download, dot: "bg-info", order: 2,
    description: "Falta algo que o Portal Biason instala sozinho (ex.: o Python da versão)." },
  requer_intervencao: { label: "Requer intervenção", tone: "warning", icon: Wrench, dot: "bg-warning", order: 3,
    description: "Falta algo que alguém precisa instalar ou conferir na máquina." },
  incompativel: { label: "Incompatível", tone: "destructive", icon: XCircle, dot: "bg-destructive", order: 4,
    description: "A máquina não roda esta versão (sistema, tela ou memória)." },
  offline: { label: "Offline", tone: "neutral", icon: WifiOff, dot: "bg-muted-foreground", order: 5,
    description: "O Portal Biason da máquina não está conectado agora. Espera na fila até voltar." },
  nao_verificada: { label: "Não verificada", tone: "outline", icon: CircleHelp, dot: "bg-muted-foreground", order: 6,
    description: "Sem inventário ou com inventário de mais de 24 h: a máquina confere ao receber." },
};

export const CLASSES_DE_COMPATIBILIDADE = Object.keys(CLASSE_DE_COMPATIBILIDADE);

export function classeDeCompatibilidadeMeta(classe?: string | null): StatusMeta {
  return (classe && CLASSE_DE_COMPATIBILIDADE[classe]) || { label: classe || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** Situação de cada motivo da prévia (``motivos[].situacao``). */
export const SITUACAO_DO_REQUISITO: Record<string, StatusMeta> = {
  ok: { label: "Atende", tone: "success", icon: CheckCircle2, dot: "bg-success", order: 6 },
  instalar: { label: "O Portal instala", tone: "info", icon: Download, dot: "bg-info", order: 3 },
  intervencao: { label: "Precisa de alguém", tone: "warning", icon: Wrench, dot: "bg-warning", order: 2 },
  impeditivo: { label: "Impede", tone: "destructive", icon: Ban, dot: "bg-destructive", order: 1 },
  a_conferir: { label: "A máquina confere", tone: "info", icon: CircleHelp, dot: "bg-info", order: 4 },
  opcional_ausente: { label: "Opcional, não tem", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground", order: 5 },
};

export function situacaoDoRequisitoMeta(situacao?: string | null): StatusMeta {
  return (situacao && SITUACAO_DO_REQUISITO[situacao]) || { label: situacao || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground", order: 9 };
}

/** Estado de uma máquina numa distribuição (``maquinas[].estado`` de GET /distribuicoes/{id}). */
export const ESTADO_NA_DISTRIBUICAO: Record<string, StatusMeta> = {
  na_fila: { label: "Na fila", tone: "neutral", icon: Hourglass, dot: "bg-muted-foreground" },
  enviada: { label: "Enviada", tone: "info", icon: Send, dot: "bg-info" },
  baixando: { label: "Baixando", tone: "info", icon: Download, dot: "bg-info" },
  verificando: { label: "Conferindo", tone: "info", icon: Loader, dot: "bg-info" },
  preparando: { label: "Preparando", tone: "info", icon: Loader, dot: "bg-info" },
  // Fase 4: rodando os testes de prontidão (ocupa vaga) e esperando um valor obrigatório da configuração (não ocupa).
  testando: { label: "Testando", tone: "info", icon: FlaskConical, dot: "bg-info" },
  aguardando_configuracao: { label: "Aguardando configuração", tone: "warning", icon: SlidersHorizontal, dot: "bg-warning" },
  pronta: { label: "Pronta", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  falhou: { label: "Falhou", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  nao_atende: { label: "Não atende", tone: "warning", icon: Wrench, dot: "bg-warning" },
  bloqueada: { label: "Bloqueada", tone: "destructive", icon: Ban, dot: "bg-destructive" },
  cancelada: { label: "Cancelada", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
};

export function estadoNaDistribuicaoMeta(estado?: string | null): StatusMeta {
  return (estado && ESTADO_NA_DISTRIBUICAO[estado]) || { label: estado || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/** Situação da distribuição inteira (``situacao``). */
export const SITUACAO_DA_DISTRIBUICAO: Record<string, StatusMeta> = {
  em_andamento: { label: "Em andamento", tone: "info", icon: Loader, dot: "bg-info" },
  concluida: { label: "Concluída", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  com_problemas: { label: "Com problemas", tone: "warning", icon: AlertTriangle, dot: "bg-warning" },
  cancelada: { label: "Cancelada", tone: "neutral", icon: Ban, dot: "bg-muted-foreground" },
};

export function situacaoDaDistribuicaoMeta(situacao?: string | null): StatusMeta {
  return (situacao && SITUACAO_DA_DISTRIBUICAO[situacao]) || { label: situacao || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

/*
 * Implantação (Fase 4, 10/12/2026): o relatório que o Portal Biason da máquina manda
 * (contracts/desired-state/v1/implantacao-relatorio.schema.json). Situação da implantação, de cada etapa e de cada teste.
 */
export const SITUACAO_DA_IMPLANTACAO: Record<string, StatusMeta> = {
  em_andamento: { label: "Em andamento", tone: "info", icon: Loader, dot: "bg-info" },
  disponivel: { label: "Disponível", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  reprovada: { label: "Reprovada nos testes", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  aguardando_configuracao: { label: "Aguardando configuração", tone: "warning", icon: SlidersHorizontal, dot: "bg-warning" },
  nao_atende: { label: "Não atende", tone: "warning", icon: Wrench, dot: "bg-warning" },
  falhou: { label: "Falhou", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
};

export function situacaoDaImplantacaoMeta(situacao?: string | null): StatusMeta {
  return (situacao && SITUACAO_DA_IMPLANTACAO[situacao]) || { label: situacao || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

export const SITUACAO_DA_ETAPA: Record<string, StatusMeta> = {
  pendente: { label: "Pendente", tone: "neutral", icon: CircleDashed, dot: "bg-muted-foreground/40" },
  em_andamento: { label: "Em andamento", tone: "info", icon: Loader, dot: "bg-info" },
  concluida: { label: "Concluída", tone: "success", icon: CheckCircle2, dot: "bg-success" },
  reaproveitada: { label: "Reaproveitada", tone: "success", icon: Recycle, dot: "bg-success",
    description: "Já estava feita e ainda vale: a máquina não refez." },
  falhou: { label: "Falhou", tone: "destructive", icon: XCircle, dot: "bg-destructive" },
  aguardando: { label: "Aguardando", tone: "warning", icon: Hourglass, dot: "bg-warning" },
  pulada: { label: "Pulada", tone: "neutral", icon: SkipForward, dot: "bg-muted-foreground" },
};

export function situacaoDaEtapaMeta(situacao?: string | null): StatusMeta {
  return (situacao && SITUACAO_DA_ETAPA[situacao]) || { label: situacao || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground" };
}

export const SITUACAO_DO_TESTE: Record<string, StatusMeta> = {
  aprovado: { label: "Aprovado", tone: "success", icon: CheckCircle2, dot: "bg-success", order: 3 },
  reprovado: { label: "Reprovado", tone: "destructive", icon: XCircle, dot: "bg-destructive", order: 1 },
  nao_verificavel: { label: "Não verificável", tone: "warning", icon: CircleHelp, dot: "bg-warning", order: 2,
    description: "A máquina não conseguiu conferir sozinha. Nunca conta como aprovado." },
};

export function situacaoDoTesteMeta(situacao?: string | null): StatusMeta {
  return (situacao && SITUACAO_DO_TESTE[situacao]) || { label: situacao || "—", tone: "neutral", icon: Circle, dot: "bg-muted-foreground", order: 9 };
}

// Ver backend/modules/telemetry/domain/states.py::ExecutionEventType — apenas os tipos
// realmente emitidos pelos Agents/telemetria (não inventar eventos que o backend não produz).
export const EVENT_TYPE_LABELS: Record<string, string> = {
  "execution.started": "Execução iniciada",
  "execution.completed": "Execução concluída",
  "execution.failed": "Execução falhou",
  "execution.cancelled": "Execução cancelada",
  "execution.timed_out": "Execução expirou (timeout)",
  "task.started": "Automação iniciada",
  "task.progress": "Progresso atualizado",
  "task.completed": "Automação concluída",
  "task.failed": "Automação falhou",
  log: "Log",
  warning: "Aviso",
  error: "Erro",
  metric: "Métrica",
  "process.started": "Processo iniciado",
  "process.exited": "Processo encerrado",
  "artifact.created": "Artefato criado",
  "artifact.available": "Artefato disponível",
  "artifact.failed": "Artefato com falha",
  diagnostic: "Diagnóstico",
};

export function eventTypeLabel(type: string): string {
  return EVENT_TYPE_LABELS[type] ?? type;
}

export const EXECUTOR_LABELS: Record<string, string> = {
  playwright: "Playwright",
  power_automate: "Power Automate",
  n8n: "n8n",
  python_script: "Python",
  http_request: "HTTP",
  shell_command: "Shell",
};

export function executorLabel(type?: string | null): string {
  return (type && EXECUTOR_LABELS[type]) || type || "—";
}

/**
 * `temporal_status` computado pelo backend em GET /schedules/calendar
 * (backend/modules/orchestration/scheduling/application/calendar.py::classify_temporal_status).
 * Cada item da Central de Agendamentos usa exatamente um destes valores — nao inventar novos
 * aqui sem que o backend os produza. `order` define a ordem em Agora/legenda; menor = mais cedo
 * na timeline passado -> presente -> futuro.
 */
export const TEMPORAL_STATUS: Record<string, StatusMeta> = {
  past_dispatch_failed: {
    label: "Falha ao disparar",
    tone: "destructive",
    icon: XCircle,
    dot: "bg-destructive",
    description: "O agendamento nunca chegou a criar uma execução — o disparo em si falhou.",
    order: 10,
  },
  past_skipped_misfire: {
    label: "Misfire ignorado",
    tone: "neutral",
    icon: SkipForward,
    dot: "bg-muted-foreground",
    description: "Passou da tolerância de atraso (misfire) antes de disparar e foi ignorado, conforme a política do agendamento.",
    order: 11,
  },
  past_skipped_overlap: {
    label: "Ignorada por overlap",
    tone: "neutral",
    icon: SkipForward,
    dot: "bg-muted-foreground",
    description: "A execução anterior deste agendamento ainda estava rodando e a política de sobreposição bloqueou esta ocorrência.",
    order: 12,
  },
  past_cancelled: {
    label: "Cancelado",
    tone: "neutral",
    icon: Ban,
    dot: "bg-muted-foreground",
    description: "A execução foi cancelada antes de concluir.",
    order: 13,
  },
  past_timed_out: {
    label: "Expirou (timeout)",
    tone: "destructive",
    icon: AlarmClockOff,
    dot: "bg-destructive",
    description: "A execução excedeu o tempo máximo permitido.",
    order: 14,
  },
  past_failed: {
    label: "Falhou",
    tone: "destructive",
    icon: XCircle,
    dot: "bg-destructive",
    description: "A execução iniciou mas terminou com falha.",
    order: 15,
  },
  past_partial: {
    label: "Parcialmente concluído",
    tone: "warning",
    icon: CheckCircle2,
    dot: "bg-warning",
    description: "Parte do fluxo concluiu com sucesso, mas ao menos uma etapa falhou.",
    order: 16,
  },
  past_succeeded: {
    label: "Concluído",
    tone: "success",
    icon: CheckCircle2,
    dot: "bg-success",
    description: "Terminou com sucesso.",
    order: 17,
  },
  past_unknown: {
    label: "Resultado desconhecido",
    tone: "neutral",
    icon: Circle,
    dot: "bg-muted-foreground",
    description: "A execução terminou em um estado que o frontend ainda não mapeia — verifique os detalhes.",
    order: 18,
  },
  delayed: {
    label: "Atrasado",
    tone: "warning",
    icon: Clock,
    dot: "bg-warning",
    description: "Passou do horário planejado e ainda não foi disparado nem resolvido.",
    order: 20,
  },
  awaiting_trigger: {
    label: "Aguardando disparo",
    tone: "warning",
    icon: Hourglass,
    dot: "bg-warning",
    description: "O horário planejado chegou; o disparo deve acontecer nos próximos instantes.",
    order: 21,
  },
  preparing: {
    label: "Em preparação",
    tone: "info",
    icon: Loader,
    dot: "bg-info",
    description: "A execução foi criada e está sendo preparada/enfileirada para um Agent.",
    order: 22,
  },
  running: {
    label: "Em andamento",
    tone: "info",
    icon: Loader,
    dot: "bg-info",
    description: "Em execução neste momento.",
    order: 23,
  },
  cancelling: {
    label: "Cancelando",
    tone: "warning",
    icon: Clock,
    dot: "bg-warning",
    description: "O cancelamento foi solicitado e está sendo processado.",
    order: 24,
  },
  future_overlap_risk: {
    label: "Aguardando liberação",
    tone: "outline",
    icon: PauseCircle,
    dot: "bg-muted-foreground",
    description: "Outra execução ativa deste agendamento pode bloquear esta ocorrência quando o horário chegar (política de sobreposição).",
    order: 30,
  },
  future_paused: {
    label: "Agendamento pausado",
    tone: "outline",
    icon: PauseCircle,
    dot: "bg-muted-foreground",
    description: "O agendamento está pausado ou desabilitado; esta ocorrência não vai disparar sozinha.",
    order: 31,
  },
  future_scheduled: {
    label: "Programado",
    tone: "outline",
    icon: CircleDashed,
    dot: "bg-muted-foreground",
    description: "Ocorrência futura calculada a partir da recorrência do agendamento.",
    order: 32,
  },
};

export function temporalStatusMeta(status?: string | null): StatusMeta {
  return (
    (status && TEMPORAL_STATUS[status]) || {
      label: status || "—",
      tone: "neutral",
      icon: Circle,
      dot: "bg-muted-foreground",
      order: 99,
    }
  );
}

/** Agrupamento grosso passado/presente/futuro de um temporal_status, para o resumo operacional. */
export function temporalBucket(status: string): "past" | "present" | "future" {
  if (status.startsWith("future_")) return "future";
  if (status.startsWith("past_")) return "past";
  return "present";
}
