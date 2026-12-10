import { useEffect, useState } from "react";
import { Activity, Ban, ChevronRight, CircleCheck, CircleX, CloudOff, Hourglass, Play, ShieldCheck, Square, TerminalSquare } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { formatDateTime, formatDuration, formatTime } from "@/lib/utils";

type Tentativa = {
  id: string;
  nome: string;
  estado: "rodando" | "parando" | "concluida" | "falha" | "cancelada" | "tempo_esgotado" | "perdida";
  etapa: string | null;
  item: string | null;
  /** Encerrada com erro: a mensagem que foi ao Portal (já mascarada). */
  erro?: string | null;
  progresso: number | null;
  inicio: string;
  fim: string | null;
  pendente: boolean;
  podeVerLogs: boolean;
  podeParar: boolean;
  estadoOficial?: string;
};
type Linha = { em: string | null; nivel: string | null; texto: string };
type Estado = "ok" | "expirado" | "sem_acesso" | "indisponivel" | "parando" | "encerrada" | "lease_expirado" | "codigo" | "credenciais"
  | "pedido" | "cancelada" | "recusada";
type Resposta = {
  consulta: number;
  estado: Estado;
  ativas?: Tentativa[];
  historico?: Tentativa[];
  antes?: number | null;
  logs?: { linhas: Linha[]; antes: number | null };
  pacotes?: { chave: string; versao: string }[];
  pastas?: { automation_id: number; caminho: string; existe: boolean }[];
  contaWindows?: boolean;
  dados?: unknown;
  mensagem?: string;
  pedirCodigo?: boolean;
  campos?: Record<string, string>;
};
type Pedido = {
  acao: "listar" | "logs" | "parar" | "catalogo" | "entrar" | "codigo" | "sair" | "opcoes" | "windows"
    | "catalogo_portal" | "historico_portal" | "formulario" | "itens" | "executar" | "recadastrar"
    | "versoes_para_assinar" | "assinar_versao";
  tentativa?: string;
  antes?: number;
  email?: string;
  senha?: string;
  codigo?: string;
  automacao?: number;
  pular?: number;
  busca?: string;
  chaves?: string[];
  parametros?: Record<string, unknown>;
  com_filiais?: boolean;
  /** Só o id: o manifesto, a senha e a assinatura ficam na janela. */
  versao_id?: number;
};
type Consultar = (pedido: Pedido, signal?: AbortSignal) => Promise<Resposta>;

const situacao = {
  rodando: "Em andamento", parando: "Parando…", concluida: "Concluída", falha: "Com falha",
  cancelada: "Cancelada", tempo_esgotado: "Tempo esgotado", perdida: "Execução perdida",
};
/** Cor (tokens) e ícone de cada situação local, usados no cartão, no histórico e na visão geral. */
const tomDaSituacao: Record<Tentativa["estado"], { classe: string; Icone: typeof Play }> = {
  rodando: { classe: "bg-primary/10 text-primary", Icone: Play },
  parando: { classe: "bg-warning/10 text-warning", Icone: Hourglass },
  concluida: { classe: "bg-success/10 text-success", Icone: CircleCheck },
  falha: { classe: "bg-destructive/10 text-destructive", Icone: CircleX },
  cancelada: { classe: "bg-muted text-muted-foreground", Icone: Ban },
  tempo_esgotado: { classe: "bg-destructive/10 text-destructive", Icone: Hourglass },
  perdida: { classe: "bg-destructive/10 text-destructive", Icone: CircleX },
};
const corDoNivel = (nivel: string | null) => /erro|error|falha|crit/i.test(nivel ?? "") ? "text-destructive"
  : /aviso|warn|aten/i.test(nivel ?? "") ? "text-warning" : "text-muted-foreground";
const segundosDesde = (inicio: string, fim: string | null) => (Date.parse(fim ?? new Date().toISOString()) - Date.parse(inicio)) / 1000;
/** Só a hora quando é de hoje; com o dia quando não é. */
const horario = (valor: string | null) => valor && new Date(valor).toDateString() === new Date().toDateString()
  ? formatTime(valor) : formatDateTime(valor);
const oficial: Record<string, string> = {
  succeeded: "Concluída", failed: "Com falha", timed_out: "Tempo esgotado",
  lost: "Execução perdida", expired: "Expirada", rejected: "Rejeitada",
};
const avisos = {
  expirado: "Seu acesso local expirou. Confirme sua conta em Diagnóstico quando o Portal estiver disponível.",
  sem_acesso: "Confirme sua conta em Diagnóstico para consultar as execuções autorizadas.",
  indisponivel: "Não foi possível consultar as execuções no Agent.",
  parando: "Parando…",
  encerrada: "A tentativa já encerrou nesta máquina.",
  lease_expirado: "O prazo da autorização de execução do Portal venceu. A parada local foi bloqueada.",
  codigo: "Confirme o código para continuar.",
  credenciais: "A conta ou o código não foi aceito.",
  pedido: "Pedido enviado ao Portal.",
  cancelada: "Assinatura cancelada. Nada foi enviado ao Portal.",
  recusada: "A assinatura foi recusada. Nada foi assinado.",
};

