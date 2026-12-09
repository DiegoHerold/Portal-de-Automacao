import { apiRequest } from "@/lib/api";
import type { Anel } from "@/lib/versoes-do-agent";

/*
 * Máquinas e cadastro de Agents (tela Máquinas). Rotas do administrador, todas com
 * `maquinas.gerenciar` (o admin passa sempre):
 * - backend/modules/fleet/api/instancias_diretas.py (GET/POST/PATCH/DELETE /maquinas)
 * - backend/modules/fleet/api/cadastro_agents.py (/agents/cadastros, quarentena, revogar, reaprovar)
 */

export type TipoDeMaquina = "dedicada" | "pc_funcionario";

/** 1 = segunda ... 7 = domingo; início e fim em "HH:MM". */
export type HorarioDaPessoa = { dias: number[]; inicio: string; fim: string };

/** Situação da identidade do Agent (agents.identity_status). */
export type SituacaoDaIdentidade = "aprovada" | "quarentena" | "revogada";

/** Força da identidade (agents.identity_strength): forte = TPM declarado na máquina. */
export type ForcaDaIdentidade = "forte" | "fraca";

export type AgentDaMaquina = {
  id: string;
  nome: string;
  hostname: string | null;
  identidade: SituacaoDaIdentidade;
  forca: ForcaDaIdentidade | null;
  conectividade: string | null;
  situacao: string | null;
  versao: string | null;
  ultimo_sinal: string | null;
};

/** GET /maquinas (cada item). Os campos novos podem faltar em respostas antigas. */
export type Maquina = {
  id: string;
  nome: string;
  status: string;
  tipo?: TipoDeMaquina;
  horario_da_pessoa?: HorarioDaPessoa | null;
  simultaneas_segundo_plano?: number;
  capacidade?: Record<string, number>;
  agent?: AgentDaMaquina | null;
  /** Anel de atualização do Portal Biason (Fase 4): "piloto" recebe primeiro; "estavel" é "Todas". */
  anel?: Anel;
  /** Fase 3 (distribuição): grupo livre (até 80 caracteres) e ambiente, para filtrar ao distribuir. */
  grupo?: string | null;
  ambiente?: Ambiente | null;
};

export type Ambiente = "producao" | "homologacao";

export const AMBIENTES: Array<{ ambiente: Ambiente; nome: string }> = [
  { ambiente: "producao", nome: "Produção" },
  { ambiente: "homologacao", nome: "Homologação" },
];

export const GRUPO_MAXIMO = 80;

export function rotuloDoAmbiente(ambiente: string | null | undefined): string {
  return AMBIENTES.find((a) => a.ambiente === ambiente)?.nome ?? "Produção";
}

/** "Fiscal · Homologação": o grupo (quando há) e o ambiente. */
export function grupoEAmbiente(maquina: { grupo?: string | null; ambiente?: string | null }): string {
  return [maquina.grupo?.trim() || null, rotuloDoAmbiente(maquina.ambiente)].filter(Boolean).join(" · ");
}

export type ListaDeMaquinas = { maquinas: Maquina[] };

/** GET /agents/cadastros (cada pedido). */
export type PedidoDeCadastro = {
  id: string;
  agent_id: string;
  status: "pendente" | "aprovado" | "recusado" | "vencido";
  nome_maquina: string;
  hostname: string | null;
  versao: string | null;
  identidade: ForcaDaIdentidade;
  tpm_declarado: boolean;
  codigo_conferencia: string;
  ip: string | null;
  user_agent: string | null;
  pedido_em: string | null;
  expira_em: string | null;
  decidido_em: string | null;
  decidido_por: string | null;
  motivo: string | null;
  nome_repetido: boolean;
  /** Cadastro de novo (pedido pela janela da máquina): a máquina em que esta instalação estava, se está livre. */
  maquina_anterior?: { id: string; nome: string } | null;
};

