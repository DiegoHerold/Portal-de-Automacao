"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Database, FileDown, History, KeyRound, LayoutDashboard, ListChecks, Play, Radio, Send, Settings2, SlidersHorizontal, Wrench } from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { useAvisos, useSegundosDesde } from "@/hooks/use-avisos";
import type { Formulario } from "@/lib/campos";
import { duracao, horario, jobsVisiveis, type JobNaFila, type VisaoFila } from "@/lib/fila";
import type { ExecucaoNoHistorico, Painel } from "@/lib/painel";
import { caminhoDaAberta, rotuloDaAberta, TOM_DA_ABERTA, type DistribuicaoAberta } from "@/lib/distribuicao";
import { podeGerenciar, veDetalhesTecnicos } from "@/lib/permissions";
import { cn } from "@/lib/utils";
import { TecnicoDaAutomacao } from "@/components/automacao/tecnico-da-automacao";
import { ArquivosDaAutomacao } from "@/components/automacao/arquivos-da-automacao";
import { AbaDaDistribuicao } from "@/components/distribuicao/aba-da-distribuicao";
import { Badge } from "@/components/ui/badge";
import { ConfiguracaoDaAutomacaoView } from "@/components/configuracao/configuracao-da-automacao";
import { RequisitosDaAutomacaoView } from "@/components/requisitos/requisitos-da-automacao";
import { DadosDaAutomacaoView } from "@/components/dados/dados-da-automacao";
import { ExecutarAutomacao } from "@/components/automacao/executar-automacao";
import { EditorDeCampos } from "@/components/campos/editor-de-campos";
import { LinhaDoHistorico } from "@/components/historico/historico-view";
import { ItensDaAutomacao } from "@/components/itens/itens-da-automacao";
import { Monitor } from "@/components/painel/painel-ao-vivo";
import { ErrorState } from "@/components/shared/error-state";
import { Button } from "@/components/ui/button";
import type { Automation } from "@/types/automation";

const ABAS = [
  { id: "geral", rotulo: "Visão geral", icone: LayoutDashboard },
  { id: "itens", rotulo: "Itens", icone: ListChecks },
  { id: "campos", rotulo: "Entradas", icone: SlidersHorizontal },
  { id: "configuracao", rotulo: "Configuração", icone: Settings2 },
  { id: "requisitos", rotulo: "Requisitos", icone: KeyRound },
  { id: "dados", rotulo: "Dados", icone: Database },
  { id: "arquivos", rotulo: "Arquivos", icone: FileDown },
  { id: "historico", rotulo: "Histórico", icone: History },
  { id: "tecnico", rotulo: "Técnico", icone: Wrench },
  // ADR-095: temporária, só enquanto há uma distribuição aberta (e para quem distribui).
  { id: "distribuicao", rotulo: "Distribuição", icone: Send },
] as const;
type Aba = (typeof ABAS)[number]["id"];
/** ADR-082: sem "Detalhes técnicos", a automação mostra só o que acompanha o trabalho. */
const ABAS_SIMPLES: readonly Aba[] = ["geral", "itens", "historico", "arquivos"];

type Historico = { cursor: string | null; execucoes: ExecucaoNoHistorico[] };

