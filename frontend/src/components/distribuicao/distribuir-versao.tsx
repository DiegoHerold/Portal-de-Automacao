"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { createContext, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { ChevronDown, Monitor, Search, Send, ShieldCheck } from "lucide-react";

import { DistribuicoesDaVersao } from "@/components/distribuicao/distribuicoes-da-versao";
import { LinhaDoMotivo, ListaDeMotivos } from "@/components/distribuicao/motivos";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { FiltrosEscondidos } from "@/components/shared/filtros-escondidos";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { MetaBadge } from "@/components/ui/status-badge";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { ErroDaApi } from "@/lib/api";
import {
  caminhoDaPrevia,
  caminhoDasDistribuicoes,
  criarDistribuicao,
  FILTROS_VAZIOS,
  filtrarPrevia,
  filtrosAtivos,
  motivoPrincipal,
  motivosQueImportam,
  opcoesDosFiltros,
  podeEscolher,
  resumirEscolha,
  rotuloDoModo,
  SEM_A_AUTOMACAO,
  telaDaDistribuicao,
  type DistribuicaoResumo,
  type FiltrosDaPrevia,
  type MaquinaNaPrevia,
  type PreviaDaDistribuicao,
  type RascunhoDaDistribuicao,
} from "@/lib/distribuicao";
import { AMBIENTES, grupoEAmbiente, rotuloDoTipo, type TipoDeMaquina } from "@/lib/maquinas-api";
import { podeGerenciar } from "@/lib/permissions";
import {
  classeDeCompatibilidadeMeta,
  CLASSES_DE_COMPATIBILIDADE,
  corDoTom,
  estadoNaDistribuicaoMeta,
} from "@/lib/status";
import { haQuanto } from "@/lib/tempo";
import { cn } from "@/lib/utils";

/*
 * Distribuir uma versão (Fase 3, 09/12/2026). A prévia diz, máquina a máquina, se ela roda a versão e por quê
 * (GET /distribuicoes/previa). Escolhe-se uma, várias ou todas (incompatível não entra), confere-se o resumo e só
 * então o Portal cria a distribuição (POST /distribuicoes, com ``confirmado: true``).
 */

/** Dentro do assistente de publicação (12/12/2026): sem o título da página e, criada a distribuição, sem sair da tela. */
/** ADR-095 (aba temporária "Distribuição"): o rascunho guardado no Portal e quem guarda cada mudança. */
type EscolhaGuardada = Pick<RascunhoDaDistribuicao, "maquinas" | "filtros" | "etapa">;
const Embutida = createContext<{
  embutido: boolean; onCriada?: (distribuicaoId: string) => void;
  rascunho?: RascunhoDaDistribuicao | null; guardar?: (escolha: EscolhaGuardada) => void;
}>({ embutido: false });

export function DistribuirVersao({ automationId, versaoId, embutido = false, onCriada, maquinasIniciais = [], rascunho, guardar }: {
  automationId: string; versaoId: string; embutido?: boolean; onCriada?: (distribuicaoId: string) => void;
  /** Já marcadas ao abrir (Técnico › Como roda › Adicionar, 17/12/2026: ``?maquina=``). */
  maquinasIniciais?: string[];
  /** A configuração guardada (volta à etapa e às máquinas escolhidas) e quem guarda a cada mudança. */
  rascunho?: RascunhoDaDistribuicao | null; guardar?: (escolha: EscolhaGuardada) => void;
}) {
  return (
    <Embutida.Provider value={{ embutido, onCriada, rascunho, guardar }}>
      <DistribuirVersaoDaPagina automationId={automationId} versaoId={versaoId} maquinasIniciais={maquinasIniciais} />
    </Embutida.Provider>
  );
}

