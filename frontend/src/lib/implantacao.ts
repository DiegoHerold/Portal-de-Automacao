/*
 * Implantação (Fase 4, 10/12/2026): as dez etapas que o Portal Biason da máquina faz para deixar uma versão disponível
 * (diagnóstico até disponível) e o resultado dos testes de prontidão. O formato é o do relatório da máquina
 * (contracts/desired-state/v1/implantacao-relatorio.schema.json); o Portal guarda o último e a tela só mostra.
 * Nunca há percentual inventado: só ``progresso`` quando a máquina mediu (download).
 */

import type { ErroExplicado } from "@/lib/erros";

export const ETAPAS_DA_IMPLANTACAO = [
  "diagnostico",
  "download",
  "integridade",
  "ambiente",
  "pre_instalacao",
  "dependencias",
  "configuracao",
  "testes",
  "registro",
  "disponivel",
] as const;

export type EtapaDaImplantacao = (typeof ETAPAS_DA_IMPLANTACAO)[number];

/** Os nomes da linha do tempo (spec, seção 12). Antes delas vem "Aguardando agente". */
export const NOME_DA_ETAPA: Record<string, string> = {
  diagnostico: "Verificando compatibilidade",
  download: "Baixando pacote",
  integridade: "Validando integridade",
  ambiente: "Preparando ambiente",
  pre_instalacao: "Executando pré-instalação",
  dependencias: "Instalando dependências",
  configuracao: "Aplicando configurações",
  testes: "Executando testes",
  registro: "Inicializando e registrando",
  disponivel: "Disponível para execução",
};

/** O nome da etapa que já terminou, no histórico da máquina ("Pacote baixado"). */
const NOME_DA_ETAPA_FEITA: Record<string, string> = {
  diagnostico: "Compatibilidade verificada",
  download: "Pacote baixado",
  integridade: "Integridade validada",
  ambiente: "Ambiente preparado",
  pre_instalacao: "Python preparado",
  dependencias: "Dependências instaladas",
  configuracao: "Configurações aplicadas",
  testes: "Testes aprovados",
  registro: "Versão registrada",
};

/** O que a etapa faz, para quem acompanha: a frase de "por que está assim" enquanto ela anda. */
export const O_QUE_A_ETAPA_FAZ: Record<string, string> = {
  diagnostico: "Conferindo se a máquina tem o que a versão pede: programas, navegador e acessos.",
  download: "Baixando o pacote do Portal.",
  integridade: "Conferindo a assinatura e cada arquivo do pacote.",
  ambiente: "Extraindo o pacote na pasta da versão.",
  pre_instalacao: "Preparando o Python da versão; se a máquina ainda não tem, baixa do Portal.",
  dependencias: "Instalando as bibliotecas da automação. Pode levar alguns minutos.",
  configuracao: "Aplicando a configuração e conferindo os dados da automação.",
  testes: "Rodando os testes de prontidão na máquina.",
  registro: "Registrando a versão como disponível nesta máquina.",
};

export function nomeNoHistorico(etapa: string, situacao: string | null | undefined): string {
  if (situacao === "falhou") return etapa === "testes" ? "Testes reprovados" : `${nomeDaEtapa(etapa)}: falhou`;
  if (situacao === "pulada") return etapa === "testes" ? "Sem testes de prontidão" : `${nomeDaEtapa(etapa)}: não se aplica`;
  if (situacao === "aguardando") return `${nomeDaEtapa(etapa)}: esperando`;
  if (situacao === "concluida" || situacao === "reaproveitada") return NOME_DA_ETAPA_FEITA[etapa] ?? nomeDaEtapa(etapa);
  return nomeDaEtapa(etapa);
}

export const AGUARDANDO_AGENTE = "Aguardando agente";

export function nomeDaEtapa(etapa: string | null | undefined): string {
  if (!etapa) return "—";
  return NOME_DA_ETAPA[etapa] ?? etapa;
}

