"use client";

import { useRef, useState } from "react";
import { Plus, X } from "lucide-react";

import { registros, type Campo, type Subcampo } from "@/lib/campos";
import { cn } from "@/lib/utils";
import { Button } from "@/components/ui/button";
import { CampoMesAno } from "@/components/campos/campo-mes-ano";

const CAIXA = "h-11 w-full rounded-md border border-input bg-background px-3 text-base";

/** Um campo do formulário no tipo dele. O Portal confere de novo ao gravar. */
export function CampoDeEntrada({ campo, valor, mudar, erro }: {
  campo: Campo;
  valor: unknown;
  mudar: (v: unknown) => void;
  erro?: string;
}) {
  const id = `campo-${campo.chave}`;
  // Deduzida uma vez: tirar todas as linhas não pode trocar a tabela pela caixa de JSON no meio da edição.
  const [deduzida] = useState(() => (campo.tipo === "json" && !campo.estrutura?.length ? deduzirEstrutura(valor) : []));
  const rotulo = (
    <span className="text-sm font-medium">
      {campo.rotulo}{campo.obrigatorio && <span className="text-destructive" aria-hidden> *</span>}
    </span>
  );
  const rodape = (
    <>
      {campo.ajuda && <span className="block text-sm text-muted-foreground">{campo.ajuda}</span>}
      {erro && <span role="alert" className="block text-sm text-destructive">{erro}</span>}
    </>
  );
  const borda = erro ? "border-destructive" : "";

  if (campo.tipo === "sim_nao") {
    return (
      <div className="space-y-1 sm:col-span-2">
        <label htmlFor={id} className="flex cursor-pointer items-center gap-3">
          <input id={id} type="checkbox" className="h-5 w-5 accent-[hsl(var(--primary))]" checked={valor === true}
            onChange={(e) => mudar(e.target.checked)} aria-label={campo.rotulo} />
          {rotulo}
        </label>
        {rodape}
      </div>
    );
  }
  const estrutura = campo.tipo === "json" ? (campo.estrutura?.length ? campo.estrutura : deduzida) : [];
  if (estrutura.length) return <CampoLista id={id} campo={{ ...campo, estrutura }} valor={valor} mudar={mudar} erro={erro} />;
  if (campo.tipo === "json") return <CampoJson id={id} campo={campo} valor={valor} mudar={mudar} erro={erro} rotulo={rotulo} />;

  let controle: React.ReactNode;
  const texto = valor === null || valor === undefined ? "" : String(valor);
  if (campo.tipo === "lista") {
    controle = (
      <select id={id} className={cn(CAIXA, borda)} value={texto} onChange={(e) => mudar(e.target.value || null)} aria-label={campo.rotulo}>
        <option value="">{campo.obrigatorio ? "Escolha…" : "—"}</option>
        {campo.opcoes.map((o) => <option key={o} value={o}>{o}</option>)}
      </select>
    );
  } else if (campo.tipo === "texto_longo") {
    controle = <textarea id={id} rows={4} className={cn(CAIXA, "h-auto py-2", borda)} value={texto}
      onChange={(e) => mudar(e.target.value)} aria-label={campo.rotulo} />;
  } else if (campo.tipo === "mes_ano") {
    controle = <CampoMesAno id={id} rotulo={campo.rotulo} valor={texto} mudar={mudar} classe={cn(CAIXA, borda)}
      sugerir={campo.obrigatorio} />;
  } else {
    const tipoHtml = { numero: "text", inteiro: "number", data: "date", email: "email" }[campo.tipo as string] ?? "text";
    const dica = { numero: "ex.: 1,5", pasta: "C:\\pasta\\destino" }[campo.tipo as string];
    controle = <input id={id} type={tipoHtml} className={cn(CAIXA, borda)} value={texto} placeholder={dica}
      inputMode={campo.tipo === "numero" ? "decimal" : undefined}
      onChange={(e) => mudar(e.target.value)} aria-label={campo.rotulo} />;
  }
  return (
    <label htmlFor={id} className={cn("space-y-1.5", campo.tipo === "texto_longo" && "sm:col-span-2")}>
      {rotulo}
      {controle}
      {rodape}
    </label>
  );
}

