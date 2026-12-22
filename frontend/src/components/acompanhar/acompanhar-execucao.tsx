"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import {
  AlertTriangle,
  Camera,
  ChevronLeft,
  ChevronRight,
  Eye,
  EyeOff,
  Lock,
  Maximize2,
  PauseCircle,
  Radio,
  ScrollText,
} from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { useAvisos } from "@/hooks/use-avisos";
import { apiRequest } from "@/lib/api";
import {
  MOTIVOS_SEM_PREVISAO,
  PAUSAS,
  SITUACOES,
  nestaTela,
  relogio,
  semImagem,
  type Acompanhamento,
  type DespachoDoJob,
  type Janela,
  type LinhaDeLog,
  type Passo,
} from "@/lib/acompanhar";
import { duracao, horario, relativo, rotuloItem } from "@/lib/fila";
import { cn } from "@/lib/utils";
import { BotaoContinuar, BotaoEncerrar, BotaoParar, LinhaDaSituacao } from "@/components/painel/controle-da-execucao";
import { PageTitle } from "@/components/shared/page-title";
import { ErrorState } from "@/components/shared/error-state";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { ImagemDoPasso } from "@/components/acompanhar/imagem-do-passo";
import { PendenciasDaExecucao } from "@/components/pendencias/pendencias";

const MAX_LINHAS = 1000;

/** Outra execução: no Portal, a tela dela; na janela da máquina, abre no lugar. */
function LinkDaExecucao({ id, naJanela, children }: { id: string; naJanela?: { abrir: (execucao: string) => void }; children: React.ReactNode }) {
  if (naJanela) {
    return <button type="button" onClick={() => naJanela.abrir(id)} className="font-medium text-primary hover:underline">{children}</button>;
  }
  return <Link href={`/execucoes/${id}`} className="font-medium text-primary hover:underline">{children}</Link>;
}

/** Segundos passados desde `gerado_em`, para os relógios andarem entre um aviso e outro. */
function useRelogio(ativo: boolean): number {
  const [agora, setAgora] = useState(() => Date.now());
  useEffect(() => {
    if (!ativo) return;
    const t = setInterval(() => setAgora(Date.now()), 1000);
    return () => clearInterval(t);
  }, [ativo]);
  return agora;
}

/**
 * ``naJanela`` (a janela da máquina, Fase 5c): sem as saídas para outras telas do Portal (detalhes técnicos,
 * pendências); "continuada" e "continua de" abrem a outra execução no lugar.
 */