export type ListaDePedidos = { cadastros: PedidoDeCadastro[] };

/** O que o administrador escolhe ao criar, editar ou aprovar (ADR-019; plano do Agent, 7.3). */
export type CamposDaMaquina = {
  tipo: TipoDeMaquina;
  horario_da_pessoa: HorarioDaPessoa | null;
  simultaneas_segundo_plano: number;
};

export const SIMULTANEAS_PADRAO = 2;
export const SIMULTANEAS_MAXIMO = 20;
/** Padrão sugerido para PC de funcionário: segunda a sexta, das 07:00 às 19:00. */
export const HORARIO_SUGERIDO: HorarioDaPessoa = { dias: [1, 2, 3, 4, 5], inicio: "07:00", fim: "19:00" };

export const DIAS_DA_SEMANA = [
  { dia: 1, curto: "Seg", nome: "Segunda" },
  { dia: 2, curto: "Ter", nome: "Terça" },
  { dia: 3, curto: "Qua", nome: "Quarta" },
  { dia: 4, curto: "Qui", nome: "Quinta" },
  { dia: 5, curto: "Sex", nome: "Sexta" },
  { dia: 6, curto: "Sáb", nome: "Sábado" },
  { dia: 7, curto: "Dom", nome: "Domingo" },
];

export const CAMPOS_PADRAO: CamposDaMaquina = { tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: SIMULTANEAS_PADRAO };

export function camposDe(maquina: Maquina | null | undefined): CamposDaMaquina {
  if (!maquina) return CAMPOS_PADRAO;
  const tipo = maquina.tipo ?? "dedicada";
  return {
    tipo,
    horario_da_pessoa: tipo === "pc_funcionario" ? maquina.horario_da_pessoa ?? HORARIO_SUGERIDO : null,
    simultaneas_segundo_plano: maquina.simultaneas_segundo_plano ?? SIMULTANEAS_PADRAO,
  };
}

const HORA = /^([01][0-9]|2[0-3]):[0-5][0-9]$/;

/** O mesmo que o backend confere (fleet/domain/maquina.py). Null quando está tudo certo. */
export function problemaNosCampos(campos: CamposDaMaquina): string | null {
  const n = campos.simultaneas_segundo_plano;
  if (!Number.isInteger(n) || n < 1 || n > SIMULTANEAS_MAXIMO) return `Em segundo plano: de 1 a ${SIMULTANEAS_MAXIMO}.`;
  if (campos.tipo !== "pc_funcionario") return null;
  const h = campos.horario_da_pessoa;
  if (!h || h.dias.length === 0) return "Escolha pelo menos um dia no horário da pessoa.";
  if (!HORA.test(h.inicio) || !HORA.test(h.fim)) return "Informe o início e o fim do horário da pessoa.";
  if (h.inicio === h.fim) return "O início e o fim do horário da pessoa não podem ser iguais.";
  return null;
}

/** Corpo para o backend: dedicada vai sem horário. */
export function corpoDosCampos(campos: CamposDaMaquina) {
  return {
    tipo: campos.tipo,
    horario_da_pessoa: campos.tipo === "pc_funcionario" ? campos.horario_da_pessoa : null,
    simultaneas_segundo_plano: campos.simultaneas_segundo_plano,
  };
}

export function rotuloDoTipo(tipo: TipoDeMaquina | undefined): string {
  return tipo === "pc_funcionario" ? "PC de funcionário" : "Dedicada";
}

/** "Seg a Sex, 07:00–19:00"; dias soltos: "Seg, Qua, Sex, 08:00–12:00". */
export function descreverHorario(h: HorarioDaPessoa | null | undefined): string {
  if (!h || h.dias.length === 0) return "sem horário definido";
  const dias = [...h.dias].sort((a, b) => a - b);
  const curto = (d: number) => DIAS_DA_SEMANA.find((x) => x.dia === d)?.curto ?? String(d);
  const seguidos = dias.length > 2 && dias.every((d, i) => i === 0 || d === dias[i - 1] + 1);
  const texto = dias.length === 7 ? "Todos os dias" : seguidos ? `${curto(dias[0])} a ${curto(dias[dias.length - 1])}` : dias.map(curto).join(", ");
  return `${texto}, ${h.inicio}–${h.fim}`;
}

