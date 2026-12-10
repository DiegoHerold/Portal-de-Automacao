"use client";

import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, ChevronDown, Monitor, PackageOpen, SlidersHorizontal } from "lucide-react";

import { CampoDaConfiguracaoEditavel } from "@/components/configuracao/campo-da-configuracao";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import {
  caminhoDaConfiguracao,
  chavesDaMaquina,
  errosDosCampos,
  formularioDe,
  herancaNaMaquina,
  herancaNoGeral,
  obrigatoriosSemValor,
  paraEnviar,
  salvarDaMaquina,
  salvarGeral,
  temValor,
  tirarDaMaquina,
  valorEscrito,
  type CampoDaConfiguracao,
  type ConfiguracaoDaAutomacao,
  type ConfiguracaoDaMaquina,
  type ValorNoFormulario,
  type ValoresGravados,
} from "@/lib/configuracao";
import { podeGerenciar } from "@/lib/permissions";
import type { PublicacaoDaAutomacao } from "@/lib/publicacao";
import { haQuanto } from "@/lib/tempo";
import { cn } from "@/lib/utils";

/*
 * Aba Configuração da automação (Fase 4, 10/12/2026): os campos que a versão publicada mais nova declara em
 * ``configuracao`` (automation.yaml), com o valor geral e, por máquina, só o que ela muda. O Portal Biason aplica na
 * implantação; mudou, as máquinas refazem configuração, testes e registro. Quem muda é quem distribui (publicar
 * versões desta automação + Máquinas em Gerenciar); os outros só veem.
 */

type Formulario = Record<string, ValorNoFormulario>;

const igual = (a: Formulario, b: Formulario) => JSON.stringify(a) === JSON.stringify(b);

/** Tira o erro do campo que a pessoa acabou de mudar. */
function semChave(erros: Record<string, string>, chave: string): Record<string, string> {
  return Object.fromEntries(Object.entries(erros).filter(([k]) => k !== chave));
}

function quemEQuando(v: ValoresGravados | null | undefined): string | null {
  if (!v?.atualizado_em) return null;
  return `${v.atualizado_por ? `${v.atualizado_por} mudou ` : "Mudou "}${haQuanto(v.atualizado_em)}`;
}

export function ConfiguracaoDaAutomacaoView({ id }: { id: string }) {
  const { user } = useAuth();
  const config = useApi<ConfiguracaoDaAutomacao>(caminhoDaConfiguracao(id));
  const gestorDeMaquinas = podeGerenciar(user, "maquinas");
  const publicacao = useApi<PublicacaoDaAutomacao>(gestorDeMaquinas ? `/publicacao/automacoes/${id}` : null);
  const podeEditar = gestorDeMaquinas && Boolean(publicacao.data?.pode_publicar);
  const c = config.data;

  if (config.error && !c) return <ErrorState message={config.error} onRetry={() => void config.refetch()} />;
  if (!c) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-80 rounded-lg" />
        <Skeleton className="h-64 rounded-xl" />
      </div>
    );
  }

  const campos = c.campos ?? [];
  return (
    <div className="space-y-8" data-testid="configuracao" data-pode-editar={podeEditar ? "sim" : "nao"}>
      <div className="space-y-1.5">
        <h2 className="titulo-condensado text-2xl">Configuração</h2>
        {c.versao ? (
          <p className="text-base text-muted-foreground" data-testid="versao-da-configuracao">
            Os campos da <b className="text-foreground">v{c.versao.versao}</b>, a versão publicada mais nova. O Portal Biason de cada
            máquina aplica estes valores ao instalar; quando mudam, a máquina refaz a configuração e os testes.
          </p>
        ) : null}
        {!podeEditar && user && (c.versao && campos.length > 0) && (
          <p className="text-sm text-muted-foreground" data-testid="so-ver">
            Só quem distribui versões desta automação (publicar versões e Máquinas em Gerenciar) muda a configuração.
          </p>
        )}
      </div>

      {!c.versao ? (
        <EmptyState icon={PackageOpen} title="Nenhuma versão publicada"
          description="A configuração vem dos campos que a versão declara. Publique uma versão para configurar." />
      ) : campos.length === 0 ? (
        <EmptyState icon={SlidersHorizontal} title="Esta versão não pede configuração"
          description={`O automation.yaml da v${c.versao.versao} não declara campos em configuracao.`} />
      ) : (
        <>
          <Geral id={id} c={c} podeEditar={podeEditar} trocar={(nova) => (nova ? config.mutate(nova) : void config.refetch())} />
          <PorMaquina id={id} c={c} podeEditar={podeEditar} trocar={(nova) => (nova ? config.mutate(nova) : void config.refetch())} />
        </>
      )}
    </div>
  );
}

