import { ErroDaApi, errorMessage } from "@/lib/api";
import { API_BASE_URL } from "@/lib/constants";

/*
 * O instalador do Portal Biason, o Agent (30/11/2026): vem no projeto (agent/instalador/, montado por
 * agent/build/montar.ps1 -ParaOProjeto); o Portal só oferece. backend/modules/fleet/api/instalador_agent.py:
 * - GET /agents/instalador          versão, tamanho, SHA-256 e o Portal do instalador (maquinas.gerenciar ou agent.read)
 * - GET /agents/instalador/arquivo  baixa o PortalBiasonSetup.exe (mesmas pessoas; confere o SHA-256; auditado)
 */

export const CAMINHO_DO_INSTALADOR = "/agents/instalador";

export type VersaoDoInstalador = {
  versao: string;
  arquivo: string;
  tamanho_bytes: number;
  sha256: string;
  portal_url: string;
  montado_em: string | null;
};

export type InstaladorDoAgent = { disponivel: boolean; atual: VersaoDoInstalador | null };

export function megabytes(bytes: number): string {
  return `${(bytes / (1024 * 1024)).toLocaleString("pt-BR", { maximumFractionDigits: 1 })} MB`;
}

/** Baixa o Setup com a sessão (o arquivo não fica num link aberto) e salva com o nome da versão. */
export async function baixarInstalador(token: string | null, nome: string): Promise<void> {
  const resposta = await fetch(`${API_BASE_URL}${CAMINHO_DO_INSTALADOR}/arquivo`, {
    headers: token ? { Authorization: `Bearer ${token}` } : {},
    cache: "no-store",
  });
  if (!resposta.ok) throw new ErroDaApi(await errorMessage(resposta), resposta.status, null);
  const conteudo = await resposta.blob();
  const url = URL.createObjectURL(conteudo);
  const link = document.createElement("a");
  link.href = url;
  link.download = nome;
  document.body.appendChild(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 60_000);
}
