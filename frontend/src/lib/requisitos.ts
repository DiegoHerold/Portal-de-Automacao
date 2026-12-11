import { apiRequest } from "@/lib/api";

/*
 * Requisitos da automação (Agent 0.5.0, 10/12/2026): as variáveis de ambiente e os segredos que a automação usa,
 * achados pelo Portal no pacote quando ele foi preparado para publicar. A pessoa só preenche os valores (vão ao cofre,
 * ligados à automação); o Portal Biason de cada máquina pede os valores na hora dos testes e da execução.
 * Rotas: GET/PUT /automations/{id}/requisitos. Quem preenche: quem aprova a automação e gerencia segredos.
 */

export type VariavelDoPlano = {
  nome: string;
  segredo: string;
  campo: string;
  sensivel: boolean;
  obrigatorio: boolean;
  usar: boolean;
  descricao: string | null;
  origem: "analise" | "pessoa";
  na_execucao: boolean | null;
  /** Contrato 1.3 (ADR-071): o que o automation.yaml declara. */
  tipo?: string;
  padrao?: string | null;
  validacao?: { expressao?: string; minimo?: number; maximo?: number; tamanho_maximo?: number; opcoes?: string[] } | null;
  escopo?: "geral" | "maquina";
  declarada?: boolean;
  /** De onde vem o valor: digitado (segredo próprio), campo de um segredo do cofre ou o padrão declarado. */
  fonte?: "valor" | "segredo" | "padrao";
};

export type FonteDaVariavel = { tipo: "valor" } | { tipo: "padrao" } | { tipo: "segredo"; segredo: string; campo: string };

export type SegredoDoPlano = {
  chave: string;
  nome: string;
  campos: { nome: string; oculto: boolean }[];
  obrigatorio: boolean;
  usar: boolean;
  proprio: boolean;
  declarado: boolean;
};

export type Divergencia = { codigo: string; gravidade: "erro" | "aviso" | "info" | string; nome?: string; mensagem: string };

export type SituacaoDoSegredo = {
  existe: boolean;
  ligado?: boolean;
  ativo?: boolean;
  vencido?: boolean;
  com_valor: string[];
  faltando?: string[];
  versao?: number | null;
  /** Só os campos visíveis (como na tela Segredos). */
  visiveis: Record<string, string>;
};

export type Faltando = { segredo: string; proprio: boolean; motivo: string; campos: string[]; variaveis: string[]; por_maquina?: boolean };

export type Decisoes = {
  variaveis?: Record<string, { usar: boolean; fonte?: FonteDaVariavel }>;
  segredos?: Record<string, { usar: boolean }>;
  extras?: VariavelAcrescentada[];
};

/** Variável que a pessoa acrescentou (à mão ou importando um .env): vai ao processo como as achadas no pacote. */
export type VariavelAcrescentada = { nome: string; sensivel?: boolean; obrigatorio?: boolean; descricao?: string | null };

export type RequisitosDaAutomacao = {
  automacao: { id: number; nome: string };
  versao: { id: number; versao: string } | null;
  analisada: boolean;
  erro_da_analise: string | null;
  python: { exata?: string | null; do_manifesto?: string | null; dependencias?: number } | null;
  execucao: { modo?: string; sessao_interativa?: boolean } | null;
  programas: unknown[];
  acessos: unknown[];
  plano: { formato: string; variaveis: VariavelDoPlano[]; segredos: SegredoDoPlano[]; divergencias: Divergencia[] };
  segredos: Record<string, SituacaoDoSegredo>;
  faltando: Faltando[];
  pronto: boolean;
  maquinas: { id: string; nome: string; faltando: Faltando[]; proprios: Record<string, SituacaoDoSegredo> }[];
  decisoes: Decisoes;
  /** Atualização: a versão de antes e só o que a nova pede de diferente (o resto continua configurado). */
  versao_anterior?: { id: number; versao: string } | null;
  novidades?: { nome: string; motivo: string }[];
};

export const caminhoDosRequisitos = (automationId: number | string) => `/automations/${automationId}/requisitos`;

