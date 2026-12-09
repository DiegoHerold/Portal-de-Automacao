"use client";

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { Ban, CheckCircle2, Pencil, Plus, Puzzle, Search, Trash2, X } from "lucide-react";

import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select, Textarea } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { ErroDaApi } from "@/lib/api";
import {
  apagarComponente,
  ARQUITETURAS,
  CAMINHO_DOS_COMPONENTES,
  criarComponente,
  descreverRegra,
  formularioDe,
  MAXIMO_DE_REGRAS,
  normalizarChave,
  PADRAO_MAXIMO,
  problemaNoComponente,
  rotuloDoTipoDeComponente,
  salvarComponente,
  TIPOS_DE_COMPONENTE,
  TIPOS_DE_REGRA,
  type Componente,
  type FormularioDeComponente,
  type TipoDeComponente,
  type TipoDeRegra,
} from "@/lib/componentes";
import { podeGerenciar } from "@/lib/permissions";
import { cn } from "@/lib/utils";

/*
 * Runtimes › Componentes (Fase 3, 09/12/2026): o que as automações pedem das máquinas e como achar no inventário.
 * O Portal Biason instala sozinho só o que é do Portal (hoje, o Python); o resto é "manual": faltando, a máquina fica
 * como Requer intervenção, com as instruções daqui. Componente pedido por versão publicada não se apaga: desativa-se.
 */