/** Máquina que pode receber um Agent novo: ativa e sem Agent aprovado ou em quarentena. */
export function semAgent(maquina: Maquina): boolean {
  return maquina.status === "ativa" && (!maquina.agent || maquina.agent.identidade === "revogada");
}

// ---- Código de conferência ----
// A máquina mostra "XXXXX-XXXXX" (A–Z e 2–7). O administrador digita; aceita minúsculas e sem hífen.

export function formatarCodigo(texto: string): string {
  const limpo = texto.toUpperCase().replace(/[^A-Z0-9]/g, "").slice(0, 10);
  return limpo.length > 5 ? `${limpo.slice(0, 5)}-${limpo.slice(5)}` : limpo;
}

export function codigoCompleto(texto: string): boolean {
  return /^[A-Z2-7]{5}-[A-Z2-7]{5}$/.test(formatarCodigo(texto));
}

// ---- Chamadas ----

export const CAMINHO_DAS_MAQUINAS = "/maquinas";
export const CAMINHO_DOS_PEDIDOS = "/agents/cadastros";

export function cadastrarMaquina(token: string | null, nome: string, campos: CamposDaMaquina) {
  return apiRequest<Maquina>("/maquinas", { method: "POST", token, body: JSON.stringify({ nome, ...corpoDosCampos(campos) }) });
}

/** PATCH: só o que vier muda. ``extras`` leva o grupo e o ambiente, e só quando mudaram. */
export function alterarMaquina(token: string | null, id: string, nome: string, campos: CamposDaMaquina,
  extras: { grupo?: string | null; ambiente?: Ambiente } = {}) {
  return apiRequest<Maquina>(`/maquinas/${id}`, { method: "PATCH", token, body: JSON.stringify({ nome, ...corpoDosCampos(campos), ...extras }) });
}

export type DestinoDaAprovacao = { maquina_id: string } | { nova_maquina: { nome: string } };

export type ResultadoDaAprovacao = {
  pedido_id: string;
  agent_id: string;
  identidade: SituacaoDaIdentidade;
  forca: ForcaDaIdentidade;
  maquina: Maquina;
  maquina_nova: boolean;
};

export function aprovarCadastro(token: string | null, pedidoId: string, codigo: string, destino: DestinoDaAprovacao, campos: CamposDaMaquina) {
  return apiRequest<ResultadoDaAprovacao>(`/agents/cadastros/${pedidoId}/aprovar`, {
    method: "POST",
    token,
    body: JSON.stringify({ codigo_conferencia: formatarCodigo(codigo), ...destino, ...corpoDosCampos(campos) }),
  });
}

export function recusarCadastro(token: string | null, pedidoId: string, motivo: string) {
  const texto = motivo.trim();
  return apiRequest<{ pedido_id: string; agent_id: string; status: "recusado" }>(`/agents/cadastros/${pedidoId}/recusar`, {
    method: "POST",
    token,
    body: JSON.stringify(texto ? { motivo: texto } : {}),
  });
}

export type AcaoNaIdentidade = "quarentena" | "revogar" | "reaprovar";

export function mudarIdentidadeDoAgent(token: string | null, agentId: string, acao: AcaoNaIdentidade, motivo = "") {
  const texto = motivo.trim();
  return apiRequest<{ agent_id: string; identidade: SituacaoDaIdentidade; machine_id: string | null }>(`/agents/${agentId}/${acao}`, {
    method: "POST",
    token,
    body: JSON.stringify(acao !== "reaprovar" && texto ? { motivo: texto } : {}),
  });
}
