import { apiRequest, apiUpload } from "@/lib/api";

/*
 * Publicação assinada (27/11/2026, Fase 2 do Agent novo). "Assinar e publicar" mostra antes o que vai
 * ser assinado (o pedido fica fixo por 10 minutos), leva ao login Microsoft da conta de publicação
 * (sempre pede a senha de novo) e o Portal assina no Azure Key Vault. A volta chega à aba Técnico com
 * o resultado no fragmento: #tecnico&assinatura=assinada|recusada&motivo=...&versao=...
 *
 * Sem Key Vault (30/11/2026, Fase 5): assina-se no PC de quem publica, com a chave de conteúdo cifrada
 * com senha. A tela baixa o pedido (24 h), mostra o comando da ferramenta e envia o manifesto assinado.
 */

export type EstadoDaAssinatura = "aguardando" | "assinada" | "sem_assinatura" | "nao_se_aplica";

export type AssinaturaDaVersao = {
  estado: EstadoDaAssinatura;
  pode_assinar: boolean;
  assinada_em: string | null;
  key_id: string | null;
  hash_do_manifesto: string | null;
};

export type PublicacaoDaAutomacao = {
  configurada: boolean;
  /** Dá para assinar no PC: raiz criada e declaração válida com chave de conteúdo (sem Key Vault). */
  assinar_no_pc?: boolean;
  /** Agent 0.5.0 (ADR-066): o Portal tem a chave de conteúdo cifrada e declarada; a senha vem da tela a cada publicação. */
  assinar_no_portal?: boolean;
  impedimento_no_portal?: "sem_configuracao" | "sem_raiz" | "declaracao_invalida" | "chave_indisponivel" | "chave_fora_da_declaracao" | null;
  raiz_criada: boolean;
  declaracao_valida: boolean;
  declaracao_codigo: string | null;
  pode_publicar: boolean;
  versoes: Record<string, AssinaturaDaVersao>;
};

export type PreviaDaAssinatura = {
  python_revisado?: string | null;
  pedido: string;
  expira_em: string;
  versao_id: number;
  automacao: string;
  tipo: string;
  chave: string;
  versao: string;
  versao_minima: string;
  publicado_em: string;
  commit: string | null;
  pacote: { sha256: string; tamanho: number };
  arquivos: number;
  /** Como o Agent roda o pacote (vai assinada no manifesto). */
  entrada?: EntradaDaAutomacao;
  hash_do_manifesto: string;
  chave_do_cofre: string;
  chaves_declaradas: string[];
  declaracao: number;
  manifesto: Record<string, unknown>;
  /** Só no pedido para assinar no PC: o pedido-de-assinatura.json que a ferramenta lê. */
  documento?: Record<string, unknown>;
};

export type EntradaDaAutomacao = {
  modo: "tela" | "navegador" | "segundo_plano";
  tipo: "powershell-script" | "executable" | "python-module" | "python-function";
  caminho?: string;
  modulo?: string;
  funcao?: string;
  argumentos?: string[];
};

export type AssinaturaRecebida = { situacao: "assinada"; automation_id: number; versao_id: number; key_id: string; hash_do_manifesto: string };

/** O comando da ferramenta deste PC (tools/publicacao/README.md). */
export const COMANDO_DE_ASSINAR =
  "python tools\\publicacao\\publicacao.py assinar-automacao --pedido pedido-de-assinatura.json --saida manifesto-assinado.json";

const MODOS: Record<EntradaDaAutomacao["modo"], string> = { tela: "tela", navegador: "navegador", segundo_plano: "segundo plano" };

/** "python-function automacao.etapas:rodar (tela)": o que o Agent vai chamar, em uma linha. */
export function descreverEntrada(entrada: EntradaDaAutomacao): string {
  const alvo = entrada.caminho ?? `${entrada.modulo ?? ""}${entrada.funcao ? `:${entrada.funcao}` : ""}`;
  const argumentos = entrada.argumentos?.length ? ` ${entrada.argumentos.join(" ")}` : "";
  return `${entrada.tipo} ${alvo}${argumentos} (${MODOS[entrada.modo] ?? entrada.modo})`;
}

/** Segredo de um registro do Entra: a data vem do .env (*_SEGREDO_VENCE_EM); dias negativos = já venceu. */
export type SegredoDoEntra = { ligado: boolean; vence_em: string | null; dias_restantes: number | null; data_invalida: boolean };

export type SituacaoDaPublicacao = {
  segredos: { login: SegredoDoEntra; publicacao: SegredoDoEntra };
  configurada: boolean;
  faltando: string[];
  cofre: string | null;
  chaves_do_cofre: { agent: string | null; conteudo: string | null };
  raiz: { criada: boolean; key_id: string | null };
  declaracao: null | {
    sequencia: number;
    emitida_em: string;
    valida_ate: string;
    dias_restantes: number;
    valida: boolean;
    codigo: string | null;
    detalhe: string | null;
    chaves: { key_id: string; papel: string }[];
    enviada_em: string;
  };
  declaracoes: { sequencia: number; emitida_em: string; valida_ate: string; enviada_em: string; enviada_por: string | null;
    chaves: { key_id: string; papel: string }[] }[];
  pedidos_de_declaracao: { id: string; sequencia: number; criado_em: string; criado_por: string | null;
    chaves: { key_id: string; papel: string }[] }[];
  assinaturas: { quando: string | null; automation_id: number; automacao: string; versao_id: number; versao: string;
    resultado: "assinada" | "recusada"; motivo: string | null; codigo: string | null; key_id: string | null;
    hash_do_manifesto: string; quem: string | null }[];
};