function DistribuirVersaoDaPagina({ automationId, versaoId, maquinasIniciais }: {
  automationId: string; versaoId: string; maquinasIniciais: string[];
}) {
  const { user } = useAuth();
  const gestor = podeGerenciar(user, "maquinas");
  const previa = useApi<PreviaDaDistribuicao>(gestor ? caminhoDaPrevia(versaoId) : null);
  const recentes = useApi<DistribuicaoResumo[]>(gestor ? caminhoDasDistribuicoes(versaoId) : null, { pollMs: 15000 });

  if (!user) return <Skeleton className="h-96 rounded-xl" />;
  if (!gestor) {
    return (
      <EmptyState icon={ShieldCheck} title="Só quem gerencia máquinas distribui"
        description="Distribuir pede Máquinas em Gerenciar e poder publicar versões desta automação. Peça a um administrador." />
    );
  }
  if (previa.error && !previa.data) {
    return (
      <div className="space-y-6">
        <Cabecalho automationId={automationId} />
        <ErrorState message={previa.error} onRetry={() => void previa.refetch()} />
      </div>
    );
  }
  if (!previa.data) {
    return (
      <div className="space-y-6" data-testid="previa-carregando">
        <Cabecalho automationId={automationId} />
        <div className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
          {Array.from({ length: 6 }).map((_, i) => <Skeleton key={i} className="h-24 rounded-xl" />)}
        </div>
        <Skeleton className="h-80 rounded-xl" />
      </div>
    );
  }
  return (
    <Previa previa={previa.data} automationId={automationId} maquinasIniciais={maquinasIniciais}
      recentes={Array.isArray(recentes.data) ? recentes.data : []} />
  );
}

function Cabecalho({ automationId, previa }: { automationId: string; previa?: PreviaDaDistribuicao }) {
  const v = previa?.versao;
  const { embutido } = useContext(Embutida);
  return (
    <div className="space-y-1.5">
      {!embutido && <p className="eyebrow"><Link href={`/automations/${automationId}#tecnico`} className="hover:underline">{v?.automacao ?? "Catálogo"}</Link></p>}
      {embutido
        ? <h3 className="titulo-condensado text-xl">Escolha as máquinas</h3>
        : <h1 className="titulo-condensado text-4xl">{v ? `Distribuir v${v.versao}` : "Distribuir"}</h1>}
      {v && (
        <p className="flex flex-wrap items-center gap-x-3 gap-y-1 text-base text-muted-foreground" data-testid="versao-da-previa">
          <span className="font-mono text-sm">{v.chave}</span>
          <span>· {rotuloDoModo(v.modo)}</span>
          <span>· {v.python ? `Python ${v.python}` : "Sem Python"}</span>
          {v.assinada && <Badge tone="success"><ShieldCheck className="h-3.5 w-3.5" /> Assinada</Badge>}
        </p>
      )}
    </div>
  );
}

