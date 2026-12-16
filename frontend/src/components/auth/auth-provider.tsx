"use client";

import type { ReactNode } from "react";
import { createContext, useEffect, useMemo, useState } from "react";

import { SESSAO_EXPIRADA, SESSAO_RENOVADA } from "@/lib/api";
import { clearStoredToken, fetchCurrentUser, getStoredToken, login, setStoredToken } from "@/lib/auth";
import { naCasca, pedirACasca } from "@/lib/casca";
import { esquecerTudo } from "@/lib/memoria-da-sessao";
import { esquecerSessaoLembrada, renovarSessao, sessaoLembrada, venceEm } from "@/lib/sessao-lembrada";

/** Navegador confiável: troca a sessão alguns minutos antes de ela vencer, para nenhuma tela ver o 401. */
const RENOVAR_ANTES_MS = 5 * 60 * 1000;

/** Para onde voltar depois de entrar de novo, e o aviso de sessão vencida (sessionStorage). */
export const VOLTAR_PARA = "portal.voltar_para";
export const AVISO_SESSAO = "portal.sessao_expirada";
import type { CurrentUser, LoginInput } from "@/types/auth";

type AuthContextValue = {
  user: CurrentUser | null;
  token: string | null;
  loading: boolean;
  signIn: (input: LoginInput) => Promise<CurrentUser>;
  /** Fim do login em dois passos (13/11/2026): guarda o token e carrega a pessoa. */
  concluirLogin: (accessToken: string, lembrete?: string) => Promise<CurrentUser>;
  signOut: () => void;
};

export const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<CurrentUser | null>(null);
  const [token, setToken] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // Saiu (ou a sessão venceu): o que as telas guardaram na memória da sessão vai junto (lib/memoria-da-sessao.ts).
  useEffect(() => {
    if (!token) esquecerTudo();
  }, [token]);

  useEffect(() => {
    let vivo = true;
    void (async () => {
      // Sem sessão guardada, o navegador confiável ainda entra sozinho (logado 30 dias desde 04/12/2026).
      const guardado = getStoredToken() ?? (naCasca() ? null : await renovarSessao());
      if (!guardado) {
        if (vivo) setLoading(false);
        return;
      }
      try {
        const currentUser = await fetchCurrentUser(guardado);
        if (!vivo) return;
        setToken(getStoredToken() ?? guardado);  // a consulta pode ter renovado a sessão no caminho
        setUser(currentUser);
      } catch {
        clearStoredToken();
        if (!vivo) return;
        setToken(null);
        setUser(null);
      } finally {
        if (vivo) setLoading(false);
      }
    })();
    return () => { vivo = false; };
  }, []);

  // A sessão foi trocada por outra (navegador confiável): as telas passam a usar o token novo.
  useEffect(() => {
    function renovada(evento: Event) {
      const novo = (evento as CustomEvent<string>).detail;
      if (typeof novo === "string" && novo) setToken(novo);
    }
    window.addEventListener(SESSAO_RENOVADA, renovada);
    return () => window.removeEventListener(SESSAO_RENOVADA, renovada);
  }, []);

  // Navegador confiável: renova antes de vencer (a aba aberta não cai a cada 60 minutos).
  useEffect(() => {
    if (!token || naCasca() || !sessaoLembrada()) return;
    const vence = venceEm(token);
    if (vence === null) return;
    const espera = Math.max(10_000, vence * 1000 - Date.now() - RENOVAR_ANTES_MS);
    const timer = window.setTimeout(() => {
      void renovarSessao().then((novo) => { if (novo) setToken(novo); });
    }, espera);
    return () => window.clearTimeout(timer);
  }, [token]);

  // Qualquer pedido que volte 401 com token: a sessão venceu. Guarda onde a pessoa estava e sai.
  useEffect(() => {
    function expirou() {
      try {
        const aqui = `${window.location.pathname}${window.location.search}`;
        if (aqui.startsWith("/") && !aqui.startsWith("/login")) window.sessionStorage.setItem(VOLTAR_PARA, aqui);
        window.sessionStorage.setItem(AVISO_SESSAO, "1");
      } catch {
        /* sem armazenamento: só sai */
      }
      clearStoredToken();
      setToken(null);
      setUser(null);
    }
    window.addEventListener(SESSAO_EXPIRADA, expirou);
    return () => window.removeEventListener(SESSAO_EXPIRADA, expirou);
  }, []);

  async function concluirLogin(accessToken: string, lembrete?: string) {
    setStoredToken(accessToken);
    // ADR-044: na janela da máquina, o lembrete fica com a janela (cifrado pela conta do Windows), não na página.
    if (lembrete && naCasca()) await pedirACasca("lembrar_sessao", { lembrete }).catch(() => undefined);
    const currentUser = await fetchCurrentUser(accessToken);
    setToken(accessToken);
    setUser(currentUser);
    return currentUser;
  }

  /** Só para quando não há código (envio de e-mail desligado); a tela de login usa o passo a passo. */
  async function signIn(input: LoginInput) {
    const result = await login(input);
    if (!("access_token" in result)) throw new Error("Este login pede o código enviado por e-mail.");
    return concluirLogin(result.access_token);
  }

  function signOut() {
    esquecerSessaoLembrada();  // "Sair" encerra também os 30 dias deste navegador
    clearStoredToken();
    setToken(null);
    setUser(null);
  }

  const value = useMemo(
    () => ({
      user,
      token,
      loading,
      signIn,
      concluirLogin,
      signOut,
    }),
    [loading, token, user],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