/** A automação no Catálogo: o que roda agora, a fila, o histórico, os itens, as entradas, os arquivos e o botão Executar. */
export function AutomacaoView({ id }: { id: string }) {
  const automacao = useApi<Automation>(`/automations/${id}`);
  const painel = useApi<Painel>("/painel", { pollMs: 30000 });
  const fila = useApi<VisaoFila>("/fila", { pollMs: 30000 });
  const aoVivo = useAvisos("/painel/avisos", () => Promise.all([painel.refetch(), fila.refetch()]), 800);
  const [aba, setAba] = useState<Aba>("geral");
  const [executando, setExecutando] = useState(false);
  const { token, user } = useAuth();
  const tecnica = veDetalhesTecnicos(user);
  // Os arquivos têm dados de clientes: a aba só aparece para quem tem "ver telas e logs" nesta automação.
  const minhas = useApi<{ acoes: string[] }>(`/automations/${id}/acessos/minhas`);
  const veArquivos = minhas.data?.acoes?.includes("ver_telas_e_logs") ?? false;
  // A distribuição aberta (ADR-095): o Portal só responde a quem distribui; os outros nem perguntam.
  const distribui = tecnica && podeGerenciar(user, "maquinas");
  const [releDistribuicao, setReleDistribuicao] = useState(30000);
  const distribuicao = useApi<DistribuicaoAberta>(distribui ? caminhoDaAberta(id) : null, { pollMs: releDistribuicao, semMemoria: true });
  const aberta = distribuicao.data?.aberta ?? null;
  useEffect(() => { setReleDistribuicao(aberta?.tipo === "distribuindo" ? 5000 : 30000); }, [aberta?.tipo]);
  const abas = (tecnica ? ABAS : ABAS.filter((a) => ABAS_SIMPLES.includes(a.id)))
    .filter((a) => a.id !== "arquivos" || veArquivos)
    .filter((a) => a.id !== "distribuicao" || aberta);

  useEffect(() => {
    const ler = () => {
      // "#tecnico&assinatura=..." (volta da publicação assinada): a aba é a primeira parte.
      const hash = window.location.hash.replace("#", "").split("&")[0];
      if (!ABAS.some((a) => a.id === hash)) return;
      // Aba técnica num link guardado: quem não vê detalhes técnicos fica na visão geral.
      setAba(tecnica || ABAS_SIMPLES.includes(hash as Aba) ? (hash as Aba) : "geral");
    };
    ler();
    window.addEventListener("hashchange", ler);
    return () => window.removeEventListener("hashchange", ler);
  }, [tecnica]);

  function abrir(nova: Aba) {
    setAba(nova);
    window.history.replaceState(null, "", `#${nova}`);
  }

  // Link guardado para #arquivos sem a permissão: fica na visão geral.
  useEffect(() => {
    if (aba === "arquivos" && minhas.data && !veArquivos) abrir("geral");
  }, [aba, minhas.data, veArquivos]);

  if (automacao.error && !automacao.data) return <ErrorState message={automacao.error} onRetry={() => void automacao.refetch()} />;
  const numero = Number(id);
  const rodando = (painel.data?.execucoes ?? []).filter((e) => e.automation_id === numero);
  const naFila = jobsVisiveis(fila.data).filter((j) => j.automation_id === numero);
  const nome = automacao.data?.name ?? "Automação";
  const arquivada = automacao.data?.status === "archived";

  async function restaurar() {
    await apiRequest(`/automations/${id}/restaurar`, { method: "POST", token });
    await automacao.refetch();
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <p className="eyebrow"><Link href="/automations" className="hover:underline">Catálogo</Link></p>
          <h1 className="titulo-condensado text-4xl">{automacao.data ? nome : <span className="skeleton inline-block h-9 w-72 rounded" />}</h1>
          <p className="mt-1 flex flex-wrap items-center gap-3 text-muted-foreground">
            {rodando.length > 0 ? (
              <span className="flex items-center gap-1.5 font-medium text-success"><span className="h-2 w-2 animate-pulse rounded-full bg-success" /> Rodando agora{rodando.length > 1 ? ` (${rodando.length})` : ""}</span>
            ) : <span>Parada</span>}
            {naFila.length > 0 && <span>{naFila.length} na fila</span>}
            {aberta && (
              <button type="button" onClick={() => abrir("distribuicao")} data-testid="indicador-distribuicao" data-tipo={aberta.tipo}
                className="rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                <Badge tone={TOM_DA_ABERTA[aberta.tipo]} className="hover:underline"><Send className="h-3.5 w-3.5" aria-hidden /> {rotuloDaAberta(aberta)}</Badge>
              </button>
            )}
            {automacao.data?.description && <span className="truncate">{automacao.data.description}</span>}
          </p>
        </div>
        <Button size="lg" onClick={() => setExecutando(true)} disabled={!automacao.data || arquivada}>
          <Play className="h-5 w-5" /> Executar
        </Button>
      </div>

      {arquivada && (
        <div role="status" className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-warning/40 bg-warning/10 px-5 py-4">
          <p><span className="font-semibold">Arquivada.</span> Fora do Catálogo e sem executar. O histórico, os itens e os campos continuam guardados.</p>
          <Button variant="outline" onClick={() => void restaurar()}>Restaurar</Button>
        </div>
      )}

      <nav aria-label="Seções da automação" className="flex gap-1 overflow-x-auto border-b border-border">
        {abas.map(({ id: aid, rotulo, icone: Icone }) => (
          <button key={aid} onClick={() => abrir(aid)} aria-current={aba === aid ? "page" : undefined}
            className={cn("-mb-px flex shrink-0 items-center gap-2 border-b-2 px-4 py-2.5 font-medium transition-colors",
              aba === aid ? "border-primary text-titulo" : "border-transparent text-muted-foreground hover:text-foreground")}>
            <Icone className="h-4 w-4" /> {rotulo}
          </button>
        ))}
      </nav>

      {aba === "geral" && <VisaoGeral id={id} rodando={rodando} naFila={naFila} painel={painel.data} aoVivo={aoVivo}
        verHistorico={() => abrir("historico")} verEntradas={tecnica ? () => abrir("campos") : undefined} />}
      {aba === "itens" && <ItensDaAutomacao id={id} embutido nome={nome} />}
      {tecnica && aba === "campos" && <EditorDeCampos id={id} />}
      {tecnica && aba === "configuracao" && <ConfiguracaoDaAutomacaoView id={id} />}
      {tecnica && aba === "requisitos" && <RequisitosDaAutomacaoView id={id} />}
      {tecnica && aba === "dados" && <DadosDaAutomacaoView id={id} />}
      {aba === "arquivos" && veArquivos && <ArquivosDaAutomacao id={id} />}
      {aba === "historico" && <HistoricoDaAutomacao id={id} />}
      {tecnica && aba === "tecnico" && <TecnicoDaAutomacao id={id} />}
      {aba === "distribuicao" && distribuicao.data && (aberta
        ? <AbaDaDistribuicao automationId={id} dados={distribuicao.data} recarregar={distribuicao.refetch} aoEncerrar={() => abrir("tecnico")} />
        : <DistribuicaoEncerrada verVersoes={() => abrir("tecnico")} />)}
      {aba === "distribuicao" && !distribui && user && <DistribuicaoEncerrada verVersoes={() => abrir("geral")} semPermissao />}

      <ExecutarAutomacao id={id} nome={nome} aberto={executando} fechar={() => setExecutando(false)}
        pedido={() => { void fila.refetch(); abrir("geral"); }} />
    </div>
  );
}