function Previa({ previa, automationId, recentes, maquinasIniciais = [] }: {
  previa: PreviaDaDistribuicao; automationId: string; recentes: DistribuicaoResumo[]; maquinasIniciais?: string[];
}) {
  const { rascunho, guardar } = useContext(Embutida);
  const [filtros, setFiltros] = useState<FiltrosDaPrevia>(() => ({ ...FILTROS_VAZIOS, ...(rascunho?.filtros ?? {}) }));
  const [escolhidas, setEscolhidas] = useState<Set<string>>(() => new Set(previa.maquinas
    .filter((m) => (maquinasIniciais.includes(m.id) || (rascunho?.maquinas ?? []).includes(m.id)) && podeEscolher(m)).map((m) => m.id)));
  const [confirmando, setConfirmando] = useState(() => rascunho?.etapa === "confirmacao" && escolhidas.size > 0);
  // Cada mudança fica guardada no Portal (0,6 s depois da última): sair, recarregar ou voltar outro dia não perde nada.
  const primeira = useRef(true);
  useEffect(() => {
    if (!guardar) return;
    if (primeira.current) { primeira.current = false; return; }
    const preenchidos = Object.fromEntries(Object.entries(filtros).filter(([, v]) => v)) as Partial<FiltrosDaPrevia>;
    const t = window.setTimeout(() => guardar({ maquinas: [...escolhidas], filtros: preenchidos, etapa: confirmando ? "confirmacao" : "escolha" }), 600);
    return () => window.clearTimeout(t);
  }, [escolhidas, filtros, confirmando, guardar]);
  const opcoes = useMemo(() => opcoesDosFiltros(previa.maquinas), [previa.maquinas]);
  const visiveis = useMemo(() => filtrarPrevia(previa.maquinas, filtros), [previa.maquinas, filtros]);
  const escolhiveisVisiveis = visiveis.filter(podeEscolher);
  const todasMarcadas = escolhiveisVisiveis.length > 0 && escolhiveisVisiveis.every((m) => escolhidas.has(m.id));
  const mudar = (campo: keyof FiltrosDaPrevia, valor: string) => setFiltros((f) => ({ ...f, [campo]: valor }));

  function escolher(id: string, marcada: boolean) {
    setEscolhidas((atual) => {
      const nova = new Set(atual);
      if (marcada) nova.add(id);
      else nova.delete(id);
      return nova;
    });
  }

  function marcarTodas(marcar: boolean) {
    setEscolhidas((atual) => {
      const nova = new Set(atual);
      for (const m of escolhiveisVisiveis) {
        if (marcar) nova.add(m.id);
        else nova.delete(m.id);
      }
      return nova;
    });
  }

  const total = escolhidas.size;

  return (
    <div className="space-y-8">
      <Cabecalho automationId={automationId} previa={previa} />

      {/* Na aba temporária (ADR-095) não há lista de distribuições antigas: a aba é a distribuição aberta. */}
      {!guardar && <DistribuicoesDaVersao distribuicoes={recentes} automationId={previa.versao.automation_id ?? automationId} />}

      <ResumoPorClasse previa={previa} ativa={filtros.classe} escolher={(c) => mudar("classe", filtros.classe === c ? "" : c)} />

      <section className="space-y-4" data-testid="maquinas-da-previa">
        <div className="flex flex-wrap items-end justify-between gap-3">
          <FiltrosEscondidos ativos={filtrosAtivos(filtros)} className="sm:grid-cols-2 lg:grid-cols-4">
            <div className="relative">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <Input className="pl-9" placeholder="Buscar máquina pelo nome" aria-label="Buscar máquina" value={filtros.busca}
                onChange={(e) => mudar("busca", e.target.value)} />
            </div>
            <Filtro rotulo="Grupo" valor={filtros.grupo} mudar={(v) => mudar("grupo", v)}
              opcoes={opcoes.grupos.map((g) => [g, g])} todos="Todos os grupos" />
            <Filtro rotulo="Ambiente" valor={filtros.ambiente} mudar={(v) => mudar("ambiente", v)}
              opcoes={AMBIENTES.map((a) => [a.ambiente, a.nome])} todos="Todos os ambientes" />
            <Filtro rotulo="Conexão" valor={filtros.conexao} mudar={(v) => mudar("conexao", v)}
              opcoes={[["online", "Online"], ["offline", "Offline"]]} todos="Online e offline" />
            <Filtro rotulo="Compatibilidade" valor={filtros.classe} mudar={(v) => mudar("classe", v)}
              opcoes={CLASSES_DE_COMPATIBILIDADE.map((c) => [c, classeDeCompatibilidadeMeta(c).label])} todos="Todas as classes" />
            <Filtro rotulo="Aplicativo disponível" valor={filtros.aplicativo} mudar={(v) => mudar("aplicativo", v)}
              opcoes={opcoes.aplicativos.map((a) => [a, a])} todos="Qualquer aplicativo" />
            <Filtro rotulo="Automação instalada" valor={filtros.automacao} mudar={(v) => mudar("automacao", v)}
              opcoes={opcoes.automacoes.map((a) => [a, a])} todos="Qualquer automação" />
            <Filtro rotulo="Versão instalada" valor={filtros.versao} mudar={(v) => mudar("versao", v)}
              opcoes={[[SEM_A_AUTOMACAO, "Sem esta automação"], ...opcoes.versoes.map((v): [string, string] => [v, `v${v}`])]}
              todos="Qualquer versão" />
          </FiltrosEscondidos>
          <Button size="lg" disabled={total === 0} onClick={() => setConfirmando(true)} data-testid="distribuir">
            <Send className="h-5 w-5" /> {total === 0 ? "Escolha as máquinas" : `Distribuir para ${total} ${total === 1 ? "máquina" : "máquinas"}`}
          </Button>
        </div>

        {previa.maquinas.length === 0 ? (
          <EmptyState icon={Monitor} title="Nenhuma máquina para distribuir"
            description="Só entram máquinas ativas com o Portal Biason aprovado e habilitado. Aprove os pedidos de cadastro em Máquinas." />
        ) : (
          <div className="rounded-xl border border-border bg-card shadow-sm">
            <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-b border-border px-5 py-3 text-sm">
              <label className="flex items-center gap-2 font-medium">
                <input type="checkbox" className="h-4 w-4" checked={todasMarcadas} disabled={escolhiveisVisiveis.length === 0}
                  onChange={(e) => marcarTodas(e.target.checked)} data-testid="marcar-todas" />
                Marcar as {escolhiveisVisiveis.length} que podem receber{visiveis.length !== previa.maquinas.length ? " (do filtro)" : ""}
              </label>
              <span className="tabular-nums text-muted-foreground" data-testid="escolhidas">{total} escolhida(s)</span>
              {total > 0 && <button type="button" className="text-primary hover:underline" onClick={() => setEscolhidas(new Set())}>Limpar</button>}
              <span className="ml-auto text-muted-foreground">Mostrando {visiveis.length} de {previa.maquinas.length}</span>
            </div>
            {visiveis.length === 0 ? (
              <p className="px-5 py-10 text-center text-muted-foreground">Nenhuma máquina com esses filtros.</p>
            ) : (
              <ul className="divide-y divide-border">
                {visiveis.map((m) => (
                  <LinhaDaMaquina key={m.id} maquina={m} escolhida={escolhidas.has(m.id)} versao={previa.versao.versao}
                    automationId={previa.versao.automation_id ?? automationId} escolher={(v) => escolher(m.id, v)} />
                ))}
              </ul>
            )}
          </div>
        )}
      </section>

      {confirmando && (
        <ConfirmarDistribuicao previa={previa} escolhidas={escolhidas} fechar={() => setConfirmando(false)} />
      )}
    </div>
  );
}