export type SituacaoDaEtapa = "pendente" | "em_andamento" | "concluida" | "reaproveitada" | "falhou" | "aguardando" | "pulada";

export type EtapaNoRelatorio = {
  etapa: EtapaDaImplantacao | string;
  situacao: SituacaoDaEtapa | string;
  inicio?: string | null;
  fim?: string | null;
  duracao_ms?: number | null;
  /** Só com medição real (download). */
  progresso?: number | null;
  bytes?: number | null;
  total_bytes?: number | null;
  bytes_por_segundo?: number | null;
  tentativas?: number | null;
  detalhe?: string | null;
  error_code?: string | null;
  /** Agent 0.5.0: o que fazer com o erro, do catálogo de erros (o Portal junta). */
  erro_explicado?: ErroExplicado | null;
};

export type ItemDeTeste = {
  chave: string;
  nome: string;
  origem: "padrao" | "automacao" | string;
  obrigatorio: boolean;
  situacao: "aprovado" | "reprovado" | "nao_verificavel" | string;
  duracao_ms?: number | null;
  descricao?: string | null;
  esperado?: string | null;
  obtido?: string | null;
  erro?: string | null;
  mensagens?: string[] | null;
  evidencias?: Array<{ rotulo: string; arquivo?: string | null }> | null;
};

export type TestesDaImplantacao = {
  /** false: a versão não tem testes de prontidão (``motivo`` diz por quê). Nunca conta como aprovado. */
  aplicavel: boolean;
  motivo?: string | null;
  pronto?: boolean | null;
  resumo?: string | null;
  duracao_ms?: number | null;
  sdk?: string | null;
  python?: string | null;
  itens?: ItemDeTeste[] | null;
};

export type SituacaoDaImplantacao = "em_andamento" | "disponivel" | "reprovada" | "aguardando_configuracao" | "nao_atende" | "falhou";

/** ``GET /distribuicoes/{id}/maquinas/{maquina_id}/implantacao``: o último relatório da máquina para a versão. */
export type Implantacao = {
  situacao: SituacaoDaImplantacao | string;
  revisao: number | null;
  iniciada_em: string | null;
  atualizada_em: string | null;
  recebido_em: string | null;
  etapas: EtapaNoRelatorio[];
  testes: TestesDaImplantacao | null;
  configuracao_faltando: string[] | null;
};

/** ``GET /maquinas/{id}/implantacoes``: as implantações da máquina (a última de cada automação). */
export type ImplantacaoNaMaquina = {
  chave: string;
  versao: string;
  situacao: SituacaoDaImplantacao | string;
  etapa_atual: string | null;
  atualizada_em: string | null;
};

export const caminhoDaImplantacao = (distribuicaoId: number | string, maquinaId: string) =>
  `/distribuicoes/${distribuicaoId}/maquinas/${encodeURIComponent(maquinaId)}/implantacao`;

export const caminhoDasImplantacoesDaMaquina = (maquinaId: string) => `/maquinas/${encodeURIComponent(maquinaId)}/implantacoes`;

/** A tela da configuração da automação (aba Configuração). */
export const telaDaConfiguracao = (automationId: number | string) => `/automations/${automationId}#configuracao`;
export const telaDosRequisitos = (automationId: number | string) => `/automations/${automationId}#requisitos`;

/**
 * As dez etapas na ordem, com o que a máquina mandou de cada uma. Etapa que o relatório não trouxe fica ``null``
 * (ainda não começou): a tela mostra o nome apagado, sem inventar situação.
 */
export function etapasNaOrdem(etapas: EtapaNoRelatorio[] | null | undefined): Array<{ etapa: EtapaDaImplantacao; dados: EtapaNoRelatorio | null }> {
  const porEtapa = new Map((etapas ?? []).map((e) => [e.etapa, e]));
  return ETAPAS_DA_IMPLANTACAO.map((etapa) => ({ etapa, dados: porEtapa.get(etapa) ?? null }));
}

