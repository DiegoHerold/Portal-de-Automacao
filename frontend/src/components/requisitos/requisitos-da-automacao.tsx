"use client";

import { useEffect, useMemo, useState } from "react";
import { AlertTriangle, CheckCircle2, ChevronDown, KeyRound, Monitor, PackageOpen, ShieldCheck, Variable, Waypoints } from "lucide-react";

import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { Novidades, VariaveisAcrescentadas } from "@/components/requisitos/env-e-variaveis";
import { FormularioDoAmbiente } from "@/components/requisitos/formulario-do-ambiente";
import type { Segredo } from "@/components/secrets/secrets-manager";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { podeGerenciar } from "@/lib/permissions";
import type { PublicacaoDaAutomacao } from "@/lib/publicacao";
import {
  campoObrigatorio,
  caminhoDosRequisitos,
  frasesDoQueFalta,
  rotuloDoCampo,
  salvarRequisitos,
  variavelDoCampo,
  type Decisoes,
  type FonteDaVariavel,
  type VariavelDoPlano,
  type RequisitosDaAutomacao,
  type SegredoDoPlano,
  type SituacaoDoSegredo,
} from "@/lib/requisitos";
import { cn } from "@/lib/utils";

/*
 * Aba Requisitos da automação (Agent 0.5.0, 10/12/2026): as variáveis de ambiente e os segredos que a versão publicada
 * mais nova usa, achados pelo Portal no pacote. A pessoa só preenche os valores; ficam no cofre (Segredos), ligados à
 * automação, e o Portal Biason de cada máquina pede na hora dos testes e da execução. Faltando valor obrigatório, o
 * Executar é recusado dizendo o quê, e a máquina fica "Aguardando configuração". Valor por máquina vale por cima do geral.
 * Contrato 1.3 (ADR-071): em "De onde vem cada valor" a pessoa escolhe a fonte de cada variável declarada (digitar, um
 * campo de um segredo que existe ou de um novo, o padrão); a de escopo "máquina" se preenche em Por máquina.
 * 12/12/2026: importar um .env (prévia antes de gravar) e acrescentar variáveis que o pacote não declara; numa versão
 * nova, o aviso diz só o que mudou. É o mesmo componente do passo "ENV e segredos" do assistente de publicação.
 */

type Formulario = Record<string, Record<string, string>>;

