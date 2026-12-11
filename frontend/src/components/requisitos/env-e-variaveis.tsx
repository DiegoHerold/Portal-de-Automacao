"use client";

import { useState } from "react";
import { Plus, Sparkles, Trash2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Label } from "@/components/ui/input";
import { useAuth } from "@/hooks/use-auth";
import { salvarRequisitos, type RequisitosDaAutomacao, type VariavelAcrescentada } from "@/lib/requisitos";

/*
 * As novidades da versão e as variáveis acrescentadas (12/12/2026): na aba Requisitos e no passo "ENV e segredos" do
 * assistente de publicação. O .env se importa no formulário do ambiente (formulario-do-ambiente.tsx).
 */

const NOME = /^[A-Za-z_][A-Za-z0-9_]{0,99}$/;
const PARECE_SENSIVEL = /(senha|password|passwd|pwd|secret|segredo|token|chave|key|credencial)/i;

type Trocar = (novo: RequisitosDaAutomacao | undefined) => void;

/** O que a versão nova pede de diferente da anterior (atualização): o resto continua como estava. */
export function Novidades({ r }: { r: RequisitosDaAutomacao }) {
  if (!r.versao_anterior) return null;
  const novidades = r.novidades ?? [];
  return (
    <p role="status" className="flex items-start gap-2 rounded-lg border border-primary/30 bg-primary/5 p-3 text-base" data-testid="novidades">
      <Sparkles className="mt-0.5 h-5 w-5 shrink-0 text-primary" aria-hidden />
      <span>
        {novidades.length === 0
          ? <>A v{r.versao?.versao} não pede nada novo em relação à v{r.versao_anterior.versao}: os valores e as escolhas continuam.</>
          : <>Em relação à v{r.versao_anterior.versao}, só isto é novo: {novidades.map((n) => `${n.nome} (${n.motivo})`).join(", ")}. O resto continua configurado.</>}
      </span>
    </p>
  );
}

/** As variáveis que a pessoa acrescentou: incluir, marcar sensível/obrigatória e tirar. */
export function VariaveisAcrescentadas({ id, r, podeEditar, trocar }: {
  id: string; r: RequisitosDaAutomacao; podeEditar: boolean; trocar: Trocar;
}) {
  const { token } = useAuth();
  const extras = r.decisoes.extras ?? [];
  const achadas = new Set(r.plano.variaveis.filter((v) => v.origem !== "pessoa").map((v) => v.nome));
  const [nome, setNome] = useState("");
  const [sensivel, setSensivel] = useState<boolean | null>(null);
  const [obrigatoria, setObrigatoria] = useState(true);
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);

  async function gravar(novas: VariavelAcrescentada[]) {
    setSalvando(true);
    setErro(null);
    try {
      trocar(await salvarRequisitos(token, id, { decisoes: { ...r.decisoes, extras: novas } }));
      return true;
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível salvar.");
      return false;
    } finally {
      setSalvando(false);
    }
  }

  async function incluir() {
    const limpo = nome.trim();
    if (!NOME.test(limpo)) return setErro("Use letras, números e sublinhado, sem começar por número.");
    if (achadas.has(limpo) || extras.some((e) => e.nome === limpo)) return setErro(`${limpo} já está na lista.`);
    if (await gravar([...extras, { nome: limpo, sensivel: sensivel ?? PARECE_SENSIVEL.test(limpo), obrigatorio: obrigatoria }])) {
      setNome("");
      setSensivel(null);
      setObrigatoria(true);
    }
  }

  if (!podeEditar && extras.length === 0) return null;
  const sensivelAgora = sensivel ?? PARECE_SENSIVEL.test(nome);
  return (
    <section className="rounded-xl border border-border bg-card shadow-sm" data-testid="acrescentadas">
      <div className="space-y-0.5 border-b border-border p-5">
        <h3 className="titulo-condensado text-xl">Variáveis acrescentadas</h3>
        <p className="text-sm text-muted-foreground">
          As que o pacote não declara, mas a automação lê do ambiente. O valor se preenche em Variáveis da automação, logo acima.
        </p>
      </div>
      <div className="space-y-4 p-5">
        {extras.length > 0 && (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {extras.map((e) => (
              <li key={e.nome} className="flex flex-wrap items-center gap-3 px-4 py-2.5" data-testid="acrescentada" data-nome={e.nome}>
                <span className="font-mono text-sm font-medium">{e.nome}</span>
                {e.sensivel && <Badge tone="warning">sensível</Badge>}
                <Badge tone={e.obrigatorio === false ? "neutral" : "outline"}>{e.obrigatorio === false ? "opcional" : "obrigatória"}</Badge>
                {podeEditar && (
                  <span className="ml-auto flex gap-1">
                    <Button size="sm" variant="ghost" disabled={salvando}
                      onClick={() => void gravar(extras.map((x) => (x.nome === e.nome ? { ...x, obrigatorio: x.obrigatorio === false } : x)))}>
                      {e.obrigatorio === false ? "Tornar obrigatória" : "Tornar opcional"}
                    </Button>
                    <Button size="sm" variant="ghost" disabled={salvando} aria-label={`Tirar ${e.nome}`}
                      onClick={() => void gravar(extras.filter((x) => x.nome !== e.nome))}>
                      <Trash2 className="h-4 w-4" />
                    </Button>
                  </span>
                )}
              </li>
            ))}
          </ul>
        )}
        {podeEditar && (
          <div className="flex flex-wrap items-end gap-3">
            <Field className="min-w-[14rem] flex-1">
              <Label htmlFor="nova-variavel">Nome da variável</Label>
              <Input id="nova-variavel" value={nome} autoComplete="off" spellCheck={false} placeholder="PASTA_DE_SAIDA"
                onChange={(e) => { setNome(e.target.value.toUpperCase()); setErro(null); }} data-testid="nome-acrescentada"
                onKeyDown={(e) => { if (e.key === "Enter") void incluir(); }} />
            </Field>
            <label className="flex h-10 items-center gap-2 text-sm">
              <input type="checkbox" className="h-4 w-4" checked={sensivelAgora} onChange={(e) => setSensivel(e.target.checked)} />
              Sensível
            </label>
            <label className="flex h-10 items-center gap-2 text-sm">
              <input type="checkbox" className="h-4 w-4" checked={obrigatoria} onChange={(e) => setObrigatoria(e.target.checked)} />
              Obrigatória
            </label>
            <Button onClick={() => void incluir()} disabled={!nome.trim() || salvando} data-testid="incluir-acrescentada">
              <Plus className="h-4 w-4" /> Incluir
            </Button>
          </div>
        )}
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </section>
  );
}
