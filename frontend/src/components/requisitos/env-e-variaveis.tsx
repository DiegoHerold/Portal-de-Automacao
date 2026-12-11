"use client";

import { useRef, useState } from "react";
import { FileUp, Plus, Sparkles, Trash2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Label, Textarea } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { useAuth } from "@/hooks/use-auth";
import {
  SITUACOES_DO_ENV,
  importarEnv,
  salvarRequisitos,
  type RequisitosDaAutomacao,
  type ResultadoDoEnv,
  type VariavelAcrescentada,
} from "@/lib/requisitos";
import { cn } from "@/lib/utils";

/*
 * Importar um .env e as variáveis acrescentadas (12/12/2026): na aba Requisitos e no passo "ENV e segredos" do
 * assistente de publicação. O texto vai ao Portal só para a prévia (que nunca devolve valores) e para aplicar; os
 * valores vão para o cofre pelo mesmo caminho do preencher. Variável que um segredo já fornece preenche o campo dele,
 * sem pedir de novo.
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

export function ImportarEnv({ id, trocar }: { id: string; trocar: Trocar }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const arquivo = useRef<HTMLInputElement>(null);
  const [aberto, setAberto] = useState(false);
  const [texto, setTexto] = useState("");
  const [previa, setPrevia] = useState<ResultadoDoEnv | null>(null);
  const [ignorar, setIgnorar] = useState<Set<string>>(new Set());
  const [substituir, setSubstituir] = useState(false);
  const [ocupado, setOcupado] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function conferir(conteudo = texto, comSubstituir = substituir) {
    if (!conteudo.trim()) return;
    setOcupado(true);
    setErro(null);
    try {
      setPrevia(await importarEnv(token, id, { texto: conteudo, substituir: comSubstituir }));
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não deu para ler o .env.");
    } finally {
      setOcupado(false);
    }
  }

  async function lerArquivo(lista: FileList | null) {
    const escolhido = lista?.[0];
    if (!escolhido) return;
    if (escolhido.size > 64 * 1024) {
      setErro("O arquivo passa de 64 KB: confira se é o .env certo.");
      return;
    }
    const conteudo = await escolhido.text();
    setTexto(conteudo);
    await conferir(conteudo);
  }

  async function aplicar() {
    setOcupado(true);
    setErro(null);
    try {
      const feito = await importarEnv(token, id, { texto, aplicar: true, substituir, ignorar: [...ignorar] });
      trocar(feito.requisitos);
      toast({ title: "Variáveis importadas", kind: "success",
        description: `${feito.aplicadas ?? 0} valor(es) guardado(s) no cofre. As máquinas refazem os testes de prontidão.` });
      fechar();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não deu para aplicar.");
    } finally {
      setOcupado(false);
    }
  }

  function fechar() {
    setAberto(false);
    setTexto("");
    setPrevia(null);
    setIgnorar(new Set());
    setSubstituir(false);
    setErro(null);
    if (arquivo.current) arquivo.current.value = "";
  }

  if (!aberto) {
    return (
      <Button variant="outline" onClick={() => setAberto(true)} data-testid="importar-env">
        <FileUp className="h-4 w-4" /> Importar .env
      </Button>
    );
  }

  const aplicaveis = previa ? previa.itens.filter((i) => SITUACOES_DO_ENV[i.situacao].aplica && !ignorar.has(i.nome)).length : 0;
  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5 shadow-sm" data-testid="painel-env">
      <div className="space-y-1">
        <h3 className="titulo-condensado text-xl">Importar .env</h3>
        <p className="text-sm text-muted-foreground">
          Escolha o arquivo ou cole o conteúdo. Antes de gravar, o Portal mostra o que acontece com cada variável. Os valores vão
          para o cofre, nunca para o pacote nem para os logs, e as sensíveis ficam ocultas.
        </p>
      </div>
      <div className="flex flex-wrap items-center gap-3">
        <input ref={arquivo} type="file" accept=".env,.txt,text/plain" className="sr-only" id="arquivo-env"
          onChange={(e) => void lerArquivo(e.target.files)} data-testid="arquivo-env" />
        <Button variant="outline" size="sm" onClick={() => arquivo.current?.click()} disabled={ocupado}>
          <FileUp className="h-4 w-4" /> Escolher arquivo
        </Button>
        <span className="text-sm text-muted-foreground">ou cole abaixo</span>
      </div>
      <Textarea rows={6} spellCheck={false} autoComplete="off" value={texto} aria-label="Conteúdo do .env"
        onChange={(e) => { setTexto(e.target.value); setPrevia(null); }} placeholder={"AMBIENTE=producao\nEMAIL_ADMIN=ti@empresa.com"}
        className="font-mono text-sm" data-testid="texto-env" />
      {!previa ? (
        <div className="flex flex-wrap justify-end gap-2">
          <Button variant="ghost" onClick={fechar}>Cancelar</Button>
          <Button onClick={() => void conferir()} disabled={!texto.trim() || ocupado} data-testid="conferir-env">Conferir</Button>
        </div>
      ) : (
        <>
          {previa.problemas.length > 0 && (
            <ul className="space-y-0.5 rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm" data-testid="problemas-env">
              {previa.problemas.map((p) => <li key={p}>{p}</li>)}
            </ul>
          )}
          <ul className="divide-y divide-border rounded-lg border border-border" data-testid="previa-env">
            {previa.itens.map((item) => {
              const meta = SITUACOES_DO_ENV[item.situacao];
              const fora = ignorar.has(item.nome);
              return (
                <li key={item.nome} className={cn("flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2.5", fora && "opacity-60")}
                  data-testid="item-env" data-nome={item.nome} data-situacao={item.situacao}>
                  {meta.aplica && (
                    <input type="checkbox" className="h-4 w-4" checked={!fora} aria-label={`Importar ${item.nome}`}
                      onChange={(e) => setIgnorar((atual) => {
                        const novo = new Set(atual);
                        if (e.target.checked) novo.delete(item.nome); else novo.add(item.nome);
                        return novo;
                      })} />
                  )}
                  <span className="font-mono text-sm font-medium">{item.nome}</span>
                  {item.sensivel && <Badge tone="warning">sensível</Badge>}
                  <span className="text-sm text-muted-foreground">
                    {meta.rotulo}{item.destino ? ` · ${item.destino}` : ""}{item.motivo ? ` · ${item.motivo}` : ""}
                  </span>
                </li>
              );
            })}
          </ul>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" className="h-4 w-4" checked={substituir} data-testid="substituir-env"
              onChange={(e) => { setSubstituir(e.target.checked); void conferir(texto, e.target.checked); }} />
            Trocar também os valores que já estão guardados
          </label>
          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-4">
            <Button variant="ghost" onClick={fechar}>Cancelar</Button>
            <Button onClick={() => void aplicar()} disabled={!aplicaveis || ocupado} data-testid="aplicar-env">
              {ocupado ? "Aplicando…" : `Aplicar ${aplicaveis} variável(is)`}
            </Button>
          </div>
        </>
      )}
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
    </section>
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