// ---- Geral ----

function Geral({ id, c, podeEditar, trocar }: {
  id: string; c: ConfiguracaoDaAutomacao; podeEditar: boolean; trocar: (nova: ConfiguracaoDaAutomacao | undefined) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const campos = c.campos;
  const inicial = useMemo(() => formularioDe(campos, c.geral?.valores), [campos, c.geral]);
  const [form, setForm] = useState<Formulario>(inicial);
  const [erros, setErros] = useState<Record<string, string>>({});
  const [erroGeral, setErroGeral] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  useEffect(() => { setForm(inicial); setErros({}); setErroGeral(null); }, [inicial]);
  const mudou = !igual(form, inicial);
  const faltando = obrigatoriosSemValor(campos, c.geral?.valores);
  const quando = quemEQuando(c.geral);

  async function salvar() {
    const { valores, erros: locais } = paraEnviar(campos, form);
    if (Object.keys(locais).length) { setErros(locais); setErroGeral("Confira os campos destacados."); return; }
    setSalvando(true);
    setErros({});
    setErroGeral(null);
    try {
      trocar(await salvarGeral(token, id, valores));
      toast({ title: "Configuração geral salva", description: "As máquinas recebem a mudança e refazem a configuração e os testes.", kind: "success" });
    } catch (e) {
      const porCampo = errosDosCampos(e);
      setErros(porCampo);
      setErroGeral(Object.keys(porCampo).length ? "Confira os campos destacados." : e instanceof Error ? e.message : "Não foi possível salvar.");
    } finally {
      setSalvando(false);
    }
  }

  return (
    <section className="rounded-xl border border-border bg-card shadow-sm" data-testid="configuracao-geral">
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-border p-5">
        <div>
          <h3 className="titulo-condensado text-xl">Geral</h3>
          <p className="mt-0.5 text-sm text-muted-foreground">Vale para todas as máquinas, menos o que cada uma muda.</p>
        </div>
        {quando && <p className="text-sm text-muted-foreground" data-testid="atualizado">{quando}</p>}
      </div>
      <div className="space-y-5 p-5">
        {faltando.length > 0 && (
          <p role="status" className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm" data-testid="faltando-no-geral">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
            <span>
              <b>Falta preencher:</b> {faltando.map((f) => f.rotulo).join(", ")}. Sem valor nem padrão, as máquinas ficam
              aguardando configuração (a máquina pode ter o próprio valor, em Por máquina).
            </span>
          </p>
        )}
        {podeEditar ? (
          <>
            <div className="grid gap-x-6 gap-y-5 sm:grid-cols-2">
              {campos.map((campo) => (
                <CampoDaConfiguracaoEditavel key={campo.chave} prefixo="geral" campo={campo} valor={form[campo.chave] ?? null}
                  heranca={herancaNoGeral(campo)} erro={erros[campo.chave]}
                  mudar={(v) => { setForm((f) => ({ ...f, [campo.chave]: v })); setErros((e) => semChave(e, campo.chave)); }} />
              ))}
            </div>
            <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
              {erroGeral && <p role="alert" className="mr-auto text-sm text-destructive" data-testid="erro-geral">{erroGeral}</p>}
              <Button variant="ghost" onClick={() => { setForm(inicial); setErros({}); setErroGeral(null); }} disabled={!mudou || salvando}>Desfazer</Button>
              <Button onClick={() => void salvar()} disabled={!mudou || salvando} data-testid="salvar-geral">
                {salvando ? "Salvando…" : "Salvar"}
              </Button>
            </div>
          </>
        ) : (
          <ValoresParaLer campos={campos} valores={c.geral?.valores} heranca={(campo) => herancaNoGeral(campo)} />
        )}
      </div>
    </section>
  );
}

/** Quem só vê: o rótulo e o valor, ou o que vale quando não tem. */
function ValoresParaLer({ campos, valores, heranca }: {
  campos: CampoDaConfiguracao[];
  valores: Record<string, unknown> | null | undefined;
  heranca: (campo: CampoDaConfiguracao) => ReturnType<typeof herancaNoGeral>;
}) {
  return (
    <dl className="grid gap-x-6 gap-y-4 sm:grid-cols-2" data-testid="valores">
      {campos.map((campo) => {
        const valor = valores?.[campo.chave];
        const h = heranca(campo);
        return (
          <div key={campo.chave} data-campo={campo.chave}>
            <dt className="text-sm text-muted-foreground">{campo.rotulo}{campo.obrigatorio ? " (obrigatório)" : ""}</dt>
            <dd className="mt-0.5 break-words text-base font-medium text-titulo">
              {temValor(valor) ? valorEscrito(campo, valor) : (
                <span className="font-normal text-muted-foreground">
                  {h ? `${h.origem === "geral" ? "Usa o geral" : "Usa o padrão"}: ${h.texto}` : "Sem valor"}
                </span>
              )}
            </dd>
          </div>
        );
      })}
    </dl>
  );
}

// ---- Por máquina ----

function PorMaquina({ id, c, podeEditar, trocar }: {
  id: string; c: ConfiguracaoDaAutomacao; podeEditar: boolean; trocar: (nova: ConfiguracaoDaAutomacao | undefined) => void;
}) {
  const [aberta, setAberta] = useState<string | null>(null);
  const maquinas = [...(c.maquinas ?? [])].sort((a, b) => a.nome.localeCompare(b.nome, "pt-BR"));
  return (
    <section className="space-y-3" data-testid="configuracao-por-maquina">
      <div>
        <h3 className="titulo-condensado text-xl">Por máquina</h3>
        <p className="text-sm text-muted-foreground">Só o que a máquina muda. O resto usa o geral.</p>
      </div>
      {maquinas.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border px-6 py-8 text-center text-muted-foreground">
          Nenhuma máquina tem esta automação ainda. Ela aparece aqui quando receber uma versão.
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm">
          {maquinas.map((m) => (
            <LinhaDaMaquina key={m.maquina_id} id={id} c={c} m={m} podeEditar={podeEditar} aberta={aberta === m.maquina_id}
              abrir={() => setAberta((a) => (a === m.maquina_id ? null : m.maquina_id))} fechar={() => setAberta(null)} trocar={trocar} />
          ))}
        </ul>
      )}
    </section>
  );
}