export function AcompanharExecucao({ id, naJanela }: { id: string; naJanela?: { abrir: (execucao: string) => void } }) {
  const { token } = useAuth();
  const caminho = `/execucoes/${id}/acompanhar`;
  const { data, error, refetch } = useApi<Acompanhamento>(caminho, { pollMs: 30000 });
  const [logs, setLogs] = useState<LinhaDeLog[]>([]);
  const [mostrarEsperas, setMostrarEsperas] = useState(false);
  const cursor = useRef<string | null>(null);
  const podeLogs = data?.pode.ver_telas_e_logs ?? false;
  // Várias janelas ao mesmo tempo: null mostra o log de todas.
  const [janelaEscolhida, setJanelaEscolhida] = useState<number | null>(null);

  const buscarLogs = useCallback(
    async (doInicio: boolean) => {
      if (!token || !podeLogs) return;
      // Com os passos: cada ação aparece no log, também a que a automação só registrou com um print.
      const params = new URLSearchParams({ limite: "300", esconder_espera: String(!mostrarEsperas), com_passos: "true" });
      if (!doInicio && cursor.current) params.set("depois", cursor.current);
      try {
        const pagina = await apiRequest<{ logs: LinhaDeLog[]; cursor: string | null }>(`/execucoes/${id}/logs?${params}`, { token });
        cursor.current = pagina.cursor ?? cursor.current;
        setLogs((anteriores) => {
          if (doInicio) return pagina.logs.slice(-MAX_LINHAS);
          // Duas buscas que se cruzam trazem as mesmas linhas: cada uma entra uma vez só.
          const vistas = new Set(anteriores.map((l) => l.id));
          return [...anteriores, ...pagina.logs.filter((l) => !vistas.has(l.id))].slice(-MAX_LINHAS);
        });
      } catch {
        /* a próxima releitura tenta de novo */
      }
    },
    [id, token, podeLogs, mostrarEsperas],
  );

  useEffect(() => {
    cursor.current = null;
    void buscarLogs(true);
  }, [buscarLogs]);

  // Um pedido por vez e no mínimo a cada 3 s (ver ``useAvisos``): a tela e o log juntos.
  const aoVivo = useAvisos(`/execucoes/${id}/avisos`, () => Promise.all([refetch(), buscarLogs(false)]), 400);

  const agoraMs = useRelogio(Boolean(data?.rodando));

  if (error && !data) return <ErrorState message={error} onRetry={() => void refetch()} />;
  if (!data) return <Carregando />;

  const passou = Math.max(0, Math.floor((agoraMs - new Date(data.gerado_em).getTime()) / 1000));
  const situacao = SITUACOES[data.execucao.status] ?? { texto: data.execucao.status, tom: "neutral" as const };
  const titulo = data.automacao.nome ?? "Execução";
  const tecnica = data.tecnica !== false;
  const janelas = data.agora.janelas ?? [];
  const janela = janelas.find((j) => j.numero === janelaEscolhida) ?? null;

  return (
    <div className="space-y-6">
      <PageTitle
        eyebrow="Acompanhar"
        title={titulo}
        description={`Execução ${data.execucao.id}${data.automacao.versao ? ` · versão ${data.automacao.versao}` : ""} · pedida ${relativo(data.execucao.criada_em)}`}
        actions={
          <div className="flex items-center gap-2">
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground" title={aoVivo ? "Atualiza sozinha" : "Sem conexão ao vivo: relendo a cada 30 s"}>
              <Radio className={cn("h-3.5 w-3.5", aoVivo ? "text-success" : "text-warning")} />
              {aoVivo ? "Ao vivo" : "Reconectando"}
            </span>
            {data.pode.controlar && data.rodando && data.situacao?.tipo === "cancelamento_sem_resposta" && (
              <BotaoEncerrar execucaoId={data.execucao.id} recebido={data.situacao.recebido} grande aoEncerrar={() => void refetch()} />
            )}
            {data.pode.controlar && data.rodando && (
              <BotaoParar execucaoId={data.execucao.id} grande situacao={data.situacao} aoParar={() => void refetch()}
                modo={data.jobs.find((j) => j.status === "running" || j.status === "cancelling")?.modo ?? null} />
            )}
            {data.pode.controlar && !data.rodando && data.execucao.status === "cancelled" && !data.execucao.continuada_em && (
              <BotaoContinuar execucaoId={data.execucao.id} size="md" aoContinuar={naJanela?.abrir} />
            )}
            {!naJanela && tecnica && (
              <Button variant="outline" size="sm" asChild>
                <Link href={`/executions/${data.execucao.id}`}>Detalhes técnicos</Link>
              </Button>
            )}
          </div>
        }
      />

      <Faixa data={data} passou={passou} situacao={situacao} />

      {!tecnica && !data.rodando && data.execucao.falha && (
        <div className="rounded-lg border border-destructive/30 bg-destructive/5 px-5 py-4" role="status" data-testid="falha-explicada">
          <p className="flex items-center gap-2 font-semibold text-titulo">
            <AlertTriangle className="h-5 w-5 text-destructive" /> {data.execucao.falha}
          </p>
          {data.execucao.o_que_fazer && <p className="mt-1 text-muted-foreground">{data.execucao.o_que_fazer}</p>}
        </div>
      )}

      {!data.rodando && !naJanela && <PendenciasDaExecucao execucaoId={data.execucao.id} />}

      {data.situacao && data.situacao.tipo !== "pausa" && <LinhaDaSituacao situacao={data.situacao} className="py-2.5 text-base" />}
      {(data.execucao.continua_de || data.execucao.continuada_em) && (
        <p className="flex flex-wrap gap-x-4 text-sm text-muted-foreground" data-testid="continuacao">
          {data.execucao.continua_de && (
            <span>Continua a execução <LinkDaExecucao id={data.execucao.continua_de} naJanela={naJanela}>que foi cancelada</LinkDaExecucao>: só com o que faltava.</span>
          )}
          {data.execucao.continuada_em && (
            <span>Esta execução foi <LinkDaExecucao id={data.execucao.continuada_em} naJanela={naJanela}>continuada numa nova</LinkDaExecucao>.</span>
          )}
        </p>
      )}
      {data.agora.pausa && (
        <div className="flex items-center gap-2 rounded-lg border border-info/30 bg-info/10 px-4 py-2.5 text-sm">
          <PauseCircle className="h-4 w-4 text-info" />
          <span>
            <strong>{PAUSAS[data.agora.pausa.motivo] ?? "Pausada"}</strong>
            {data.agora.pausa.detalhe ? ` · ${data.agora.pausa.detalhe}` : ""} · desde {horario(data.agora.pausa.desde)}. Esse tempo
            não entra na estimativa.
            {data.agora.pausa.motivo === "pessoa" && (
              <>
                {" "}{data.agora.pausa.orientacao ?? ""}{" "}
                <Link href="/pendencias" className="font-medium text-primary hover:underline">Ver em Pendências</Link>
              </>
            )}
          </span>
        </div>
      )}
      {data.agora.atencoes.length > 0 && (
        <div className="rounded-lg border border-warning/40 bg-warning/5 px-4 py-3 text-sm">
          <p className="mb-1 flex items-center gap-2 font-semibold text-titulo">
            <AlertTriangle className="h-4 w-4 text-warning" /> Precisa de uma pessoa
          </p>
          <ul className="space-y-0.5">
            {data.agora.atencoes.map((a) => (
              <li key={a.id}>
                {a.item ? <span className="tabular mr-1.5 rounded bg-secondary px-1.5 text-xs">{a.item}</span> : null}
                {a.motivo}
              </li>
            ))}
          </ul>
        </div>
      )}

      {data.pode.ver_telas_e_logs ? (
        <>
        {janelas.length > 1 && (
          <Janelas data={data} janelas={janelas} passou={passou} escolhida={janela?.numero ?? null} escolher={setJanelaEscolhida} />
        )}
        {/* Com várias janelas e nenhuma escolhida, a tela grande trocaria de item o tempo todo: só os quadros e o log. */}
        <div className={cn("grid gap-4", (janela || janelas.length < 2) && "xl:grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)]")}>
          {(janela || janelas.length < 2) && (
            <TelaAoVivo key={janela?.numero ?? "unica"} data={data} passou={passou} janela={janela} />
          )}
          <LogAoVivo linhas={janela ? logs.filter((l) => l.item != null && janela.itens.includes(l.item)) : logs}
            janela={janela?.numero} janelas={janela ? undefined : janelas}
            telas={janelas.length > 1 ? janelas.map((j) => j.numero) : []} escolher={setJanelaEscolhida} mostrarEsperas={mostrarEsperas} alternar={() => setMostrarEsperas((v) => !v)}
            titulo={tecnica ? "Log ao vivo" : "Detalhes da execução"} />
        </div>
        </>
      ) : (
        <div className="flex items-start gap-3 rounded-lg border border-dashed border-border bg-muted/40 px-5 py-6 text-sm">
          <Lock className="mt-0.5 h-5 w-5 text-muted-foreground" />
          <div>
            <p className="font-semibold text-titulo">Telas e logs desta automação são restritos</p>
            <p className="text-muted-foreground">
              Você acompanha o andamento, mas as imagens e o log mostram dados de clientes. Peça ao administrador a permissão
              “Ver telas e logs” nesta automação.
            </p>
          </div>
        </div>
      )}

      <Etapas data={data} />
      {tecnica && <Jobs data={data} />}
    </div>
  );
}

