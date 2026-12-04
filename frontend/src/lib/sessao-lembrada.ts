import { API_BASE_URL } from "@/lib/constants";

/*
 * Navegador confiável (13/11/2026; logado 30 dias desde 04/12/2026). Ao marcar "Confiar neste navegador", o Portal
 * devolve um lembrete do dispositivo, guardado aqui por e-mail. Com ele:
 * - o login com a senha pula o código;
 * - a sessão de 60 minutos é trocada por outra sozinha (``/auth/navegador/renovar``), sem senha nem código, até o
 *   lembrete vencer (30 dias desde que a pessoa marcou). "Sair" esquece o lembrete deste navegador.
 * O armazenamento é por endereço: `localhost` e `192.168.1.109` são navegadores diferentes para o Portal.
 * Na janela da máquina (a casca) não vale: ela tem o próprio lembrete (ADR-044).
 */

const TOKEN_KEY = "portal_token";
const DISPOSITIVOS_KEY = "portal_dispositivos";
/** E-mail de quem está logado com o navegador confiável (a sessão se renova sozinha). */
const LEMBRADO_KEY = "portal_lembrado";

/** Pedido de renovação em andamento: várias telas recebendo 401 juntas pedem uma vez só. */
let renovando: Promise<string | null> | null = null;

function lerDispositivos(): Record<string, string> {
  try {
    const bruto = window.localStorage.getItem(DISPOSITIVOS_KEY);
    const dados = bruto ? (JSON.parse(bruto) as unknown) : {};
    return dados && typeof dados === "object" ? (dados as Record<string, string>) : {};
  } catch {
    return {};
  }
}

function normal(email: string): string {
  return email.trim().toLowerCase();
}

export function dispositivoDe(email: string): string | undefined {
  if (typeof window === "undefined") return undefined;
  return lerDispositivos()[normal(email)];
}

export function guardarDispositivo(email: string, token: string): void {
  try {
    window.localStorage.setItem(DISPOSITIVOS_KEY, JSON.stringify({ ...lerDispositivos(), [normal(email)]: token }));
  } catch {
    /* sem armazenamento: na próxima vez pede o código */
  }
}

export function esquecerDispositivo(email: string): void {
  try {
    const dados = lerDispositivos();
    delete dados[normal(email)];
    window.localStorage.setItem(DISPOSITIVOS_KEY, JSON.stringify(dados));
    if (window.localStorage.getItem(LEMBRADO_KEY) === normal(email)) window.localStorage.removeItem(LEMBRADO_KEY);
  } catch {
    /* nada a fazer */
  }
}

/** Depois de entrar com o navegador confiável: a sessão passa a se renovar sozinha. */
export function lembrarSessao(email: string): void {
  try {
    if (dispositivoDe(email)) window.localStorage.setItem(LEMBRADO_KEY, normal(email));
  } catch {
    /* sem armazenamento: a sessão dura os 60 minutos */
  }
}

export function sessaoLembrada(): boolean {
  if (typeof window === "undefined") return false;
  try {
    const email = window.localStorage.getItem(LEMBRADO_KEY);
    return Boolean(email && dispositivoDe(email));
  } catch {
    return false;
  }
}

/**
 * Troca o lembrete por uma sessão nova e a guarda. ``null``: não há lembrete, ou ele não vale mais (venceu, a senha
 * mudou, a pessoa saiu em outro lugar): o lembrete é esquecido e a pessoa entra de novo.
 */
export function renovarSessao(): Promise<string | null> {
  if (typeof window === "undefined") return Promise.resolve(null);
  renovando ??= (async () => {
    let email: string | null = null;
    try {
      email = window.localStorage.getItem(LEMBRADO_KEY);
    } catch {
      return null;
    }
    const dispositivo = email ? dispositivoDe(email) : undefined;
    if (!email || !dispositivo) return null;
    try {
      const resposta = await fetch(`${API_BASE_URL}/auth/navegador/renovar`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ dispositivo }),
        cache: "no-store",
      });
      if (resposta.status === 401) {
        esquecerDispositivo(email);
        return null;
      }
      if (!resposta.ok) return null;  // Portal fora do ar: tenta na próxima, sem esquecer o lembrete
      const dados = (await resposta.json()) as { access_token?: string };
      if (!dados.access_token) return null;
      window.localStorage.setItem(TOKEN_KEY, dados.access_token);
      return dados.access_token;
    } catch {
      return null;
    }
  })().finally(() => {
    renovando = null;
  });
  return renovando;
}

/** "Sair": este navegador deixa de ficar logado (e o próximo login pede o código). */
export function esquecerSessaoLembrada(): void {
  if (typeof window === "undefined") return;
  let email: string | null = null;
  try {
    email = window.localStorage.getItem(LEMBRADO_KEY);
    window.localStorage.removeItem(LEMBRADO_KEY);
  } catch {
    return;
  }
  const dispositivo = email ? dispositivoDe(email) : undefined;
  if (!email || !dispositivo) return;
  esquecerDispositivo(email);
  void fetch(`${API_BASE_URL}/auth/navegador/sair`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dispositivo }),
    keepalive: true,
  }).catch(() => undefined);
}

/** Quando vence o token (segundos desde 1970), lido do próprio JWT. Sem conseguir ler: ``null``. */
export function venceEm(token: string): number | null {
  try {
    const parte = token.split(".")[1];
    const json = JSON.parse(atob(parte.replace(/-/g, "+").replace(/_/g, "/"))) as { exp?: unknown };
    return typeof json.exp === "number" ? json.exp : null;
  } catch {
    return null;
  }
}