/** Link guardado (um aviso, por exemplo) para uma distribuição que já fechou, ou para quem não distribui. */
function DistribuicaoEncerrada({ verVersoes, semPermissao = false }: { verVersoes: () => void; semPermissao?: boolean }) {
  return (
    <div role="status" data-testid="distribuicao-encerrada"
      className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-border bg-card px-5 py-4 shadow-sm">
      <p>{semPermissao
        ? "A distribuição só aparece para quem distribui versões desta automação."
        : "Esta automação não tem distribuição aberta: a última já terminou ou foi encerrada."}</p>
      <Button variant="outline" onClick={verVersoes}>{semPermissao ? "Ver a automação" : "Ver as versões"}</Button>
    </div>
  );
}

function VisaoGeral({ id, rodando, naFila, painel, aoVivo, verHistorico, verEntradas }: {
  id: string;
  rodando: Painel["execucoes"];
  naFila: JobNaFila[];
  painel: Painel | null;
  aoVivo: boolean;
  verHistorico: () => void;
  verEntradas?: () => void;
}) {
  const passou = useSegundosDesde(painel?.gerado_em, rodando.length > 0);
  const ultimas = useApi<Historico>(`/historico?automacao=${id}&limite=5`);
  const form = useApi<Formulario>(`/automations/${id}/formulario`);
  const pede = (form.data?.entrada ?? []).filter((c) => !c.fora_de_uso);
  return (
    <div className="space-y-8">
      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="titulo-condensado text-2xl">Agora</h2>
          <span className="flex items-center gap-1.5 text-sm text-muted-foreground"><Radio className={cn("h-4 w-4", aoVivo && "text-success")} /> {aoVivo ? "Ao vivo" : "Relendo a cada 30 s"}</span>
        </div>
        {!painel ? <div className="skeleton h-48 rounded-xl" /> : rodando.length === 0 ? (
          <p className="rounded-xl border border-dashed border-border px-6 py-8 text-muted-foreground">
            Nada rodando desta automação agora.
          </p>
        ) : (
          <div className="grid gap-5 xl:grid-cols-2" data-testid="rodando-agora">
            {rodando.map((e) => <Monitor key={e.execucao_id} e={e} passou={passou} />)}
          </div>
        )}
      </section>

      {form.data && (
        <section className="space-y-2" data-testid="o-que-pede">
          <div className="flex items-center justify-between">
            <h2 className="titulo-condensado text-2xl">Para executar</h2>
            {verEntradas && <button onClick={verEntradas} className="text-sm font-medium text-primary hover:underline">Ver as entradas</button>}
          </div>
          <p className="flex flex-wrap items-center gap-2 text-muted-foreground">
            {form.data.item && form.data.item.selecionar !== false && <span className="rounded-md border border-border bg-card px-2.5 py-1 font-medium text-foreground">{form.data.item.nome}s</span>}
            {pede.map((c) => (
              <span key={c.chave} className="rounded-md bg-secondary px-2.5 py-1 text-secondary-foreground">{c.rotulo}{c.obrigatorio ? " *" : ""}</span>
            ))}
            {(!form.data.item || form.data.item.selecionar === false) && pede.length === 0 && <span>Não pede nenhuma informação.</span>}
          </p>
        </section>
      )}

      {naFila.length > 0 && (
        <section className="space-y-3">
          <h2 className="titulo-condensado text-2xl">Na fila</h2>
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-sm" data-testid="na-fila">
            {naFila.map((j) => (
              <li key={j.job_id} className="flex flex-wrap items-center gap-x-6 gap-y-1 px-5 py-3">
                <span className="titulo-condensado w-8 text-xl text-muted-foreground">{j.posicao}</span>
                <span className="min-w-0 flex-1 truncate">{j.itens.length ? j.itens.join(", ") : "sem itens"}</span>
                <span className="text-sm text-muted-foreground">{j.inicio_previsto ? `começa ${horario(j.inicio_previsto)}` : "sem previsão"}</span>
                <span className="text-sm text-muted-foreground">{j.estimativa_s != null ? duracao(j.estimativa_s) : ""}</span>
              </li>
            ))}
          </ul>
          <Link href="/fila" className="text-sm font-medium text-primary hover:underline">Ver a fila inteira</Link>
        </section>
      )}

      <section className="space-y-3">
        <div className="flex items-center justify-between">
          <h2 className="titulo-condensado text-2xl">Últimas execuções</h2>
          <button onClick={verHistorico} className="text-sm font-medium text-primary hover:underline">Ver o histórico</button>
        </div>
        {!ultimas.data ? <div className="skeleton h-32 rounded-xl" /> : (ultimas.data.execucoes ?? []).length === 0 ? (
          <p className="rounded-xl border border-dashed border-border px-6 py-8 text-center text-muted-foreground">Esta automação ainda não rodou.</p>
        ) : (
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-sm">
            {ultimas.data.execucoes.map((h) => <LinhaDoHistorico key={h.execucao_id} h={h} />)}
          </ul>
        )}
      </section>
    </div>
  );
}

function HistoricoDaAutomacao({ id }: { id: string }) {
  const [antes, setAntes] = useState<string | null>(null);
  const [linhas, setLinhas] = useState<ExecucaoNoHistorico[]>([]);
  const pagina = useApi<Historico>(`/historico?automacao=${id}&limite=30${antes ? `&antes=${encodeURIComponent(antes)}` : ""}`);
  useEffect(() => {
    if (pagina.data) setLinhas((atuais) => (antes ? [...atuais, ...pagina.data!.execucoes] : pagina.data!.execucoes));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pagina.data]);
  return (
    <section className="space-y-3">
      <h2 className="titulo-condensado text-2xl">Histórico</h2>
      {!pagina.data && linhas.length === 0 ? <div className="skeleton h-64 rounded-xl" /> : linhas.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border px-6 py-8 text-center text-muted-foreground">Esta automação ainda não rodou.</p>
      ) : (
        <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-sm" data-testid="historico-da-automacao">
          {linhas.map((h) => <LinhaDoHistorico key={h.execucao_id} h={h} />)}
        </ul>
      )}
      {pagina.data?.cursor && <Button variant="outline" onClick={() => setAntes(pagina.data!.cursor)}>Carregar mais</Button>}
    </section>
  );
}