function Filtro({ rotulo, valor, mudar, opcoes, todos }: {
  rotulo: string; valor: string; mudar: (v: string) => void; opcoes: Array<[string, string]>; todos: string;
}) {
  return (
    <label className="space-y-1.5">
      <span className="text-sm font-medium text-titulo">{rotulo}</span>
      <Select value={valor} onChange={(e) => mudar(e.target.value)} aria-label={rotulo}>
        <option value="">{todos}</option>
        {opcoes.map(([v, t]) => <option key={v} value={v}>{t}</option>)}
      </Select>
    </label>
  );
}

/** Seis números grandes, um por classe. Clicar filtra a lista por ela (clicar de novo tira o filtro). */
function ResumoPorClasse({ previa, ativa, escolher }: { previa: PreviaDaDistribuicao; ativa: string; escolher: (c: string) => void }) {
  return (
    <section aria-label="Resumo por compatibilidade" data-testid="resumo-por-classe" className="grid gap-3 sm:grid-cols-3 xl:grid-cols-6">
      {CLASSES_DE_COMPATIBILIDADE.map((classe) => {
        const meta = classeDeCompatibilidadeMeta(classe);
        const Icone = meta.icon;
        const n = previa.resumo?.por_classe?.[classe] ?? previa.maquinas.filter((m) => m.classe === classe).length;
        return (
          <button key={classe} type="button" onClick={() => escolher(classe)} aria-pressed={ativa === classe}
            data-testid={`classe-${classe}`} title={meta.description}
            className={cn("rounded-xl border bg-card p-4 text-left shadow-sm transition-colors hover:border-primary/50",
              ativa === classe ? "border-primary ring-1 ring-primary/30" : "border-border", n === 0 && "opacity-60")}>
            <span className="titulo-condensado block text-4xl tabular-nums text-titulo">{n}</span>
            <span className={cn("mt-1 flex items-start gap-2 text-sm font-medium", corDoTom(meta.tone))}>
              <Icone className="mt-0.5 h-4 w-4 shrink-0" aria-hidden /> {meta.label}
            </span>
          </button>
        );
      })}
    </section>
  );
}

