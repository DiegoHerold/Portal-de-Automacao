import { apiRequest } from "@/lib/api";

/*
 * Versões do Portal Biason (o Agent) e anéis de atualização (Fase 4 do Agent novo, 30/11/2026). As versões vêm do
 * projeto (agent/versoes/<versao>/, assinadas no PC de quem monta); o Portal confere e distribui pelos anéis:
 * "piloto" recebe a versão nova na hora; "estavel" (na tela: "Todas") recebe depois de 24 h no piloto com pelo
 * menos uma máquina nela, ou pelo botão Promover. backend/modules/fleet/api/versoes_do_agent.py:
 * - GET  /agents/versoes                     versões, anéis, piso e cada máquina (maquinas.gerenciar ou agent.read)
 * - POST /agents/versoes/{versao}/pausar     {motivo?}; /retomar; /promover (maquinas.gerenciar); devolvem o mesmo do GET
 * - PUT  /maquinas/{id}/anel                 {anel: "piloto" | "estavel"} (maquinas.gerenciar)
 */

export const CAMINHO_DAS_VERSOES = "/agents/versoes";

export type Anel = "piloto" | "estavel";
export type SituacaoDaVersao = "piloto" | "estavel" | "pausada" | "recusada";

export type VersaoDoAgent = {
  versao: string;
  situacao: SituacaoDaVersao;
  recusa: string | null;
  detalhe: string | null;
  publicado_em: string | null;
  commit: string | null;
  tamanho: number | null;
  versao_minima: string | null;
  /** Quantas máquinas rodam esta versão agora. */
  maquinas: number;
  piloto_desde: string | null;
  promovida_em: string | null;
  promovida_por: string | null;
  /** Só enquanto está no piloto: quando vai sozinha para todas (se uma máquina já estiver nela). */
  promocao_automatica_em: string | null;
  pausada_em: string | null;
  motivo_da_pausa: string | null;
};

/** O item ``kind: agent`` do último andamento que a máquina contou. */
export type AndamentoDaTroca = {
  kind: string;
  key: string;
  version: string | null;
  state: string;
  since?: string | null;
  error_code?: string | null;
};

export type VersaoNaMaquina = {
  maquina_id: string;
  nome: string;
  anel: Anel;
  tem_agent: boolean;
  atual: string | null;
  desejada: string | null;
  revisao: number | null;
  revisao_aplicada: number | null;
  andamento: AndamentoDaTroca | null;
  andamento_em: string | null;
};

export type VersoesDoAgent = {
  versoes: VersaoDoAgent[];
  aneis: { piloto: string | null; estavel: string | null };
  piso: string;
  maquinas: VersaoNaMaquina[];
  promover_depois_horas: number;
};

/** Os anéis como aparecem na tela (o "estavel" é "Todas"). */
export const ANEIS: Array<{ anel: Anel; nome: string; curto: string; explica: string }> = [
  { anel: "piloto", nome: "Piloto (recebe primeiro)", curto: "Piloto", explica: "Recebe a versão nova do Portal Biason assim que ela sai." },
  { anel: "estavel", nome: "Todas (estável)", curto: "Todas", explica: "Recebe a versão depois que ela passou pelo piloto." },
];

export const ANEL_PADRAO: Anel = "estavel";

export function rotuloDoAnel(anel: string | null | undefined): string {
  return ANEIS.find((a) => a.anel === anel)?.curto ?? "—";
}

// ---- Textos ----

/** Por que a versão foi recusada (o Portal confere a pasta inteira; recusada não vai a nenhuma máquina). */
const TEXTO_DA_RECUSA: Record<string, string> = {
  PASTA_INCOMPLETA: "faltam arquivos na pasta da versão",
  SEM_DECLARACAO: "o Portal ainda não recebeu a declaração de chaves",
  RAIZ_INVALIDA: "a raiz de confiança ainda não foi criada",
  CHAVE_DESCONHECIDA: "assinada por uma chave que a raiz não declarou",
  PAPEL_ERRADO: "assinada por uma chave que não é a do Agent",
  ASSINATURA_INVALIDA: "a assinatura não confere",
  TAMANHO_DIFERENTE: "o pacote não é o que foi assinado",
  HASH_DIFERENTE: "o pacote não é o que foi assinado",
  ABAIXO_DO_PISO: "abaixo da versão mínima",
  MANIFESTO_INVALIDO: "manifesto fora do formato",
  DECLARACAO_VENCIDA: "a declaração de chaves venceu",
  OUTRA_VERSAO: "o manifesto é de outra versão",
};