/** Os testes na ordem de atenção: obrigatório reprovado, não verificável, depois os opcionais e os aprovados. */
export function testesParaMostrar(itens: ItemDeTeste[] | null | undefined): ItemDeTeste[] {
  const peso = (t: ItemDeTeste) => {
    const base = t.situacao === "reprovado" ? 0 : t.situacao === "nao_verificavel" ? 1 : t.situacao === "aprovado" ? 3 : 2;
    return base * 2 + (t.obrigatorio ? 0 : 1);
  };
  return [...(itens ?? [])].map((t, i) => ({ t, i })).sort((a, b) => peso(a.t) - peso(b.t) || a.i - b.i).map(({ t }) => t);
}

/** Duração de uma etapa ou teste: "< 1 s", "2,1 s", "1 min 08 s", "1 h 02 min". */
export function duracaoEmMs(ms: number | null | undefined): string | null {
  if (ms == null || Number.isNaN(ms) || ms < 0) return null;
  if (ms < 1000) return "< 1 s";
  const s = ms / 1000;
  if (s < 10) return `${s.toLocaleString("pt-BR", { maximumFractionDigits: 1 })} s`;
  const inteiros = Math.round(s);
  if (inteiros < 60) return `${inteiros} s`;
  const min = Math.floor(inteiros / 60);
  if (min < 60) return `${min} min ${String(inteiros % 60).padStart(2, "0")} s`;
  return `${Math.floor(min / 60)} h ${String(min % 60).padStart(2, "0")} min`;
}

/** Duração da etapa: a que a máquina mandou ou, sem ela, a diferença entre início e fim. */
export function duracaoDaEtapa(e: EtapaNoRelatorio): string | null {
  if (e.duracao_ms != null) return duracaoEmMs(e.duracao_ms);
  if (e.inicio && e.fim) return duracaoEmMs(new Date(e.fim).getTime() - new Date(e.inicio).getTime());
  return null;
}

/** "18,0 MB", "512 KB", "900 B". */
export function tamanho(bytes: number | null | undefined): string | null {
  if (bytes == null || Number.isNaN(bytes) || bytes < 0) return null;
  if (bytes < 1024) return `${bytes} B`;
  const unidades = ["KB", "MB", "GB", "TB"];
  let valor = bytes / 1024;
  let i = 0;
  while (valor >= 1024 && i < unidades.length - 1) {
    valor /= 1024;
    i += 1;
  }
  return `${valor.toLocaleString("pt-BR", { maximumFractionDigits: valor >= 100 ? 0 : 1 })} ${unidades[i]}`;
}

/** O que o download mediu: "12,4 MB de 18 MB · 271 KB/s · 2 tentativas". Só o que veio. */
export function medidasDoDownload(e: EtapaNoRelatorio): string[] {
  const partes: string[] = [];
  const feito = tamanho(e.bytes);
  const total = tamanho(e.total_bytes);
  if (feito && total) partes.push(`${feito} de ${total}`);
  else if (feito) partes.push(feito);
  else if (total) partes.push(`${total} no total`);
  const velocidade = tamanho(e.bytes_por_segundo);
  if (velocidade && e.bytes_por_segundo) partes.push(`${velocidade}/s`);
  if (e.tentativas != null && e.tentativas > 0) partes.push(e.tentativas === 1 ? "1 tentativa" : `${e.tentativas} tentativas`);
  return partes;
}

/** O ``progresso`` medido pela máquina, entre 0 e 100; null quando ela não mandou (a tela não inventa). */
export function progressoMedido(e: EtapaNoRelatorio | null | undefined): number | null {
  if (!e || e.progresso == null || Number.isNaN(e.progresso)) return null;
  return Math.max(0, Math.min(100, Math.round(e.progresso)));
}