function Carregando() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Carregando a execução">
      <div className="skeleton h-10 w-72" />
      <div className="skeleton h-28 w-full rounded-xl" />
      <div className="grid gap-4 xl:grid-cols-[1.6fr_1fr]">
        <div className="skeleton h-96" />
        <div className="skeleton h-96" />
      </div>
    </div>
  );
}

function Faixa({ data, passou, situacao }: { data: Acompanhamento; passou: number; situacao: { texto: string; tom: string } }) {
  const p = data.agora.progresso;
  const decorrido = data.decorrido_s != null ? data.decorrido_s + (data.rodando ? passou : 0) : null;
  const falta = data.falta_s != null ? Math.max(data.falta_s - passou, 0) : null;
  const motivo = data.jobs.find((j) => j.status === "running" && j.motivo_sem_previsao)?.motivo_sem_previsao;
  const etapa = data.agora.etapa_atual;
  const juntos = (data.agora.janelas ?? []).filter((j) => j.item).length;
  return (
    <section className="faixa-noite overflow-hidden rounded-xl shadow-md">
      <dl className="grid grid-cols-2 divide-[hsl(var(--faixa-divisao))] md:grid-cols-5 md:divide-x">
        <Numero rotulo="Situação" valor={situacao.texto} detalhe={juntos > 1 ? `${juntos} itens ao mesmo tempo` : etapa ? `etapa ${etapa.etapa}${etapa.item ? ` · item ${etapa.item}` : ""}` : data.agora.conclusao?.resumo ?? "—"} pulso={data.rodando} />
        <Numero rotulo="Decorrido" valor={relogio(decorrido)} detalhe={data.execucao.iniciada_em ? `desde ${horario(data.execucao.iniciada_em)}` : "ainda não começou"} />
        <Numero
          rotulo="Falta"
          valor={!data.rodando ? "—" : falta != null ? duracao(falta) : "Sem previsão"}
          detalhe={!data.rodando ? "não está rodando" : falta != null ? "pelas etapas que faltam" : MOTIVOS_SEM_PREVISAO[motivo ?? ""] ?? "sem base de histórico"}
          alerta={data.rodando && falta == null}
        />
        <Numero
          rotulo="Término previsto"
          valor={data.execucao.concluida_em ? horario(data.execucao.concluida_em) : data.termino_previsto ? horario(data.termino_previsto) : "—"}
          detalhe={data.execucao.concluida_em ? "terminou" : data.termino_previsto ? relativo(data.termino_previsto) : "sem previsão"}
        />
        <div className="col-span-2 px-5 py-4 md:col-span-1">
          <dt className="text-xs font-bold uppercase tracking-[0.16em] faixa-rotulo">Progresso</dt>
          <dd className="titulo-condensado mt-1 text-3xl leading-none">{p ? `${p.atual}/${p.total}` : "—"}</dd>
          <dd className="mt-2 h-1.5 overflow-hidden rounded-full bg-[hsl(var(--faixa-divisao))]">
            <div className="h-full rounded-full bg-primary transition-[width]" style={{ width: p ? `${Math.round((p.atual / Math.max(p.total, 1)) * 100)}%` : "0%" }} />
          </dd>
          <dd className="mt-1.5 truncate text-xs faixa-apoio">{p?.rotulo ?? "a automação não informou progresso"}</dd>
        </div>
      </dl>
    </section>
  );
}