function LinhaDaMaquina({ maquina: m, escolhida, escolher, versao, automationId }: {
  maquina: MaquinaNaPrevia; escolhida: boolean; escolher: (v: boolean) => void; versao: string; automationId: number | string;
}) {
  const [aberta, setAberta] = useState(false);
  const meta = classeDeCompatibilidadeMeta(m.classe);
  const pode = podeEscolher(m);
  const principal = motivoPrincipal(m);
  const importantes = motivosQueImportam(m);
  const tipo = m.tipo ? rotuloDoTipo(m.tipo as TipoDeMaquina) : null;
  return (
    <li className={cn("px-5 py-4", escolhida && "bg-primary/5")} data-maquina={m.nome} data-classe={m.classe}>
      <div className="flex flex-wrap items-start gap-x-4 gap-y-2">
        <input type="checkbox" className="mt-1.5 h-4 w-4" checked={escolhida} disabled={!pode}
          aria-label={`Escolher ${m.nome}`} onChange={(e) => escolher(e.target.checked)} />
        <div className="min-w-[12rem] flex-1 space-y-1">
          <p className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <span className="text-lg font-semibold text-titulo">{m.nome}</span>
            <span className={cn("flex items-center gap-1.5 text-sm", m.online ? "text-success" : "text-muted-foreground")}>
              <span className={cn("h-2 w-2 rounded-full", m.online ? "bg-success" : "bg-muted-foreground")} aria-hidden />
              {m.online ? "Online" : "Offline"}
            </span>
          </p>
          <p className="text-sm text-muted-foreground">
            {[grupoEAmbiente(m), tipo, m.inventario_em ? `inventário ${haQuanto(m.inventario_em)}` : "sem inventário"].filter(Boolean).join(" · ")}
          </p>
          {!pode && (
            <p className="text-sm text-destructive" data-testid="nao-escolhe">
              Não dá para escolher: incompatível{principal ? ` (${principal.requisito}${principal.detalhe ? `: ${principal.detalhe}` : ""})` : ""}.
            </p>
          )}
          {pode && principal && !aberta && (
            <ul><LinhaDoMotivo motivo={principal} /></ul>
          )}
          {pode && !principal && (
            <p className={cn("text-sm", m.classe === "compativel" ? "text-success" : "text-muted-foreground")}>
              {m.classe === "compativel" ? "Atende a tudo o que a versão pede." : meta.description}
            </p>
          )}
          {m.motivos.length > (pode && principal ? 1 : 0) && (
            <button type="button" onClick={() => setAberta((v) => !v)} aria-expanded={aberta}
              className="flex items-center gap-1 text-sm font-medium text-primary hover:underline">
              <ChevronDown className={cn("h-4 w-4 transition-transform", aberta && "rotate-180")} aria-hidden />
              {aberta ? "Esconder os requisitos" : m.motivos.length === 1 ? "Ver o requisito" : `Ver os ${m.motivos.length} requisitos`}
            </button>
          )}
          {aberta && <ListaDeMotivos motivos={[...importantes, ...m.motivos.filter((x) => x.situacao === "ok")]} className="pt-1" />}
        </div>
        <div className="flex min-w-[11rem] flex-col items-start gap-1.5 sm:items-end">
          <MetaBadge meta={meta} data-testid="classe" />
          <VersaoNaMaquina maquina={m} versao={versao} automationId={automationId} />
        </div>
      </div>
    </li>
  );
}

function VersaoNaMaquina({ maquina: m, versao, automationId }: { maquina: MaquinaNaPrevia; versao: string; automationId: number | string }) {
  const partes: ReactNode[] = [];
  if (m.pronta_nesta_versao) partes.push(<Badge key="pronta" tone="success">Pronta nesta versão</Badge>);
  else if (m.versao_instalada) partes.push(<span key="inst" className="text-sm tabular-nums text-muted-foreground">Instalada: v{m.versao_instalada}</span>);
  else partes.push(<span key="sem" className="text-sm text-muted-foreground">Sem esta automação</span>);
  if (m.em_distribuicao) {
    const estado = estadoNaDistribuicaoMeta(m.em_distribuicao.estado);
    partes.push(
      <Link key="dist" href={telaDaDistribuicao(automationId, m.em_distribuicao.distribuicao_id)}
        className={cn("text-sm font-medium hover:underline", corDoTom(estado.tone))} data-testid="em-distribuicao">
        Em distribuição: {estado.label}
      </Link>,
    );
  }
  return <div className="flex flex-col items-start gap-1 sm:items-end" data-versao={versao}>{partes}</div>;
}