/** Lista JSON sem colunas declaradas: se já tem registros simples (ex.: [{codigo, descricao}]),
 *  as colunas saem dos próprios dados. Qualquer outra coisa continua como JSON. */
function deduzirEstrutura(valor: unknown): Subcampo[] {
  const linhas = registros(valor);
  if (!linhas.length || (Array.isArray(valor) && linhas.length !== valor.length)) return [];
  const chaves: string[] = [];
  for (const l of linhas) {
    for (const [k, v] of Object.entries(l)) {
      if (v !== null && typeof v === "object") return [];
      if (!chaves.includes(k)) chaves.push(k);
    }
  }
  if (!chaves.length || chaves.length > 10) return [];
  return chaves.map((k, n) => {
    const valores = linhas.map((l) => l[k]).filter((v) => v !== undefined && v !== null && v !== "");
    const tipo = valores.length && valores.every((v) => Number.isInteger(v)) ? "inteiro"
      : valores.length && valores.every((v) => typeof v === "number") ? "numero" : "texto";
    return { chave: k, rotulo: (k.charAt(0).toUpperCase() + k.slice(1)).replace(/_/g, " "), tipo, obrigatorio: n === 0 };
  });
}

/** Valor digitado na coluna: número quando a coluna é numérica e o texto é um número; senão, como veio (o Portal confere). */
function doTexto(s: Subcampo, texto: string): unknown {
  const limpo = texto.trim();
  if (!limpo || s.tipo === "texto") return limpo;
  if (s.tipo === "inteiro") return /^-?\d+$/.test(limpo) ? Number(limpo) : limpo;
  return /^-?\d+([.,]\d+)?$/.test(limpo) ? Number(limpo.replace(",", ".")) : limpo;
}

function ordem(a: unknown, b: unknown): number {
  return String(a ?? "").localeCompare(String(b ?? ""), "pt-BR", { numeric: true });
}