function Numero({ rotulo, valor, detalhe, alerta, pulso }: { rotulo: string; valor: string; detalhe: string; alerta?: boolean; pulso?: boolean }) {
  return (
    <div className="px-5 py-4">
      <dt className="text-xs font-bold uppercase tracking-[0.16em] faixa-rotulo">{rotulo}</dt>
      <dd className={cn("titulo-condensado mt-1 flex items-center gap-2 text-3xl leading-none", alerta ? "faixa-alerta" : "faixa-valor")}>
        {pulso && <span className="h-2 w-2 animate-pulse-dot rounded-full bg-success" />}
        {valor}
      </dd>
      <dd className="mt-1.5 truncate text-xs faixa-apoio">{detalhe}</dd>
    </div>
  );
}

/** Uma tela por janela (ADR-083): cada uma com a sua empresa, o último print e se espera uma pessoa. Clicar mostra
 * embaixo só os passos e o log dela. */
function Janelas({ data, janelas, passou, escolhida, escolher }: {
  data: Acompanhamento; janelas: Janela[]; passou: number; escolhida: number | null; escolher: (numero: number | null) => void;
}) {
  const nomes = new Map(data.estimativa.jobs.flatMap((j) => j.etapas).map((e) => [e.etapa, e.nome]));
  return (
    <section className="space-y-3" data-testid="janelas">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="titulo-condensado text-xl">{data.rodando ? `${janelas.length} telas ao mesmo tempo` : `Última tela de cada uma das ${janelas.length} janelas`}</h2>
        {escolhida != null && (
          <Button size="sm" variant="outline" onClick={() => escolher(null)}>Ver todas juntas</Button>
        )}
        {escolhida == null && <p className="text-sm text-muted-foreground">Clique numa tela para ver só os passos e o log dela.</p>}
      </div>
      <div className={cn("grid gap-3 sm:grid-cols-2", janelas.length === 3 || janelas.length > 4 ? "xl:grid-cols-3" : janelas.length === 4 && "xl:grid-cols-4")}>
        {janelas.map((j) => {
          const ativa = j.numero === escolhida;
          const esperando = j.pausa ?? null;
          const doAnterior = Boolean(j.item && j.tela && j.tela.item !== j.item);
          const segundos = data.rodando && j.tela?.segundos_nesta_tela != null ? j.tela.segundos_nesta_tela + passou : null;
          return (
            <button key={j.numero} type="button" aria-pressed={ativa} data-testid="janela" onClick={() => escolher(ativa ? null : j.numero)}
              className={cn("overflow-hidden rounded-lg border bg-card text-left shadow-sm transition-shadow hover:shadow-md",
                esperando ? "border-warning ring-2 ring-warning/40" : ativa ? "border-primary ring-2 ring-primary/40" : "border-border")}>
              <span className="flex items-start justify-between gap-2 px-3 py-2.5">
                <span className="min-w-0">
                  <span className="block text-xs text-muted-foreground">Tela {j.numero}{j.maquina ? ` · ${j.maquina}` : ""}</span>
                  <span className="block truncate font-semibold text-titulo">
                    {j.item ? j.rotulo ?? j.item : data.rodando ? "Entre um item e outro" : "Terminou"}
                  </span>
                </span>
                {j.item && !esperando && <span className="mt-1.5 h-2.5 w-2.5 shrink-0 animate-pulse-dot rounded-full bg-success" aria-label="Trabalhando" />}
                {esperando && <PauseCircle className="h-5 w-5 shrink-0 text-warning" aria-label="Esperando uma pessoa" />}
              </span>
              <span className="relative block bg-[hsl(var(--tela-fundo))]">
                <ImagemDoPasso execucao={data.execucao.id} imagem={j.tela?.imagem_id ?? null} tamanho="media" alt={`Tela ${j.numero}: ${j.tela?.rotulo ?? "sem imagem ainda"}`}
                  recusada={semImagem(j.tela?.imagem)} pronta={j.tela?.imagem?.situacao === "pronta"} className={cn("aspect-video w-full", doAnterior && "opacity-40")} />
                {doAnterior ? (
                  <span className="absolute bottom-2 left-2 rounded bg-[#0e1729]/85 px-2 py-0.5 text-xs text-white">tela do item anterior</span>
                ) : segundos != null ? (
                  <span className="titulo-condensado absolute bottom-2 left-2 rounded bg-[#0e1729]/85 px-2 py-0.5 text-white">{nestaTela(segundos)}</span>
                ) : null}
              </span>
              <span className={cn("block truncate px-3 py-2 text-sm", esperando || j.sem_sinal_desde ? "font-medium text-warning" : "text-muted-foreground")}>
                {esperando ? `${PAUSAS[esperando.motivo] ?? "Pausada"}${esperando.detalhe ? `: ${esperando.detalhe}` : ""}`
                  : j.sem_sinal_desde ? `Sem sinal desde ${horario(j.sem_sinal_desde)}`
                  : j.espera?.rotulo ?? (j.etapa ? nomes.get(j.etapa) ?? j.etapa : null)
                  ?? `${j.itens.length} ${j.itens.length === 1 ? "item passou" : "itens passaram"} por aqui`}
              </span>
            </button>
          );
        })}
      </div>
    </section>
  );
}