export function RequisitosDaAutomacaoView({ id }: { id: string }) {
  const { user } = useAuth();
  const req = useApi<RequisitosDaAutomacao>(caminhoDosRequisitos(id));
  const gestorDeSegredos = podeGerenciar(user, "segredos");
  const publicacao = useApi<PublicacaoDaAutomacao>(gestorDeSegredos ? `/publicacao/automacoes/${id}` : null);
  const podeEditar = gestorDeSegredos && Boolean(publicacao.data?.pode_publicar);
  const r = req.data;

  if (req.error && !r) return <ErrorState message={req.error} onRetry={() => void req.refetch()} />;
  if (!r) {
    return (
      <div className="space-y-6">
        <Skeleton className="h-10 w-80 rounded-lg" />
        <Skeleton className="h-64 rounded-xl" />
      </div>
    );
  }

  const trocar = (novo: RequisitosDaAutomacao | undefined) => (novo ? req.mutate(novo) : void req.refetch());
  const emUso = r.plano.segredos.filter((s) => s.usar);
  return (
    <div className="space-y-8" data-testid="requisitos" data-pode-editar={podeEditar ? "sim" : "nao"}>
      <div className="space-y-2">
        <h2 className="titulo-condensado text-2xl">Requisitos</h2>
        {r.versao && (
          <p className="text-base text-muted-foreground">
            O que a <b className="text-foreground">v{r.versao.versao}</b> usa para rodar, achado no pacote. Preencha só os valores: ficam
            guardados no cofre do Portal, e o Portal Biason de cada máquina entrega à automação na hora dos testes e da execução.
          </p>
        )}
        {!podeEditar && user && emUso.length > 0 && (
          <p className="text-sm text-muted-foreground" data-testid="so-ver">
            Só quem publica versões desta automação e gerencia segredos preenche os valores.
          </p>
        )}
      </div>

      {!r.versao ? (
        <EmptyState icon={PackageOpen} title="Nenhuma versão publicada" description="Os requisitos vêm do pacote. Publique uma versão." />
      ) : (
        <>
          {!r.analisada && emUso.length === 0 && (
            <EmptyState icon={PackageOpen} title="Versão publicada antes da análise de requisitos"
              description={r.erro_da_analise ?? "Publique a versão de novo (o mesmo pacote serve) para o Portal achar as variáveis e os segredos que ela usa."} />
          )}
          {emUso.length > 0 && <Situacao r={r} />}
          <Novidades r={r} />
          <FormularioDoAmbiente id={id} r={r} podeEditar={podeEditar} trocar={trocar} />
          {emUso.length > 0 && <PorMaquina id={id} r={r} podeEditar={podeEditar} trocar={trocar} />}
          <details className="group rounded-xl border border-border bg-card px-5 py-4" data-testid="mais-opcoes">
            <summary className="flex cursor-pointer list-none items-center gap-2 text-base font-medium">
              <ChevronDown className="h-4 w-4 transition-transform group-open:rotate-180" aria-hidden />
              Mais opções: de onde vem cada valor, variáveis acrescentadas e as que ficam fora
            </summary>
            <div className="mt-4 space-y-6">
              {emUso.length > 0 && <FontesDasVariaveis id={id} r={r} podeEditar={podeEditar} trocar={trocar} />}
              <VariaveisAcrescentadas id={id} r={r} podeEditar={podeEditar} trocar={trocar} />
              {emUso.length > 0 && <NaoUsados id={id} r={r} podeEditar={podeEditar} trocar={trocar} />}
            </div>
          </details>
        </>
      )}
      <Avisos r={r} />
    </div>
  );
}

function Situacao({ r }: { r: RequisitosDaAutomacao }) {
  if (r.pronto) {
    return (
      <p role="status" className="flex items-center gap-2 rounded-lg border border-success/40 bg-success/10 p-3 text-base" data-testid="pronto">
        <CheckCircle2 className="h-5 w-5 shrink-0 text-success" aria-hidden />
        Tudo preenchido: a automação pode executar.
      </p>
    );
  }
  return (
    <p role="status" className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-base" data-testid="faltando">
      <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-warning" aria-hidden />
      <span>
        <b>Falta preencher:</b>{" "}
        {[frasesDoQueFalta(r.faltando), ...r.maquinas.filter((m) => m.faltando.length).map((m) => `em ${m.nome}, ${frasesDoQueFalta(m.faltando)}`)]
          .filter(Boolean).join("; ")}. Sem isso, o Executar é recusado e as máquinas ficam aguardando.
      </span>
    </p>
  );
}

// ---- Um segredo (o próprio da automação ou um acesso que ela pede) ----

