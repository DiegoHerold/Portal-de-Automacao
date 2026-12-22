"use client";

import { useEffect, useRef, useState } from "react";

import { useAuth } from "@/hooks/use-auth";
import { abrirStream } from "@/lib/stream";

/** Menor intervalo entre duas recargas, qualquer que seja o pedido de quem usa (ver ``useAvisos``). */
export const INTERVALO_MINIMO_MS = 3000;

/**
 * Avisos em tempo real (SSE com o token no cabeçalho). Vários avisos seguidos viram uma
 * chamada só de ``aoMudar``. Devolve se a conexão ao vivo está de pé.
 *
 * 22/12/2026: com uma automação rodando, o "mudou" chega o tempo todo, e cada tela aberta (Painel, Acompanhar, a
 * janela de cada máquina) recarregava a cada 0,4 a 0,8 s, sem esperar a resposta anterior. Com o Portal mais lento, os
 * pedidos se acumulavam e ele travava de vez. Agora é um pedido por vez (``aoMudar`` pode devolver a promessa) e no
 * mínimo ``INTERVALO_MINIMO_MS`` entre um e outro; o que mudar no meio vira uma recarga só, logo depois.
 */
export function useAvisos(caminho: string | null, aoMudar: () => unknown, esperaMs = 500): boolean {
  const { token } = useAuth();
  const [aoVivo, setAoVivo] = useState(false);
  const callback = useRef(aoMudar);
  callback.current = aoMudar;

  useEffect(() => {
    if (!token || !caminho) return;
    let agendado: ReturnType<typeof setTimeout> | null = null;
    let ocupado = false;
    let pendente = false;
    let ultima = 0;
    let vivo = true;
    const rodar = async () => {
      agendado = null;
      ocupado = true;
      pendente = false;
      try {
        await callback.current();
      } catch {
        /* a tela mostra o erro; o próximo aviso tenta de novo */
      } finally {
        ultima = Date.now();
        ocupado = false;
        if (pendente && vivo) agendar();
      }
    };
    const agendar = () => {
      if (agendado || ocupado) {
        pendente = true;
        return;
      }
      const espera = Math.max(esperaMs, INTERVALO_MINIMO_MS - (Date.now() - ultima));
      agendado = setTimeout(() => void rodar(), espera);
    };
    const fechar = abrirStream(
      caminho,
      token,
      (evento) => {
        if (evento.evento === "mudou") agendar();
      },
      { aoMudarConexao: setAoVivo },
    );
    return () => {
      vivo = false;
      fechar();
      if (agendado) clearTimeout(agendado);
    };
  }, [caminho, token, esperaMs]);

  return aoVivo;
}

/** Segundos passados desde ``desde`` (ISO), andando a cada segundo enquanto ``ativo``. */
export function useSegundosDesde(desde: string | null | undefined, ativo = true): number {
  const [agora, setAgora] = useState(() => Date.now());
  useEffect(() => {
    if (!ativo) return;
    const t = setInterval(() => setAgora(Date.now()), 1000);
    return () => clearInterval(t);
  }, [ativo]);
  if (!desde) return 0;
  return Math.max(0, Math.floor((agora - new Date(desde).getTime()) / 1000));
}
