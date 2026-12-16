"use client";

import { useCallback, useEffect, useRef, useState, type SetStateAction } from "react";

import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { buscarUmaVez, daMemoria, guardar } from "@/lib/memoria-da-sessao";

type Options = {
  /** Polling interval in ms. When set, data refetches on this cadence. */
  pollMs?: number;
  enabled?: boolean;
};

/**
 * Client-side data fetching with loading/error state, manual refetch and optional polling.
 * The app authenticates with a bearer token held client-side, so data is fetched here
 * rather than in Server Components.
 *
 * 16/12/2026: a última resposta de cada endereço fica na memória da sessão (`lib/memoria-da-sessao.ts`). Voltar a
 * uma tela mostra na hora o que ela tinha e atualiza por trás; `loading` só é verdadeiro quando ainda não há nada
 * para mostrar, e `atualizando` diz que uma resposta nova está a caminho. Recarregar (`refetch`) nunca apaga a tela.
 */
export function useApi<T>(path: string | null, { pollMs, enabled = true }: Options = {}) {
  const { token } = useAuth();
  const ativo = Boolean(token && path && enabled);
  const [data, setData] = useState<T | null>(() => (ativo ? daMemoria<T>(path) ?? null : null));
  const [loading, setLoading] = useState(() => ativo && daMemoria<T>(path) === undefined);
  const [atualizando, setAtualizando] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);
  const temDados = useRef(data !== null);

  // A full URL is the request identity. Show what the session already has for it, or nothing.
  useEffect(() => {
    const guardado = ativo ? daMemoria<T>(path) : undefined;
    setData(guardado ?? null);
    temDados.current = guardado !== undefined;
    setError(null);
    setLoading(ativo && guardado === undefined);
  }, [token, path, enabled, ativo]);

  const load = useCallback(
    async (forcar = false) => {
      if (!token || !path || !enabled) return;
      if (temDados.current) setAtualizando(true);
      else setLoading(true);
      try {
        // `refetch` (depois de uma alteração) pede de novo; o resto aproveita o pedido que já está a caminho.
        const pedir = () => apiRequest<T>(path, { token });
        const result = forcar
          ? await pedir().then((valor) => { guardar(path, valor); return valor; })
          : await buscarUmaVez<T>(path, pedir);
        if (mounted.current) {
          setData(result);
          temDados.current = true;
          setError(null);
        }
      } catch (err) {
        if (mounted.current) setError(err instanceof Error ? err.message : "Falha ao carregar dados.");
      } finally {
        if (mounted.current) {
          setLoading(false);
          setAtualizando(false);
        }
      }
    },
    [token, path, enabled],
  );

  useEffect(() => {
    mounted.current = true;
    void load();
    return () => {
      mounted.current = false;
    };
  }, [load]);

  useEffect(() => {
    if (!pollMs || !enabled) return;
    const id = setInterval(() => void load(), pollMs);
    return () => clearInterval(id);
  }, [pollMs, enabled, load]);

  const mutate = useCallback(
    (valor: SetStateAction<T | null>) => {
      setData((anterior) => {
        const novo = typeof valor === "function" ? (valor as (a: T | null) => T | null)(anterior) : valor;
        if (path && novo !== null) guardar(path, novo);
        temDados.current = novo !== null;
        return novo;
      });
    },
    [path],
  );

  return { data, loading, atualizando, error, refetch: () => load(true), mutate };
}