/** A janela que diz o que vai acontecer antes de chamar POST /distribuicoes. */
function ConfirmarDistribuicao({ previa, escolhidas, fechar }: { previa: PreviaDaDistribuicao; escolhidas: Set<string>; fechar: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const router = useRouter();
  const { onCriada, guardar } = useContext(Embutida);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [aberta, setAberta] = useState<string | null>(null);
  const r = resumirEscolha(previa, escolhidas);
  const v = previa.versao;
  const nomes = previa.maquinas.filter((m) => escolhidas.has(m.id)).map((m) => m.nome);

  async function confirmar() {
    setEnviando(true);
    setErro(null);
    setAberta(null);
    try {
      const ids = previa.maquinas.filter((m) => escolhidas.has(m.id) && podeEscolher(m)).map((m) => m.id);
      const d = await criarDistribuicao(token, v.id, ids);
      toast({ title: "Distribuição criada", description: `v${v.versao} para ${ids.length} máquina(s).`, kind: "success" });
      if (onCriada) {
        // Na aba temporária a janela fica até a aba trocar para o acompanhamento (fechar guardaria o rascunho de novo).
        if (!guardar) fechar();
        onCriada(String(d.id));
      } else {
        router.push(telaDaDistribuicao(d.versao?.automation_id ?? v.automation_id, d.id));
      }
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível criar a distribuição.");
      setAberta(distribuicaoAberta(e));
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} className="max-w-2xl" title={`Distribuir v${v.versao} para ${r.total} ${r.total === 1 ? "máquina" : "máquinas"}?`}
      description="Confira o que vai acontecer. Nada é enviado antes de confirmar."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Voltar</Button>
        <Button onClick={() => void confirmar()} disabled={enviando || r.total === 0} data-testid="confirmar-distribuir">
          <Send className="h-4 w-4" /> {enviando ? "Criando…" : `Distribuir para ${r.total} ${r.total === 1 ? "máquina" : "máquinas"}`}
        </Button>
      </>}>
      <div className="space-y-5" data-testid="confirmar-distribuicao">
        <Bloco titulo="Versão a instalar" testid="resumo-versao">
          <p><span className="font-semibold text-titulo">{v.automacao} v{v.versao}</span>{" "}
            <span className="text-muted-foreground">({v.chave} · {rotuloDoModo(v.modo)}{v.python ? ` · Python ${v.python}` : ""})</span></p>
        </Bloco>

        <Bloco titulo={`Máquinas escolhidas (${r.total})`} testid="resumo-maquinas">
          <p className="text-sm">{nomes.join(", ")}</p>
          <ul className="flex flex-wrap gap-2 pt-1" data-testid="resumo-por-classe-escolhida">
            {r.porClasse.map(({ classe, quantas }) => {
              const meta = classeDeCompatibilidadeMeta(classe);
              return <li key={classe}><Badge tone={meta.tone}><meta.icon className="h-3.5 w-3.5" aria-hidden /> {quantas} {meta.label}</Badge></li>;
            })}
          </ul>
        </Bloco>

        {r.instalar.length > 0 && (
          <Bloco titulo="O Portal Biason instala sozinho" testid="resumo-instalar">
            <ListaDoResumo itens={r.instalar} />
          </Bloco>
        )}

        {r.intervencao.length > 0 && (
          <Bloco titulo="Precisa de alguém na máquina" testid="resumo-intervencao" tom="warning">
            <ListaDoResumo itens={r.intervencao} />
            <p className="text-sm text-muted-foreground">Essas máquinas recebem a versão, mas ficam como <b>Não atende</b> até alguém
              resolver. Depois, use Tentar de novo na distribuição.</p>
          </Bloco>
        )}

        {r.offline.length > 0 && (
          <Bloco titulo="Offline: esperam na fila até voltar" testid="resumo-offline">
            <p className="text-sm">{r.offline.join(", ")}</p>
          </Bloco>
        )}

        {r.naoVerificadas.length > 0 && (
          <Bloco titulo="Não verificadas: a máquina confere ao receber" testid="resumo-nao-verificadas">
            <p className="text-sm">{r.naoVerificadas.join(", ")}</p>
          </Bloco>
        )}

        {r.jaProntas.length > 0 && (
          <Bloco titulo="Já prontas nesta versão: entram como Pronta" testid="resumo-ja-prontas">
            <p className="text-sm">{r.jaProntas.join(", ")}</p>
          </Bloco>
        )}

        {r.emOutraDistribuicao.length > 0 && (
          <Bloco titulo="Já estão em outra distribuição" testid="resumo-em-outra">
            <p className="text-sm">{r.emOutraDistribuicao.join(", ")}</p>
          </Bloco>
        )}

        {r.incompativeisFora.length > 0 && (
          <Bloco titulo={`Ficam de fora: ${r.incompativeisFora.length} incompatível(is)`} testid="resumo-incompativeis" tom="destructive">
            <ul className="space-y-1 text-sm">
              {r.incompativeisFora.map((x) => <li key={x.nome}><span className="font-medium">{x.nome}</span>{x.motivo && <span className="text-muted-foreground"> · {x.motivo}</span>}</li>)}
            </ul>
          </Bloco>
        )}

        <Bloco titulo="O que acontece" testid="resumo-o-que-acontece">
          <ul className="list-disc space-y-1.5 pl-5 text-sm">
            <li>Até <b className="tabular-nums">{previa.limite_simultaneas}</b> máquinas baixam ou preparam ao mesmo tempo (limite do Portal todo). As
              outras esperam na fila, na ordem.</li>
            <li>Cada máquina baixa o pacote do Portal, confere a assinatura e prepara o ambiente.</li>
            <li>Falha numa máquina não para as outras. Dá para tentar de novo só as que falharam.</li>
            <li>A aba Distribuição desta automação mostra o andamento, mesmo se você sair da tela, e deixa cancelar o que ainda estiver na fila.</li>
          </ul>
        </Bloco>

        {erro && (
          <div role="alert" className="space-y-2 rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
            <p>{erro}</p>
            {aberta && (
              <Button asChild size="sm" variant="outline">
                <Link href={telaDaDistribuicao(v.automation_id, aberta)} data-testid="acompanhar-distribuicao-aberta">
                  Acompanhar a distribuição aberta
                </Link>
              </Button>
            )}
          </div>
        )}
      </div>
    </Modal>
  );
}

