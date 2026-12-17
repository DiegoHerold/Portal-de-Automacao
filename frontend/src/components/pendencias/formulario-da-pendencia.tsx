"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Check, ChevronsUpDown, Lightbulb, Search, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";

/*
 * O formulário de uma pendência (ADR-080, 17/12/2026), montado só com o que a automação declarou no contrato de
 * eventos (``formulario`` da atenção): campos, tipos, opções e sugestões vêm dela; nada aqui é de uma automação só.
 * O Portal confere tudo de novo no servidor; aqui os erros aparecem por linha e campo.
 */

export type Opcao = { valor: string; rotulo?: string };
export type Campo = {
  chave: string; titulo: string; tipo: "texto" | "numero" | "data" | "escolha" | "escolha_multipla" | "sim_nao";
  obrigatorio?: boolean; minimo?: number; maximo?: number; formato?: string; ajuda?: string; sugestao_de?: string;
  opcoes?: Opcao[];
};
export type Formulario = {
  titulo: string | null; orientacao: string | null; contexto: Record<string, string | number>;
  campos: Campo[]; destino: { tipo: "resposta" | "lista_do_item"; lista?: string; chave?: string }; cancelavel: boolean;
};
export type Valor = string | number | boolean | string[] | null;
/** Por linha (posição na tabela) e campo. */
export type RespostasDoItem = Record<string, Record<string, Valor>>;
export type ErrosDoItem = Record<string, Record<string, string>>;

const vazio = (v: Valor | undefined) => v === undefined || v === null || v === "" || (Array.isArray(v) && v.length === 0);

/** A linha está resolvida: ignorada (ação no cadastro) ou com todos os obrigatórios preenchidos. */
export function linhaResolvida(f: Formulario, respostas: RespostasDoItem, linha: number, ignorada: boolean): boolean {
  if (ignorada) return true;
  const obrigatorios = f.campos.filter((c) => c.obrigatorio);
  if (!obrigatorios.length) return f.campos.some((c) => !vazio(respostas[String(linha)]?.[c.chave]));
  return obrigatorios.every((c) => !vazio(respostas[String(linha)]?.[c.chave]));
}

/** Título, orientação, contexto e onde as respostas ficam. */
export function CabecalhoDoFormulario({ f, resolvidas, total }: { f: Formulario; resolvidas: number; total: number }) {
  const contexto = Object.entries(f.contexto ?? {});
  return (
    <div className="space-y-2" data-testid="cabecalho-do-formulario">
      {f.titulo && <p className="titulo-condensado text-lg">{f.titulo}</p>}
      {f.orientacao && <p className="text-sm">{f.orientacao}</p>}
      {contexto.length > 0 && (
        <dl className="flex flex-wrap gap-2 text-sm">
          {contexto.map(([k, v]) => (
            <div key={k} className="rounded-md border border-border px-2 py-0.5"><dt className="inline text-muted-foreground">{k}: </dt><dd className="inline font-medium">{String(v)}</dd></div>
          ))}
        </dl>
      )}
      {f.campos.length > 0 && (
        <div className="space-y-1">
          <p className="text-sm text-muted-foreground" data-testid="onde-ficam">
            {f.destino.tipo === "lista_do_item" ? "As respostas ficam guardadas e valem também para as próximas execuções."
              : "As respostas valem só para continuar este processo."}
          </p>
          <div className="flex items-center gap-3">
            <div className="h-1.5 max-w-xs flex-1 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={total}
              aria-valuenow={resolvidas} aria-label="Linhas resolvidas">
              <div className={cn("h-full rounded-full transition-[width] duration-300", resolvidas === total ? "bg-success" : "bg-warning")}
                style={{ width: total ? `${(resolvidas / total) * 100}%` : "0%" }} />
            </div>
            <span className="tabular text-sm text-muted-foreground" data-testid="progresso-do-item">{resolvidas} de {total} {total === 1 ? "linha resolvida" : "linhas resolvidas"}</span>
          </div>
        </div>
      )}
    </div>
  );
}

