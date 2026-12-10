import { ErroDaApi, apiRequest } from "@/lib/api";
import type { TipoDeCampo } from "@/lib/campos";

/*
 * Configuração da automação (Fase 4, 10/12/2026): os campos que a versão declara em ``configuracao`` no automation.yaml,
 * com um valor geral e, por cima, o de cada máquina. O Portal Biason aplica na etapa "configuracao" da implantação;
 * faltando um obrigatório (sem valor e sem padrão), a máquina fica "Aguardando configuração". Nunca segredo.
 * Rotas: GET/PUT /automations/{id}/configuracao, PUT/DELETE /automations/{id}/configuracao/maquinas/{maquina_id}.
 * Quem muda: o mesmo que distribui (publicar versões da automação + maquinas.gerenciar). 422: ``details.campos``.
 */

export type CampoDaConfiguracao = {
  chave: string;
  rotulo: string;
  tipo?: TipoDeCampo | string | null;
  obrigatorio?: boolean | null;
  padrao?: unknown;
  opcoes?: Array<string | number> | null;
  ajuda?: string | null;
};

export type ValoresGravados = {
  valores: Record<string, unknown> | null;
  atualizado_em: string | null;
  atualizado_por: string | null;
};

export type ConfiguracaoDaMaquina = ValoresGravados & { maquina_id: string; nome: string };

export type ConfiguracaoDaAutomacao = {
  /** A versão publicada mais nova; null quando nenhuma foi publicada. */
  versao: { id: number; versao: string } | null;
  campos: CampoDaConfiguracao[];
  geral: ValoresGravados;
  maquinas: ConfiguracaoDaMaquina[];
};

export const caminhoDaConfiguracao = (automationId: number | string) => `/automations/${automationId}/configuracao`;
const caminhoDaMaquina = (automationId: number | string, maquinaId: string) =>
  `${caminhoDaConfiguracao(automationId)}/maquinas/${encodeURIComponent(maquinaId)}`;

export function salvarGeral(token: string | null, automationId: number | string, valores: Record<string, unknown>) {
  return apiRequest<ConfiguracaoDaAutomacao | undefined>(caminhoDaConfiguracao(automationId), {
    method: "PUT", token, body: JSON.stringify({ valores }),
  });
}

export function salvarDaMaquina(token: string | null, automationId: number | string, maquinaId: string, valores: Record<string, unknown>) {
  return apiRequest<ConfiguracaoDaAutomacao | undefined>(caminhoDaMaquina(automationId, maquinaId), {
    method: "PUT", token, body: JSON.stringify({ valores }),
  });
}

export function tirarDaMaquina(token: string | null, automationId: number | string, maquinaId: string) {
  return apiRequest<ConfiguracaoDaAutomacao | undefined>(caminhoDaMaquina(automationId, maquinaId), { method: "DELETE", token });
}

/** O motivo de cada campo num 422 (``error.details.campos``: ``{chave: mensagem}``). */
export function errosDosCampos(e: unknown): Record<string, string> {
  if (!(e instanceof ErroDaApi) || !e.dados) return {};
  const erro = e.dados.error as { details?: { campos?: unknown } } | undefined;
  const detalhe = e.dados.detail as { campos?: unknown } | undefined;
  const campos = erro?.details?.campos ?? (detalhe && typeof detalhe === "object" ? detalhe.campos : undefined);
  if (!campos || typeof campos !== "object") return {};
  return Object.fromEntries(Object.entries(campos as Record<string, unknown>).map(([k, v]) => [k, String(v)]));
}

/** Vazio, nulo ou só espaços: sem valor (na máquina, quer dizer "usar o geral"). */
export function temValor(valor: unknown): boolean {
  if (valor === null || valor === undefined) return false;
  if (typeof valor === "string") return valor.trim() !== "";
  return true;
}

export const tipoDo = (campo: CampoDaConfiguracao): string => campo.tipo || "texto";

/** O valor no formulário: texto em todos os tipos, menos sim/não (true, false ou null = sem valor). */
export type ValorNoFormulario = string | boolean | null;

export function paraFormulario(campo: CampoDaConfiguracao, valor: unknown): ValorNoFormulario {
  const tipo = tipoDo(campo);
  if (tipo === "sim_nao") return typeof valor === "boolean" ? valor : null;
  if (!temValor(valor)) return "";
  if (tipo === "json") return typeof valor === "string" ? valor : JSON.stringify(valor, null, 2);
  if (tipo === "numero" && typeof valor === "number") return String(valor).replace(".", ",");
  return String(valor);
}

