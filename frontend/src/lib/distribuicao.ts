import { apiRequest } from "@/lib/api";
import type { ErroExplicado } from "@/lib/erros";
import { O_QUE_A_ETAPA_FAZ } from "@/lib/implantacao";
import { CLASSES_DE_COMPATIBILIDADE, situacaoDoRequisitoMeta } from "@/lib/status";

/*
 * Distribuição (Fase 3, 09/12/2026): uma versão assinada para várias máquinas, cada uma com a sua implantação.
 * Rotas em backend/modules/fleet/ (prévia, criar, acompanhar, tentar de novo, cancelar a fila). Quem distribui
 * precisa publicar versões da automação (can_approve) e gerenciar máquinas. As regras de compatibilidade ficam no
 * backend (backend/modules/fleet/domain/compatibilidade.py e deteccao.py): a tela só mostra, filtra e resume.
 */

export type ClasseDeCompatibilidade =
  | "compativel"
  | "compativel_com_instalacao"
  | "requer_intervencao"
  | "incompativel"
  | "offline"
  | "nao_verificada";

export type SituacaoDoRequisito = "ok" | "instalar" | "intervencao" | "impeditivo" | "a_conferir" | "opcional_ausente";

export type MotivoDaPrevia = { requisito: string; situacao: SituacaoDoRequisito | string; detalhe: string };

export type VersaoDaPrevia = {
  id: number;
  automation_id: number;
  automacao: string;
  chave: string;
  versao: string;
  assinada: boolean;
  modo: string | null;
  python: string | null;
};

export type MaquinaNaPrevia = {
  id: string;
  nome: string;
  grupo: string | null;
  ambiente: string | null;
  tipo: string | null;
  online: boolean;
  classe: ClasseDeCompatibilidade | string;
  motivos: MotivoDaPrevia[];
  inventario_em: string | null;
  versao_instalada: string | null;
  pronta_nesta_versao: boolean;
  automacoes_instaladas: Array<{ chave: string; versao: string }>;
  componentes_achados: string[];
  em_distribuicao: { distribuicao_id: string | number; estado: string } | null;
};

export type PreviaDaDistribuicao = {
  versao: VersaoDaPrevia;
  limite_simultaneas: number;
  maquinas: MaquinaNaPrevia[];
  resumo: { total: number; por_classe: Record<string, number> };
};

export type EstadoNaDistribuicao =
  | "na_fila"
  | "enviada"
  | "baixando"
  | "verificando"
  | "preparando"
  | "testando"
  | "aguardando_configuracao"
  | "pronta"
  | "falhou"
  | "nao_atende"
  | "bloqueada"
  | "cancelada";

export type SituacaoDaDistribuicao = "em_andamento" | "concluida" | "com_problemas" | "cancelada";

/**
 * Uma linha do histórico: um estado (na fila, enviada, pronta...) ou, desde 21/12/2026, uma etapa da implantação, que muda
 * no lugar conforme a máquina conta. Linha gravada antes não tem ``etapa``.
 */
export type PassoDoHistorico = {
  estado: string;
  em: string;
  detalhe: string | null;
  etapa?: string | null;
  situacao?: string | null;
  duracao_ms?: number | null;
  /** Os testes que não aprovaram, um texto por teste. */
  itens?: string[] | null;
};

export type MaquinaNaDistribuicao = {
  id: string | number;
  maquina_id: string;
  nome: string;
  online: boolean;
  classe_na_previa: string | null;
  estado: EstadoNaDistribuicao | string;
  /** Fase 4: a etapa da implantação do último andamento (``diagnostico`` … ``disponivel``); null em Agent antigo. */
  etapa?: string | null;
  progresso: number | null;
  /** Em ``aguardando_configuracao``: um por campo sem valor, com ``requisito = "configuracao:<chave>"``. */
  motivos: Array<{ requisito: string; detalhe: string }>;
  erro_codigo: string | null;
  erro: string | null;
  /** Agent 0.5.0: o que aconteceu, o que fazer e quem resolve, do catálogo de erros (null sem código ou código desconhecido). */
  erro_explicado?: ErroExplicado | null;
  historico: PassoDoHistorico[];
  atualizado_em: string | null;
  iniciado_em: string | null;
  terminado_em: string | null;
};

