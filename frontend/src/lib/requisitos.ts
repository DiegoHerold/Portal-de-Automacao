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
  /** A automação pede este valor num segredo dela e a pessoa escolheu outra fonte (ADR-093): na execução, o pedido
   * daquele campo recebe o valor escolhido. */
  substitui?: { segredo: string; campo: string } | null;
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

/** O valor digitado de uma variável, para conferir o que foi salvo (só o do cofre da automação; auditado). */
export async function revelarValor(token: string | null, automationId: number | string, variavel: string): Promise<string> {
  const r = await apiRequest<{ valor: string }>(`${caminhoDosRequisitos(automationId)}/revelar`,
    { method: "POST", token, body: JSON.stringify({ variavel }) });
  return r.valor;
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

const EMAIL = /^[^@\s;,]+@[^@\s;,]+\.[^@\s;,]+$/;
const URL_VALIDA = /^(https?|wss?|ftp):\/\/\S+$/i;
const SIM_NAO = new Set(["true", "false", "1", "0", "sim", "nao", "não", "yes", "no"]);

/**
 * O que está errado num valor digitado, pelas regras que o automation.yaml declara (tipo e validação), ou `null`.
 * Espelha `validar_valor` de `backend/modules/catalog/domain/requisitos.py`: a tela avisa enquanto a pessoa digita, e o
 * Portal confere de novo ao salvar. Sem o nome na frente (a linha já mostra a variável).
 */
export function problemaNoValor(v: Pick<VariavelDoPlano, "tipo" | "validacao">, valor: string): string | null {
  const texto = valor.trim();
  const regras = v.validacao ?? {};
  if (v.tipo === "inteiro" && !/^[+-]?\d+$/.test(texto)) return "Informe um número inteiro.";
  if (v.tipo === "inteiro" || v.tipo === "numero") {
    const numero = v.tipo === "numero" ? Number(texto.replace(",", ".")) : Number.parseInt(texto, 10);
    if (!texto || Number.isNaN(numero)) return "Informe um número.";
    if (typeof regras.minimo === "number" && numero < regras.minimo) return `No mínimo ${regras.minimo}.`;
    if (typeof regras.maximo === "number" && numero > regras.maximo) return `No máximo ${regras.maximo}.`;
  }
  if (v.tipo === "sim_nao" && !SIM_NAO.has(texto.toLowerCase())) return "Use true ou false.";
  if (v.tipo === "email" && !texto.split(/[;,]/).map((p) => p.trim()).filter(Boolean).every((p) => EMAIL.test(p))) {
    return "Informe um e-mail válido (vários separados por ;).";
  }
  if (v.tipo === "url" && !URL_VALIDA.test(texto)) return "Informe um endereço começando com http:// ou https://.";
  if (v.tipo === "json") {
    try {
      JSON.parse(texto);
    } catch {
      return "Informe um JSON válido.";
    }
  }
  if (typeof regras.tamanho_maximo === "number" && valor.length > regras.tamanho_maximo) return `No máximo ${regras.tamanho_maximo} caracteres.`;
  if (Array.isArray(regras.opcoes) && regras.opcoes.length && !regras.opcoes.map(String).includes(texto)) {
    return `Use uma destas opções: ${regras.opcoes.join(", ")}.`;
  }
  const expressao = regras.expressao;
  if (typeof expressao === "string" && expressao && !expressao.includes("(?") && expressao.length <= 200) {
    try {
      if (!new RegExp(`^(?:${expressao})$`).test(valor)) return "O valor não segue o formato esperado.";
    } catch {
      return null;
    }
  }
  return null;
}

/** Um exemplo do que cabe no campo, pelo tipo declarado (para o espaço vazio do campo). */
export function exemploDoTipo(v: Pick<VariavelDoPlano, "tipo" | "validacao">): string | null {
  const opcoes = v.validacao?.opcoes;
  if (Array.isArray(opcoes) && opcoes.length) return `ex.: ${opcoes.slice(0, 3).join(", ")}`;
  switch (v.tipo) {
    case "inteiro": return "ex.: 10";
    case "numero": return "ex.: 2,5";
    case "sim_nao": return "true ou false";
    case "email": return "ex.: ti@empresa.com.br";
    case "url": return "ex.: https://servidor/caminho";
    case "json": return "ex.: {\"chave\": \"valor\"}";
    case "pasta": case "caminho": return "ex.: C:\\Robos\\Saida";
    default: return null;
  }
}
