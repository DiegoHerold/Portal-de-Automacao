"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, CheckCircle2, ChevronDown, Hourglass, Loader } from "lucide-react";

import { ErrorState } from "@/components/shared/error-state";
import { MetaBadge } from "@/components/ui/status-badge";
import { SkeletonText } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { ErroDaApi, apiRequest } from "@/lib/api";
import { ESTADOS_ANDANDO, type MaquinaNaDistribuicao } from "@/lib/distribuicao";
import { quemResolve, type ErroExplicado } from "@/lib/erros";
import { horario } from "@/lib/fila";
import {
  AGUARDANDO_AGENTE,
  caminhoDaImplantacao,
  duracaoDaEtapa,
  duracaoEmMs,
  etapasNaOrdem,
  medidasDoDownload,
  nomeDaEtapa,
  progressoMedido,
  telaDaConfiguracao,
  testesParaMostrar,
  type EtapaNoRelatorio,
  type Implantacao,
  type ItemDeTeste,
  type TestesDaImplantacao,
} from "@/lib/implantacao";
import { corDoTom, situacaoDaEtapaMeta, situacaoDaImplantacaoMeta, situacaoDoTesteMeta, type StatusMeta } from "@/lib/status";
import { haQuanto } from "@/lib/tempo";
import { cn } from "@/lib/utils";

/*
 * A implantação de uma versão numa máquina (Fase 4, 10/12/2026): "Aguardando agente" e as dez etapas, com a situação,
 * os horários, a duração, o que o download mediu (bytes, velocidade, tentativas; barra só com o ``progresso`` real), o
 * detalhe e o código do erro; depois os testes de prontidão, item a item. Vem de
 * GET /distribuicoes/{id}/maquinas/{maquina_id}/implantacao; 404 = a máquina ainda não mandou o relatório.
 */

export const SEM_RELATORIO = "A máquina ainda não mandou o relatório da implantação.";

type Estado = { dados: Implantacao | null; semRelatorio: boolean; erro: string | null; carregando: boolean };

/** Lê o relatório e, com ``pollMs``, relê enquanto a distribuição anda (como a tela da distribuição). */
function useImplantacao(distribuicaoId: string | number, maquinaId: string, pollMs?: number) {
  const { token } = useAuth();
  const [tentativa, setTentativa] = useState(0);
  const [estado, setEstado] = useState<Estado>({ dados: null, semRelatorio: false, erro: null, carregando: true });
  const caminho = caminhoDaImplantacao(distribuicaoId, maquinaId);

  useEffect(() => {
    if (!token) return;
    let vivo = true;
    const ler = () => {
      apiRequest<Implantacao>(caminho, { token })
        .then((dados) => vivo && setEstado({ dados, semRelatorio: false, erro: null, carregando: false }))
        .catch((e: unknown) => {
          if (!vivo) return;
          if (e instanceof ErroDaApi && e.status === 404) setEstado({ dados: null, semRelatorio: true, erro: null, carregando: false });
          // Erro de rede no meio da releitura: mantém o último relatório e avisa.
          else setEstado((atual) => ({ ...atual, erro: e instanceof Error ? e.message : "Erro na comunicação com o Portal.", carregando: false }));
        });
    };
    ler();
    const relogio = pollMs ? setInterval(ler, pollMs) : null;
    return () => {
      vivo = false;
      if (relogio) clearInterval(relogio);
    };
  }, [token, caminho, pollMs, tentativa]);

  return { ...estado, reler: () => setTentativa((n) => n + 1) };
}