function LinhaDaMaquina({ id, c, m, podeEditar, aberta, abrir, fechar, trocar }: {
  id: string; c: ConfiguracaoDaAutomacao; m: ConfiguracaoDaMaquina; podeEditar: boolean; aberta: boolean;
  abrir: () => void; fechar: () => void; trocar: (nova: ConfiguracaoDaAutomacao | undefined) => void;
}) {
  const campos = c.campos;
  const muda = chavesDaMaquina(m);
  const rotulos = muda.map((k) => campos.find((x) => x.chave === k)?.rotulo ?? k);
  const faltando = obrigatoriosSemValor(campos, c.geral?.valores, m.valores);
  const quando = quemEQuando(m);
  return (
    <li className="px-5 py-4" data-maquina={m.nome}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="flex min-w-[10rem] items-center gap-2">
          <Monitor className="h-4 w-4 text-muted-foreground" aria-hidden />
          <span className="text-lg font-semibold text-titulo">{m.nome}</span>
        </p>
        <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2" data-testid="o-que-muda">
          {muda.length === 0 ? <span className="text-muted-foreground">Usa o geral em tudo</span> : (
            <>
              <span className="text-muted-foreground">Muda:</span>
              {rotulos.map((r) => <Badge key={r} tone="primary">{r}</Badge>)}
            </>
          )}
          {faltando.length > 0 && (
            <Badge tone="warning" data-testid="faltando-na-maquina">Falta: {faltando.map((f) => f.rotulo).join(", ")}</Badge>
          )}
        </div>
        {quando && <span className="text-sm text-muted-foreground">{quando}</span>}
        {podeEditar ? (
          <Button size="sm" variant="outline" onClick={abrir} aria-expanded={aberta} aria-label={`Mudar a configuração em ${m.nome}`}>
            {muda.length ? "Editar" : "Mudar nesta máquina"}
            <ChevronDown className={cn("h-4 w-4 transition-transform", aberta && "rotate-180")} aria-hidden />
          </Button>
        ) : muda.length > 0 && (
          <button type="button" onClick={abrir} aria-expanded={aberta} className="flex items-center gap-1 text-sm font-medium text-primary hover:underline">
            Ver os valores <ChevronDown className={cn("h-4 w-4 transition-transform", aberta && "rotate-180")} aria-hidden />
          </button>
        )}
      </div>
      {aberta && (podeEditar
        ? <EditarDaMaquina id={id} c={c} m={m} fechar={fechar} trocar={trocar} />
        : (
          <div className="mt-4 rounded-lg border border-border p-4">
            <ValoresParaLer campos={campos.filter((x) => muda.includes(x.chave))} valores={m.valores}
              heranca={(campo) => herancaNaMaquina(campo, c.geral?.valores)} />
          </div>
        ))}
    </li>
  );
}

