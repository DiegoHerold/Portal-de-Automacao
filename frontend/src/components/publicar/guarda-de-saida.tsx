"use client";

import { createContext, useContext, useEffect, useRef } from "react";

/**
 * Valores digitados e ainda não salvos (16/12/2026): o formulário que tem alterações se registra aqui, e quem troca de
 * passo (o assistente de Publicar automação) pergunta antes de sair: salvar e seguir, descartar ou ficar. Fora do
 * assistente (aba Requisitos), não há guarda e nada muda. Os valores ficam só no estado do formulário, nunca em
 * armazenamento do navegador.
 */
export type Alteracoes = {
  /** Quantos valores ainda não foram salvos. */
  pendentes: () => number;
  /** Salva tudo; `false` se não deu (o formulário mostra o motivo). */
  salvar: () => Promise<boolean>;
  descartar: () => void;
};

export type GuardaDeSaida = { registrar: (alteracoes: Alteracoes) => () => void };

export const GuardaDeSaidaContext = createContext<GuardaDeSaida | null>(null);

/** Registra as alterações do formulário enquanto ele está na tela, e avisa ao fechar ou recarregar a aba com pendências. */
export function useGuardaDeSaida(alteracoes: Alteracoes, pendentes: number) {
  const guarda = useContext(GuardaDeSaidaContext);
  const atual = useRef(alteracoes);
  atual.current = alteracoes;
  useEffect(() => guarda?.registrar({
    pendentes: () => atual.current.pendentes(),
    salvar: () => atual.current.salvar(),
    descartar: () => atual.current.descartar(),
  }), [guarda]);
  useEffect(() => {
    if (pendentes === 0) return;
    const avisar = (e: BeforeUnloadEvent) => {
      e.preventDefault();
      e.returnValue = "";
    };
    window.addEventListener("beforeunload", avisar);
    return () => window.removeEventListener("beforeunload", avisar);
  }, [pendentes]);
}