function useConsulta(consultar: Consultar, acao: Pedido["acao"], tentativa?: string, antes?: number, intervalo = 3000, habilitada = true) {
  const [resposta, setResposta] = useState<Resposta>();
  useEffect(() => {
    setResposta(undefined);
    if (!habilitada) return;
    const controle = new AbortController();
    let timer: number;
    async function carregar() {
      const resultado = await consultar({ acao, tentativa, antes }, controle.signal);
      if (!controle.signal.aborted) {
        setResposta(resultado);
        timer = window.setTimeout(carregar, intervalo);
      }
    }
    void carregar();
    return () => {
      controle.abort();
      window.clearTimeout(timer);
    };
  }, [acao, antes, consultar, habilitada, intervalo, tentativa]);
  return resposta;
}

function Logs({ id, consultar, compactos, encerrada }: { id: string; consultar: Consultar; compactos?: boolean; encerrada?: boolean }) {
  const [cursor, setCursor] = useState<number>();
  const resposta = useConsulta(consultar, "logs", id, cursor);
  if (!resposta) return <p className="text-sm text-muted-foreground">Consultando logs…</p>;
  if (resposta.estado !== "ok") return <p className="text-sm text-muted-foreground">{avisos[resposta.estado]}</p>;
  const linhas = resposta.logs?.linhas ?? [];
  const antes = resposta.logs?.antes;
  return (
    <section className="space-y-2">
      <h3 className="flex items-center gap-2 text-sm font-bold text-titulo">
        <TerminalSquare aria-hidden className="size-4 text-primary" />
        {cursor ? "Linhas anteriores de log" : "Últimas linhas de log locais"}
      </h3>
      {linhas.length ? (
        <ul className="max-h-60 space-y-1 overflow-auto rounded-xl border bg-muted/60 p-3 font-mono text-xs leading-relaxed">
          {[...(compactos ? linhas.slice(0, 3) : linhas)].reverse().map((linha, indice) => (
            <li key={indice} className="grid grid-cols-[auto_auto_minmax(0,1fr)] gap-x-2">
              <span className="tabular-nums text-muted-foreground">{horario(linha.em)}</span>
              <span className={`font-bold ${corDoNivel(linha.nivel)}`}>{linha.nivel ?? "·"}</span>
              <span className="break-words whitespace-pre-wrap">{linha.texto}</span>
            </li>
          ))}
        </ul>
      ) : <p className="text-sm text-muted-foreground">{encerrada
        ? "O log desta execução já foi para o Portal: abra a execução lá para ver todas as linhas."
        : "Nenhuma linha de log pendente de envio nesta máquina."}</p>}
      {!compactos && antes != null && linhas.length > 0 && (
        <Button variant="outline" size="sm" onClick={() => setCursor(antes)}>Carregar logs anteriores</Button>
      )}
      {cursor && <Button variant="ghost" size="sm" onClick={() => setCursor(undefined)}>Voltar aos logs recentes</Button>}
    </section>
  );
}