export function salvarRequisitos(token: string | null, automationId: number | string, corpo: {
  valores?: Record<string, Record<string, string>>;
  decisoes?: Decisoes;
  maquina_id?: string;
}) {
  return apiRequest<RequisitosDaAutomacao>(caminhoDosRequisitos(automationId), { method: "PUT", token, body: JSON.stringify(corpo) });
}

/** O rótulo de um campo: no segredo próprio, o nome da variável; nos outros, o campo e a variável que ele vira. */
export function rotuloDoCampo(r: RequisitosDaAutomacao, segredo: SegredoDoPlano, campo: string): { titulo: string; detalhe: string | null } {
  const variaveis = r.plano.variaveis.filter((v) => v.usar && v.segredo === segredo.chave && v.campo === campo);
  if (segredo.proprio) return { titulo: variaveis[0]?.nome ?? campo, detalhe: variaveis[0]?.descricao ?? null };
  const nomes = variaveis.map((v) => v.nome).join(", ");
  return { titulo: campo, detalhe: nomes ? `vira ${nomes}` : null };
}

/** A variável (em uso) que um campo vira: para o tipo, o padrão e o escopo por máquina. */
export function variavelDoCampo(r: RequisitosDaAutomacao, segredo: SegredoDoPlano, campo: string): VariavelDoPlano | undefined {
  return r.plano.variaveis.find((v) => v.usar && v.segredo === segredo.chave && v.campo === campo);
}

/** O campo é obrigatório para executar (variável obrigatória dele, ou segredo obrigatório que não é o próprio). */
export function campoObrigatorio(r: RequisitosDaAutomacao, segredo: SegredoDoPlano, campo: string): boolean {
  if (!segredo.proprio && segredo.obrigatorio) return true;
  return r.plano.variaveis.some((v) => v.usar && v.obrigatorio && v.segredo === segredo.chave && v.campo === campo);
}

/** Uma frase com o que falta: "AMBIENTE, EMAIL_ADMIN; segredo dominio (senha)". */
export function frasesDoQueFalta(itens: Faltando[]): string {
  return itens.map((f) => (f.proprio ? f.variaveis.join(", ") || f.segredo : `${f.segredo} (${f.motivo}: ${f.campos.join(", ")})`)).join("; ");
}

/** O que acontece com cada variável de um .env (``POST /requisitos/env``). Nunca traz o valor. */
export type ItemDoEnv = {
  nome: string;
  com_valor: boolean;
  situacao: "nova" | "preenche" | "substitui" | "religa" | "ja_tem_valor" | "sem_valor" | "invalida" | "usa_o_padrao" | "por_maquina" | "ignorada";
  sensivel: boolean;
  destino?: string;
  motivo?: string;
};

export type ResultadoDoEnv = {
  itens: ItemDoEnv[];
  problemas: string[];
  resumo: Record<string, number>;
  aplicaveis: number;
  aplicadas?: number;
  requisitos?: RequisitosDaAutomacao;
};

export function importarEnv(token: string | null, automationId: number | string, corpo: {
  texto: string; aplicar?: boolean; substituir?: boolean; ignorar?: string[];
}) {
  return apiRequest<ResultadoDoEnv>(`${caminhoDosRequisitos(automationId)}/env`, { method: "POST", token, body: JSON.stringify(corpo) });
}

export const SITUACOES_DO_ENV: Record<ItemDoEnv["situacao"], { rotulo: string; aplica: boolean }> = {
  nova: { rotulo: "nova: entra como variável da automação", aplica: true },
  preenche: { rotulo: "preenche", aplica: true },
  substitui: { rotulo: "troca o valor guardado", aplica: true },
  religa: { rotulo: "volta a ser usada e preenche", aplica: true },
  ja_tem_valor: { rotulo: "já tem valor (marque substituir para trocar)", aplica: false },
  sem_valor: { rotulo: "vazia no .env", aplica: false },
  invalida: { rotulo: "valor inválido", aplica: false },
  usa_o_padrao: { rotulo: "usa o padrão do automation.yaml", aplica: false },
  por_maquina: { rotulo: "um valor por máquina", aplica: false },
  ignorada: { rotulo: "fica de fora", aplica: false },
};