export type VersaoDaDistribuicao = { id: number; automation_id: number; automacao: string; chave: string; versao: string };

export type Distribuicao = {
  id: string | number;
  versao: VersaoDaDistribuicao;
  criada_por: string | null;
  criada_em: string;
  situacao: SituacaoDaDistribuicao | string;
  contagem: Record<string, number>;
  limite_simultaneas: number;
  maquinas: MaquinaNaDistribuicao[];
};

export type DistribuicaoResumo = Omit<Distribuicao, "maquinas" | "limite_simultaneas">;

// ---- Caminhos e chamadas ----

export const caminhoDaPrevia = (versaoId: number | string) => `/distribuicoes/previa?versao_id=${versaoId}`;
export const caminhoDasDistribuicoes = (versaoId: number | string) => `/distribuicoes?versao_id=${versaoId}`;
export const caminhoDaDistribuicao = (id: number | string) => `/distribuicoes/${id}`;

/** A tela da distribuição (dentro da automação). */
export const telaDaDistribuicao = (automationId: number | string, id: number | string) => `/automations/${automationId}/distribuicoes/${id}`;
export const telaDeDistribuir = (automationId: number | string, versaoId: number | string) =>
  `/automations/${automationId}/versoes/${versaoId}/distribuir`;

export function criarDistribuicao(token: string | null, versaoId: number, maquinas: string[]) {
  return apiRequest<Distribuicao>("/distribuicoes", {
    method: "POST",
    token,
    body: JSON.stringify({ versao_id: versaoId, maquinas, confirmado: true }),
  });
}

export function tentarDeNovo(token: string | null, distribuicaoId: number | string, maquinaId: string) {
  return apiRequest<Distribuicao>(`/distribuicoes/${distribuicaoId}/maquinas/${maquinaId}/tentar-de-novo`, { method: "POST", token });
}

export function cancelarAFila(token: string | null, distribuicaoId: number | string) {
  return apiRequest<Distribuicao>(`/distribuicoes/${distribuicaoId}/cancelar`, { method: "POST", token });
}

// ---- A distribuição aberta (ADR-095): a aba temporária "Distribuição" e o indicador ----

export type TipoDaAberta = "configuracao" | "distribuindo" | "pendencias";

export type ResumoDaAberta = {
  tipo: TipoDaAberta;
  distribuicao_id: string | null;
  versao_id: number;
  versao: string | null;
  prontas: number;
  falhas: number;
  aguardando: number;
  total: number;
  desde: string | null;
};

export type RascunhoDaDistribuicao = {
  versao_id: number;
  maquinas: string[];
  filtros: Partial<FiltrosDaPrevia>;
  etapa: "escolha" | "confirmacao";
  atualizado_em: string | null;
  atualizado_por: string | null;
};

export type DistribuicaoAberta = { aberta: ResumoDaAberta | null; rascunho?: RascunhoDaDistribuicao | null; distribuicao?: Distribuicao };

/** A aba temporária dentro da automação. */
export const ABA_DA_DISTRIBUICAO = "distribuicao";
export const telaDaAbaDeDistribuicao = (automationId: number | string) => `/automations/${automationId}#${ABA_DA_DISTRIBUICAO}`;
export const caminhoDaAberta = (automationId: number | string) => `/automations/${automationId}/distribuicao-aberta`;
export const CAMINHO_DAS_ABERTAS = "/distribuicoes/abertas";

export function guardarRascunho(token: string | null, automationId: number | string,
  corpo: { versao_id: number; maquinas: string[]; filtros?: Partial<FiltrosDaPrevia>; etapa?: "escolha" | "confirmacao" }) {
  return apiRequest<RascunhoDaDistribuicao>(`${caminhoDaAberta(automationId)}/rascunho`, { method: "PUT", token, body: JSON.stringify(corpo) });
}

export function descartarRascunho(token: string | null, automationId: number | string) {
  return apiRequest<{ descartado: boolean }>(`${caminhoDaAberta(automationId)}/rascunho`, { method: "DELETE", token });
}