export function formularioDe(campos: CampoDaConfiguracao[], valores: Record<string, unknown> | null | undefined): Record<string, ValorNoFormulario> {
  return Object.fromEntries(campos.map((c) => [c.chave, paraFormulario(c, valores?.[c.chave])]));
}

/**
 * O que vai no ``PUT``: cada campo declarado, convertido para o tipo dele (número, inteiro, a opção da lista, o JSON);
 * vazio vai ``null`` (sem valor). O Portal confere de novo; JSON que não abre fica marcado aqui, sem chamar a API.
 */
export function paraEnviar(campos: CampoDaConfiguracao[], formulario: Record<string, ValorNoFormulario>) {
  const valores: Record<string, unknown> = {};
  const erros: Record<string, string> = {};
  for (const campo of campos) {
    const tipo = tipoDo(campo);
    const bruto = formulario[campo.chave];
    if (tipo === "sim_nao") {
      valores[campo.chave] = typeof bruto === "boolean" ? bruto : null;
      continue;
    }
    const texto = typeof bruto === "string" ? bruto : "";
    const limpo = texto.trim();
    if (!limpo) {
      valores[campo.chave] = null;
      continue;
    }
    if (tipo === "inteiro") valores[campo.chave] = /^-?\d+$/.test(limpo) ? Number(limpo) : limpo;
    else if (tipo === "numero") valores[campo.chave] = /^-?\d+([.,]\d+)?$/.test(limpo) ? Number(limpo.replace(",", ".")) : limpo;
    else if (tipo === "lista") valores[campo.chave] = (campo.opcoes ?? []).find((o) => String(o) === limpo) ?? limpo;
    else if (tipo === "json") {
      try {
        valores[campo.chave] = JSON.parse(limpo);
      } catch {
        erros[campo.chave] = "JSON inválido.";
      }
    } else if (tipo === "texto_longo") valores[campo.chave] = texto;
    else valores[campo.chave] = limpo;
  }
  return { valores, erros };
}

/** O valor escrito para quem só vê: "Sim", "31/10/2026", "C:\saida" ou o JSON numa linha. */
export function valorEscrito(campo: CampoDaConfiguracao, valor: unknown): string {
  if (!temValor(valor)) return "";
  const tipo = tipoDo(campo);
  if (tipo === "sim_nao" || typeof valor === "boolean") return valor ? "Sim" : "Não";
  if (tipo === "data" && typeof valor === "string" && /^\d{4}-\d{2}-\d{2}$/.test(valor)) return valor.split("-").reverse().join("/");
  if (tipo === "numero" && typeof valor === "number") return valor.toLocaleString("pt-BR");
  if (typeof valor === "object") {
    const json = JSON.stringify(valor);
    return json.length > 120 ? `${json.slice(0, 117)}…` : json;
  }
  return String(valor);
}

/** O que vale quando o campo fica sem valor: o geral (na máquina) ou o padrão do automation.yaml. */
export type Heranca = { origem: "geral" | "padrao"; texto: string } | null;

export function herancaNaMaquina(campo: CampoDaConfiguracao, geral: Record<string, unknown> | null | undefined): Heranca {
  const doGeral = geral?.[campo.chave];
  if (temValor(doGeral)) return { origem: "geral", texto: valorEscrito(campo, doGeral) };
  if (temValor(campo.padrao)) return { origem: "padrao", texto: valorEscrito(campo, campo.padrao) };
  return null;
}

export function herancaNoGeral(campo: CampoDaConfiguracao): Heranca {
  return temValor(campo.padrao) ? { origem: "padrao", texto: valorEscrito(campo, campo.padrao) } : null;
}

/** Os campos obrigatórios que ficariam sem valor (nem geral, nem da máquina, nem padrão): a máquina para esperando. */
export function obrigatoriosSemValor(
  campos: CampoDaConfiguracao[], geral: Record<string, unknown> | null | undefined, daMaquina?: Record<string, unknown> | null,
): CampoDaConfiguracao[] {
  return campos.filter((c) => c.obrigatorio
    && !temValor(daMaquina?.[c.chave]) && !temValor(geral?.[c.chave]) && !temValor(c.padrao));
}

/** As chaves que a máquina muda (as que têm valor próprio). */
export function chavesDaMaquina(m: ConfiguracaoDaMaquina): string[] {
  return Object.entries(m.valores ?? {}).filter(([, v]) => temValor(v)).map(([k]) => k);
}