function TelaAoVivo({ data, passou, janela }: { data: Acompanhamento; passou: number; janela: Janela | null }) {
  const passos = useMemo(
    () => (janela ? data.agora.passos.filter((p) => p.item != null && janela.itens.includes(p.item)) : data.agora.passos),
    [data.agora.passos, janela],
  );
  const comImagem = useMemo(() => passos.filter((p) => p.imagem_id), [passos]);
  const [fixado, setFixado] = useState<string | null>(null);
  const [ampliada, setAmpliada] = useState(false);
  const trilha = useRef<HTMLDivElement>(null);
  const tela = janela ? janela.tela : data.agora.tela;
  const escolhido: Passo | null = fixado ? passos.find((p) => p.id === fixado) ?? null : null;
  const imagemId = escolhido ? escolhido.imagem_id : tela?.imagem_id ?? null;
  const recusa = semImagem(escolhido ? escolhido.imagem : tela?.imagem);
  const pronta = (escolhido ? escolhido.imagem : tela?.imagem)?.situacao === "pronta";
  const segundos = !escolhido && tela?.segundos_nesta_tela != null ? tela.segundos_nesta_tela + passou : null;
  const indice = escolhido ? comImagem.findIndex((p) => p.id === escolhido.id) : comImagem.length - 1;

  function irPara(delta: number) {
    const alvo = comImagem[Math.min(Math.max(indice + delta, 0), comImagem.length - 1)];
    if (!alvo) return;
    setFixado(alvo === comImagem[comImagem.length - 1] ? null : alvo.id);
  }

  return (
    <section className="overflow-hidden rounded-lg border border-border bg-card shadow-sm">
      <header className="flex items-center justify-between gap-3 border-b border-border px-4 py-3">
        <div className="min-w-0">
          <p className="eyebrow text-xs">{escolhido ? "Passo anterior" : data.rodando ? "Tela agora" : "Última tela"}{janela ? ` · tela ${janela.numero}` : ""}</p>
          <p className="truncate font-semibold text-titulo">{(escolhido ?? tela)?.rotulo ?? "Sem passos com imagem ainda"}</p>
        </div>
        <div className="flex shrink-0 items-center gap-1">
          {escolhido && (
            <Button size="sm" variant="primary" onClick={() => setFixado(null)}>
              <Radio className="h-3.5 w-3.5" /> Voltar ao vivo
            </Button>
          )}
          <Button size="icon" variant="ghost" onClick={() => irPara(-1)} disabled={indice <= 0} aria-label="Passo anterior">
            <ChevronLeft className="h-4 w-4" />
          </Button>
          <Button size="icon" variant="ghost" onClick={() => irPara(1)} disabled={indice >= comImagem.length - 1} aria-label="Próximo passo">
            <ChevronRight className="h-4 w-4" />
          </Button>
          <Button size="icon" variant="ghost" onClick={() => setAmpliada(true)} disabled={!imagemId || Boolean(recusa)} aria-label="Ampliar a tela">
            <Maximize2 className="h-4 w-4" />
          </Button>
        </div>
      </header>
      <div className="relative bg-[hsl(var(--tela-fundo))]">
        <ImagemDoPasso execucao={data.execucao.id} imagem={imagemId} tamanho="media" alt={(escolhido ?? tela)?.rotulo ?? "Tela"} recusada={recusa} pronta={pronta} className="aspect-video w-full" />
        {segundos != null && (
          <span className="titulo-condensado absolute bottom-3 left-3 rounded-md bg-[#0e1729]/85 px-2.5 py-1 text-base text-white ring-1 ring-nevoa/40">
            {nestaTela(segundos)}
            {tela?.espera_rotulo ? <span className="ml-1.5 font-sans text-xs text-nevoa">· {tela.espera_rotulo}</span> : null}
          </span>
        )}
        {(escolhido ?? tela)?.item && (
          <span className="tabular absolute right-3 top-3 rounded bg-[#0e1729]/85 px-2 py-0.5 text-xs text-white">item {(escolhido ?? tela)?.item}</span>
        )}
      </div>
      {comImagem.length > 0 && (
        <div ref={trilha} className="flex gap-2 overflow-x-auto border-t border-border p-3" aria-label="Passos com imagem">
          {comImagem.map((p, i) => {
            const ativo = escolhido ? p.id === escolhido.id : i === comImagem.length - 1;
            return (
              <button
                key={p.id}
                onClick={() => setFixado(i === comImagem.length - 1 ? null : p.id)}
                className={cn("w-28 shrink-0 overflow-hidden rounded-md border text-left", ativo ? "border-primary ring-2 ring-primary/40" : "border-border")}
                title={`${p.rotulo ?? ""} · ${horario(p.quando)}`}
              >
                <ImagemDoPasso execucao={data.execucao.id} imagem={p.imagem_id} tamanho="miniatura" alt={p.rotulo ?? "Passo"} recusada={semImagem(p.imagem)} pronta={p.imagem?.situacao === "pronta"} className="aspect-video w-full" />
                <span className={cn("block truncate px-1.5 py-1 text-xs", p.tipo === "falha" ? "text-destructive" : "text-muted-foreground")}>{p.rotulo}</span>
              </button>
            );
          })}
        </div>
      )}
      <Modal open={ampliada} onClose={() => setAmpliada(false)} title={(escolhido ?? tela)?.rotulo ?? "Tela"} className="max-w-6xl">
        {ampliada && imagemId ? <ImagemDoPasso execucao={data.execucao.id} imagem={imagemId} tamanho="cheia" alt="Tela ampliada" pronta={pronta} className="w-full" /> : null}
      </Modal>
    </section>
  );
}