export function ImplantacaoDaMaquina({ distribuicaoId, maquina, automationId, relerMs, rotuloDoCampo }: {
  distribuicaoId: string | number;
  maquina: MaquinaNaDistribuicao;
  automationId: string | number;
  /** Relê a cada tanto enquanto a distribuição está em andamento. */
  relerMs?: number;
  rotuloDoCampo: (chave: string) => string;
}) {
  const r = useImplantacao(distribuicaoId, maquina.maquina_id, relerMs);

  let conteudo: ReactNode;
  if (r.carregando && !r.dados) conteudo = <SkeletonText lines={5} />;
  else if (r.dados) conteudo = <Relatorio i={r.dados} automationId={automationId} rotuloDoCampo={rotuloDoCampo} />;
  else if (r.semRelatorio) conteudo = <SemRelatorio maquina={maquina} />;
  else conteudo = <ErrorState message={r.erro} onRetry={r.reler} />;

  return (
    <div className="mt-3 space-y-5 rounded-lg border border-border bg-muted/20 p-4" data-testid="implantacao">
      {conteudo}
      {r.dados && r.erro && <p className="text-sm text-warning" data-testid="erro-ao-reler">Não deu para reler agora: {r.erro}</p>}
    </div>
  );
}

/** Sem relatório: na fila ou a caminho, "Aguardando agente" é a etapa atual; senão, só o aviso. */
function SemRelatorio({ maquina }: { maquina: MaquinaNaDistribuicao }) {
  const esperando = maquina.estado === "na_fila" || ESTADOS_ANDANDO.has(maquina.estado);
  if (maquina.estado === "bloqueada" || maquina.estado === "cancelada") {
    return <p className="text-base text-muted-foreground" data-testid="sem-relatorio">A versão não foi enviada a esta máquina: não há implantação.</p>;
  }
  if (!esperando) return <p className="text-base text-muted-foreground" data-testid="sem-relatorio">{SEM_RELATORIO}</p>;
  return (
    <ol className="space-y-0" data-testid="linha-do-tempo">
      <Passo nome={AGUARDANDO_AGENTE} tom="info" icone={<Loader className="h-4 w-4 animate-spin" aria-hidden />} destaque
        situacao="Em andamento" data-etapa="aguardando_agente">
        <p className="text-sm text-muted-foreground" data-testid="sem-relatorio">{SEM_RELATORIO}</p>
      </Passo>
      {etapasNaOrdem([]).map(({ etapa }, n, todas) => (
        <Passo key={etapa} nome={nomeDaEtapa(etapa)} tom="neutral" apagado ultimo={n === todas.length - 1} data-etapa={etapa} />
      ))}
    </ol>
  );
}

function Relatorio({ i, automationId, rotuloDoCampo }: {
  i: Implantacao; automationId: string | number; rotuloDoCampo: (chave: string) => string;
}) {
  const meta = situacaoDaImplantacaoMeta(i.situacao);
  const faltando = i.configuracao_faltando ?? [];
  const etapas = etapasNaOrdem(i.etapas);
  return (
    <>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <MetaBadge meta={meta} girando={i.situacao === "em_andamento"} data-testid="situacao-da-implantacao" className="px-3 py-1 text-sm" />
        <span className="text-sm text-muted-foreground" data-testid="quando">
          {i.iniciada_em && <>começou {horario(i.iniciada_em)}</>}
          {i.atualizada_em && <> · atualizada {haQuanto(i.atualizada_em)}</>}
          {i.revisao != null && <> · revisão {i.revisao}</>}
        </span>
      </div>

      {faltando.length > 0 && <ConfiguracaoFaltando chaves={faltando} automationId={automationId} rotuloDoCampo={rotuloDoCampo} />}

      <ol className="space-y-0" data-testid="linha-do-tempo">
        <Passo nome={AGUARDANDO_AGENTE} tom="success" icone={<CheckCircle2 className="h-4 w-4" aria-hidden />} situacao="Concluída"
          tempos={i.iniciada_em ? `a máquina começou ${horario(i.iniciada_em)}` : undefined} data-etapa="aguardando_agente" />
        {etapas.map(({ etapa, dados }, n) => (
          <PassoDaEtapa key={etapa} etapa={etapa} e={dados} ultimo={n === etapas.length - 1} />
        ))}
      </ol>

      {i.testes && <BlocoDosTestes t={i.testes} />}
    </>
  );
}