function CartaoDoSegredo({ id, r, s, podeEditar, trocar, maquina }: {
  id: string; r: RequisitosDaAutomacao; s: SegredoDoPlano; podeEditar: boolean;
  trocar: (novo: RequisitosDaAutomacao | undefined) => void; maquina?: { id: string; nome: string; propria?: SituacaoDoSegredo };
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const situacao: SituacaoDoSegredo = (maquina ? maquina.propria : r.segredos[s.chave]) ?? { existe: false, com_valor: [], visiveis: {} };
  const geral = r.segredos[s.chave];
  // Pelo conteúdo, não pelo objeto: salvar outro cartão traz uma resposta nova e não pode apagar o que se digitou aqui.
  const chaveDoInicial = JSON.stringify([s.campos, situacao.visiveis ?? {}, situacao.com_valor]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const inicial = useMemo(() => Object.fromEntries(s.campos.map((c) => [c.nome, c.oculto ? "" : situacao.visiveis?.[c.nome] ?? ""])),
    [chaveDoInicial]);
  const [form, setForm] = useState<Record<string, string>>(inicial);
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  useEffect(() => { setForm(inicial); setErro(null); }, [inicial]);
  const mudados = Object.fromEntries(Object.entries(form).filter(([k, v]) => v !== "" && v !== inicial[k]));
  const titulo = s.proprio ? "Variáveis da automação" : `Acesso ${s.nome}`;

  async function salvar(extra?: { decisoes?: Decisoes }) {
    setSalvando(true);
    setErro(null);
    try {
      trocar(await salvarRequisitos(token, id, {
        ...(Object.keys(mudados).length ? { valores: { [s.chave]: mudados } } : {}),
        ...(maquina ? { maquina_id: maquina.id } : {}),
        ...(extra ?? {}),
      }));
      toast({ title: extra?.decisoes ? "Requisitos atualizados" : "Valores salvos",
        description: "As máquinas recebem a mudança e refazem os testes de prontidão.", kind: "success" });
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível salvar.");
    } finally {
      setSalvando(false);
    }
  }

  function naoUsar() {
    void salvar({ decisoes: { ...r.decisoes, segredos: { ...(r.decisoes.segredos ?? {}), [s.chave]: { usar: false } } } });
  }

  return (
    <section className={cn("rounded-xl border border-border bg-card shadow-sm", maquina && "shadow-none")} data-testid="segredo" data-chave={s.chave}>
      <div className="flex flex-wrap items-end justify-between gap-3 border-b border-border p-5">
        <div className="space-y-0.5">
          <h3 className="flex items-center gap-2 titulo-condensado text-xl">
            {s.proprio ? <Variable className="h-5 w-5 text-muted-foreground" aria-hidden /> : <KeyRound className="h-5 w-5 text-muted-foreground" aria-hidden />}
            {titulo}
            {!s.obrigatorio && <Badge tone="neutral">opcional</Badge>}
          </h3>
          <p className="text-sm text-muted-foreground">
            {s.proprio
              ? "Cada uma vai para a variável de ambiente com o mesmo nome. As sensíveis ficam ocultas e viram *** nos logs."
              : `Guardado em Segredos como ${s.chave}; a automação pede pelo SDK e recebe também nas variáveis indicadas.`}
          </p>
        </div>
        {!s.proprio && !s.obrigatorio && podeEditar && !maquina && (
          <Button size="sm" variant="ghost" onClick={naoUsar} disabled={salvando}>Não usar</Button>
        )}
      </div>
      <div className="space-y-4 p-5">
        <ul className="grid gap-x-6 gap-y-5 sm:grid-cols-2">
          {s.campos.map((c) => {
            const { titulo: rotulo, detalhe } = rotuloDoCampo(r, s, c.nome);
            const temValor = situacao.com_valor.includes(c.nome);
            const doGeral = maquina && geral?.com_valor.includes(c.nome);
            const obrigatorio = campoObrigatorio(r, s, c.nome);
            const idDoCampo = `req-${maquina?.id ?? "geral"}-${s.chave}-${c.nome}`;
            const variavel = variavelDoCampo(r, s, c.nome);
            const daMaquina = variavel?.escopo === "maquina";
            if (daMaquina && !maquina) {
              return (
                <li key={c.nome} className="space-y-1.5" data-campo={c.nome}>
                  <p className="flex flex-wrap items-center gap-2 text-sm font-medium text-titulo">
                    <span className="font-mono">{rotulo}</span><Badge tone="primary">um valor por máquina</Badge>
                  </p>
                  <p className="text-sm text-muted-foreground">Preencha em Por máquina, logo abaixo.</p>
                </li>
              );
            }
            return (
              <li key={c.nome} className="space-y-1.5" data-campo={c.nome}>
                <label htmlFor={idDoCampo} className="flex flex-wrap items-center gap-2 text-sm font-medium text-titulo">
                  <span className="font-mono">{rotulo}</span>
                  {obrigatorio ? <Badge tone="outline">obrigatório</Badge> : <Badge tone="neutral">opcional</Badge>}
                  {temValor ? <Badge tone="success">com valor</Badge> : doGeral && !daMaquina ? <Badge tone="neutral">usa o geral</Badge>
                    : variavel?.padrao != null ? <Badge tone="neutral">usa o padrão</Badge>
                    : obrigatorio && (!maquina || daMaquina) ? <Badge tone="warning">falta</Badge> : null}
                </label>
                {detalhe && <p className="text-sm text-muted-foreground">{detalhe}</p>}
                {podeEditar ? (
                  <Input id={idDoCampo} type={c.oculto ? "password" : "text"} autoComplete="off" spellCheck={false}
                    value={form[c.nome] ?? ""} onChange={(e) => setForm((f) => ({ ...f, [c.nome]: e.target.value }))}
                    placeholder={c.oculto ? (temValor ? "guardado (digite para trocar)" : "valor oculto")
                      : maquina && !daMaquina ? "vazio: usa o geral" : variavel?.padrao != null ? `vazio: ${variavel.padrao}` : dica(variavel)} />
                ) : (
                  <p className="text-base text-foreground">
                    {c.oculto ? (temValor ? "guardado" : "sem valor") : (situacao.visiveis?.[c.nome] || (temValor ? "guardado" : "sem valor"))}
                  </p>
                )}
              </li>
            );
          })}
        </ul>
        {podeEditar && (
          <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
            {erro && <p role="alert" className="mr-auto text-sm text-destructive" data-testid="erro">{erro}</p>}
            <Button variant="ghost" onClick={() => { setForm(inicial); setErro(null); }} disabled={!Object.keys(mudados).length || salvando}>Desfazer</Button>
            <Button onClick={() => void salvar()} disabled={!Object.keys(mudados).length || salvando} data-testid="salvar">
              {salvando ? "Salvando…" : "Salvar"}
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}

function dica(v: VariavelDoPlano | undefined): string {
  if (!v) return "";
  const opcoes = v.validacao?.opcoes;
  if (opcoes?.length) return opcoes.join(" ou ");
  return ({ inteiro: "número inteiro", numero: "número", sim_nao: "true ou false", email: "e-mail", url: "https://…",
    caminho: "C:\\pasta", json: "{…}" } as Record<string, string>)[v.tipo ?? ""] ?? "";
}

// ---- De onde vem cada valor (contrato 1.3) ----

const NOMES_DOS_TIPOS: Record<string, string> = {
  texto: "texto", inteiro: "inteiro", numero: "número", sim_nao: "sim/não", email: "e-mail", url: "endereço",
  caminho: "caminho", lista: "lista", json: "JSON",
};

function FontesDasVariaveis({ id, r, podeEditar, trocar }: {
  id: string; r: RequisitosDaAutomacao; podeEditar: boolean; trocar: (novo: RequisitosDaAutomacao | undefined) => void;
}) {
  const declaradas = r.plano.variaveis.filter((v) => v.usar && v.declarada);
  const cofre = useApi<{ segredos: Segredo[] }>(podeEditar && declaradas.length ? "/segredos" : null);
  if (!declaradas.length) return null;
  const segredos = (cofre.data?.segredos ?? []).filter((s) => !s.chave.startsWith("ambiente.") && !s.chave.includes(".maquina."));
  return (
    <section className="rounded-xl border border-border bg-card shadow-sm" data-testid="fontes">
      <div className="border-b border-border p-5">
        <h3 className="flex items-center gap-2 titulo-condensado text-xl">
          <Waypoints className="h-5 w-5 text-muted-foreground" aria-hidden /> De onde vem cada valor
        </h3>
        <p className="text-sm text-muted-foreground">
          Declaradas no automation.yaml. Escolha só a fonte: o valor fica no cofre do Portal e o Portal Biason de cada
          máquina entrega na hora (nenhum arquivo .env nas máquinas).
        </p>
      </div>
      <ul className="divide-y divide-border">
        {declaradas.map((v) => (
          <LinhaDaFonte key={v.nome} id={id} r={r} v={v} segredos={segredos} podeEditar={podeEditar} trocar={trocar} />
        ))}
      </ul>
    </section>
  );
}

function LinhaDaFonte({ id, r, v, segredos, podeEditar, trocar }: {
  id: string; r: RequisitosDaAutomacao; v: VariavelDoPlano; segredos: Segredo[]; podeEditar: boolean;
  trocar: (novo: RequisitosDaAutomacao | undefined) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const atual: FonteDaVariavel = v.fonte === "segredo" ? { tipo: "segredo", segredo: v.segredo, campo: v.campo }
    : v.fonte === "padrao" ? { tipo: "padrao" } : { tipo: "valor" };
  const [fonte, setFonte] = useState<FonteDaVariavel>(atual);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const chaveAtual = JSON.stringify(atual);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  useEffect(() => { setFonte(atual); setErro(null); }, [chaveAtual]);
  const mudou = JSON.stringify(fonte) !== chaveAtual;
  const escolhido = fonte.tipo === "segredo" ? segredos.find((s) => s.chave === fonte.segredo) : undefined;
  const fornecidaPelaAnalise = v.fonte === "segredo" && !r.decisoes.variaveis?.[v.nome]?.fonte;

  async function aplicar() {
    setSalvando(true);
    setErro(null);
    try {
      const decisoes: Decisoes = { ...r.decisoes, variaveis: { ...(r.decisoes.variaveis ?? {}), [v.nome]: { usar: true, fonte } } };
      trocar(await salvarRequisitos(token, id, { decisoes }));
      toast({ title: "Fonte trocada", description: "As máquinas refazem os testes de prontidão, sem publicar de novo.", kind: "success" });
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível trocar.");
    } finally {
      setSalvando(false);
    }
  }

  const rotuloAtual = v.escopo === "maquina" && v.fonte !== "padrao" ? "um valor por máquina"
    : v.fonte === "padrao" ? `o padrão (${v.padrao})` : v.fonte === "segredo" ? `${v.segredo} · ${v.campo}` : "digitado abaixo";
  return (
    <li className="space-y-3 px-5 py-4" data-variavel={v.nome}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-base font-semibold text-titulo">{v.nome}</span>
        <Badge tone="neutral">{NOMES_DOS_TIPOS[v.tipo ?? "texto"] ?? v.tipo}</Badge>
        {v.obrigatorio ? <Badge tone="outline">obrigatória</Badge> : <Badge tone="neutral">opcional</Badge>}
        {v.sensivel && <Badge tone="neutral">sensível</Badge>}
        <span className="ml-auto text-sm text-muted-foreground" data-testid="fonte-atual">{rotuloAtual}</span>
      </div>
      {v.descricao && <p className="text-sm text-muted-foreground">{v.descricao}</p>}
      {podeEditar && !fornecidaPelaAnalise && (
        <div className="flex flex-wrap items-end gap-3">
          <label className="flex flex-col gap-1 text-sm">
            <span className="text-muted-foreground">Fonte</span>
            <select aria-label={`Fonte de ${v.nome}`} value={fonte.tipo} disabled={salvando}
              onChange={(e) => setFonte(e.target.value === "segredo" ? { tipo: "segredo", segredo: "", campo: "" }
                : { tipo: e.target.value as "valor" | "padrao" })}
              className="h-10 rounded-md border border-input bg-background px-3">
              <option value="valor">{v.escopo === "maquina" ? "Digitar (um valor por máquina)" : "Digitar o valor"}</option>
              {v.padrao != null && <option value="padrao">Usar o padrão ({v.padrao})</option>}
              <option value="segredo">Campo de um segredo</option>
            </select>
          </label>
          {fonte.tipo === "segredo" && (
            <>
              <label className="flex flex-col gap-1 text-sm">
                <span className="text-muted-foreground">Segredo (escolha ou digite um novo)</span>
                <Input list={`segredos-${v.nome}`} aria-label={`Segredo de ${v.nome}`} value={fonte.segredo} spellCheck={false}
                  onChange={(e) => setFonte({ ...fonte, segredo: e.target.value.trim().toLowerCase() })} className="w-64" />
                <datalist id={`segredos-${v.nome}`}>
                  {segredos.map((s) => <option key={s.id} value={s.chave}>{s.nome}</option>)}
                </datalist>
              </label>
              <label className="flex flex-col gap-1 text-sm">
                <span className="text-muted-foreground">Campo</span>
                <Input list={`campos-${v.nome}`} aria-label={`Campo de ${v.nome}`} value={fonte.campo} spellCheck={false}
                  onChange={(e) => setFonte({ ...fonte, campo: e.target.value.trim().toLowerCase() })} className="w-44" />
                <datalist id={`campos-${v.nome}`}>
                  {(escolhido?.campos ?? []).map((c) => <option key={c.nome} value={c.nome} />)}
                </datalist>
              </label>
              {fonte.segredo && !escolhido && <Badge tone="primary">segredo novo: preencha o valor no cartão dele</Badge>}
            </>
          )}
          <Button size="sm" onClick={() => void aplicar()} disabled={!mudou || salvando || (fonte.tipo === "segredo" && (!fonte.segredo || !fonte.campo))}>
            {salvando ? "Aplicando…" : "Aplicar"}
          </Button>
          {erro && <p role="alert" className="w-full text-sm text-destructive">{erro}</p>}
        </div>
      )}
    </li>
  );
}

// ---- O que a análise achou e ficou de fora ----

function NaoUsados({ id, r, podeEditar, trocar }: {
  id: string; r: RequisitosDaAutomacao; podeEditar: boolean; trocar: (novo: RequisitosDaAutomacao | undefined) => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [aberto, setAberto] = useState(false);
  const variaveis = r.plano.variaveis.filter((v) => !v.usar);
  const segredos = r.plano.segredos.filter((s) => !s.usar);
  if (!variaveis.length && !segredos.length) return null;

  async function usar(decisoes: Decisoes) {
    try {
      trocar(await salvarRequisitos(token, id, { decisoes }));
    } catch (e) {
      toast({ title: "Não foi possível mudar", description: e instanceof Error ? e.message : undefined, kind: "error" });
    }
  }

  return (
    <section className="rounded-xl border border-dashed border-border" data-testid="nao-usados">
      <button type="button" onClick={() => setAberto((a) => !a)} aria-expanded={aberto}
        className="flex w-full items-center justify-between gap-3 px-5 py-4 text-left">
        <span>
          <span className="font-medium text-titulo">Fora da execução ({variaveis.length + segredos.length})</span>
          <span className="block text-sm text-muted-foreground">Aparecem no projeto, mas a execução não usa (só no exemplo, ou marcados como não usar).</span>
        </span>
        <ChevronDown className={cn("h-4 w-4 shrink-0 transition-transform", aberto && "rotate-180")} aria-hidden />
      </button>
      {aberto && (
        <ul className="divide-y divide-border border-t border-border">
          {segredos.map((s) => (
            <li key={s.chave} className="flex flex-wrap items-center gap-3 px-5 py-3">
              <span className="font-mono text-sm">{s.chave}</span><Badge tone="neutral">segredo</Badge>
              {podeEditar && (
                <Button size="sm" variant="outline" className="ml-auto"
                  onClick={() => void usar({ ...r.decisoes, segredos: { ...(r.decisoes.segredos ?? {}), [s.chave]: { usar: true } } })}>Usar</Button>
              )}
            </li>
          ))}
          {variaveis.map((v) => (
            <li key={v.nome} className="flex flex-wrap items-center gap-3 px-5 py-3">
              <span className="font-mono text-sm">{v.nome}</span>
              {v.descricao && <span className="text-sm text-muted-foreground">{v.descricao}</span>}
              {podeEditar && (
                <Button size="sm" variant="outline" className="ml-auto"
                  onClick={() => void usar({ ...r.decisoes, variaveis: { ...(r.decisoes.variaveis ?? {}), [v.nome]: { usar: true } } })}>Usar</Button>
              )}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

// ---- Por máquina ----

function PorMaquina({ id, r, podeEditar, trocar }: {
  id: string; r: RequisitosDaAutomacao; podeEditar: boolean; trocar: (novo: RequisitosDaAutomacao | undefined) => void;
}) {
  const [aberta, setAberta] = useState<string | null>(null);
  return (
    <section className="space-y-3" data-testid="requisitos-por-maquina">
      <div>
        <h3 className="titulo-condensado text-xl">Por máquina</h3>
        <p className="text-sm text-muted-foreground">Um valor só para uma máquina (outro banco, outro usuário) vale por cima do geral.</p>
      </div>
      {r.maquinas.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border px-6 py-8 text-center text-muted-foreground">
          Nenhuma máquina tem esta automação ainda. Ela aparece aqui quando receber uma versão.
        </p>
      ) : (
        <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm">
          {r.maquinas.map((m) => {
            const proprios = Object.keys(m.proprios ?? {});
            const estaAberta = aberta === m.id;
            return (
              <li key={m.id} className="px-5 py-4" data-maquina={m.nome}>
                <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
                  <p className="flex min-w-[10rem] items-center gap-2">
                    <Monitor className="h-4 w-4 text-muted-foreground" aria-hidden />
                    <span className="text-lg font-semibold text-titulo">{m.nome}</span>
                  </p>
                  <div className="flex min-w-0 flex-1 flex-wrap items-center gap-2">
                    {m.faltando.length ? <Badge tone="warning">Falta: {frasesDoQueFalta(m.faltando)}</Badge> : <Badge tone="success">Pronta</Badge>}
                    {proprios.length > 0 && <Badge tone="primary">Valores próprios: {proprios.length}</Badge>}
                  </div>
                  {podeEditar && (
                    <Button size="sm" variant="outline" onClick={() => setAberta(estaAberta ? null : m.id)} aria-expanded={estaAberta}
                      aria-label={`Valores só em ${m.nome}`}>
                      Valor só nesta máquina
                      <ChevronDown className={cn("h-4 w-4 transition-transform", estaAberta && "rotate-180")} aria-hidden />
                    </Button>
                  )}
                </div>
                {estaAberta && (
                  <div className="mt-4 space-y-4">
                    {r.plano.segredos.filter((s) => s.usar).map((s) => (
                      <CartaoDoSegredo key={s.chave} id={id} r={r} s={s} podeEditar={podeEditar} trocar={trocar}
                        maquina={{ id: m.id, nome: m.nome, propria: Object.entries(m.proprios ?? {}).find(([k]) => k.startsWith(`${s.chave}.maquina.`))?.[1] }} />
                    ))}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

// ---- Avisos da análise ----

function Avisos({ r }: { r: RequisitosDaAutomacao }) {
  const avisos = r.plano.divergencias.filter((d) => d.gravidade !== "info");
  if (!avisos.length) return null;
  return (
    <details className="rounded-xl border border-border bg-card px-5 py-4" data-testid="avisos-da-analise">
      <summary className="cursor-pointer font-medium text-titulo">Avisos para quem mantém a automação ({avisos.length})</summary>
      <ul className="mt-3 space-y-2 text-sm">
        {avisos.map((d, i) => (
          <li key={`${d.codigo}-${d.nome ?? i}`} className="flex gap-2">
            <Badge tone={d.gravidade === "erro" ? "destructive" : "warning"}>{d.codigo}</Badge>
            <span className="text-muted-foreground">{d.mensagem}</span>
          </li>
        ))}
      </ul>
    </details>
  );
}
