import { FolderOpen, Github, Package, type LucideIcon } from "lucide-react";

/** `GET /automations/catalogo` (16/12/2026): o que o cartão do Catálogo mostra além da automação. */
export type ResumoDoCatalogo = {
  automation_id: number;
  /** `github`, `pasta` ou `manual_upload` (ZIP); `null`: sem origem guardada (ex.: instalada na máquina). */
  origem: string | null;
  /** "dono/nome", só do GitHub. */
  repositorio: string | null;
  /** O ramo (GitHub). */
  referencia: string | null;
  /** A versão mais nova: a publicada ou, sem nenhuma publicada, a que espera assinatura. */
  versao: string | null;
  /** Falso: a versão acima ainda espera assinatura (não vai às máquinas). */
  versao_publicada: boolean;
  publicada_em: string | null;
  /** O que a última "Verificar atualização" (aba Técnico) achou. Não pergunta ao GitHub. */
  atualizacao_disponivel: boolean;
  verificada_em: string | null;
};

export type Origem = { rotulo: string; detalhe: string | null; icone: LucideIcon };

export function origemDoCartao(r: ResumoDoCatalogo | undefined): Origem | null {
  if (!r?.origem) return null;
  if (r.origem === "github") {
    return { rotulo: r.repositorio ?? "GitHub", detalhe: r.referencia, icone: Github };
  }
  if (r.origem === "pasta") return { rotulo: "Pasta local", detalhe: null, icone: FolderOpen };
  if (r.origem === "manual_upload") return { rotulo: "Pacote ZIP", detalhe: null, icone: Package };
  return { rotulo: r.origem, detalhe: null, icone: Package };
}

export type Ordem = "nome" | "ultima" | "publicada";

export const ORDENS: { value: Ordem; label: string }[] = [
  { value: "nome", label: "Nome (A–Z)" },
  { value: "ultima", label: "Última execução" },
  { value: "publicada", label: "Versão mais recente" },
];