/** Erros que a máquina conta ao trocar de versão (além dos códigos de recusa acima). */
const TEXTO_DO_ERRO: Record<string, string> = {
  NUCLEO_CAIU: "a versão nova caiu ao subir",
  NUCLEO_NAO_CONECTOU: "não conectou ao Portal em 5 min",
  NUCLEO_TRAVOU: "travou",
  NUCLEO_ALTERADO: "os arquivos não conferiram",
  VERSAO_INDISPONIVEL: "o Portal não tem a versão",
  PREPARO_FALHOU: "não deu para preparar a pasta",
  ...TEXTO_DA_RECUSA,
};

/** O texto do código de recusa; código desconhecido aparece como veio. */
export function textoDaRecusa(codigo: string | null | undefined): string {
  if (!codigo) return "";
  return TEXTO_DA_RECUSA[codigo] ?? codigo;
}

export function textoDoErro(codigo: string | null | undefined): string {
  if (!codigo) return "";
  return TEXTO_DO_ERRO[codigo] ?? codigo;
}

/** "Baixando"; "Voltou para a anterior: a versão nova caiu ao subir". Null sem andamento. */
export function descreverAndamento(andamento: AndamentoDaTroca | null | undefined, rotulo: string): string | null {
  if (!andamento) return null;
  const erro = textoDoErro(andamento.error_code);
  return erro ? `${rotulo}: ${erro}` : rotulo;
}

/** "0.2.0 → 0.3.0" quando a máquina ainda vai trocar; senão a versão que ela tem. */
export function versoesDaMaquina(v: Pick<VersaoNaMaquina, "atual" | "desejada">): string | null {
  if (v.atual && v.desejada && v.desejada !== v.atual) return `${v.atual} → ${v.desejada}`;
  if (v.atual) return v.atual;
  return v.desejada ? `→ ${v.desejada}` : null;
}

export function commitCurto(commit: string | null | undefined): string | null {
  return commit ? commit.slice(0, 7) : null;
}

export function quantasMaquinas(n: number): string {
  if (!n) return "nenhuma máquina";
  return n === 1 ? "1 máquina" : `${n} máquinas`;
}

/** Lê a resposta com cuidado: campo que faltar vira vazio (a tela não quebra com resposta antiga). */
export function lerVersoes(dados: unknown): VersoesDoAgent {
  const d = (dados && typeof dados === "object" && !Array.isArray(dados) ? dados : {}) as Partial<VersoesDoAgent>;
  return {
    versoes: Array.isArray(d.versoes) ? d.versoes : [],
    aneis: { piloto: d.aneis?.piloto ?? null, estavel: d.aneis?.estavel ?? null },
    piso: d.piso ?? "",
    maquinas: Array.isArray(d.maquinas) ? d.maquinas : [],
    promover_depois_horas: d.promover_depois_horas ?? 24,
  };
}

// ---- Chamadas ----

export function pausarVersao(token: string | null, versao: string, motivo = "") {
  const texto = motivo.trim().slice(0, 300);
  return apiRequest<VersoesDoAgent>(`${CAMINHO_DAS_VERSOES}/${encodeURIComponent(versao)}/pausar`, {
    method: "POST",
    token,
    body: JSON.stringify(texto ? { motivo: texto } : {}),
  });
}

export function retomarVersao(token: string | null, versao: string) {
  return apiRequest<VersoesDoAgent>(`${CAMINHO_DAS_VERSOES}/${encodeURIComponent(versao)}/retomar`, { method: "POST", token });
}

export function promoverVersao(token: string | null, versao: string) {
  return apiRequest<VersoesDoAgent>(`${CAMINHO_DAS_VERSOES}/${encodeURIComponent(versao)}/promover`, { method: "POST", token });
}

export function mudarAnelDaMaquina(token: string | null, maquinaId: string, anel: Anel) {
  return apiRequest<{ id: string; anel: Anel }>(`/maquinas/${maquinaId}/anel`, { method: "PUT", token, body: JSON.stringify({ anel }) });
}