export function ComponentesManager() {
  const { user } = useAuth();
  const gerencia = podeGerenciar(user, "runtimes");
  const lista = useApi<Componente[]>(CAMINHO_DOS_COMPONENTES);
  const [busca, setBusca] = useState("");
  const [editando, setEditando] = useState<Componente | "novo" | null>(null);
  const [apagando, setApagando] = useState<Componente | null>(null);
  const [ativando, setAtivando] = useState<Componente | null>(null);
  const componentes = useMemo(() => {
    const t = busca.trim().toLowerCase();
    const todos = Array.isArray(lista.data) ? lista.data : [];
    return t ? todos.filter((c) => `${c.nome} ${c.chave} ${c.descricao ?? ""}`.toLowerCase().includes(t)) : todos;
  }, [lista.data, busca]);

  if (lista.error && !lista.data) return <ErrorState message={lista.error} onRetry={() => void lista.refetch()} />;

  return (
    <div className="space-y-5" data-testid="componentes">
      <p className="max-w-3xl text-muted-foreground">
        O que as automações pedem das máquinas (no <span className="font-mono text-sm">automation.yaml</span>) e como o Portal acha cada
        um no inventário. O Portal Biason instala sozinho só o que é do Portal; o resto alguém instala, com as instruções daqui.
      </p>
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center">
        <div className="relative max-w-md flex-1">
          <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
          <Input className="pl-9" placeholder="Buscar por nome ou chave" aria-label="Buscar componente" value={busca}
            onChange={(e) => setBusca(e.target.value)} />
        </div>
        {gerencia && (
          <Button className="sm:ml-auto" onClick={() => setEditando("novo")} data-testid="novo-componente">
            <Plus className="h-4 w-4" /> Novo componente
          </Button>
        )}
      </div>

      {lista.loading && !lista.data ? (
        <Skeleton className="h-64 rounded-xl" />
      ) : componentes.length === 0 ? (
        <EmptyState icon={Puzzle} title={busca ? "Nada com essa busca" : "Nenhum componente"}
          description={busca ? "Tente outro nome ou chave." : "Cadastre o que as automações pedem das máquinas, como o Excel ou um driver ODBC."} />
      ) : (
        <div className="overflow-x-auto rounded-xl border border-border bg-card shadow-sm">
          <table className="w-full min-w-[56rem] text-sm">
            <thead className="border-b border-border bg-muted/30 text-left text-xs uppercase tracking-wider text-muted-foreground">
              <tr>
                <th className="px-4 py-3">Componente</th>
                <th className="px-4 py-3">Tipo</th>
                <th className="px-4 py-3">Instalação</th>
                <th className="px-4 py-3">Como achar</th>
                <th className="px-4 py-3">Usado por</th>
                <th className="px-4 py-3">Situação</th>
                {gerencia && <th className="px-4 py-3" />}
              </tr>
            </thead>
            <tbody>
              {componentes.map((c) => (
                <tr key={c.chave} data-componente={c.chave} className="border-b border-border align-top last:border-0">
                  <td className="px-4 py-3">
                    <p className="text-base font-semibold text-titulo">{c.nome}</p>
                    <p className="font-mono text-xs text-muted-foreground">{c.chave}</p>
                    {c.descricao && <p className="mt-1 line-clamp-2 text-muted-foreground">{c.descricao}</p>}
                  </td>
                  <td className="px-4 py-3">{rotuloDoTipoDeComponente(c.tipo)}</td>
                  <td className="px-4 py-3">
                    {c.instalacao === "portal"
                      ? <Badge tone="primary">Portal{c.runtime_chave ? ` · ${c.runtime_chave}` : ""}</Badge>
                      : <Badge tone="outline">Manual</Badge>}
                    {c.precisa_admin && <p className="mt-1 text-xs text-muted-foreground">Precisa de administrador</p>}
                  </td>
                  <td className="px-4 py-3">
                    {(c.regras ?? []).length === 0 ? <span className="text-warning">Sem regras: não é conferido</span> : (
                      <ul className="space-y-0.5">{c.regras.map((r, i) => <li key={i} className="font-mono text-xs">{descreverRegra(r)}</li>)}</ul>
                    )}
                  </td>
                  <td className="px-4 py-3 tabular" data-testid="usado-por">
                    {c.usado_por > 0 ? `${c.usado_por} ${c.usado_por === 1 ? "versão" : "versões"}` : <span className="text-muted-foreground">Nenhuma</span>}
                  </td>
                  <td className="px-4 py-3">
                    <Badge tone={c.ativo ? "success" : "neutral"}>{c.ativo ? "Ativo" : "Desativado"}</Badge>
                  </td>
                  {gerencia && (
                    <td className="px-4 py-3">
                      <div className="flex justify-end gap-1">
                        <Icone rotulo={`Editar ${c.nome}`} onClick={() => setEditando(c)}><Pencil className="h-4 w-4" /></Icone>
                        {c.usado_por === 0 ? (
                          <Icone rotulo={`Apagar ${c.nome}`} perigo onClick={() => setApagando(c)}><Trash2 className="h-4 w-4" /></Icone>
                        ) : c.ativo ? (
                          <Icone rotulo={`Desativar ${c.nome}`} onClick={() => setAtivando(c)}><Ban className="h-4 w-4" /></Icone>
                        ) : (
                          <Icone rotulo={`Reativar ${c.nome}`} onClick={() => setAtivando(c)}><CheckCircle2 className="h-4 w-4" /></Icone>
                        )}
                      </div>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editando && (
        <FormularioDoComponente componente={editando === "novo" ? null : editando} fechar={() => setEditando(null)}
          salvo={() => { setEditando(null); void lista.refetch(); }} />
      )}
      {apagando && (
        <ApagarComponente componente={apagando} fechar={() => setApagando(null)}
          feito={() => { setApagando(null); void lista.refetch(); }}
          desativar={() => { setAtivando(apagando); setApagando(null); }} />
      )}
      {ativando && (
        <MudarAtivo componente={ativando} fechar={() => setAtivando(null)} feito={() => { setAtivando(null); void lista.refetch(); }} />
      )}
    </div>
  );
}

function Icone({ rotulo, onClick, perigo, children }: { rotulo: string; onClick: () => void; perigo?: boolean; children: ReactNode }) {
  return (
    <button type="button" aria-label={rotulo} title={rotulo} onClick={onClick}
      className={cn("rounded-md p-1.5 text-muted-foreground hover:bg-muted", perigo ? "hover:text-destructive" : "hover:text-foreground")}>
      {children}
    </button>
  );
}

/** Novo e Editar: todos os campos do componente. A chave não muda depois de criada. */
function FormularioDoComponente({ componente, fechar, salvo }: { componente: Componente | null; fechar: () => void; salvo: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [f, setF] = useState<FormularioDeComponente>(() => formularioDe(componente));
  const [chaveMexida, setChaveMexida] = useState(Boolean(componente));
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const problema = problemaNoComponente(f);
  const caixaDoErro = useRef<HTMLParagraphElement>(null);
  useEffect(() => { if (erro) caixaDoErro.current?.scrollIntoView({ block: "nearest" }); }, [erro]);
  const mudar = <K extends keyof FormularioDeComponente>(campo: K, valor: FormularioDeComponente[K]) => setF((x) => ({ ...x, [campo]: valor }));

  function mudarNome(nome: string) {
    setF((x) => ({ ...x, nome, chave: chaveMexida ? x.chave : normalizarChave(nome) }));
  }

  function mudarRegra(i: number, regra: Partial<{ tipo: TipoDeRegra; padrao: string }>) {
    setF((x) => ({ ...x, regras: x.regras.map((r, n) => (n === i ? { ...r, ...regra } : r)) }));
  }

  async function salvar() {
    setEnviando(true);
    setErro(null);
    try {
      if (componente) await salvarComponente(token, componente.chave, f);
      else await criarComponente(token, f);
      toast({ title: componente ? `${f.nome} salvo` : `${f.nome} cadastrado`, kind: "success" });
      salvo();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível salvar o componente.");
    } finally {
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} className="max-w-3xl" title={componente ? `Editar ${componente.nome}` : "Novo componente"}
      description="O que uma automação pede da máquina e como o Portal acha no inventário."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button onClick={() => void salvar()} disabled={enviando || !!problema} data-testid="salvar-componente">
          {enviando ? "Salvando…" : componente ? "Salvar" : "Cadastrar"}
        </Button>
      </>}>
      <div className="space-y-6" data-testid="formulario-do-componente">
        <div className="grid gap-4 sm:grid-cols-2">
          <Campo rotulo="Nome">
            <Input value={f.nome} onChange={(e) => mudarNome(e.target.value)} placeholder="Ex.: Microsoft Excel" aria-label="Nome" maxLength={120} />
          </Campo>
          <Campo rotulo="Chave" ajuda={componente ? "Não muda depois de criada." : "É o que o automation.yaml usa em programas."}>
            <Input value={f.chave} disabled={Boolean(componente)} aria-label="Chave" className="font-mono"
              onChange={(e) => { setChaveMexida(true); mudar("chave", normalizarChave(e.target.value)); }} placeholder="excel" />
          </Campo>
          <Campo rotulo="Tipo">
            <Select value={f.tipo} onChange={(e) => mudar("tipo", e.target.value as TipoDeComponente)} aria-label="Tipo">
              {TIPOS_DE_COMPONENTE.map((t) => <option key={t.tipo} value={t.tipo}>{t.nome}</option>)}
            </Select>
          </Campo>
          <Campo rotulo="Descrição" opcional>
            <Input value={f.descricao ?? ""} onChange={(e) => mudar("descricao", e.target.value)} aria-label="Descrição" />
          </Campo>
        </div>

        <fieldset className="space-y-3" data-testid="regras">
          <legend className="text-sm font-semibold text-titulo">Como achar na máquina</legend>
          <p className="text-sm text-muted-foreground">É achado se qualquer regra achar. Sem regras, o componente não é conferido e a máquina
            aparece como Requer intervenção.</p>
          {f.regras.map((r, i) => {
            const tipo = TIPOS_DE_REGRA.find((t) => t.tipo === r.tipo);
            return (
              <div key={i} className="space-y-1" data-regra={i}>
                <div className="flex flex-wrap gap-2">
                  <div className="w-52">
                    <Select value={r.tipo} aria-label={`Tipo da regra ${i + 1}`}
                      onChange={(e) => mudarRegra(i, { tipo: e.target.value as TipoDeRegra })}>
                      {TIPOS_DE_REGRA.map((t) => <option key={t.tipo} value={t.tipo}>{t.nome}</option>)}
                    </Select>
                  </div>
                  <Input className="min-w-[12rem] flex-1 font-mono" value={r.padrao} maxLength={PADRAO_MAXIMO} placeholder={tipo?.exemplo}
                    aria-label={`Padrão da regra ${i + 1}`} onChange={(e) => mudarRegra(i, { padrao: e.target.value })} />
                  <Button variant="ghost" size="icon" aria-label={`Tirar a regra ${i + 1}`}
                    onClick={() => mudar("regras", f.regras.filter((_, n) => n !== i))}><X className="h-4 w-4" /></Button>
                </div>
                {tipo && <p className="text-sm text-muted-foreground">{tipo.ajuda}</p>}
              </div>
            );
          })}
          {f.regras.length < MAXIMO_DE_REGRAS && (
            <Button variant="outline" size="sm" onClick={() => mudar("regras", [...f.regras, { tipo: "executavel", padrao: "" }])}>
              <Plus className="h-4 w-4" /> Acrescentar regra
            </Button>
          )}
        </fieldset>

        <fieldset className="space-y-3">
          <legend className="text-sm font-semibold text-titulo">Instalação</legend>
          <div className="grid gap-2 sm:grid-cols-2">
            {([["manual", "Manual", "Alguém instala na máquina. Faltando, ela fica como Requer intervenção."],
              ["portal", "Portal Biason instala", "Só o que é portátil e assinado pelo Portal (hoje, o Python de Runtimes)."]] as const).map(([v, nome, explica]) => (
              <label key={v} className={cn("flex cursor-pointer gap-3 rounded-lg border p-3",
                f.instalacao === v ? "border-primary bg-primary/5 ring-1 ring-primary/30" : "border-border hover:bg-muted/40")}>
                <input type="radio" name="instalacao" className="mt-1 h-4 w-4" checked={f.instalacao === v} aria-label={nome}
                  onChange={() => mudar("instalacao", v)} />
                <span><span className="block font-semibold text-titulo">{nome}</span><span className="block text-sm text-muted-foreground">{explica}</span></span>
              </label>
            ))}
          </div>
          {f.instalacao === "portal" && (
            <Campo rotulo="Runtime que o Portal instala" ajuda="A chave do runtime em Runtimes (ex.: python).">
              <Input value={f.runtime_chave ?? ""} onChange={(e) => mudar("runtime_chave", e.target.value)} aria-label="Runtime que o Portal instala"
                className="font-mono" />
            </Campo>
          )}
          <Campo rotulo="Instruções" opcional ajuda="O que fazer quando falta. Aparece na intervenção da máquina.">
            <Textarea rows={3} value={f.instrucoes ?? ""} onChange={(e) => mudar("instrucoes", e.target.value)} aria-label="Instruções" />
          </Campo>
          <div className="grid gap-4 sm:grid-cols-3">
            <Campo rotulo="Origem oficial" opcional>
              <Input value={f.origem_oficial ?? ""} onChange={(e) => mudar("origem_oficial", e.target.value)} aria-label="Origem oficial"
                placeholder="https://" />
            </Campo>
            <Campo rotulo="Licença" opcional>
              <Input value={f.licenca ?? ""} onChange={(e) => mudar("licenca", e.target.value)} aria-label="Licença" />
            </Campo>
            <Campo rotulo="Atualização" opcional>
              <Input value={f.politica_de_atualizacao ?? ""} onChange={(e) => mudar("politica_de_atualizacao", e.target.value)}
                aria-label="Política de atualização" />
            </Campo>
          </div>
          <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
            <Marcar rotulo="Precisa de administrador para instalar" valor={f.precisa_admin} mudar={(v) => mudar("precisa_admin", v)} />
            <Marcar rotulo="Precisa reiniciar depois" valor={f.precisa_reiniciar} mudar={(v) => mudar("precisa_reiniciar", v)} />
          </div>
        </fieldset>

        <fieldset className="space-y-2">
          <legend className="text-sm font-semibold text-titulo">Onde roda</legend>
          <p className="text-sm text-muted-foreground">Sistema: {f.sistemas.map((s) => (s === "windows" ? "Windows" : s)).join(", ")}</p>
          <div className="flex flex-wrap gap-x-6 gap-y-2 text-sm">
            {ARQUITETURAS.map((a) => (
              <Marcar key={a} rotulo={a} valor={f.arquiteturas.includes(a)}
                mudar={(v) => mudar("arquiteturas", v ? [...f.arquiteturas, a] : f.arquiteturas.filter((x) => x !== a))} />
            ))}
          </div>
        </fieldset>

        <Marcar rotulo="Ativo" valor={f.ativo} mudar={(v) => mudar("ativo", v)} />

        {problema && <p className="text-sm text-warning" data-testid="problema-do-componente">{problema}</p>}
        {/* O motivo do Portal (422) fica perto do botão, onde a pessoa está olhando. */}
        {erro && <p ref={caixaDoErro} role="alert" className="rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive"
          data-testid="erro-do-componente">{erro}</p>}
      </div>
    </Modal>
  );
}

function Campo({ rotulo, ajuda, opcional, children }: { rotulo: string; ajuda?: string; opcional?: boolean; children: ReactNode }) {
  return (
    <label className="block space-y-1.5">
      <span className="text-sm font-semibold text-titulo">{rotulo}{opcional && <span className="font-normal text-muted-foreground"> (opcional)</span>}</span>
      {children}
      {ajuda && <span className="block text-sm text-muted-foreground">{ajuda}</span>}
    </label>
  );
}

function Marcar({ rotulo, valor, mudar }: { rotulo: string; valor: boolean; mudar: (v: boolean) => void }) {
  return (
    <label className="flex items-center gap-2 text-sm">
      <input type="checkbox" className="h-4 w-4" checked={valor} onChange={(e) => mudar(e.target.checked)} />
      {rotulo}
    </label>
  );
}

/** Apagar só sem versão publicada que peça. 409 (alguém publicou no meio): oferece desativar. */
function ApagarComponente({ componente: c, fechar, feito, desativar }: {
  componente: Componente; fechar: () => void; feito: () => void; desativar: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<{ texto: string; emUso: boolean } | null>(null);

  async function apagar() {
    setEnviando(true);
    setErro(null);
    try {
      await apagarComponente(token, c.chave);
      toast({ title: `${c.nome} apagado`, kind: "success" });
      feito();
    } catch (e) {
      setErro({ texto: e instanceof Error ? e.message : "Não foi possível apagar.", emUso: e instanceof ErroDaApi && e.status === 409 });
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={`Apagar ${c.nome}?`}
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        {erro?.emUso
          ? <Button onClick={desativar}>Desativar em vez disso</Button>
          : <Button variant="destructive" onClick={() => void apagar()} disabled={enviando}>{enviando ? "Apagando…" : "Apagar"}</Button>}
      </>}>
      <div className="space-y-3" data-testid="apagar-componente">
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          <li>O componente <span className="font-mono">{c.chave}</span> sai do catálogo.</li>
          <li>Nenhuma versão publicada pede ele hoje.</li>
          <li>Se uma versão nova pedir <span className="font-mono">{c.chave}</span>, ele fica sem regras: as máquinas aparecem como Requer
            intervenção até alguém cadastrar de novo.</li>
        </ul>
        {erro && <p role="alert" className="text-sm text-destructive">{erro.texto}</p>}
      </div>
    </Modal>
  );
}

/** Desativar (pedido por versão publicada) ou reativar: manda o componente inteiro com ``ativo`` trocado. */
function MudarAtivo({ componente: c, fechar, feito }: { componente: Componente; fechar: () => void; feito: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const ativar = !c.ativo;

  async function confirmar() {
    setEnviando(true);
    setErro(null);
    try {
      await salvarComponente(token, c.chave, { ...formularioDe(c), ativo: ativar });
      toast({ title: ativar ? `${c.nome} reativado` : `${c.nome} desativado`, kind: "success" });
      feito();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível salvar.");
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={ativar ? `Reativar ${c.nome}?` : `Desativar ${c.nome}?`}
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button onClick={() => void confirmar()} disabled={enviando}>{enviando ? "Salvando…" : ativar ? "Reativar" : "Desativar"}</Button>
      </>}>
      <div className="space-y-3" data-testid="mudar-ativo">
        {ativar ? (
          <p className="text-sm">O componente volta a valer no catálogo, com as mesmas regras.</p>
        ) : (
          <ul className="list-disc space-y-1.5 pl-5 text-sm">
            <li>{c.usado_por} {c.usado_por === 1 ? "versão publicada pede" : "versões publicadas pedem"} este componente: por isso ele não se apaga.</li>
            <li>Ele fica no catálogo como Desativado, com as regras guardadas.</li>
            <li>Dá para reativar depois, pelo mesmo botão.</li>
          </ul>
        )}
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </Modal>
  );
}
