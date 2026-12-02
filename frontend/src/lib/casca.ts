/**
 * A casca do Portal Biason (a janela da máquina, ADR-033/038): quando esta página roda dentro dela (WebView2), pede
 * à casca um catálogo fechado de coisas da máquina, como as pastas locais (Fase 5b). Fora dela (navegador comum), nada
 * disso existe e a página só usa o Portal.
 *
 * Protocolo: `chrome.webview.postMessage({id, pedido, dados})` → a casca responde `{id, ok, dados | erro}`.
 */

type Resposta = { id: string; ok: boolean; dados?: unknown; erro?: string };
type WebView = {
  postMessage: (mensagem: unknown) => void;
  addEventListener: (tipo: "message", ouvinte: (e: { data: unknown }) => void) => void;
};

const pendentes = new Map<string, { resolver: (d: unknown) => void; rejeitar: (e: Error) => void; prazo: number }>();
let ouvindo = false;

function webview(): WebView | null {
  if (typeof window === "undefined") return null;
  const chrome = (window as unknown as { chrome?: { webview?: WebView } }).chrome;
  return chrome?.webview ?? null;
}

export function naCasca(): boolean {
  return webview() !== null;
}

function ouvir(wv: WebView) {
  if (ouvindo) return;
  ouvindo = true;
  wv.addEventListener("message", (e) => {
    const r = e.data as Resposta;
    const pendente = r && typeof r.id === "string" ? pendentes.get(r.id) : undefined;
    if (!pendente) return;
    pendentes.delete(r.id);
    window.clearTimeout(pendente.prazo);
    if (r.ok) pendente.resolver(r.dados ?? null);
    else pendente.rejeitar(new Error(r.erro || "A janela da máquina não atendeu o pedido."));
  });
}

/** Um pedido à casca. `esperaMs`: escolher a pasta espera a pessoa (até 10 min); o resto, 30 s. */
export function pedirACasca<T>(pedido: string, dados: Record<string, unknown> = {}, esperaMs = 30_000): Promise<T> {
  const wv = webview();
  if (!wv) return Promise.reject(new Error("Isto só funciona na janela do Portal Biason, nesta máquina."));
  ouvir(wv);
  const id = `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 10)}`;
  return new Promise<T>((resolver, rejeitar) => {
    const prazo = window.setTimeout(() => {
      pendentes.delete(id);
      rejeitar(new Error("A janela da máquina não respondeu."));
    }, esperaMs);
    pendentes.set(id, { resolver: resolver as (d: unknown) => void, rejeitar, prazo });
    wv.postMessage({ id, pedido, dados });
  });
}

export type PastaLigada = { automation_id: number; caminho: string; existe: boolean };
export type PastaEscolhida = { selecao: string; nome: string; manifesto: string };