export function encerrarDistribuicao(token: string | null, distribuicaoId: number | string) {
  return apiRequest<Distribuicao>(`/distribuicoes/${distribuicaoId}/encerrar`, { method: "POST", token });
}

export function tentarDeNovoAsQueFalharam(token: string | null, distribuicaoId: number | string) {
  return apiRequest<Distribuicao & { recusadas: Record<string, string> }>(`/distribuicoes/${distribuicaoId}/tentar-de-novo`, { method: "POST", token });
}

/** "Distribuição em configuração", "Distribuindo — 3/5 máquinas" ou "Distribuição com pendências". */
export function rotuloDaAberta(r: ResumoDaAberta): string {
  if (r.tipo === "configuracao") return "Distribuição em configuração";
  if (r.tipo === "distribuindo") return r.total > 0 ? `Distribuindo — ${r.prontas}/${r.total} ${r.total === 1 ? "máquina" : "máquinas"}` : "Distribuindo";
  return "Distribuição com pendências";
}

export const TOM_DA_ABERTA: Record<TipoDaAberta, "info" | "warning" | "outline"> = {
  configuracao: "outline", distribuindo: "info", pendencias: "warning",
};

// ---- Prévia: seleção, filtros e o resumo da confirmação ----

/** Incompatível não se escolhe: o Portal bloquearia. */
export function podeEscolher(m: MaquinaNaPrevia): boolean {
  return m.classe !== "incompativel";
}

/** Os motivos que importam (tudo menos "atende"), do pior para o mais leve. */
export function motivosQueImportam(m: { motivos: MotivoDaPrevia[] }): MotivoDaPrevia[] {
  return (m.motivos ?? [])
    .filter((x) => x.situacao !== "ok")
    .sort((a, b) => (situacaoDoRequisitoMeta(a.situacao).order ?? 9) - (situacaoDoRequisitoMeta(b.situacao).order ?? 9));
}

/** "Rodar esta versão pede…" de uma linha: o pior motivo, ou nada quando tudo atende. */
export function motivoPrincipal(m: MaquinaNaPrevia): MotivoDaPrevia | null {
  return motivosQueImportam(m)[0] ?? null;
}

export const SEM_A_AUTOMACAO = "__sem__";

export type FiltrosDaPrevia = {
  busca: string;
  grupo: string;
  ambiente: string;
  conexao: "" | "online" | "offline";
  classe: string;
  aplicativo: string;
  automacao: string;
  versao: string;
};

export const FILTROS_VAZIOS: FiltrosDaPrevia = {
  busca: "", grupo: "", ambiente: "", conexao: "", classe: "", aplicativo: "", automacao: "", versao: "",
};

/** Quantos filtros (fora a busca) estão ligados: o número do botão "Filtros (n)". */
export function filtrosAtivos(f: FiltrosDaPrevia): number {
  return [f.grupo, f.ambiente, f.conexao, f.classe, f.aplicativo, f.automacao, f.versao].filter(Boolean).length;
}

const semAcento = (t: string) => t.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

export function filtrarPrevia(maquinas: MaquinaNaPrevia[], f: FiltrosDaPrevia): MaquinaNaPrevia[] {
  const busca = semAcento(f.busca.trim());
  return maquinas.filter((m) => {
    if (busca && !semAcento(m.nome).includes(busca)) return false;
    if (f.grupo && (m.grupo ?? "") !== f.grupo) return false;
    if (f.ambiente && (m.ambiente ?? "producao") !== f.ambiente) return false;
    if (f.conexao === "online" && !m.online) return false;
    if (f.conexao === "offline" && m.online) return false;
    if (f.classe && m.classe !== f.classe) return false;
    if (f.aplicativo && !(m.componentes_achados ?? []).includes(f.aplicativo)) return false;
    if (f.automacao && !(m.automacoes_instaladas ?? []).some((a) => a.chave === f.automacao)) return false;
    if (f.versao === SEM_A_AUTOMACAO && m.versao_instalada) return false;
    if (f.versao && f.versao !== SEM_A_AUTOMACAO && m.versao_instalada !== f.versao) return false;
    return true;
  });
}