const FUNDO_DO_TOM: Record<string, string> = {
  success: "bg-success/15 text-success",
  info: "bg-info/15 text-info",
  warning: "bg-warning/15 text-warning",
  destructive: "bg-destructive/15 text-destructive",
};

function Passo({ nome, tom, icone, situacao, tempos, destaque, apagado, ultimo, children, ...resto }: {
  nome: string;
  tom: StatusMeta["tone"];
  icone?: ReactNode;
  situacao?: string;
  tempos?: string;
  destaque?: boolean;
  apagado?: boolean;
  ultimo?: boolean;
  children?: ReactNode;
  "data-etapa"?: string;
  "data-situacao"?: string;
}) {
  return (
    <li className="relative flex gap-3 pb-4 last:pb-0" data-etapa={resto["data-etapa"]} data-situacao={resto["data-situacao"]}>
      {!ultimo && <span className="absolute bottom-0 left-3 top-7 w-px -translate-x-1/2 bg-border" aria-hidden />}
      <span className={cn("relative z-10 flex h-6 w-6 shrink-0 items-center justify-center rounded-full",
        FUNDO_DO_TOM[tom] ?? "bg-muted text-muted-foreground")}>
        {icone ?? <span className="h-2 w-2 rounded-full bg-muted-foreground/40" aria-hidden />}
      </span>
      <div className="min-w-0 flex-1 space-y-1.5">
        <div className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5">
          <span className={cn("text-base", apagado ? "text-muted-foreground" : "font-medium text-titulo", destaque && "font-semibold")}>{nome}</span>
          {situacao && <span className={cn("text-sm font-medium", corDoTom(tom))} data-testid="situacao-da-etapa">{situacao}</span>}
          {tempos && <span className="ml-auto text-sm tabular-nums text-muted-foreground" data-testid="tempos-da-etapa">{tempos}</span>}
        </div>
        {children}
      </div>
    </li>
  );
}

function PassoDaEtapa({ etapa, e, ultimo }: { etapa: string; e: EtapaNoRelatorio | null; ultimo: boolean }) {
  if (!e) return <Passo nome={nomeDaEtapa(etapa)} tom="neutral" apagado ultimo={ultimo} data-etapa={etapa} />;
  const meta = situacaoDaEtapaMeta(e.situacao);
  const Icone = meta.icon;
  const andando = e.situacao === "em_andamento";
  const pendente = e.situacao === "pendente";
  const progresso = progressoMedido(e);
  const medidas = etapa === "download" || e.bytes != null || e.tentativas != null ? medidasDoDownload(e) : [];
  return (
    <Passo nome={nomeDaEtapa(etapa)} tom={meta.tone} apagado={pendente} destaque={andando} ultimo={ultimo} data-etapa={etapa}
      data-situacao={e.situacao} situacao={pendente ? undefined : meta.label} tempos={temposDaEtapa(e)}
      icone={pendente ? undefined : <Icone className={cn("h-4 w-4", andando && "animate-spin")} aria-hidden />}>
      {progresso != null && (
        <div className="flex max-w-xl items-center gap-3" data-testid="progresso-da-etapa">
          <div className="h-2.5 flex-1 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={100}
            aria-valuenow={progresso} aria-label={nomeDaEtapa(etapa)}>
            <div className={cn("h-full rounded-full transition-all", e.situacao === "falhou" ? "bg-destructive" : "bg-info")}
              style={{ width: `${progresso}%` }} />
          </div>
          <span className="titulo-condensado text-xl tabular-nums text-titulo">{progresso}%</span>
        </div>
      )}
      {medidas.length > 0 && <p className="text-sm tabular-nums text-muted-foreground" data-testid="medidas">{medidas.join(" · ")}</p>}
      {e.detalhe && <p className={cn("text-sm", e.situacao === "falhou" ? "text-destructive" : "text-muted-foreground")} data-testid="detalhe">{e.detalhe}</p>}
      {e.error_code && <p className="font-mono text-sm text-destructive" data-testid="codigo-do-erro">{e.error_code}</p>}
      {e.erro_explicado?.o_que_fazer && <OQueFazer erro={e.erro_explicado} />}
    </Passo>
  );
}

