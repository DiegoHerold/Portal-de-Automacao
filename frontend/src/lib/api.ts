import { API_BASE_URL } from "@/lib/constants";
import { renovarSessao } from "@/lib/sessao-lembrada";

type RequestOptions = RequestInit & {
  token?: string | null;
  /** Interno: já é a segunda tentativa, com a sessão renovada. */
  jaRenovou?: boolean;
};

/** O login venceu (o token vale 60 min): avisa o AuthProvider, que leva para a tela de login. */
export const SESSAO_EXPIRADA = "portal:sessao-expirada";
/** Navegador confiável: a sessão foi trocada por outra sozinha (``detail``: o token novo). */
export const SESSAO_RENOVADA = "portal:sessao-renovada";
const TEXTO_SESSAO_EXPIRADA = "Sua sessão expirou. Entre de novo.";

function sessaoExpirada(response: Response, token: string | null | undefined): boolean {
  if (response.status !== 401 || !token) return false;
  if (typeof window !== "undefined") window.dispatchEvent(new CustomEvent(SESSAO_EXPIRADA));
  return true;
}

/** Erro da API com o status e o corpo (13/11/2026): quem precisar lê ``dados`` (ex.: tentativas restantes). */
export class ErroDaApi extends Error {
  constructor(mensagem: string, readonly status: number, readonly dados: Record<string, unknown> | null) {
    super(mensagem);
  }
}

export async function apiRequest<T>(path: string, options: RequestOptions = {}): Promise<T> {
  const { jaRenovou, ...pedido } = options;
  const headers = new Headers(options.headers);
  headers.set("Content-Type", "application/json");

  if (options.token) {
    headers.set("Authorization", `Bearer ${options.token}`);
  }

  const response = await fetch(`${API_BASE_URL}${path}`, {
    ...pedido,
    headers,
    cache: "no-store",
  });

  if (!response.ok) {
    // Navegador confiável: a sessão de 60 min venceu, mas o lembrete ainda vale. Troca e repete o pedido.
    if (response.status === 401 && options.token && !jaRenovou) {
      const novo = await renovarSessao();
      if (novo) {
        window.dispatchEvent(new CustomEvent(SESSAO_RENOVADA, { detail: novo }));
        return apiRequest<T>(path, { ...options, token: novo, jaRenovou: true });
      }
    }
    if (sessaoExpirada(response, options.token)) throw new Error(TEXTO_SESSAO_EXPIRADA);
    const bruto = await response.clone().text().catch(() => "");
    let dados: Record<string, unknown> | null = null;
    try {
      const lido = bruto ? (JSON.parse(bruto) as unknown) : null;
      dados = lido && typeof lido === "object" ? (lido as Record<string, unknown>) : null;
    } catch {
      dados = null;
    }
    throw new ErroDaApi(await errorMessage(response), response.status, dados);
  }

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  if (!text) {
    return undefined as T;
  }

  return JSON.parse(text) as T;
}

/**
 * Multipart upload (e.g. ZIP import). Deliberately does not set Content-Type
 * so the browser fills in the multipart boundary itself.
 */
export async function apiUpload<T>(path: string, formData: FormData, token: string | null): Promise<T> {
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${API_BASE_URL}${path}`, {
    method: "POST",
    headers,
    body: formData,
    cache: "no-store",
  });

  if (!response.ok) {
    if (sessaoExpirada(response, token)) throw new Error(TEXTO_SESSAO_EXPIRADA);
    throw new Error(await errorMessage(response));
  }

  const text = await response.text();
  return text ? (JSON.parse(text) as T) : (undefined as T);
}

/**
 * Baixa um arquivo autenticado (ex: artefato de execução) e dispara o download no navegador.
 * Necessário porque o endpoint exige o header Authorization — um <a href> puro não bastaria.
 */
export async function apiDownload(path: string, token: string | null, filename?: string): Promise<void> {
  const headers = new Headers();
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const response = await fetch(`${API_BASE_URL}${path}`, { headers, cache: "no-store" });
  if (!response.ok) {
    if (sessaoExpirada(response, token)) throw new Error(TEXTO_SESSAO_EXPIRADA);
    throw new Error(await errorMessage(response));
  }
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = filename || "download";
  document.body.appendChild(link);
  link.click();
  link.remove();
  URL.revokeObjectURL(url);
}

export async function errorMessage(response: Response): Promise<string> {
  const text = await response.text();
  if (!text) return "Erro na comunicacao com a API.";
  try {
    const parsed = JSON.parse(text) as {
      error?: { code?: string; message?: string; correlation_id?: string };
      detail?: string | Array<{ msg?: string }>;
      erro?: string;
    };
    if (typeof parsed.erro === "string") return parsed.erro;  // rotas novas: {"erro": "..."}
    if (parsed.error?.message) {
      const suffix = parsed.error.correlation_id ? ` (${parsed.error.correlation_id})` : "";
      return `${parsed.error.message}${suffix}`;
    }
    if (typeof parsed.detail === "string") return parsed.detail;
    if (Array.isArray(parsed.detail) && parsed.detail[0]?.msg) return parsed.detail[0].msg;
  } catch {
    // Fall through to raw text.
  }
  return text || "Erro na comunicacao com a API.";
}
