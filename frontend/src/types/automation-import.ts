export type AutomationImportPreview = {
  staging_id: string | null;
  key: string;
  name: string;
  version: string;
  description?: string | null;
  category?: string | null;
  runtime_id: string;
  entrypoint_type: string;
  path?: string | null;
  manifest_path?: string | null;
  commit_sha?: string | null;
  source_type: "github" | "manual_upload";
  already_imported: boolean;
  validation_status: "valid" | "invalid";
  errors: string[];
  package_sha256: string;
  package_size: number;
};

export type { AutomationVersionResponse as AutomationVersion } from "@/types/catalog";

export type AutomationSource = {
  id: number;
  automation_id: number;
  type: "github" | "manual_upload";
  integration_id?: number | null;
  owner?: string | null;
  repository?: string | null;
  branch?: string | null;
  automation_path?: string | null;
  manifest_path?: string | null;
  last_commit_sha?: string | null;
  last_synced_at?: string | null;
  sync_status?: string | null;
  original_filename?: string | null;
  uploaded_at?: string | null;
};

export type GithubIntegration = {
  id: number;
  /**
   * "token": token fine-grained (09/12/2026, a forma padrão); "app": instalação do GitHub App; "oauth": conta ligada
   * pelo código em github.com/login/device.
   */
  auth_kind: "app" | "oauth" | "token";
  installation_id: number | null;
  nome?: string | null;
  account_login: string;
  account_type: string;
  connected_at?: string | null;
  suspended_at?: string | null;
  token_expira_em?: string | null;
  validada_em?: string | null;
  validacao?: "ok" | "token_invalido" | "sem_acesso" | "sem_rede" | "erro" | null;
  validacao_mensagem?: string | null;
  situacao?: "ativa" | "vence_em_breve" | "vencida" | "falhou" | "desativada";
  projetos_vinculados?: number;
};

export type GithubTag = { nome: string; commit: string };

/** Conectar pelo código (04/12/2026). */
export type GithubOauthConfig = { configurado: boolean; origem: "servidor" | "portal" | null; client_id: string | null };

export type GithubCodigo = {
  id: string;
  user_code: string;
  verification_uri: string;
  expires_in: number;
  interval: number;
  expira_em: string;
};

export type GithubConferencia = { situacao: "aguardando" | "conectado" | "vencido" | "negado"; interval: number; conta?: string };

export type GithubRepository = {
  id: number;
  owner: string;
  name: string;
  full_name: string;
  default_branch: string;
  private: boolean;
};

export type GithubDiscoveryItem = {
  key: string | null;
  name: string | null;
  version: string | null;
  description?: string | null;
  category?: string | null;
  runtime_id?: string | null;
  entrypoint_type?: string | null;
  path: string;
  manifest_path: string;
  commit_sha: string;
  already_imported: boolean;
  validation_status: "valid" | "invalid";
  errors: string[];
};