/** O que fazer com um erro (do catálogo de erros, junto pelo Portal) e quem resolve. */
export function OQueFazer({ erro }: { erro: ErroExplicado }) {
  const quem = quemResolve(erro);
  return (
    <p className="rounded-lg border border-border bg-muted/40 px-3 py-2 text-sm" data-testid="o-que-fazer" data-codigo={erro.codigo}>
      <span className="font-medium text-titulo">O que fazer:</span> {erro.o_que_fazer}
      {quem && <span className="block text-muted-foreground">{quem}</span>}
    </p>
  );
}

/** "14:02 → 14:03 · 1 min 08 s", ou "desde 14:02 (há 3 min)" enquanto anda. Só o que a máquina mandou. */
function temposDaEtapa(e: EtapaNoRelatorio): string | undefined {
  const partes: string[] = [];
  if (e.inicio && e.fim) partes.push(`${horario(e.inicio)} → ${horario(e.fim)}`);
  else if (e.inicio && e.situacao === "em_andamento") partes.push(`desde ${horario(e.inicio)} (${haQuanto(e.inicio)})`);
  else if (e.inicio) partes.push(`começou ${horario(e.inicio)}`);
  else if (e.fim) partes.push(`terminou ${horario(e.fim)}`);
  const d = duracaoDaEtapa(e);
  if (d) partes.push(d);
  return partes.length ? partes.join(" · ") : undefined;
}

function ConfiguracaoFaltando({ chaves, automationId, rotuloDoCampo }: {
  chaves: string[]; automationId: string | number; rotuloDoCampo: (chave: string) => string;
}) {
  return (
    <div role="status" className="flex flex-wrap items-start gap-x-3 gap-y-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm"
      data-testid="configuracao-faltando">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
      <span className="min-w-0 flex-1">
        <b>Falta configurar:</b> {chaves.map(rotuloDoCampo).join(", ")}. A máquina espera até alguém preencher.
      </span>
      <Link href={telaDaConfiguracao(automationId)} className="font-medium text-primary hover:underline">Abrir a configuração</Link>
    </div>
  );
}

// ---- Testes de prontidão ----

function BlocoDosTestes({ t }: { t: TestesDaImplantacao }) {
  const [verAprovados, setVerAprovados] = useState(false);
  const itens = testesParaMostrar(t.itens);
  const problemas = itens.filter((x) => x.situacao !== "aprovado");
  const aprovados = itens.filter((x) => x.situacao === "aprovado");
  const apoio = [duracaoEmMs(t.duracao_ms), t.sdk ? `SDK ${t.sdk}` : null, t.python ? `Python ${t.python}` : null].filter(Boolean).join(" · ");

  return (
    <section className="space-y-3" data-testid="testes" data-aplicavel={t.aplicavel ? "sim" : "nao"}>
      <h4 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">Testes de prontidão</h4>
      {!t.aplicavel ? (
        <p className="rounded-lg border border-border bg-card p-3 text-base" data-testid="sem-testes">
          Esta versão não tem testes de prontidão{t.motivo ? `: ${t.motivo}` : "."}
          <span className="block text-sm text-muted-foreground">Ela fica disponível sem testes. Isso não conta como aprovada.</span>
        </p>
      ) : (
        <>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            {t.pronto === true ? (
              <span className="flex items-center gap-1.5 text-base font-semibold text-success" data-testid="pronto">
                <CheckCircle2 className="h-5 w-5" aria-hidden /> Pronta: os obrigatórios passaram
              </span>
            ) : t.pronto === false ? (
              <span className="flex items-center gap-1.5 text-base font-semibold text-destructive" data-testid="pronto">
                <AlertTriangle className="h-5 w-5" aria-hidden /> Não está pronta
              </span>
            ) : (
              <span className="flex items-center gap-1.5 text-base font-semibold text-info" data-testid="pronto">
                <Hourglass className="h-5 w-5" aria-hidden /> Testando
              </span>
            )}
            {t.resumo && <span className="text-base text-foreground" data-testid="resumo-dos-testes">{t.resumo}</span>}
            {apoio && <span className="ml-auto text-sm tabular-nums text-muted-foreground">{apoio}</span>}
          </div>
          {itens.length === 0 ? <p className="text-sm text-muted-foreground">Nenhum resultado de teste ainda.</p> : (
            <>
              {problemas.length > 0 && (
                <ul className="space-y-2" data-testid="testes-com-problema">
                  {problemas.map((x) => <LinhaDoTeste key={x.chave} t={x} />)}
                </ul>
              )}
              {aprovados.length > 0 && (
                <div>
                  <button type="button" onClick={() => setVerAprovados((v) => !v)} aria-expanded={verAprovados}
                    className="flex items-center gap-1 text-sm font-medium text-primary hover:underline">
                    {aprovados.length === 1 ? "1 aprovado" : `${aprovados.length} aprovados`}
                    <ChevronDown className={cn("h-4 w-4 transition-transform", verAprovados && "rotate-180")} aria-hidden />
                  </button>
                  {verAprovados && (
                    <ul className="mt-2 space-y-2" data-testid="testes-aprovados">
                      {aprovados.map((x) => <LinhaDoTeste key={x.chave} t={x} />)}
                    </ul>
                  )}
                </div>
              )}
            </>
          )}
        </>
      )}
    </section>
  );
}