const distintos = (valores: Array<string | null | undefined>) =>
  [...new Set(valores.filter((v): v is string => Boolean(v)))].sort((a, b) => a.localeCompare(b, "pt-BR"));

/** As escolhas de cada filtro, tiradas das próprias máquinas da prévia. */
export function opcoesDosFiltros(maquinas: MaquinaNaPrevia[]) {
  return {
    grupos: distintos(maquinas.map((m) => m.grupo)),
    aplicativos: distintos(maquinas.flatMap((m) => m.componentes_achados ?? [])),
    automacoes: distintos(maquinas.flatMap((m) => (m.automacoes_instaladas ?? []).map((a) => a.chave))),
    versoes: distintos(maquinas.map((m) => m.versao_instalada)),
  };
}

export type ItemDoResumo = { texto: string; maquinas: string[] };

export type ResumoDaEscolha = {
  total: number;
  porClasse: Array<{ classe: string; quantas: number }>;
  instalar: ItemDoResumo[];
  intervencao: ItemDoResumo[];
  offline: string[];
  naoVerificadas: string[];
  jaProntas: string[];
  emOutraDistribuicao: string[];
  incompativeisFora: Array<{ nome: string; motivo: string | null }>;
};

function juntar(lista: Array<{ texto: string; maquina: string }>): ItemDoResumo[] {
  const mapa = new Map<string, string[]>();
  for (const { texto, maquina } of lista) mapa.set(texto, [...(mapa.get(texto) ?? []), maquina]);
  return [...mapa.entries()].map(([texto, maquinas]) => ({ texto, maquinas }));
}

const textoDoMotivo = (x: MotivoDaPrevia) => (x.detalhe ? `${x.requisito}: ${x.detalhe}` : x.requisito);

/** O que a janela de confirmação mostra: por classe, o que o Portal instala, o que precisa de alguém e quem espera. */
export function resumirEscolha(previa: PreviaDaDistribuicao, escolhidas: Set<string>): ResumoDaEscolha {
  const lista = previa.maquinas.filter((m) => escolhidas.has(m.id));
  const contagem = new Map<string, number>();
  for (const m of lista) contagem.set(m.classe, (contagem.get(m.classe) ?? 0) + 1);
  const ordem = (c: string) => {
    const i = CLASSES_DE_COMPATIBILIDADE.indexOf(c);
    return i < 0 ? 99 : i;
  };
  return {
    total: lista.length,
    porClasse: [...contagem.entries()].map(([classe, quantas]) => ({ classe, quantas })).sort((a, b) => ordem(a.classe) - ordem(b.classe)),
    instalar: juntar(lista.flatMap((m) => m.motivos.filter((x) => x.situacao === "instalar").map((x) => ({ texto: textoDoMotivo(x), maquina: m.nome })))),
    intervencao: juntar(lista.flatMap((m) => m.motivos.filter((x) => x.situacao === "intervencao").map((x) => ({ texto: textoDoMotivo(x), maquina: m.nome })))),
    offline: lista.filter((m) => !m.online || m.classe === "offline").map((m) => m.nome),
    naoVerificadas: lista.filter((m) => m.classe === "nao_verificada").map((m) => m.nome),
    jaProntas: lista.filter((m) => m.pronta_nesta_versao).map((m) => m.nome),
    emOutraDistribuicao: lista.filter((m) => m.em_distribuicao && !m.pronta_nesta_versao).map((m) => m.nome),
    incompativeisFora: previa.maquinas.filter((m) => !podeEscolher(m)).map((m) => {
      const pior = motivoPrincipal(m);
      return { nome: m.nome, motivo: pior ? textoDoMotivo(pior) : null };
    }),
  };
}

export const MODOS: Record<string, string> = {
  tela: "Usa a tela",
  navegador: "Usa o navegador",
  segundo_plano: "Segundo plano",
};

export function rotuloDoModo(modo: string | null | undefined): string {
  return (modo && MODOS[modo]) || "—";
}

// ---- Acompanhar a distribuição ----