function Cartao({ tentativa, consultar, compactos }: { tentativa: Tentativa; consultar: Consultar; compactos?: boolean }) {
  const decorrido = segundosDesde(tentativa.inicio, tentativa.fim);
  const [confirmando, confirmar] = useState(false);
  const [pedido, setPedido] = useState<Estado | "enviando">();
  const parando = tentativa.estado === "parando" || pedido === "parando";
  const progresso = tentativa.progresso !== null && Number.isFinite(tentativa.progresso)
    ? Math.min(100, Math.max(0, tentativa.progresso)) : null;
  const tom = tomDaSituacao[parando && !tentativa.fim ? "parando" : tentativa.estado];
  const avisoDoPedido = pedido && pedido !== "ok" && pedido !== "parando" && pedido !== "enviando"
    ? (pedido === "sem_acesso" ? "Sua conta não pode parar esta tentativa." : avisos[pedido]) : null;
  async function parar() {
    confirmar(false);
    setPedido("enviando");
    const resposta = await consultar({ acao: "parar", tentativa: tentativa.id });
    setPedido(resposta.estado);
  }
  return (
    <Card className="overflow-hidden rounded-2xl">
      <div className="flex flex-wrap items-start gap-x-3 gap-y-2 border-b bg-primary/5 p-4 sm:px-5">
        <span aria-hidden className={`relative grid size-10 shrink-0 place-items-center rounded-xl ${tom.classe}`}>
          <tom.Icone className="size-5" />
          {!tentativa.fim && <span className="absolute -right-1 -top-1 size-3 animate-pulse-dot rounded-full border-2 border-card bg-success" />}
        </span>
        <div className="min-w-0 flex-1 basis-48">
          <h2 className="break-words text-lg font-bold leading-snug text-titulo">{tentativa.nome}</h2>
          <p className="text-sm text-muted-foreground">
            {tentativa.fim ? `Encerrou ${horario(tentativa.fim)}` : `Começou ${horario(tentativa.inicio)}`} · {formatDuration(decorrido)}
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <p role="status" className={`rounded-full px-2.5 py-1 text-xs font-bold ${tom.classe}`}>
            {parando && !tentativa.fim ? "Parando…" : situacao[tentativa.estado]}
          </p>
          {!tentativa.fim && (
            <Button variant="outline" size="sm" className="border-destructive/40 text-destructive hover:bg-destructive/10 hover:text-destructive"
              disabled={!tentativa.podeParar || parando || pedido === "enviando" || confirmando} onClick={() => confirmar(true)}>
              <Square aria-hidden className="size-3.5 fill-current" /> {parando ? "Parando…" : "Parar"}
            </Button>
          )}
        </div>
      </div>
      {(tentativa.pendente || (tentativa.estadoOficial && oficial[tentativa.estadoOficial]) || (!tentativa.fim && (!tentativa.podeParar || confirmando || avisoDoPedido))) && (
        <div className="space-y-2 border-b px-4 py-3 text-sm sm:px-5">
          {tentativa.pendente && <p className="flex items-center gap-2 font-bold text-warning"><CloudOff aria-hidden className="size-4" /> Sincronização pendente</p>}
          {tentativa.estadoOficial && oficial[tentativa.estadoOficial] && <p>Situação no Portal: {oficial[tentativa.estadoOficial]}</p>}
          {!tentativa.fim && !tentativa.podeParar && <p className="text-muted-foreground">Sua conta não pode parar esta tentativa.</p>}
          {!tentativa.fim && confirmando && <div className="flex flex-wrap items-center gap-3 rounded-xl border border-destructive/25 bg-destructive/5 p-3">
            <p className="min-w-0 flex-1 basis-56 font-bold text-titulo">Parar agora a execução de {tentativa.nome} nesta máquina?</p>
            <div className="flex flex-wrap gap-2">
              <Button variant="destructive" size="sm" onClick={() => void parar()}>Confirmar parada</Button>
              <Button variant="outline" size="sm" onClick={() => confirmar(false)}>Voltar</Button>
            </div>
          </div>}
          {!tentativa.fim && avisoDoPedido && <p role="status">{avisoDoPedido}</p>}
        </div>
      )}
      <CardContent className="space-y-4 p-4 pt-4 sm:p-5">
        {progresso !== null && <div className="space-y-2">
          <div className="flex items-end justify-between gap-2">
            <span className="text-sm text-muted-foreground">Progresso</span>
            <strong className="font-display text-3xl leading-none tabular-nums text-titulo">{progresso}%</strong>
          </div>
          <progress aria-label="Progresso da execução" value={progresso} max={100} className="block h-2.5 w-full overflow-hidden rounded-full bg-muted [&::-webkit-progress-bar]:bg-muted [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-primary" />
        </div>}
        {tentativa.fim && tentativa.erro && tentativa.estado !== "concluida" && (
          <div role="alert" data-testid="erro-da-execucao" className="space-y-1 rounded-xl border border-destructive/25 bg-destructive/5 px-3 py-2">
            <p className="text-xs font-bold text-destructive">O que deu errado</p>
            <p className="break-words text-sm text-titulo">{tentativa.erro}</p>
          </div>
        )}
        <dl className="grid gap-2 text-sm sm:grid-cols-3">
          <div className="min-w-0 rounded-xl border bg-background/50 px-3 py-2">
            <dt className="text-xs text-muted-foreground">{tentativa.fim && tentativa.estado !== "concluida" ? "Etapa onde parou" : "Etapa"}</dt>
            <dd className="break-words font-bold text-titulo">{tentativa.etapa ?? (tentativa.fim ? "Não informada" : "Ainda não informada")}</dd>
          </div>
          <div className="min-w-0 rounded-xl border bg-background/50 px-3 py-2">
            <dt className="text-xs text-muted-foreground">Item</dt>
            <dd className="break-words font-bold text-titulo">{tentativa.item ?? "—"}</dd>
          </div>
          <div className="min-w-0 rounded-xl border bg-background/50 px-3 py-2">
            <dt className="text-xs text-muted-foreground">{progresso === null && !tentativa.fim ? "Decorrido · progresso não informado" : "Decorrido"}</dt>
            <dd className="font-bold tabular-nums text-titulo">{formatDuration(decorrido)}</dd>
          </div>
        </dl>
        {tentativa.podeVerLogs ? <Logs key={tentativa.id} id={tentativa.id} consultar={consultar} compactos={compactos} encerrada={!!tentativa.fim} />
          : <p className="text-sm text-muted-foreground">Sua conta não tem acesso aos logs desta execução.</p>}
      </CardContent>
    </Card>
  );
}

