"use client";

import type { ReactNode } from "react";

import { tipoDo, type CampoDaConfiguracao, type Heranca, type ValorNoFormulario } from "@/lib/configuracao";
import { cn } from "@/lib/utils";

/*
 * Um campo da configuração no tipo dele (Fase 4). Sem valor é um estado de verdade: no geral, vale o padrão do
 * automation.yaml; na máquina, vale o geral. Por isso o sim/não tem o "Limpar" e a lista tem a opção vazia.
 */

const CAIXA = "w-full rounded-md border border-input bg-background px-3 text-base shadow-sm focus-visible:outline-none "
  + "focus-visible:ring-2 focus-visible:ring-ring placeholder:text-muted-foreground";

const DICA: Record<string, string> = {
  mes_ano: "MM/AAAA",
  numero: "ex.: 1,5",
  inteiro: "ex.: 10",
  pasta: "C:\\pasta\\destino",
  email: "nome@biason.com.br",
};

function textoDaHeranca(h: NonNullable<Heranca>): string {
  return h.origem === "geral" ? `Geral: ${h.texto}` : `Padrão: ${h.texto}`;
}

export function CampoDaConfiguracaoEditavel({ campo, valor, mudar, erro, heranca, prefixo }: {
  campo: CampoDaConfiguracao;
  valor: ValorNoFormulario;
  mudar: (v: ValorNoFormulario) => void;
  erro?: string;
  /** O que vale quando fica sem valor (o geral ou o padrão); null: nada vale. */
  heranca: Heranca;
  /** Para o id único quando a mesma chave aparece no geral e numa máquina. */
  prefixo: string;
}) {
  const tipo = tipoDo(campo);
  const id = `${prefixo}-${campo.chave}`;
  const vazio = valor === null || valor === "";
  const texto = typeof valor === "string" ? valor : "";
  const borda = erro ? "border-destructive" : "";
  const largo = tipo === "texto_longo" || tipo === "json";

  const rotulo = (
    <span className="flex flex-wrap items-baseline gap-x-2 text-base font-medium text-titulo">
      {campo.rotulo}
      {campo.obrigatorio && <span className="text-sm font-normal text-destructive">obrigatório</span>}
    </span>
  );

  const rodape: ReactNode = (
    <>
      {vazio && (
        <span className="block text-sm text-muted-foreground" data-testid="sem-valor">
          {heranca ? `Sem valor aqui: vale ${heranca.origem === "geral" ? "o geral" : "o padrão"} (${heranca.texto}).`
            : campo.obrigatorio ? "Sem valor e sem padrão: as máquinas ficam aguardando configuração." : "Sem valor."}
        </span>
      )}
      {campo.ajuda && <span className="block text-sm text-muted-foreground">{campo.ajuda}</span>}
      {erro && <span role="alert" className="block text-sm text-destructive" data-testid="erro-do-campo">{erro}</span>}
    </>
  );

  if (tipo === "sim_nao") {
    const ligado = valor === true;
    return (
      <div className="space-y-1.5" data-campo={campo.chave}>
        <span id={`${id}-rotulo`}>{rotulo}</span>
        <div className="flex flex-wrap items-center gap-3">
          <button id={id} type="button" role="switch" aria-checked={ligado} aria-labelledby={`${id}-rotulo`}
            onClick={() => mudar(!ligado)}
            className={cn("relative inline-flex h-7 w-12 shrink-0 items-center rounded-full border transition-colors",
              ligado ? "border-primary bg-primary" : "border-input bg-muted", erro && "border-destructive")}>
            <span className={cn("inline-block h-5 w-5 rounded-full bg-card shadow transition-transform", ligado ? "translate-x-6" : "translate-x-1")} />
          </button>
          <span className="text-base" data-testid="valor-sim-nao">{valor === null ? "Sem valor" : ligado ? "Sim" : "Não"}</span>
          {valor !== null && (
            <button type="button" onClick={() => mudar(null)} className="text-sm font-medium text-primary hover:underline">
              {heranca?.origem === "geral" ? "Usar o geral" : "Limpar"}
            </button>
          )}
        </div>
        {rodape}
      </div>
    );
  }

  let controle: ReactNode;
  const dica = heranca ? textoDaHeranca(heranca) : DICA[tipo];
  if (tipo === "lista") {
    controle = (
      <select id={id} className={cn(CAIXA, "h-11", borda)} value={texto} onChange={(e) => mudar(e.target.value)}>
        <option value="">{heranca ? (heranca.origem === "geral" ? `Usar o geral (${heranca.texto})` : `Padrão (${heranca.texto})`) : "Sem valor"}</option>
        {(campo.opcoes ?? []).map((o) => <option key={String(o)} value={String(o)}>{String(o)}</option>)}
      </select>
    );
  } else if (tipo === "texto_longo" || tipo === "json") {
    controle = (
      <textarea id={id} rows={tipo === "json" ? 6 : 4} spellCheck={tipo !== "json"} value={texto} placeholder={dica}
        onChange={(e) => mudar(e.target.value)} className={cn(CAIXA, "py-2", tipo === "json" && "font-mono text-sm", borda)} />
    );
  } else {
    const tipoHtml = tipo === "data" ? "date" : tipo === "email" ? "email" : "text";
    const modo = tipo === "numero" ? "decimal" : tipo === "inteiro" || tipo === "mes_ano" ? "numeric" : undefined;
    controle = (
      <input id={id} type={tipoHtml} inputMode={modo} value={texto} placeholder={dica} onChange={(e) => mudar(e.target.value)}
        className={cn(CAIXA, "h-11", borda)} />
    );
  }

  return (
    <div className={cn("space-y-1.5", largo && "sm:col-span-2")} data-campo={campo.chave}>
      <label htmlFor={id}>{rotulo}</label>
      {controle}
      {rodape}
    </div>
  );
}