function Bloco({ titulo, children, testid, tom }: { titulo: string; children: ReactNode; testid?: string; tom?: "warning" | "destructive" }) {
  return (
    <section className="space-y-1.5" data-testid={testid}>
      <h3 className={cn("text-sm font-semibold uppercase tracking-wider",
        tom === "warning" ? "text-warning" : tom === "destructive" ? "text-destructive" : "text-muted-foreground")}>{titulo}</h3>
      {children}
    </section>
  );
}

function ListaDoResumo({ itens }: { itens: Array<{ texto: string; maquinas: string[] }> }) {
  return (
    <ul className="space-y-1 text-sm">
      {itens.map((i) => (
        <li key={i.texto}><span className="font-medium">{i.texto}</span> <span className="text-muted-foreground">— {i.maquinas.join(", ")}</span></li>
      ))}
    </ul>
  );
}

/** A distribuição que já tem a máquina (recusa ``MAQUINA_EM_DISTRIBUICAO``): a primeira, para acompanhar. */
function distribuicaoAberta(e: unknown): string | null {
  if (!(e instanceof ErroDaApi) || !e.dados) return null;
  const erro = (e.dados.detail as { error?: { code?: string; details?: { distribuicoes?: Record<string, string> } } } | undefined)?.error
    ?? (e.dados.error as { code?: string; details?: { distribuicoes?: Record<string, string> } } | undefined);
  if (erro?.code !== "MAQUINA_EM_DISTRIBUICAO") return null;
  return Object.values(erro.details?.distribuicoes ?? {})[0] ?? null;
}
