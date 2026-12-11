import { apiRequest, apiUpload } from "@/lib/api";
import type { ErroExplicado } from "@/lib/erros";

/** Área Runtimes › Python das máquinas (Agent 0.5.0, ADR-068). Ver docs/telas/runtimes.md. */
export const CAMINHO_DO_PYTHON = "/runtimes/python-das-maquinas";

export type SituacaoDoPython = "pronto" | "aguardando_assinatura" | "descontinuado" | "recusado";

export type MaquinaQueUsa = {
  machine_id: string;
  nome: string;
  automacao: string;
  versao: string;
  situacao: string;
  codigo: string | null;
  quando: string | null;
};

export type VersaoDoPython = {
  chave: string;
  versao: string;
  situacao: SituacaoDoPython;
  recusa: string | null;
  detalhe: string | null;
  erro_explicado: ErroExplicado | null;
  tamanho: number | null;
  sha256: string | null;
  arquivos: number | null;
  key_id: string | null;
  assinado_em: string | null;
  preparo: { preparado_em?: string; preparado_por?: string; origem?: { arquivo?: string; sha256?: string; tamanho?: number } } | null;
  descontinuado: { em?: string; por?: string; motivo?: string | null } | null;
  automacoes: { automation_id: number; nome: string; versao: string }[];
  maquinas: MaquinaQueUsa[];
};

export type ProblemaDoPython = {
  codigo: string;
  python: string;
  mensagem: string;
  erro_explicado: ErroExplicado | null;
  automacoes: { automation_id: number; nome: string; versao: string }[];
  maquinas: string[];
};

export type PythonDasMaquinas = {
  pasta: string;
  assinar_no_portal: boolean;
  versoes: VersaoDoPython[];
  problemas: ProblemaDoPython[];
};

export const ROTULO_DA_SITUACAO: Record<SituacaoDoPython, string> = {
  pronto: "Pronto para as máquinas",
  aguardando_assinatura: "Aguardando assinatura",
  descontinuado: "Descontinuado",
  recusado: "Recusado",
};

/** O que a implantação na máquina diz do runtime: "disponivel" é o Python validado de verdade lá. */
export function rotuloDoUso(situacao: string): { texto: string; tom: "success" | "warning" | "destructive" | "neutral" } {
  if (situacao === "disponivel") return { texto: "Validado na máquina", tom: "success" };
  if (situacao === "falhou" || situacao === "reprovada") return { texto: "Falhou na máquina", tom: "destructive" };
  if (situacao === "aguardando_configuracao" || situacao === "nao_atende") return { texto: "Esperando a máquina", tom: "warning" };
  return { texto: "Preparando", tom: "neutral" };
}

export function tamanhoLegivel(bytes: number | null | undefined): string {
  if (!bytes) return "—";
  if (bytes >= 1024 * 1024) return `${(bytes / 1024 / 1024).toFixed(1).replace(".", ",")} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

export function prepararPython(token: string | null, versao: string, arquivo: File) {
  const dados = new FormData();
  dados.append("versao", versao);
  dados.append("arquivo", arquivo);
  return apiUpload<VersaoDoPython>(`${CAMINHO_DO_PYTHON}/preparar`, dados, token);
}

export function assinarPython(token: string | null, versao: string, senha: string) {
  return apiRequest<VersaoDoPython>(`${CAMINHO_DO_PYTHON}/${encodeURIComponent(versao)}/assinar`, {
    method: "POST", token, body: JSON.stringify({ senha }),
  });
}

export function descontinuarPython(token: string | null, versao: string, motivo: string) {
  return apiRequest<VersaoDoPython>(`${CAMINHO_DO_PYTHON}/${encodeURIComponent(versao)}/descontinuar`, {
    method: "POST", token, body: JSON.stringify({ motivo: motivo.trim() || null }),
  });
}

export function reativarPython(token: string | null, versao: string) {
  return apiRequest<VersaoDoPython>(`${CAMINHO_DO_PYTHON}/${encodeURIComponent(versao)}/reativar`, { method: "POST", token });
}

export function descartarPreparo(token: string | null, versao: string) {
  return apiRequest<void>(`${CAMINHO_DO_PYTHON}/${encodeURIComponent(versao)}/preparo`, { method: "DELETE", token });
}