export function ExecucoesLocais({ consultar, recente, visaoGeral, abrirDiagnostico }: {
  consultar: Consultar; recente?: Resposta; visaoGeral: boolean; abrirDiagnostico(): void;
}) {
  const [cursor, setCursor] = useState<number>();
  const pagina = useConsulta(consultar, "listar", undefined, cursor, 3000, cursor != null);
  const resposta = recente?.estado === "ok" && cursor != null ? pagina : recente;
  const [selecionada, selecionar] = useState<string>();
  const acesso = resposta?.estado === "sem_acesso" || resposta?.estado === "expirado";
  if (resposta?.estado !== "ok") return <Card>
    <CardContent className="flex flex-wrap items-center gap-4 p-5 pt-5">
      <span aria-hidden className="grid size-11 shrink-0 place-items-center rounded-xl bg-primary/10 text-primary">
        {acesso ? <ShieldCheck className="size-5" /> : <Activity className="size-5" />}
      </span>
      <div className="min-w-0 flex-1" role="status">
        <h2 className="font-bold text-titulo">{acesso ? "Acesso às execuções" : "Atividade da máquina"}</h2>
        <p className="mt-1 text-sm text-muted-foreground">{resposta ? avisos[resposta.estado] : "Consultando o Agent…"}</p>
      </div>
      {acesso && <Button variant="outline" onClick={abrirDiagnostico}>Confirmar conta <ChevronRight aria-hidden className="size-4" /></Button>}
    </CardContent>
  </Card>;
  const ativas = resposta.ativas ?? [];
  const terminadas = resposta.historico ?? [];
  const antes = resposta.antes;
  const detalhe = [...ativas, ...terminadas].find(t => t.id === selecionada);
  return (
    <div className="space-y-4">
      {ativas.length ? ativas.map(tentativa => (
        <Cartao key={tentativa.id} tentativa={tentativa} consultar={consultar} compactos={visaoGeral} />
      )) : <Card className="rounded-2xl border-dashed"><CardContent className="flex items-center gap-4 p-5 pt-5">
        <span aria-hidden className="grid size-11 shrink-0 place-items-center rounded-xl bg-muted text-muted-foreground"><Activity className="size-5" /></span>
        <div>
          <h2 className="font-bold text-titulo">Nenhuma execução em andamento</h2>
          <p className="text-sm text-muted-foreground">Quando uma automação rodar nesta máquina, o progresso e o log aparecem aqui.</p>
        </div>
      </CardContent></Card>}
      {!visaoGeral && (
        <details className="group rounded-2xl border bg-card shadow-sm">
          <summary className="flex cursor-pointer list-none items-center justify-between gap-2 rounded-2xl p-4 font-bold text-titulo focus-visible:outline focus-visible:outline-2 focus-visible:outline-ring">
            <span className="flex items-center gap-2">Histórico local
              {terminadas.length > 0 && <span className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">{terminadas.length}</span>}
            </span>
            <ChevronRight aria-hidden className="size-4 transition-transform group-open:rotate-90" />
          </summary>
          <div className="space-y-3 border-t p-4">
            {terminadas.length ? <ul className="divide-y">
              {terminadas.map(t => {
                const tom = tomDaSituacao[t.estado];
                return <li key={t.id} className="flex items-center gap-3 py-2.5">
                  <span aria-hidden className={`grid size-8 shrink-0 place-items-center rounded-lg ${tom.classe}`}><tom.Icone className="size-4" /></span>
                  <div className="min-w-0 flex-1">
                    <button type="button" className="text-start font-bold text-titulo hover:text-primary hover:underline" onClick={() => selecionar(t.id)}>{t.nome}</button>
                    <p className="text-sm text-muted-foreground">{situacao[t.estado]} · {formatDateTime(t.fim)} {t.pendente && "· Sincronização pendente"}</p>
                  </div>
                </li>;
              })}
            </ul> : <p className="text-sm text-muted-foreground">Nenhuma execução encerrada no histórico local.</p>}
            {antes != null && <Button variant="outline" onClick={() => setCursor(antes)}>Carregar mais</Button>}
            {cursor != null && <Button variant="ghost" onClick={() => setCursor(undefined)}>Voltar às mais recentes</Button>}
            {detalhe && <Cartao key={detalhe.id} tentativa={detalhe} consultar={consultar} />}
          </div>
        </details>
      )}
    </div>
  );
}

export { horario, segundosDesde, situacao, tomDaSituacao, useConsulta };
export type { Consultar, Pedido, Resposta, Tentativa };