/** Estados em que a máquina ainda anda e ocupa vaga (Fase 4: ``testando`` também). */
export const ESTADOS_ANDANDO = new Set(["enviada", "baixando", "verificando", "preparando", "testando"]);
/** Estados que esperam alguém: a configuração que falta (Fase 4) ou o que a máquina não tem. */
export const ESTADOS_AGUARDANDO_INTERVENCAO = new Set(["aguardando_configuracao", "nao_atende"]);
/** Estados em que a implantação falhou: o erro da máquina ou a versão incompatível. */
export const ESTADOS_COM_FALHA = new Set(["falhou", "bloqueada"]);
export const ESTADOS_COM_PROBLEMA = new Set(["falhou", "nao_atende", "bloqueada"]);
/** "Tentar de novo" só vale aqui (bloqueada: o Portal recalcula; ainda incompatível, 409 com o motivo). */
export const ESTADOS_PARA_TENTAR_DE_NOVO = ESTADOS_COM_PROBLEMA;

/** Ordem na lista: o que precisa de atenção primeiro, depois o que anda, a fila, as prontas e as canceladas. */
const ORDEM_DE_ATENCAO: Record<string, number> = {
  falhou: 0, aguardando_configuracao: 1, nao_atende: 2, bloqueada: 3, baixando: 4, verificando: 5, preparando: 6, testando: 7,
  enviada: 8, na_fila: 9, pronta: 10, cancelada: 11,
};

export function ordenarParaAcompanhar<T extends { estado: string; nome: string }>(maquinas: T[]): T[] {
  return [...maquinas].sort((a, b) => (ORDEM_DE_ATENCAO[a.estado] ?? 6) - (ORDEM_DE_ATENCAO[b.estado] ?? 6)
    || a.nome.localeCompare(b.nome, "pt-BR"));
}

/** Contagem por estado: a do Portal (``contagem``) ou, sem ela, a contada nas máquinas. */
export function contarEstados(d: Pick<Distribuicao, "contagem"> & { maquinas?: Array<{ estado: string }> }): Record<string, number> {
  if (d.contagem && Object.keys(d.contagem).length > 0) return d.contagem;
  const c: Record<string, number> = {};
  for (const m of d.maquinas ?? []) c[m.estado] = (c[m.estado] ?? 0) + 1;
  return c;
}

export type Andamento = {
  total: number;
  prontas: number;
  andando: number;
  naFila: number;
  /** Aguardando intervenção: ``aguardando_configuracao`` e ``nao_atende``. */
  intervencao: number;
  /** Falharam: ``falhou`` e ``bloqueada``. */
  falhas: number;
  /** Intervenção + falhas (o "Terminou com N problema(s)"). */
  problemas: number;
  canceladas: number;
};

const somar = (contagem: Record<string, number>, estados: Set<string>) => [...estados].reduce((s, k) => s + (contagem[k] ?? 0), 0);

export function andamentoDa(contagem: Record<string, number>): Andamento {
  const n = (k: string) => contagem[k] ?? 0;
  const intervencao = somar(contagem, ESTADOS_AGUARDANDO_INTERVENCAO);
  const falhas = somar(contagem, ESTADOS_COM_FALHA);
  const total = Object.values(contagem).reduce((s, v) => s + v, 0);
  return {
    total, prontas: n("pronta"), andando: somar(contagem, ESTADOS_ANDANDO), naFila: n("na_fila"), intervencao, falhas,
    problemas: intervencao + falhas, canceladas: n("cancelada"),
  };
}

/** Os grupos da visão consolidada, na ordem da tela, com os estados de cada um (para o detalhe "2 baixando · 1 testando"). */
export const GRUPOS_DO_ANDAMENTO = [
  { chave: "prontas", rotulo: "Concluídas", estados: ["pronta"], cor: "bg-success" },
  { chave: "andando", rotulo: "Em andamento", estados: [...ESTADOS_ANDANDO], cor: "bg-info" },
  { chave: "intervencao", rotulo: "Aguardando intervenção", estados: [...ESTADOS_AGUARDANDO_INTERVENCAO], cor: "bg-warning" },
  { chave: "falhas", rotulo: "Falharam", estados: [...ESTADOS_COM_FALHA], cor: "bg-destructive" },
  { chave: "naFila", rotulo: "Na fila", estados: ["na_fila"], cor: "bg-muted-foreground/40" },
] as const;

