/*
 * As máquinas de uma automação em ordem de preferência e a prioridade padrão (Técnico › Como roda, 17/12/2026;
 * ADR-079). Backend: backend/modules/dispatch/api/maquinas_da_automacao.py e
 * backend/modules/catalog/api/prioridade_padrao.py.
 */

import { apiRequest } from "@/lib/api";

export type SituacaoDaMaquina = "disponivel" | "ocupada" | "offline" | "manutencao" | "indisponivel";
export type ModoDoDespacho = "proxima" | "aguardar";
export type PapelDaMaquina = "preferencial" | "alternativa" | "desabilitada";

export type MaquinaDaAutomacao = {
  id: string;
  nome: string;
  posicao: number;
  habilitada: boolean;
  /** Gravada na lista; ``false``: recebeu a automação depois e entra no fim até alguém salvar. */
  salva: boolean;
  papel: PapelDaMaquina;
  tem_a_automacao: boolean;
  pode_executar: boolean;
  situacao: SituacaoDaMaquina;
  detalhe: string;
};

export type MaquinasDaAutomacao = {
  automacao: { id: number; nome: string; prioridade_padrao: string };
  modo: ModoDoDespacho;
  configurada: boolean;
  pool: string;
  maquinas: MaquinaDaAutomacao[];
  candidatas: Array<{ id: string; nome: string; tem_a_automacao: boolean }>;
  pode_editar: boolean;
  pode_remover: boolean;
};

export const SITUACAO: Record<SituacaoDaMaquina, { texto: string; tom: "success" | "warning" | "destructive" | "info" | "neutral" }> = {
  disponivel: { texto: "Disponível", tom: "success" },
  ocupada: { texto: "Ocupada", tom: "warning" },
  offline: { texto: "Offline", tom: "destructive" },
  manutencao: { texto: "Manutenção", tom: "info" },
  indisponivel: { texto: "Indisponível", tom: "neutral" },
};

export const MODOS: Array<{ valor: ModoDoDespacho; titulo: string; texto: string }> = [
  { valor: "proxima", titulo: "Executar na próxima máquina disponível",
    texto: "Com a preferencial ocupada, offline ou em manutenção, vai para a próxima da lista que estiver livre." },
  { valor: "aguardar", titulo: "Aguardar a disponibilidade da máquina preferencial",
    texto: "O job fica na fila até a preferencial ficar livre, mesmo com outra máquina livre." },
];

export const PRIORIDADES = [
  { valor: "critical", texto: "Crítica" },
  { valor: "high", texto: "Alta" },
  { valor: "normal", texto: "Normal" },
  { valor: "low", texto: "Baixa" },
] as const;

export const caminhoDasMaquinasDaAutomacao = (automationId: number | string) =>
  `/automations/${automationId}/maquinas-do-despacho`;

export function gravarMaquinasDaAutomacao(token: string | null, automationId: number | string, modo: ModoDoDespacho,
  maquinas: Array<{ id: string; habilitada: boolean }>) {
  return apiRequest<MaquinasDaAutomacao>(caminhoDasMaquinasDaAutomacao(automationId), {
    method: "PUT", token, body: JSON.stringify({ modo, maquinas }),
  });
}

export function removerMaquinaDaAutomacao(token: string | null, automationId: number | string, machineId: string) {
  return apiRequest<MaquinasDaAutomacao>(`${caminhoDasMaquinasDaAutomacao(automationId)}/${encodeURIComponent(machineId)}`, {
    method: "DELETE", token,
  });
}

export function mudarPrioridadePadrao(token: string | null, automationId: number | string, prioridade: string) {
  return apiRequest<{ id: number; prioridade_padrao: string }>(`/automations/${automationId}/prioridade-padrao`, {
    method: "PATCH", token, body: JSON.stringify({ prioridade }),
  });
}

/** Move um item da lista de ``de`` para ``para`` (arrastar ou as setas). */
export function mover<T>(lista: T[], de: number, para: number): T[] {
  if (de === para || de < 0 || para < 0 || de >= lista.length || para >= lista.length) return lista;
  const nova = [...lista];
  const [item] = nova.splice(de, 1);
  nova.splice(para, 0, item);
  return nova;
}