export const ESTADOS: Record<EstadoDaAssinatura, { texto: string; tom: "success" | "warning" | "neutral" | "outline" }> = {
  aguardando: { texto: "Aguardando assinatura", tom: "warning" },
  assinada: { texto: "Publicada (assinada)", tom: "success" },
  sem_assinatura: { texto: "Sem assinatura", tom: "neutral" },
  nao_se_aplica: { texto: "", tom: "outline" },
};

/** Os motivos fixos da recusa (backend: modules/catalog/domain/publicacao.py e o login de novo). */
export const MOTIVOS: Record<string, string> = {
  conta_errada: "Esta conta Microsoft não é a conta de publicação. Entre com a conta configurada para publicar.",
  tenant_errado: "Esta conta Microsoft é de outra organização.",
  estado_invalido: "O login com a Microsoft venceu ou foi aberto em outra janela. Tente de novo.",
  provedor_indisponivel: "A Microsoft não confirmou o login (cancelado ou fora do ar). Tente de novo.",
  conta_inativa: "Sua conta no Portal está inativa.",
  sem_permissao: "Você não pode publicar versões desta automação.",
  pedido_invalido: "O pedido de assinatura venceu ou já foi usado. Prepare de novo.",
  versao_mudou: "A versão ou o pacote mudou depois do pedido. Prepare de novo.",
  raiz_nao_criada: "A raiz de confiança ainda não foi criada.",
  declaracao_invalida: "A declaração de chaves não vale (falta, venceu ou é de outra raiz).",
  chave_nao_declarada: "A chave do Key Vault não está na declaração de chaves vigente.",
  cofre_indisponivel: "O Key Vault recusou ou não respondeu. Confira a permissão da conta na chave.",
  assinatura_invalida: "O Key Vault devolveu uma assinatura que não confere com a chave declarada. Nada foi gravado.",
  nao_publicavel: "A versão não pode ser publicada agora (pacote ou runtime).",
  destino_indisponivel: "Uma das máquinas selecionadas ficou indisponível. Selecione os destinos novamente.",
  envelope_invalido: "O manifesto assinado enviado não confere. Nada foi gravado.",
};

/** Lê e tira do endereço o resultado que a volta da Microsoft deixou no fragmento (#aba&chave=valor). */
export function resultadoNoEndereco(aba: string): Record<string, string> | null {
  if (typeof window === "undefined") return null;
  const [primeira, ...partes] = window.location.hash.replace("#", "").split("&");
  if (primeira !== aba || partes.length === 0) return null;
  const lido: Record<string, string> = {};
  for (const parte of partes) {
    const [k, v = ""] = parte.split("=");
    if (k) lido[k] = decodeURIComponent(v);
  }
  window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}#${aba}`);
  return lido;
}

export function prepararAssinatura(token: string, versaoId: number, revisarEnvio = false) {
  return apiRequest<PreviaDaAssinatura>(
    `/publicacao/versoes/${versaoId}/pedido${revisarEnvio ? "?revisar_envio=true" : ""}`, { method: "POST", token });
}

/** ``credentials: include``: o cookie do fluxo vale também com a API em outra porta. */
export function assinar(token: string, versaoId: number, pedido: string, maquinas: string[] = [], revisado = false) {
  return apiRequest<{ url: string }>(`/publicacao/versoes/${versaoId}/assinar`, {
    method: "POST", token, credentials: "include", body: JSON.stringify({ pedido, maquinas, revisado }),
  });
}

export function prepararAssinaturaNoPc(token: string, versaoId: number) {
  return apiRequest<PreviaDaAssinatura>(`/publicacao/versoes/${versaoId}/pedido-no-pc`, { method: "POST", token });
}

/** O manifesto-assinado.json feito no PC: o Portal confere a cadeia inteira e publica. */
export type ResultadoDaAssinaturaNoPortal = {
  key_id: string;
  assinadas: number;
  recusadas: number;
  versoes: Array<{ versao_id: number; situacao: "assinada" | "recusada"; erro?: string; codigo?: string | null }>;
};

/** Agent 0.5.0 (ADR-066): uma senha assina o conjunto no Portal. ``pedidos``: o pedido que a tela mostrou de cada versão. */
export function assinarNoPortal(token: string, versoes: number[], senha: string, pedidos?: Record<number, string>) {
  return apiRequest<ResultadoDaAssinaturaNoPortal>("/publicacao/assinar-no-portal", {
    method: "POST", token, body: JSON.stringify({ versoes, senha, ...(pedidos ? { pedidos } : {}) }),
  });
}

export function enviarAssinatura(token: string, versaoId: number, arquivo: File) {
  const dados = new FormData();
  dados.append("arquivo", arquivo);
  return apiUpload<AssinaturaRecebida>(`/publicacao/versoes/${versaoId}/assinatura`, dados, token);
}

/** Baixa um JSON que já está na tela (o pedido de assinatura) como arquivo. */
export function baixarJson(documento: unknown, nome: string) {
  const url = URL.createObjectURL(new Blob([`${JSON.stringify(documento, null, 2)}\n`], { type: "application/json" }));
  const link = document.createElement("a");
  link.href = url;
  link.download = nome;
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export function prepararDeclaracao(token: string) {
  return apiRequest<{ url: string }>("/publicacao/declaracao/preparar", { method: "POST", token, credentials: "include" });
}

export function enviarDeclaracao(token: string, arquivo: File) {
  const dados = new FormData();
  dados.append("arquivo", arquivo);
  return apiUpload<{ situacao: "recebida" | "ja_valia"; sequencia: number; valida_ate: string }>("/publicacao/declaracao", dados, token);
}

export function curto(hash: string | null | undefined, n = 16): string {
  if (!hash) return "—";
  return hash.length > n ? `${hash.slice(0, n)}…` : hash;
}