/** As chaves dos campos que faltam (``requisito = "configuracao:<chave>"``), na ordem em que vieram. */
export function camposQueFaltam(motivos: Array<{ requisito: string }> | null | undefined): string[] {
  return (motivos ?? []).map((m) => m.requisito).filter((r) => r.startsWith("configuracao:")).map((r) => r.slice("configuracao:".length));
}

/** Agent 0.5.0: os segredos sem valor no Portal (``requisito = "ambiente:<segredo>"``): preencher em Requisitos. */
export function segredosQueFaltam(motivos: Array<{ requisito: string }> | null | undefined): string[] {
  return (motivos ?? []).map((m) => m.requisito).filter((r) => r.startsWith("ambiente:")).map((r) => r.slice("ambiente:".length));
}

/** "esperando a máquina" -> "Esperando a máquina" (a máquina manda o detalhe em minúscula). */
export const comMaiuscula = (texto: string) => texto.charAt(0).toUpperCase() + texto.slice(1);

/** O que dizer de um estado do histórico que não trouxe detalhe. */
export const DETALHE_DO_ESTADO: Record<string, string> = {
  na_fila: "Esperando a vez de receber a versão.",
  enviada: "O Portal pediu a versão à máquina; esperando o Portal Biason dela começar.",
  pronta: "A versão já pode ser executada nesta máquina.",
};

/** A frase de "por que está assim" de cada máquina, para quem acompanha. */
export function porQue(m: MaquinaNaDistribuicao, limite: number): string | null {
  if (m.etapa && ["baixando", "verificando", "preparando", "testando"].includes(m.estado)) {
    // A etapa parada esperando algo (alguém entrar no Windows, a máquina ficar livre) diz o quê.
    const ultima = (m.historico ?? []).at(-1);
    if (ultima?.etapa === m.etapa && ultima.situacao === "aguardando" && ultima.detalhe) return comMaiuscula(ultima.detalhe);
    if (O_QUE_A_ETAPA_FAZ[m.etapa]) return O_QUE_A_ETAPA_FAZ[m.etapa];
  }
  switch (m.estado) {
    case "na_fila":
      return m.online ? `Esperando vaga: até ${limite} máquinas baixam ou preparam ao mesmo tempo.` : "Esperando a máquina voltar: ela está offline.";
    case "enviada":
      return m.online ? "Esperando o Portal Biason da máquina pegar a versão." : "Enviada; a máquina está offline e pega quando voltar.";
    case "baixando":
      return "Baixando o pacote do Portal.";
    case "verificando":
      return "Conferindo a assinatura e o pacote.";
    case "preparando":
      return "Preparando o ambiente (Python e dependências).";
    case "testando":
      return "Rodando os testes de prontidão na máquina.";
    case "aguardando_configuracao":
      // "dados:..." é a máquina esperando os dados da automação: o Portal restaura e valida sozinho (16/12/2026).
      if ((m.motivos ?? []).length && (m.motivos ?? []).every((x) => x.requisito.startsWith("dados:"))) {
        const motivo = m.motivos[0];
        return ["dados:bloqueado", "dados:principal_indisponivel"].includes(motivo.requisito) && motivo.detalhe
          ? `Esperando os dados: ${motivo.detalhe}.` : "Esperando os dados: o Portal restaura e valida nesta máquina.";
      }
      return camposQueFaltam(m.motivos).length ? null : "Falta um valor obrigatório na configuração da automação.";
    case "pronta":
      return null;
    case "falhou":
      if (m.erro_explicado) return `${m.erro_explicado.titulo}${m.erro ? ` ${m.erro}` : ""} (${m.erro_explicado.codigo})`;
      return m.erro ? (m.erro_codigo ? `${m.erro} (${m.erro_codigo})` : m.erro) : m.erro_codigo ?? "Falhou sem dizer o motivo.";
    case "nao_atende":
      return m.motivos.length ? null : "A máquina não atende ao que a versão pede.";
    case "bloqueada":
      return m.motivos.length ? null : "Incompatível com esta versão: não foi enviada.";
    case "cancelada":
      return "Saiu da fila quando a distribuição foi cancelada.";
    default:
      return null;
  }
}