function LinhaDoTeste({ t }: { t: ItemDeTeste }) {
  const meta = situacaoDoTesteMeta(t.situacao);
  const Icone = meta.icon;
  const duracao = duracaoEmMs(t.duracao_ms);
  const evidencias = t.evidencias ?? [];
  return (
    <li className={cn("space-y-1.5 rounded-lg border bg-card p-3",
      t.situacao === "aprovado" ? "border-border" : t.obrigatorio ? "border-destructive/40" : "border-warning/40")}
      data-teste={t.chave} data-situacao={t.situacao}>
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Icone className={cn("h-4 w-4 shrink-0", corDoTom(meta.tone))} aria-hidden />
        <span className="font-medium text-titulo">{t.nome}</span>
        <span className={cn("text-sm font-medium", corDoTom(meta.tone))} data-testid="situacao-do-teste" title={meta.description}>{meta.label}</span>
        <span className="text-sm text-muted-foreground" data-testid="obrigatorio">{t.obrigatorio ? "Obrigatório" : "Opcional"}</span>
        {duracao && <span className="ml-auto text-sm tabular-nums text-muted-foreground">{duracao}</span>}
      </div>
      {t.descricao && <p className="text-sm text-muted-foreground">{t.descricao}</p>}
      {(t.esperado || t.obtido) && (
        <dl className="grid gap-x-6 gap-y-1 text-sm sm:grid-cols-2">
          {t.esperado && (
            <div><dt className="inline text-muted-foreground">Esperado: </dt><dd className="inline font-mono" data-testid="esperado">{t.esperado}</dd></div>
          )}
          {t.obtido && (
            <div><dt className="inline text-muted-foreground">Obtido: </dt><dd className="inline font-mono" data-testid="obtido">{t.obtido}</dd></div>
          )}
        </dl>
      )}
      {t.erro && <p className="whitespace-pre-wrap break-words text-sm text-destructive" data-testid="erro-do-teste">{t.erro}</p>}
      {(t.mensagens ?? []).length > 0 && (
        <ul className="space-y-0.5 rounded-md bg-muted/50 px-3 py-2 font-mono text-xs text-muted-foreground" data-testid="mensagens">
          {(t.mensagens ?? []).map((m, n) => <li key={n} className="break-words">{m}</li>)}
        </ul>
      )}
      {evidencias.length > 0 && (
        <p className="text-sm text-muted-foreground" data-testid="evidencias">
          Evidências: {evidencias.map((ev) => (ev.arquivo ? `${ev.rotulo} (${ev.arquivo})` : ev.rotulo)).join(", ")}
        </p>
      )}
    </li>
  );
}