/** Uma célula editável: o campo certo para o tipo, o erro e a sugestão (que só entra com um clique). */
export function CampoDaLinha({ campo, valor, erro, sugestao, desabilitado, rotulo, onValor }: {
  campo: Campo; valor: Valor | undefined; erro?: string; sugestao?: unknown; desabilitado: boolean; rotulo: string;
  onValor: (v: Valor) => void;
}) {
  const idErro = useId();
  const sugerida = sugestao === undefined || sugestao === null || sugestao === "" || !vazio(valor) ? null : String(sugestao);
  const opcaoSugerida = sugerida ? (campo.opcoes ?? []).find((o) => o.valor === sugerida) : undefined;
  const sugestaoValida = sugerida && (!campo.opcoes?.length || opcaoSugerida) ? sugerida : null;
  const atributos = { "aria-label": rotulo, "aria-invalid": erro ? true : undefined, "aria-describedby": erro ? idErro : undefined, disabled: desabilitado };
  const borda = erro ? "border-destructive" : undefined;
  let controle: React.ReactNode;
  if (campo.tipo === "escolha" || campo.tipo === "escolha_multipla") {
    controle = <Escolha campo={campo} valor={valor} rotulo={rotulo} erro={Boolean(erro)} desabilitado={desabilitado} onValor={onValor} />;
  } else if (campo.tipo === "sim_nao") {
    controle = (
      <select {...atributos} value={valor === true ? "sim" : valor === false ? "nao" : ""}
        onChange={(e) => onValor(e.target.value === "" ? null : e.target.value === "sim")}
        className={cn("h-9 w-full rounded-md border border-input bg-background px-2 text-sm", borda)}>
        <option value="">Escolha</option><option value="sim">Sim</option><option value="nao">Não</option>
      </select>
    );
  } else {
    controle = (
      <Input {...atributos} type={campo.tipo === "data" ? "date" : "text"} inputMode={campo.tipo === "numero" ? "decimal" : undefined}
        value={valor === undefined || valor === null ? "" : String(valor)} onChange={(e) => onValor(e.target.value)}
        className={cn("h-9 min-w-[8rem]", borda)} autoComplete="off" />
    );
  }
  return (
    <div className="min-w-[10rem] space-y-1">
      {controle}
      {sugestaoValida && !desabilitado && (
        <button type="button" onClick={() => onValor(sugestaoValida)} className="flex items-center gap-1 text-xs text-primary hover:underline" data-testid="usar-sugestao">
          <Lightbulb className="h-3.5 w-3.5" aria-hidden /> Usar a sugestão: {opcaoSugerida?.rotulo ? `${sugestaoValida} · ${opcaoSugerida.rotulo}` : sugestaoValida}
        </button>
      )}
      {erro && <p id={idErro} className="text-xs text-destructive" data-testid="erro-do-campo">{erro}</p>}
      {campo.ajuda && !erro && <p className="text-xs text-muted-foreground">{campo.ajuda}</p>}
    </div>
  );
}