function EditarDaMaquina({ id, c, m, fechar, trocar }: {
  id: string; c: ConfiguracaoDaAutomacao; m: ConfiguracaoDaMaquina; fechar: () => void;
  trocar: (nova: ConfiguracaoDaAutomacao | undefined) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const campos = c.campos;
  const inicial = useMemo(() => formularioDe(campos, m.valores), [campos, m.valores]);
  const [form, setForm] = useState<Formulario>(inicial);
  const [erros, setErros] = useState<Record<string, string>>({});
  const [erroGeral, setErroGeral] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  const mudou = !igual(form, inicial);
  const temProprio = chavesDaMaquina(m).length > 0;

  async function rodar(acao: () => Promise<ConfiguracaoDaAutomacao | undefined>, aviso: string) {
    setSalvando(true);
    setErros({});
    setErroGeral(null);
    try {
      trocar(await acao());
      toast({ title: aviso, description: `${m.nome} recebe a mudança e refaz a configuração e os testes.`, kind: "success" });
      fechar();
    } catch (e) {
      const porCampo = errosDosCampos(e);
      setErros(porCampo);
      setErroGeral(Object.keys(porCampo).length ? "Confira os campos destacados." : e instanceof Error ? e.message : "Não foi possível salvar.");
      setSalvando(false);
    }
  }

  function salvar() {
    const { valores, erros: locais } = paraEnviar(campos, form);
    if (Object.keys(locais).length) { setErros(locais); setErroGeral("Confira os campos destacados."); return; }
    void rodar(() => salvarDaMaquina(token, id, m.maquina_id, valores), `Configuração de ${m.nome} salva`);
  }

  return (
    <div className="mt-4 space-y-5 rounded-lg border border-border bg-muted/20 p-4" data-testid="editar-da-maquina">
      <p className="text-sm text-muted-foreground">Deixe vazio para usar o geral. Só o que tiver valor aqui vale nesta máquina.</p>
      <div className="grid gap-x-6 gap-y-5 sm:grid-cols-2">
        {campos.map((campo) => (
          <CampoDaConfiguracaoEditavel key={campo.chave} prefixo={`maquina-${m.maquina_id}`} campo={campo} valor={form[campo.chave] ?? null}
            heranca={herancaNaMaquina(campo, c.geral?.valores)} erro={erros[campo.chave]}
            mudar={(v) => { setForm((f) => ({ ...f, [campo.chave]: v })); setErros((e) => semChave(e, campo.chave)); }} />
        ))}
      </div>
      <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
        {erroGeral && <p role="alert" className="mr-auto text-sm text-destructive" data-testid="erro-geral">{erroGeral}</p>}
        {temProprio && (
          <Button variant="outline" disabled={salvando} data-testid="usar-o-geral"
            onClick={() => void rodar(() => tirarDaMaquina(token, id, m.maquina_id), `${m.nome} voltou a usar o geral`)}>
            Usar o geral em tudo
          </Button>
        )}
        <Button variant="ghost" onClick={fechar} disabled={salvando}>Cancelar</Button>
        <Button onClick={salvar} disabled={!mudou || salvando} data-testid="salvar-da-maquina">{salvando ? "Salvando…" : "Salvar"}</Button>
      </div>
    </div>
  );
}
