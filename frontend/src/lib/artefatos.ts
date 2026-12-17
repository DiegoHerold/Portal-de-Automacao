/** Artefatos (ADR-082): os arquivos que as automações entregaram (`GET /artefatos`). */

import { apiDownload, errorMessage } from "@/lib/api";
import { API_BASE_URL } from "@/lib/constants";

export type Artefato = {
  id: string;
  nome: string;
  tipo: string | null;
  bytes: number | null;
  quando: string | null;
  automation_id: number;
  automacao: string | null;
  execucao_id: string;
  item: string | null;
  item_nome: string | null;
  competencia: string | null;
};

export type PaginaDeArtefatos = {
  arquivos: Artefato[];
  cursor: string | null;
  automacoes: Array<{ id: number; nome: string }>;
};

export const TIPOS_DE_ARQUIVO = [
  { valor: "planilha", rotulo: "Planilhas" },
  { valor: "pdf", rotulo: "PDF" },
  { valor: "texto", rotulo: "Texto" },
  { valor: "imagem", rotulo: "Imagens" },
] as const;

export function tamanho(bytes: number | null): string {
  if (bytes == null) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;
}

/** O tipo do arquivo como a pessoa conhece ("Planilha", "PDF"...). */
export function tipoLegivel(nome: string, tipo: string | null): string {
  const ext = nome.split(".").pop()?.toLowerCase() ?? "";
  if (["xlsx", "xls", "csv"].includes(ext) || /sheet|excel|csv/.test(tipo ?? "")) return "Planilha";
  if (ext === "pdf" || (tipo ?? "").includes("pdf")) return "PDF";
  if (["txt", "log"].includes(ext) || (tipo ?? "").startsWith("text/")) return "Texto";
  if ((tipo ?? "").startsWith("image/")) return "Imagem";
  return ext ? ext.toUpperCase() : "Arquivo";
}

/** Abre no navegador o que ele sabe mostrar (PDF, imagem, texto); o resto só se baixa. */
export function podeVerNoNavegador(a: Pick<Artefato, "nome" | "tipo">): boolean {
  return ["PDF", "Imagem", "Texto"].includes(tipoLegivel(a.nome, a.tipo));
}

function caminho(a: Pick<Artefato, "automation_id" | "id">): string {
  return `/automations/${a.automation_id}/arquivos/${encodeURIComponent(a.id)}/baixar`;
}

export function baixarArtefato(a: Artefato, token: string | null): Promise<void> {
  return apiDownload(caminho(a), token, a.nome);
}

/** Abre numa aba nova. O arquivo vem pela API com o token (nunca há endereço público) e o acesso fica na auditoria. */
export async function verArtefato(a: Artefato, token: string | null): Promise<void> {
  const aba = window.open("", "_blank");
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);
  const resposta = await fetch(`${API_BASE_URL}${caminho(a)}`, { headers, cache: "no-store" });
  if (!resposta.ok) {
    aba?.close();
    throw new Error(await errorMessage(resposta));
  }
  const tipo = a.tipo && a.tipo !== "application/octet-stream" ? a.tipo : undefined;
  const blob = await resposta.blob();
  const url = URL.createObjectURL(tipo ? new Blob([blob], { type: tipo }) : blob);
  if (aba) aba.location.href = url;
  else window.open(url, "_blank");
  window.setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