const CORES_NIVEL: Record<string, string> = {
  debug: "text-muted-foreground",
  info: "text-foreground",
  aviso: "text-warning",
  erro: "text-destructive",
  passo: "text-muted-foreground",
  critico: "text-destructive font-semibold",
};

function LogAoVivo({ linhas, janela, janelas, telas = [], escolher, mostrarEsperas, alternar, titulo }: {
  linhas: LinhaDeLog[]; janela?: number; janelas?: Janela[]; telas?: number[]; escolher?: (numero: number | null) => void;
  mostrarEsperas: boolean; alternar: () => void; titulo: string;
}) {
  const caixa = useRef<HTMLDivElement>(null);
  // O log de todas as janelas juntas: cada linha diz de qual tela é.
  const telaDoItem = useMemo(() => {
    const mapa = new Map<string, number>();
    if ((janelas?.length ?? 0) > 1) for (const j of janelas ?? []) for (const i of j.itens) mapa.set(i, j.numero);
    return mapa;
  }, [janelas]);
  const colado = useRef(true);
  useEffect(() => {
    const el = caixa.current;
    if (el && colado.current) el.scrollTop = el.scrollHeight;
  }, [linhas]);
  return (
    <section className="flex min-h-[24rem] flex-col overflow-hidden rounded-lg border border-border bg-card shadow-sm xl:max-h-[38rem]">
      <header className="flex items-center justify-between gap-2 border-b border-border px-4 py-3">
        <p className="flex items-center gap-2 font-semibold text-titulo">
          <ScrollText className="h-4 w-4 text-muted-foreground" /> {titulo}
        </p>
        {telas.length > 1 && escolher && (
          // Filtro do log por tela: o mesmo que clicar no quadro da tela, lá em cima.
          <div className="flex flex-wrap gap-1" role="group" aria-label="Mostrar o log de" data-testid="filtro-de-tela">
            {[null, ...telas].map((n) => (
              <Button key={n ?? "todas"} size="sm" variant={(janela ?? null) === n ? "secondary" : "ghost"} aria-pressed={(janela ?? null) === n}
                onClick={() => escolher(n)}>
                {n == null ? "Todas" : `Tela ${n}`}
              </Button>
            ))}
          </div>
        )}
        <Button size="sm" variant="ghost" onClick={alternar} aria-pressed={mostrarEsperas}>
          {mostrarEsperas ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
          {mostrarEsperas ? "Ocultar esperas" : "Mostrar esperas"}
        </Button>
      </header>
      <div
        ref={caixa}
        onScroll={(e) => {
          const el = e.currentTarget;
          colado.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40;
        }}
        className="flex-1 overflow-y-auto bg-muted/40 px-3 py-2 font-mono text-xs leading-relaxed"
        data-testid="log-ao-vivo"
      >
        {linhas.length === 0 ? (
          <p className="py-8 text-center font-sans text-sm text-muted-foreground">Nada registrado ainda.</p>
        ) : (
          linhas.map((l) => (
            <p key={l.id} className={cn("whitespace-pre-wrap break-words", CORES_NIVEL[l.nivel ?? "info"], l.espera && "opacity-60")}
              data-nivel={l.nivel ?? "info"}>
              <span className="mr-2 text-muted-foreground">{new Date(l.quando).toLocaleTimeString("pt-BR")}</span>
              {l.item && telaDoItem.has(l.item) ? (
                <button type="button" onClick={() => escolher?.(telaDoItem.get(l.item!) ?? null)} title="Mostrar só esta tela"
                  className="mr-1.5 rounded bg-secondary px-1 font-sans font-semibold text-titulo hover:bg-primary hover:text-primary-foreground">
                  Tela {telaDoItem.get(l.item)}
                </button>
              ) : null}
              {l.item ? <span className="mr-1.5 text-muted-foreground">[{l.item}]</span> : null}
              {l.nivel === "passo" && <Camera className="mr-1 inline h-3 w-3 align-[-2px]" aria-label="Ação com print" />}
              {l.texto}
            </p>
          ))
        )}
      </div>
    </section>
  );
}

const SITUACAO_ETAPA: Record<string, { texto: string; tom: "success" | "warning" | "destructive" | "info" | "neutral" }> = {
  pendente: { texto: "A fazer", tom: "neutral" },
  executando: { texto: "Fazendo", tom: "info" },
  ok: { texto: "Feita", tom: "success" },
  erro: { texto: "Erro", tom: "destructive" },
  interrompida: { texto: "Interrompida", tom: "warning" },
};

function Etapas({ data }: { data: Acompanhamento }) {
  const linhas = data.estimativa.jobs.flatMap((j) => j.etapas);
  if (linhas.length === 0) return null;
  return (
    <section className="space-y-3">
      <h2 className="titulo-condensado text-xl">Etapas: estimativa e tempo real</h2>
      <div className="overflow-x-auto rounded-lg border border-border bg-card shadow-sm">
        <table className="w-full text-sm">
          <thead className="bg-muted text-left text-xs font-bold uppercase tracking-[0.12em] text-muted-foreground">
            <tr>
              <th className="px-4 py-2.5">Etapa</th>
              <th className="px-4 py-2.5">Item</th>
              <th className="px-4 py-2.5">Situação</th>
              <th className="px-4 py-2.5">Estimativa</th>
              <th className="px-4 py-2.5">Real</th>
              <th className="px-4 py-2.5">Base</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-border">
            {linhas.map((e) => {
              const s = SITUACAO_ETAPA[e.situacao] ?? { texto: e.situacao, tom: "neutral" as const };
              return (
                <tr key={`${e.etapa}-${e.item ?? ""}`}>
                  <td className="px-4 py-2.5 font-medium text-titulo">{e.nome}</td>
                  <td className="tabular px-4 py-2.5 text-xs">{e.item ?? "—"}</td>
                  <td className="px-4 py-2.5"><Badge tone={s.tom}>{s.texto}</Badge></td>
                  <td className="px-4 py-2.5">
                    {e.estimativa_s != null ? <span className="titulo-condensado text-base">{duracao(e.estimativa_s)}</span> : <span className="font-medium text-warning">Sem previsão</span>}
                    {e.tarefas_previstas != null && <span className="ml-1.5 text-xs text-muted-foreground">{e.tarefas_feitas}/{e.tarefas_previstas}</span>}
                  </td>
                  <td className="px-4 py-2.5">{e.real_s != null ? duracao(e.real_s) : "—"}</td>
                  <td className="px-4 py-2.5 text-xs text-muted-foreground first-letter:uppercase">{e.base?.texto ?? e.motivo_texto ?? "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </section>
  );
}

/** O rastro do despacho (17/12/2026): preferencial, usada, por que foi para outra, prioridade e quanto esperou. */
function ComoFoiEscolhida({ d }: { d: DespachoDoJob }) {
  const prioridade = d.prioridade_pedida && d.prioridade_aplicada && d.prioridade_pedida !== d.prioridade_aplicada
    ? `${d.prioridade_pedida} → ${d.prioridade_aplicada} (subiu esperando)` : d.prioridade_aplicada;
  return (
    <dl className="mt-3 space-y-1 border-t border-border pt-2 text-xs text-muted-foreground" data-testid="rastro-do-despacho">
      {d.preferencial && (
        <div className="flex gap-1">
          <dt>Preferencial:</dt>
          <dd className="font-medium text-foreground">{d.preferencial}{d.alternativa ? "" : " (usada)"}</dd>
        </div>
      )}
      {d.alternativa && (
        <div><dt className="inline">Foi para a alternativa {d.usada}:</dt> <dd className="inline">{d.motivo ?? "sem motivo registrado"}</dd></div>
      )}
      {prioridade && <div className="flex gap-1"><dt>Prioridade:</dt><dd>{prioridade}</dd></div>}
      {d.espera_s != null && <div className="flex gap-1"><dt>Esperou na fila:</dt><dd>{d.espera_s < 60 ? "menos de 1 min" : duracao(d.espera_s)}</dd></div>}
    </dl>
  );
}

function Jobs({ data }: { data: Acompanhamento }) {
  return (
    <section className="space-y-3">
      <h2 className="titulo-condensado text-xl">Onde roda</h2>
      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {data.jobs.map((j) => {
          const s = SITUACOES[j.status] ?? { texto: j.status, tom: "neutral" as const };
          return (
            <article key={j.job_id} className="rounded-lg border border-border bg-card p-4 text-sm shadow-sm">
              <div className="flex items-start justify-between gap-2">
                <div className="min-w-0">
                  <p className="truncate font-semibold text-titulo">{j.maquina_nome ?? "Máquina ainda não definida"}</p>
                  <p className="text-xs text-muted-foreground">
                    {j.modo === "direct" ? "Modo direto" : j.modo ? "Agent" : "—"}
                    {j.tentativa ? ` · tentativa ${j.tentativa}` : ""}
                  </p>
                </div>
                <Badge tone={s.tom}>{s.texto}</Badge>
              </div>
              <p className="mt-2 flex flex-wrap gap-1">
                {j.itens.slice(0, 6).map((i) => (
                  <span key={rotuloItem(i)} className="tabular rounded bg-secondary px-1.5 py-0.5 text-xs">{rotuloItem(i)}</span>
                ))}
              </p>
              {j.status === "running" && (
                <p className="mt-2 text-xs text-muted-foreground">
                  {j.falta_s != null ? `falta ${duracao(j.falta_s)}` : `sem previsão: ${MOTIVOS_SEM_PREVISAO[j.motivo_sem_previsao ?? ""] ?? "sem base"}`}
                </p>
              )}
              {j.falha && <p className="mt-2 text-xs text-destructive">{j.falha}</p>}
              {j.despacho && <ComoFoiEscolhida d={j.despacho} />}
            </article>
          );
        })}
      </div>
    </section>
  );
}
