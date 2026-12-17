"use client";

import Link from "next/link";
import { AlertTriangle, ArrowRight, Ban, ChevronDown, ChevronUp, Clock, ListOrdered, Play, RotateCcw } from "lucide-react";

import { duracao, ehAnonimo, horario, relativo, rotuloItem, type EmExecucao, type JobNaFila, type JobPerdido, type VisaoFila } from "@/lib/fila";
import { cn } from "@/lib/utils";
import { EmptyState } from "@/components/shared/empty-state";
import { Button } from "@/components/ui/button";

/**
 * A fila para quem não tem "Detalhes técnicos" (ADR-082): o que roda, o que espera, em que ordem, quando
 * começa e termina e por que espera. Sem máquinas. A execução de outra automação aparece anonimizada, só para
 * mostrar a ocupação: sem nome, sem link e sem ação.
 */
export function FilaSimples({ visao, agora, ocupado, podeMexer, prioridade, cancelar, decidir }: {
  visao: VisaoFila;
  agora: Date;
  ocupado: string | null;
  podeMexer: boolean;
  prioridade: (job: JobNaFila, valor: number) => void;
  cancelar: (job: JobNaFila) => void;
  decidir: (job: JobPerdido, decisao: "continuar" | "recomecar") => void;
}) {
  const rodando = visao.em_execucao ?? [];
  const terminos = visao.jobs.map((j) => j.termino_previsto);
  const fim = terminos.length > 0 && terminos.every(Boolean) ? terminos.reduce((a, b) => (a! > b! ? a : b)) : null;
  return (
    <div className="space-y-8" data-testid="fila-simples">
      <section className="faixa-noite overflow-hidden rounded-xl shadow-md">
        <dl className="grid grid-cols-1 divide-[hsl(var(--faixa-divisao))] sm:grid-cols-3 sm:divide-x">
          <Numero rotulo="Em execução" valor={String(rodando.length)} detalhe={rodando.length === 1 ? "automação rodando" : "automações rodando"} />
          <Numero rotulo="Aguardando" valor={String(visao.jobs.length)} detalhe={visao.jobs.length === 1 ? "execução na fila" : "execuções na fila"} />
          <Numero rotulo="A fila termina" valor={visao.jobs.length === 0 ? "—" : fim ? horario(fim, agora) : "Sem previsão"}
            detalhe={visao.jobs.length === 0 ? "nada aguardando" : fim ? relativo(fim, agora) : "alguma execução ainda não tem previsão"} />
        </dl>
      </section>

      {visao.perdidos.length > 0 && <Interrompidas perdidos={visao.perdidos} ocupado={ocupado} decidir={decidir} />}

      <section className="space-y-3" data-testid="fila-em-execucao">
        <h2 className="titulo-condensado text-2xl">Em execução</h2>
        {rodando.length === 0 ? (
          <p className="rounded-xl border border-dashed border-border px-6 py-6 text-muted-foreground">Nenhuma automação em execução no momento.</p>
        ) : (
          <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-sm">
            {rodando.map((r, i) => <LinhaRodando key={r.execucao_id ?? `outra-${i}`} r={r} agora={agora} />)}
          </ul>
        )}
      </section>

      <section className="space-y-3" data-testid="fila-aguardando">
        <h2 className="titulo-condensado text-2xl">Aguardando execução</h2>
        {visao.jobs.length === 0 ? (
          <EmptyState icon={ListOrdered} title="Nenhuma automação aguardando execução"
            description="Quando você pedir uma execução, ela aparece aqui com a ordem, a previsão de início e de término." />
        ) : (
          <ol className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-sm">
            {visao.jobs.map((job) => ehAnonimo(job) ? (
              <li key={`outra-${job.posicao}`} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-4 text-muted-foreground"
                data-testid="job-anonimo">
                <Posicao n={job.posicao} apagada />
                <p className="min-w-0 flex-1 font-medium">Outra automação aguardando execução</p>
                <Previsao inicio={job.inicio_previsto} termino={job.termino_previsto} agora={agora} />
              </li>
            ) : (
              <LinhaAguardando key={job.job_id} job={job} agora={agora} ocupado={ocupado === job.job_id} podeMexer={podeMexer}
                prioridade={prioridade} cancelar={cancelar} />
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}

function Numero({ rotulo, valor, detalhe }: { rotulo: string; valor: string; detalhe: string }) {
  return (
    <div className="px-5 py-4">
      <dt className="text-xs font-bold uppercase tracking-[0.16em] faixa-rotulo">{rotulo}</dt>
      <dd className="titulo-condensado faixa-valor mt-1 text-3xl leading-none">{valor}</dd>
      <dd className="mt-1.5 text-sm faixa-apoio">{detalhe}</dd>
    </div>
  );
}

function Posicao({ n, apagada = false }: { n: number; apagada?: boolean }) {
  return (
    <span className={cn("titulo-condensado flex h-9 w-9 shrink-0 items-center justify-center rounded-md text-lg",
      apagada ? "bg-muted text-muted-foreground" : "bg-secondary text-titulo")}>
      {n}
    </span>
  );
}

function Previsao({ inicio, termino, agora }: { inicio: string | null; termino: string | null; agora: Date }) {
  if (!inicio) return <span className="text-sm font-medium text-warning">Sem previsão de início</span>;
  return (
    <span className="tabular text-sm">
      Começa {horario(inicio, agora)} <ArrowRight className="mx-1 inline h-3.5 w-3.5 text-muted-foreground" />
      termina {termino ? horario(termino, agora) : "sem previsão"}
      <span className="block text-muted-foreground">{relativo(inicio, agora)}</span>
    </span>
  );
}

function itensDe(itens: string[] | undefined): string {
  const lista = itens ?? [];
  if (lista.length === 0) return "";
  return lista.length <= 3 ? lista.join(", ") : `${lista.slice(0, 3).join(", ")} e mais ${lista.length - 3}`;
}

function LinhaRodando({ r, agora }: { r: EmExecucao; agora: Date }) {
  const termina = r.termino_previsto ? `termina ${horario(r.termino_previsto, agora)} (${relativo(r.termino_previsto, agora)})` : "sem previsão de término";
  if (r.anonima || !r.execucao_id) {
    return (
      <li className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-4 text-muted-foreground" data-testid="rodando-anonimo">
        <span className="h-2.5 w-2.5 shrink-0 rounded-full bg-muted-foreground/50" />
        <p className="min-w-0 flex-1 font-medium">Outra automação em execução</p>
        <span className="text-sm">{termina}</span>
      </li>
    );
  }
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-4">
      <span className="h-2.5 w-2.5 shrink-0 animate-pulse-dot rounded-full bg-success" />
      <Link href={`/execucoes/${r.execucao_id}`} className="min-w-0 flex-1 hover:underline">
        <span className="font-semibold text-titulo">{r.automacao ?? "Automação"}</span>
        {itensDe(r.itens) && <span className="text-muted-foreground"> · {itensDe(r.itens)}</span>}
      </Link>
      <span className="text-sm text-muted-foreground">{r.desde ? `desde ${horario(r.desde, agora)} · ` : ""}{termina}</span>
    </li>
  );
}

function LinhaAguardando({ job, agora, ocupado, podeMexer, prioridade, cancelar }: {
  job: JobNaFila; agora: Date; ocupado: boolean; podeMexer: boolean;
  prioridade: (job: JobNaFila, valor: number) => void; cancelar: (job: JobNaFila) => void;
}) {
  return (
    <li className="space-y-2 px-5 py-4" data-testid="job-na-fila">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <Posicao n={job.posicao} />
        <Link href={`/execucoes/${job.execution_id}`} className="min-w-0 flex-1 hover:underline">
          <span className="font-semibold text-titulo">{job.automacao ?? "Automação"}</span>
          {itensDe(job.itens) && <span className="text-muted-foreground"> · {itensDe(job.itens)}</span>}
          {job.estimativa_s != null && <span className="block text-sm text-muted-foreground">leva {duracao(job.estimativa_s)}</span>}
        </Link>
        <Previsao inicio={job.inicio_previsto} termino={job.termino_previsto} agora={agora} />
        {podeMexer && (
          <div className="flex items-center gap-1">
            <span className="inline-flex items-center rounded-md border border-input" title="Prioridade">
              <button className="px-1.5 py-1 text-muted-foreground hover:text-foreground disabled:opacity-40"
                onClick={() => prioridade(job, job.prioridade - 1)} disabled={ocupado} aria-label="Baixar prioridade">
                <ChevronDown className="h-4 w-4" />
              </button>
              <span className="tabular min-w-[2ch] text-center text-sm">{job.prioridade}</span>
              <button className="px-1.5 py-1 text-muted-foreground hover:text-foreground disabled:opacity-40"
                onClick={() => prioridade(job, job.prioridade + 1)} disabled={ocupado} aria-label="Subir prioridade">
                <ChevronUp className="h-4 w-4" />
              </button>
            </span>
            <Button variant="ghost" size="sm" onClick={() => cancelar(job)} disabled={ocupado}
              className="px-2 text-destructive hover:bg-destructive/10 hover:text-destructive" title="Cancelar esta execução">
              <Ban className="h-4 w-4" /> <span className="sr-only">Cancelar</span>
            </Button>
          </div>
        )}
      </div>
      {job.motivos.length > 0 && (
        <ul className="ml-[3.25rem] space-y-1 rounded-md bg-warning/10 px-3 py-2 text-sm" data-testid="motivos">
          {job.motivos.map((m) => (
            <li key={m.texto} className="flex gap-2">
              <Clock className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
              <span className="block first-letter:uppercase">{m.texto}</span>
            </li>
          ))}
        </ul>
      )}
    </li>
  );
}

function Interrompidas({ perdidos, ocupado, decidir }: {
  perdidos: JobPerdido[]; ocupado: string | null; decidir: (job: JobPerdido, decisao: "continuar" | "recomecar") => void;
}) {
  return (
    <section className="space-y-3">
      <div className="flex items-center gap-2">
        <AlertTriangle className="h-5 w-5 text-warning" />
        <h2 className="titulo-condensado text-2xl">Execuções interrompidas</h2>
      </div>
      <p className="text-muted-foreground">
        Estas execuções pararam no meio e esperam uma decisão: continuar de onde pararam ou recomeçar do zero.
      </p>
      <div className="grid gap-3 lg:grid-cols-2">
        {perdidos.map((job) => (
          <article key={job.job_id} className="rounded-lg border border-warning/40 bg-warning/5 p-4">
            <p className="font-semibold text-titulo">{job.automacao ?? "Automação"}</p>
            <p className="text-sm text-muted-foreground">
              {[itensDe(job.itens.map(rotuloItem)), job.perdido_em ? `interrompida ${relativo(job.perdido_em)}` : null].filter(Boolean).join(" · ")}
            </p>
            <div className="mt-4 flex flex-wrap gap-2">
              <Button size="sm" onClick={() => decidir(job, "continuar")} disabled={ocupado === job.job_id}>
                <Play className="h-3.5 w-3.5" /> Continuar
              </Button>
              <Button size="sm" variant="outline" onClick={() => decidir(job, "recomecar")} disabled={ocupado === job.job_id}>
                <RotateCcw className="h-3.5 w-3.5" /> Recomeçar do zero
              </Button>
            </div>
          </article>
        ))}
      </div>
    </section>
  );
}