/** Lista de registros (ex.: rubricas ignoradas): uma tabela para ver, tirar e acrescentar linhas. */
function CampoLista({ id, campo, valor, mudar, erro }: {
  id: string; campo: Campo; valor: unknown; mudar: (v: unknown) => void; erro?: string;
}) {
  const colunas = campo.estrutura ?? [];
  const chave = colunas[0];
  const linhas = registros(valor);
  const [nova, setNova] = useState<Record<string, string>>({});
  const [aviso, setAviso] = useState<string | null>(null);
  const primeiro = useRef<HTMLInputElement>(null);
  const vistas = linhas.map((l, i) => ({ l, i })).sort((a, b) => ordem(a.l[chave.chave], b.l[chave.chave]));

  function acrescentar() {
    const registro: Record<string, unknown> = {};
    for (const s of colunas) {
      const v = doTexto(s, nova[s.chave] ?? "");
      if (v === "" && s.obrigatorio) { setAviso(`Informe ${s.rotulo.toLowerCase()}.`); primeiro.current?.focus(); return; }
      if (v !== "") registro[s.chave] = v;
    }
    if (Object.keys(registro).length === 0) return;
    if (linhas.some((l) => String(l[chave.chave] ?? "") === String(registro[chave.chave] ?? ""))) {
      setAviso(`${chave.rotulo} ${String(registro[chave.chave])} já está na lista.`);
      return;
    }
    mudar([...linhas, registro]);
    setNova({});
    setAviso(null);
    primeiro.current?.focus();
  }

  return (
    <div className="space-y-2 sm:col-span-2" data-testid={`lista-${campo.chave}`}>
      <div className="flex items-baseline justify-between gap-3">
        <span id={id} className="text-sm font-medium">{campo.rotulo}</span>
        <span className="text-sm text-muted-foreground">{linhas.length} na lista</span>
      </div>
      {campo.ajuda && <p className="text-sm text-muted-foreground">{campo.ajuda}</p>}
      <div className={cn("overflow-hidden rounded-lg border", erro ? "border-destructive" : "border-border")}>
        <div className="max-h-64 overflow-y-auto">
          <table className="w-full text-sm" aria-labelledby={id}>
            <thead className="sticky top-0 bg-muted text-left text-xs font-bold uppercase tracking-[0.12em] text-muted-foreground">
              <tr>{colunas.map((s) => <th key={s.chave} className="px-3 py-2">{s.rotulo}</th>)}<th className="w-12" /></tr>
            </thead>
            <tbody className="divide-y divide-border">
              {vistas.length === 0 && (
                <tr><td colSpan={colunas.length + 1} className="px-3 py-4 text-center text-muted-foreground">Nenhuma ainda.</td></tr>
              )}
              {vistas.map(({ l, i }) => (
                <tr key={i}>
                  {colunas.map((s, n) => (
                    <td key={s.chave} className={cn("px-3 py-1.5", n === 0 && "tabular font-medium text-titulo")}>{String(l[s.chave] ?? "")}</td>
                  ))}
                  <td className="px-1 py-1 text-right">
                    <Button variant="ghost" size="icon" aria-label={`Tirar ${String(l[chave.chave] ?? "")}`}
                      onClick={() => mudar(linhas.filter((_, j) => j !== i))}>
                      <X className="h-4 w-4" />
                    </Button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="flex flex-wrap items-center gap-2 border-t border-border bg-muted/40 p-2">
          {colunas.map((s, n) => (
            <input key={s.chave} ref={n === 0 ? primeiro : undefined} value={nova[s.chave] ?? ""} placeholder={s.rotulo}
              aria-label={`Nova linha: ${s.rotulo}`} inputMode={s.tipo === "texto" ? undefined : "numeric"}
              className={cn("h-10 rounded-md border border-input bg-card px-3 text-base", n === 0 ? "w-32" : "min-w-[10rem] flex-1")}
              onChange={(e) => { setNova({ ...nova, [s.chave]: e.target.value }); setAviso(null); }}
              onKeyDown={(e) => { if (e.key === "Enter") { e.preventDefault(); acrescentar(); } }} />
          ))}
          <Button variant="outline" className="h-10" onClick={acrescentar}><Plus className="h-4 w-4" /> Acrescentar</Button>
        </div>
      </div>
      {aviso && <p role="status" className="text-sm text-destructive">{aviso}</p>}
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
    </div>
  );
}

function CampoJson({ id, campo, valor, mudar, erro, rotulo }: {
  id: string; campo: Campo; valor: unknown; mudar: (v: unknown) => void; erro?: string; rotulo: React.ReactNode;
}) {
  const [texto, setTexto] = useState(() => (valor === undefined || valor === null ? "" : JSON.stringify(valor, null, 2)));
  const [invalido, setInvalido] = useState(false);
  return (
    <label htmlFor={id} className="space-y-1.5 sm:col-span-2">
      {rotulo}
      <textarea id={id} rows={5} spellCheck={false} aria-label={campo.rotulo}
        className={cn(CAIXA, "h-auto py-2 font-mono text-sm", (erro || invalido) && "border-destructive")} value={texto}
        onChange={(e) => {
          setTexto(e.target.value);
          if (!e.target.value.trim()) { setInvalido(false); mudar(null); return; }
          try { mudar(JSON.parse(e.target.value)); setInvalido(false); } catch { setInvalido(true); }
        }} />
      <span className="block text-sm text-muted-foreground">{campo.ajuda ?? "Dados avançados, em JSON."}</span>
      {(erro || invalido) && <span role="alert" className="block text-sm text-destructive">{erro ?? "JSON inválido"}</span>}
    </label>
  );
}
