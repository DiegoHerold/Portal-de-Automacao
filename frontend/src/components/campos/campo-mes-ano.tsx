"use client";

import { useMemo, useState } from "react";

import { completar, mascarar, mesAnterior, mesesRecentes } from "@/lib/mes-ano";
import { cn } from "@/lib/utils";

/*
 * Mês/ano (ex.: competência). Vazio, o Tab põe o mês anterior; "112026" vira 11/2026; "11" e Tab pega o ano;
 * o clique abre os meses, do atual para trás.
 */
export function CampoMesAno({ id, rotulo, valor, mudar, classe, sugerir }: {
  id: string;
  rotulo: string;
  valor: string;
  mudar: (v: string) => void;
  classe: string;
  /** Tab no campo vazio põe o mês anterior (só nos obrigatórios: num opcional, passar por ele não preenche). */
  sugerir: boolean;
}) {
  const [aberto, setAberto] = useState(false);
  const [marcado, setMarcado] = useState(0);
  const meses = useMemo(() => mesesRecentes(), []);
  const anterior = meses[1]?.valor ?? mesAnterior();

  function escolher(v: string) {
    mudar(v);
    setAberto(false);
  }

  function abrir() {
    const n = meses.findIndex((m) => m.valor === valor);
    setMarcado(n >= 0 ? n : 1);
    setAberto(true);
  }

  return (
    <div>
      <input id={id} type="text" inputMode="numeric" autoComplete="off" className={classe} value={valor}
        placeholder={sugerir ? `${anterior} · Tab para usar` : "MM/AAAA"} aria-label={rotulo}
        aria-expanded={aberto} aria-controls={`${id}-meses`} role="combobox"
        onChange={(e) => { mudar(mascarar(e.target.value)); setAberto(false); }}
        onClick={() => (aberto ? setAberto(false) : abrir())}
        onBlur={() => { setAberto(false); const pronto = completar(valor); if (pronto !== valor) mudar(pronto); }}
        onKeyDown={(e) => {
          if (e.key === "Tab" && !e.shiftKey && !valor.trim() && sugerir) { mudar(anterior); return; }
          if (e.key === "ArrowDown" || e.key === "ArrowUp") {
            e.preventDefault();
            if (!aberto) { abrir(); return; }
            setMarcado((n) => Math.min(meses.length - 1, Math.max(0, n + (e.key === "ArrowDown" ? 1 : -1))));
          } else if (e.key === "Enter" && aberto) {
            e.preventDefault();
            escolher(meses[marcado].valor);
          } else if (e.key === "Escape" && aberto) {
            e.preventDefault();
            setAberto(false);
          }
        }} />
      {aberto && (
        <ul id={`${id}-meses`} role="listbox" aria-label="Escolher o mês"
          // Na linha, não flutuando: dentro de uma janela com rolagem, a lista flutuante ficava cortada.
          className="mt-1 max-h-60 overflow-y-auto rounded-md border border-border bg-card py-1 shadow-md">
          {meses.map((m, i) => (
            <li key={m.valor} role="option" aria-selected={m.valor === valor}
              ref={i === marcado ? (el) => el?.scrollIntoView({ block: "nearest" }) : undefined}
              // mousedown: o campo não perde o foco; click: o preventDefault impede o <label> em volta de reabrir a lista.
              onMouseDown={(e) => e.preventDefault()}
              onClick={(e) => { e.preventDefault(); escolher(m.valor); }}
              onMouseEnter={() => setMarcado(i)}
              className={cn("flex cursor-pointer items-baseline justify-between gap-3 px-3 py-2 text-base",
                i === marcado && "bg-muted", m.valor === valor && "font-semibold text-primary")}>
              <span>{m.nome}</span>
              <span className="text-sm text-muted-foreground">
                {i === 0 ? "mês atual" : i === 1 ? "mês anterior" : m.valor}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