/** Escolha única ou múltipla com busca pelo valor e pela descrição (listas longas, como um plano de contas). */
function Escolha({ campo, valor, rotulo, erro, desabilitado, onValor }: {
  campo: Campo; valor: Valor | undefined; rotulo: string; erro: boolean; desabilitado: boolean; onValor: (v: Valor) => void;
}) {
  const [aberto, setAberto] = useState(false);
  const [busca, setBusca] = useState("");
  const caixa = useRef<HTMLDivElement>(null);
  // A lista abre por cima da página (a tabela tem rolagem e a cortaria), para cima quando falta espaço embaixo.
  const [lugar, setLugar] = useState<{ left: number; top?: number; bottom?: number; width: number } | null>(null);
  function abrir() {
    const r = caixa.current?.getBoundingClientRect();
    if (!r) return;
    const width = Math.min(Math.max(r.width, 288), window.innerWidth - 16);
    const left = Math.min(r.left, window.innerWidth - width - 8);
    const embaixo = window.innerHeight - r.bottom;
    setLugar(embaixo < 340 && r.top > embaixo ? { left, bottom: window.innerHeight - r.top + 4, width } : { left, top: r.bottom + 4, width });
    setAberto(true);
  }
  const multipla = campo.tipo === "escolha_multipla";
  const escolhidos = useMemo(() => (multipla ? (Array.isArray(valor) ? valor : []) : vazio(valor) ? [] : [String(valor)]), [multipla, valor]);
  const opcoes = useMemo(() => campo.opcoes ?? [], [campo.opcoes]);
  const termo = busca.trim().toLowerCase();
  const vistas = termo ? opcoes.filter((o) => o.valor.toLowerCase().includes(termo) || (o.rotulo ?? "").toLowerCase().includes(termo)) : opcoes;
  useEffect(() => {
    if (!aberto) return;
    const fora = (e: MouseEvent) => { if (!caixa.current?.contains(e.target as Node)) setAberto(false); };
    const tecla = (e: KeyboardEvent) => { if (e.key === "Escape") setAberto(false); };
    const rolou = (e: Event) => { if (!caixa.current?.contains(e.target as Node)) setAberto(false); };
    document.addEventListener("mousedown", fora);
    document.addEventListener("keydown", tecla);
    window.addEventListener("scroll", rolou, true);
    window.addEventListener("resize", rolou);
    return () => {
      document.removeEventListener("mousedown", fora);
      document.removeEventListener("keydown", tecla);
      window.removeEventListener("scroll", rolou, true);
      window.removeEventListener("resize", rolou);
    };
  }, [aberto]);
  function escolher(o: Opcao) {
    if (multipla) onValor(escolhidos.includes(o.valor) ? escolhidos.filter((v) => v !== o.valor) : [...escolhidos, o.valor]);
    else { onValor(o.valor); setAberto(false); setBusca(""); }
  }
  const texto = escolhidos.length === 0 ? "Escolha" : escolhidos.map((v) => { const o = opcoes.find((x) => x.valor === v); return o?.rotulo ? `${v} · ${o.rotulo}` : v; }).join(", ");
  return (
    <div className="relative" ref={caixa}>
      <button type="button" role="combobox" aria-expanded={aberto} aria-label={rotulo} aria-invalid={erro || undefined} disabled={desabilitado}
        onClick={() => (aberto ? setAberto(false) : abrir())} className={cn("flex h-9 w-full min-w-[12rem] items-center justify-between gap-2 rounded-md border border-input bg-background px-2 text-left text-sm disabled:opacity-60", erro && "border-destructive")}>
        <span className={cn("truncate", escolhidos.length === 0 && "text-muted-foreground")}>{texto}</span>
        <ChevronsUpDown className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
      </button>
      {aberto && lugar && (
        <div style={lugar} className="fixed z-50 rounded-lg border border-border bg-popover p-2 text-popover-foreground shadow-lg">
          {opcoes.length > 8 && (
            <div className="relative mb-2">
              <Search className="pointer-events-none absolute left-2.5 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <Input autoFocus value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Código ou descrição" aria-label={`Buscar em ${rotulo}`} className="h-9 pl-8 pr-8" />
              {busca && <button type="button" onClick={() => setBusca("")} aria-label="Limpar" className="absolute right-2 top-1/2 -translate-y-1/2 text-muted-foreground"><X className="h-4 w-4" /></button>}
            </div>
          )}
          <ul role="listbox" aria-multiselectable={multipla || undefined} className="max-h-64 overflow-y-auto">
            {vistas.slice(0, 100).map((o) => {
              const marcada = escolhidos.includes(o.valor);
              return (
                <li key={o.valor} role="option" aria-selected={marcada}>
                  <button type="button" onClick={() => escolher(o)} className={cn("flex w-full items-center gap-2 rounded-md px-2 py-1.5 text-left text-sm hover:bg-accent", marcada && "bg-primary/10")}>
                    <span className="flex h-4 w-4 shrink-0 items-center justify-center">{marcada && <Check className="h-4 w-4 text-primary" />}</span>
                    <span className="tabular font-medium">{o.valor}</span>{o.rotulo && <span className="truncate text-muted-foreground">{o.rotulo}</span>}
                  </button>
                </li>
              );
            })}
            {vistas.length === 0 && <li className="px-2 py-2 text-sm text-muted-foreground">Nada com &quot;{busca}&quot;.</li>}
            {vistas.length > 100 && <li className="px-2 py-1 text-xs text-muted-foreground">Mostrando 100 de {vistas.length}: refine a busca.</li>}
          </ul>
          {multipla && <div className="mt-2 flex justify-end"><Button size="sm" variant="outline" onClick={() => setAberto(false)}>Pronto</Button></div>}
        </div>
      )}
    </div>
  );
}
