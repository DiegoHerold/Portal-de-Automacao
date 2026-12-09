import {
  Activity, ArrowRight, CircleAlert, CircleCheck, CircleDashed, Copy, Cpu, FilePenLine, HardDrive, HeartPulse, History, KeyRound,
  LayoutDashboard, ListOrdered, LogIn, LogOut, Monitor, Package, Play, RotateCcw, ShieldCheck, Wifi, WifiOff,
} from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import { createRoot } from "react-dom/client";
import { Button } from "@/components/ui/button";
import { Card, CardContent } from "@/components/ui/card";
import { formatDateTime, formatDuration } from "@/lib/utils";
import {
  ExecucoesLocais, horario, segundosDesde, situacao, tomDaSituacao, useConsulta,
  type Consultar, type Pedido as PedidoDeLeitura, type Resposta,
} from "./execucoes-locais";
import { CatalogoLocal, HistoricoDaMaquina } from "./automacoes";
import { AssinarVersoes } from "./assinar-versoes";
import { MarcaPortalBiason, SimboloPortalBiason } from "./marca";

type Estado = {
  maquina: string;
  agente: string;
  portal: string;
  mensagem: string;
  /** A situação do status.json (revogado, recusado, pendente...). */
  situacao?: string | null;
  codigo: string | null;
  versao: string | null;
  identidade: string;
  ultimoSinal: string | null;
  portalConfigurado: string | null;
};

type Pedido = "estado" | "copiar_codigo";
type Canal = {
  postMessage(pedido: Pedido | (PedidoDeLeitura & { consulta: number })): void;
  addEventListener(tipo: "message", listener: (evento: MessageEvent<Estado | Resposta>) => void): void;
  removeEventListener(tipo: "message", listener: (evento: MessageEvent<Estado | Resposta>) => void): void;
};

const canal = (window as Window & { chrome?: { webview?: Canal } }).chrome?.webview;
let numeroDaConsulta = 0;
const consultar: Consultar = (pedido, signal) => new Promise(resolve => {
  const consulta = ++numeroDaConsulta;
  if (!canal || signal?.aborted) {
    resolve({ consulta, estado: "indisponivel" });
    return;
  }
  const ponte = canal;
  function terminar(resposta: Resposta) {
    window.clearTimeout(prazo);
    ponte.removeEventListener("message", receber);
    signal?.removeEventListener("abort", cancelar);
    resolve(resposta);
  }
  function receber(evento: MessageEvent<Estado | Resposta>) {
    if ("consulta" in evento.data && evento.data.consulta === consulta) terminar(evento.data);
  }
  function cancelar() {
    terminar({ consulta, estado: "indisponivel" });
  }
  // Assinar espera a pessoa conferir e digitar a senha nas caixas do Windows.
  const tempo = pedido.acao === "assinar_versao" ? 1800000 : pedido.acao === "windows" || pedido.acao === "executar" ? 200000 :
    pedido.acao === "entrar" || pedido.acao === "codigo" || pedido.acao === "sair" || pedido.acao === "versoes_para_assinar" ? 15000 : 7000;
  const prazo = window.setTimeout(cancelar, tempo);
  signal?.addEventListener("abort", cancelar, { once: true });
  ponte.addEventListener("message", receber);
  ponte.postMessage({ ...pedido, consulta });
});
const abas = [
  { nome: "Visão geral", Icone: LayoutDashboard },
  { nome: "Automações", Icone: Package },
  { nome: "Execuções", Icone: History },
  { nome: "Assinar versões", Icone: FilePenLine },
  { nome: "Diagnóstico", Icone: Activity },
] as const;
const ASSINAR = 3;
const DIAGNOSTICO = 4;

function AcessoLocal({ acesso, expirou, conectado }: { acesso: boolean; expirou: boolean; conectado: boolean }) {
  const [contaWindows, setContaWindows] = useState(false);
  const [codigo, pedirCodigo] = useState(false);
  const [aguarde, setAguarde] = useState(false);
  const [mensagem, setMensagem] = useState("");
  const [erro, setErro] = useState(false);
  const [email, setEmail] = useState("");
  const campoCodigo = useRef<HTMLInputElement>(null);
  useEffect(() => {
    const controle = new AbortController();
    void consultar({ acao: "opcoes" }, controle.signal).then(resposta => {
      if (!controle.signal.aborted) setContaWindows(resposta.contaWindows === true);
    });
    return () => controle.abort();
  }, [conectado]);
  useEffect(() => {
    if (codigo) campoCodigo.current?.focus();
  }, [codigo]);
  async function entrar(evento: FormEvent<HTMLFormElement>) {
    evento.preventDefault();
    const formulario = evento.currentTarget;
    const dados = new FormData(formulario);
    formulario.reset();
    setAguarde(true);
    setMensagem("");
    const resposta = await consultar(codigo
      ? { acao: "codigo", codigo: String(dados.get("codigo") ?? "").trim() }
      : { acao: "entrar", email: String(dados.get("email") ?? "").trim(), senha: String(dados.get("senha") ?? "") });
    pedirCodigo(resposta.estado === "codigo" || (codigo && (resposta.pedirCodigo ?? true) && resposta.estado !== "ok"));
    setErro(resposta.estado !== "ok" && resposta.estado !== "codigo");
    setMensagem(resposta.mensagem ?? (resposta.estado === "ok" ? "Acesso atualizado." : resposta.estado === "codigo"
      ? "Informe o código de verificação enviado por e-mail." : resposta.estado === "credenciais"
        ? (codigo ? "O código não foi aceito." : "O e-mail ou a senha não foram aceitos.") : "Não foi possível atualizar o acesso agora."));
    setAguarde(false);
  }
  async function sair() {
    setAguarde(true);
    const resposta = await consultar({ acao: "sair" });
    pedirCodigo(false);
    setErro(resposta.estado !== "ok");
    setMensagem(resposta.estado === "ok" ? "Sessão local encerrada." : "Não foi possível confirmar o encerramento da sessão.");
    setAguarde(false);
  }
  return (
    <Card className="overflow-hidden rounded-2xl">
      <div className="flex items-center gap-3 border-b bg-primary/5 p-5">
        <span aria-hidden className="grid size-10 shrink-0 place-items-center rounded-xl bg-primary/10 text-primary"><ShieldCheck className="size-5" /></span>
        <h2 className="text-lg font-bold text-titulo">Conta do Portal</h2>
      </div>
      <CardContent className="space-y-4 pt-5">
        {acesso ? <>
          <p className="flex items-center gap-2 font-bold text-success"><CircleCheck aria-hidden className="size-5" /> Conta confirmada</p>
          <p className="text-sm text-muted-foreground">Você pode usar as automações e execuções autorizadas para a sua conta.</p>
        </> : <>
        <p className="text-sm leading-relaxed text-muted-foreground">{codigo
          ? "Digite os seis dígitos enviados pelo Portal ao e-mail da sua conta."
          : "Use a mesma conta do Portal para acessar as automações e execuções da máquina."}</p>
        {!conectado && !codigo && <p className="rounded-lg border border-warning/25 bg-warning/10 p-3 text-sm">A confirmação da conta precisa de conexão com o Portal.</p>}
        <form onSubmit={entrar} className="space-y-3">
          {codigo ? <label className="block text-sm font-bold">Código de confirmação
            <input ref={campoCodigo} autoComplete="one-time-code" inputMode="numeric" name="codigo" required maxLength={6}
              className="mt-1 block h-11 w-full max-w-48 rounded-lg border bg-background/60 px-3 font-mono text-base tracking-widest focus-visible:outline focus-visible:outline-ring" />
          </label> : <>
            <label className="block text-sm font-bold">E-mail
              <input autoComplete="username" name="email" type="email" required maxLength={254} value={email} onChange={e => setEmail(e.target.value)}
                className="mt-1 block h-11 w-full rounded-lg border bg-background/60 px-3 font-normal focus-visible:outline focus-visible:outline-ring" />
            </label>
            <label className="block text-sm font-bold">Senha
              <input autoComplete="current-password" name="senha" type="password" required maxLength={256}
                className="mt-1 block h-11 w-full rounded-lg border bg-background/60 px-3 font-normal focus-visible:outline focus-visible:outline-ring" />
            </label>
          </>}
          <div className="flex flex-wrap gap-2">
            <Button type="submit" disabled={aguarde}>{aguarde ? "Confirmando…" : codigo ? "Confirmar código" : "Confirmar conta"}</Button>
            {contaWindows && !codigo && <Button variant="outline" disabled={aguarde} onClick={async () => {
              setAguarde(true);
              const resposta = await consultar({ acao: "windows" });
              setErro(resposta.estado !== "ok");
              setMensagem(resposta.estado === "ok" ? "Acesso atualizado." : "O acesso pela conta do Windows não foi confirmado.");
              setAguarde(false);
            }}>Usar conta do Windows</Button>}
            {codigo && <Button variant="ghost" disabled={aguarde} onClick={() => { pedirCodigo(false); setMensagem(""); }}>Voltar ao login</Button>}
          </div>
        </form>
        </>}
        {(acesso || expirou) && <Button variant="outline" disabled={aguarde} onClick={() => void sair()}>
          <LogOut aria-hidden className="size-4" /> Sair da conta
        </Button>}
        {mensagem && <p role={erro ? "alert" : "status"} className={`rounded-lg border p-3 text-sm ${erro ? "border-destructive/25 bg-destructive/5 text-destructive" : "bg-muted"}`}>{mensagem}</p>}
      </CardContent>
    </Card>
  );
}

type Saude = { nome: string; nivel: "ok" | "atencao" | "consultando"; texto: string; Icone: typeof Cpu };

function itensDeSaude(estado: Estado | undefined, recente: Resposta | undefined): Saude[] {
  const conectado = estado?.portal === "Conectado ao Portal";
  const forte = estado?.identidade?.startsWith("Forte");
  return [
    { nome: "Agent", Icone: Cpu, nivel: !estado ? "consultando" : estado.agente === "Agent em execução" ? "ok" : "atencao",
      texto: estado?.agente ?? "Consultando o Agent…" },
    { nome: "Portal", Icone: conectado ? Wifi : WifiOff, nivel: !estado ? "consultando" : conectado ? "ok" : "atencao",
      texto: !estado ? "Consultando o Portal…" : conectado && estado.ultimoSinal ? `Conectado · último sinal ${horario(estado.ultimoSinal)}` : estado.portal },
    { nome: "Conta", Icone: ShieldCheck, nivel: !recente ? "consultando" : recente.estado === "ok" ? "ok" : "atencao",
      texto: !recente ? "Consultando…" : recente.estado === "ok" ? "Conta confirmada nesta máquina"
        : recente.estado === "expirado" ? "O acesso local expirou" : recente.estado === "sem_acesso" ? "Conta não confirmada" : "Sem resposta do Agent" },
    { nome: "Identidade", Icone: KeyRound, nivel: !estado ? "consultando" : forte ? "ok" : "atencao",
      texto: estado?.identidade && estado.identidade !== "—" ? estado.identidade : "Não informada" },
  ];
}

const tomDaSaude = {
  ok: { classe: "text-success", Sinal: CircleCheck },
  atencao: { classe: "text-warning", Sinal: CircleAlert },
  consultando: { classe: "text-muted-foreground", Sinal: CircleDashed },
};

function SaudeDaMaquina({ estado, recente, abrirDiagnostico }: { estado?: Estado; recente?: Resposta; abrirDiagnostico?(): void }) {
  const itens = itensDeSaude(estado, recente);
  const pendencias = itens.filter(i => i.nivel === "atencao").length;
  return <Card className="rounded-2xl">
    <div className="flex flex-wrap items-center justify-between gap-2 px-5 pb-3 pt-5">
      <h2 className="flex items-center gap-2 font-bold text-titulo"><HeartPulse aria-hidden className="size-4 text-primary" /> Saúde da máquina</h2>
      <span className={`rounded-full px-2.5 py-1 text-xs font-bold ${pendencias ? "bg-warning/10 text-warning" : "bg-success/10 text-success"}`}>
        {pendencias ? `${pendencias} ${pendencias === 1 ? "ponto de atenção" : "pontos de atenção"}` : "Tudo certo"}
      </span>
    </div>
    <CardContent>
      <ul className="divide-y">
        {itens.map(({ nome, Icone, nivel, texto }) => {
          const { classe, Sinal } = tomDaSaude[nivel];
          return <li key={nome} className="flex items-center gap-3 py-2.5">
            <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-lg bg-muted text-muted-foreground"><Icone className="size-4" /></span>
            <div className="min-w-0 flex-1">
              <p className="text-xs text-muted-foreground">{nome}</p>
              <p className="break-words text-sm font-bold text-titulo">{texto}</p>
            </div>
            <Sinal aria-label={nivel === "ok" ? "Em ordem" : nivel === "atencao" ? "Atenção" : "Consultando"} className={`size-5 shrink-0 ${classe}`} />
          </li>;
        })}
      </ul>
      {abrirDiagnostico && <Button variant="ghost" size="sm" className="mt-2 -ml-2" onClick={abrirDiagnostico}>
        Abrir diagnóstico <ArrowRight aria-hidden className="size-4" />
      </Button>}
    </CardContent>
  </Card>;
}

function AtividadeRecente({ recente, abrirExecucoes }: { recente?: Resposta; abrirExecucoes(): void }) {
  const lista = (recente?.historico ?? []).slice(0, 5);
  return <Card className="rounded-2xl">
    <div className="flex flex-wrap items-center justify-between gap-2 px-5 pb-3 pt-5">
      <h2 className="flex items-center gap-2 font-bold text-titulo"><History aria-hidden className="size-4 text-primary" /> Atividade recente</h2>
      <Button variant="ghost" size="sm" onClick={abrirExecucoes}>Ver execuções <ArrowRight aria-hidden className="size-4" /></Button>
    </div>
    <CardContent>
      {lista.length ? <ul className="divide-y">
        {lista.map(t => {
          const tom = tomDaSituacao[t.estado];
          return <li key={t.id} className="flex items-center gap-3 py-2.5">
            <span aria-hidden className={`grid size-8 shrink-0 place-items-center rounded-lg ${tom.classe}`}><tom.Icone className="size-4" /></span>
            <div className="min-w-0 flex-1">
              <p className="truncate text-sm font-bold text-titulo">{t.nome}</p>
              <p className="text-xs text-muted-foreground">
                {situacao[t.estado]} · {horario(t.fim)} · {formatDuration(segundosDesde(t.inicio, t.fim))}{t.pendente && " · Sincronização pendente"}
              </p>
            </div>
          </li>;
        })}
      </ul> : <p className="py-2 text-sm text-muted-foreground">Nenhuma execução encerrada recentemente nesta máquina.</p>}
    </CardContent>
  </Card>;
}

type CatalogoDoPortal = { automacoes: { id: number }[]; locais: { id: number }[]; fila: unknown[] };

function Numero({ rotulo, valor, apoio, Icone }: { rotulo: string; valor: number | string; apoio: string; Icone: typeof Cpu }) {
  return <div className="min-w-0 rounded-xl border border-sidebar-primary/15 bg-sidebar/40 p-3">
    <dt className="flex items-center gap-1.5 text-xs font-bold text-sidebar-primary"><Icone aria-hidden className="size-3.5 shrink-0" /> {rotulo}</dt>
    <dd className="mt-1 font-display text-3xl font-bold leading-none tabular-nums text-sidebar-foreground">{valor}</dd>
    <dd className="mt-1.5 truncate text-xs text-sidebar-foreground/70">{apoio}</dd>
  </div>;
}

function ResumoDaMaquina({ estado, recente, conectado, abrirAba }: {
  estado?: Estado; recente?: Resposta; conectado: boolean; abrirAba(indice: number): void;
}) {
  const inventario = useConsulta(consultar, "catalogo", undefined, undefined, 15000);
  const portal = useConsulta(consultar, "catalogo_portal", undefined, undefined, 15000);
  const catalogo = portal?.estado === "ok" ? portal.dados as CatalogoDoPortal : undefined;
  const ativas = recente?.estado === "ok" ? recente.ativas ?? [] : undefined;
  const automacoes = catalogo ? new Set([...catalogo.locais, ...catalogo.automacoes].map(a => a.id)).size : undefined;
  const pacotes = inventario?.estado === "ok" ? inventario.pacotes?.length ?? 0 : undefined;
  const pastas = inventario?.estado === "ok" ? inventario.pastas?.filter(p => p.existe).length ?? 0 : undefined;
  const semPortal = !conectado ? "Portal indisponível" : portal?.estado === "sem_acesso" || portal?.estado === "expirado" ? "Confirme a conta" : "Consultando…";
  const rodando = estado?.agente === "Agent em execução";
  return <section aria-label="Resumo da máquina" className="relative overflow-hidden rounded-2xl bg-gradient-to-br from-sidebar via-sidebar to-sidebar-accent text-sidebar-foreground shadow-sm ring-1 ring-sidebar-border">
    <SimboloPortalBiason className="pointer-events-none absolute -bottom-12 right-6 h-72 text-sidebar-primary/[0.07]" />
    <div className="relative grid gap-5 p-5 sm:p-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div className="min-w-0">
          <p className="eyebrow text-sidebar-primary">Esta máquina</p>
          <h2 className="mt-2 break-words font-display text-4xl font-bold leading-tight text-sidebar-foreground">{estado?.maquina ?? "Esta máquina"}</h2>
          <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-sidebar-foreground/80">
            <span className="inline-flex items-center gap-1.5">
              <span aria-hidden className={`size-2 rounded-full ${rodando ? "bg-success" : estado ? "bg-warning" : "bg-sidebar-foreground/50"}`} />
              {estado?.agente ?? "Consultando o Agent…"}
            </span>
            <span className="inline-flex items-center gap-1.5">
              {conectado ? <Wifi aria-hidden className="size-3.5" /> : <WifiOff aria-hidden className="size-3.5" />}
              {estado?.portal ?? "Consultando o Portal…"}
            </span>
            {estado?.versao && <span>Versão {estado.versao}</span>}
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button className="bg-sidebar-primary text-sidebar hover:bg-nevoa" onClick={() => abrirAba(1)}>
            <Package aria-hidden className="size-4" /> Abrir automações
          </Button>
          <Button variant="ghost" className="text-sidebar-foreground hover:bg-sidebar-accent hover:text-sidebar-foreground" onClick={() => abrirAba(2)}>
            Ver execuções <ArrowRight aria-hidden className="size-4" />
          </Button>
        </div>
      </div>
      {estado?.mensagem && <p role="status" className="rounded-lg border border-areia/30 bg-areia/10 px-3 py-2 text-sm text-areia">{estado.mensagem}</p>}
      <dl className="grid grid-cols-2 gap-2 lg:grid-cols-4">
        <Numero rotulo="Em andamento" Icone={Play} valor={ativas?.length ?? "—"}
          apoio={!ativas ? "Confirme a conta" : ativas.length ? ativas[0].nome : "Nada rodando agora"} />
        <Numero rotulo="Na fila" Icone={ListOrdered} valor={catalogo?.fila.length ?? "—"}
          apoio={catalogo ? (catalogo.fila.length ? "Aguardando esta máquina" : "Fila vazia") : semPortal} />
        <Numero rotulo="Automações" Icone={Package} valor={automacoes ?? "—"}
          apoio={automacoes !== undefined ? "Disponíveis para você" : semPortal} />
        <Numero rotulo="Inventário local" Icone={HardDrive} valor={pacotes === undefined ? "—" : pacotes + (pastas ?? 0)}
          apoio={pacotes === undefined ? "Consultando o Agent…" : `${pacotes} ${pacotes === 1 ? "pacote" : "pacotes"} · ${pastas} ${pastas === 1 ? "pasta" : "pastas"}`} />
      </dl>
    </div>
  </section>;
}

/**
 * Revogado ou recusado no Portal: pedir outro cadastro sem reinstalar. O Agent troca a chave (a antiga não serve mais)
 * e manda um pedido novo; o código novo aparece aqui e quem aprova em Máquinas confere.
 */
function CadastroDeNovo({ estado }: { estado?: Estado }) {
  const [aguarde, setAguarde] = useState(false);
  const [enviado, setEnviado] = useState(false);
  const [falhou, setFalhou] = useState(false);
  if (estado?.situacao !== "revogado" && estado?.situacao !== "recusado") return null;
  async function pedir() {
    setAguarde(true);
    setFalhou(false);
    const resposta = await consultar({ acao: "recadastrar" });
    setEnviado(resposta.estado === "pedido");
    setFalhou(resposta.estado !== "pedido");
    setAguarde(false);
  }
  return <Card className="overflow-hidden rounded-2xl border-warning/30" data-testid="cadastro-de-novo">
    <CardContent className="flex flex-wrap items-center justify-between gap-4 pt-5">
      <div className="min-w-0 flex-1 space-y-1">
        <h2 className="flex items-center gap-2 text-lg font-bold text-titulo">
          <RotateCcw aria-hidden className="size-5 text-warning" />
          {estado.situacao === "revogado" ? "Esta máquina foi revogada no Portal" : "O cadastro desta máquina foi recusado"}
        </h2>
        <p className="text-sm text-muted-foreground">
          Para usar o Portal de novo, peça outro cadastro. Sai um código novo, que quem aprova no Portal, em Máquinas, confere.
        </p>
        {enviado && <p role="status" className="text-sm text-success">Pedido enviado. O código novo aparece em instantes.</p>}
        {falhou && <p role="alert" className="text-sm text-destructive">Não foi possível pedir agora. Confira se o Agent está em execução e tente de novo.</p>}
      </div>
      <Button disabled={aguarde || enviado} onClick={() => void pedir()}>
        <RotateCcw aria-hidden className="size-4" /> {aguarde ? "Pedindo…" : enviado ? "Pedido enviado" : "Pedir cadastro de novo"}
      </Button>
    </CardContent>
  </Card>;
}

function SituacaoDaMaquina({ estado }: { estado?: Estado }) {
  return <Card className="overflow-hidden rounded-2xl">
    <div className="flex items-center gap-3 border-b bg-primary/5 p-5">
      <span aria-hidden className="grid size-10 shrink-0 place-items-center rounded-xl bg-primary/10 text-primary"><Monitor className="size-5" /></span>
      <h2 className="text-lg font-bold text-titulo">Situação da máquina</h2>
    </div>
    <CardContent className="space-y-4 pt-5">
      {estado?.mensagem && <p role="status" className="rounded-lg border border-warning/25 bg-warning/10 p-3 text-sm">{estado.mensagem}</p>}
      <div className="rounded-xl border bg-background/50 p-4">
        <p className="text-xs text-muted-foreground">Código da máquina</p>
        <div className="mt-1 flex flex-wrap items-center justify-between gap-2">
          <span className="break-all font-mono text-2xl font-bold tracking-wider text-titulo">{estado?.codigo ?? "Indisponível"}</span>
          {estado?.codigo && (
            <Button variant="outline" size="sm" onClick={() => canal?.postMessage("copiar_codigo")}>
              <Copy aria-hidden="true" className="size-4" /> Copiar
            </Button>
          )}
        </div>
        <p className="mt-1 text-xs text-muted-foreground">Quem aprova no Portal, em Máquinas, confere este código.</p>
      </div>
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] items-center gap-x-4 gap-y-2.5 text-sm">
        <dt className="text-muted-foreground">Máquina</dt><dd className="font-bold text-titulo">{estado?.maquina ?? "—"}</dd>
        <dt className="text-muted-foreground">Versão</dt><dd>{estado?.versao ?? "Indisponível"}</dd>
        <dt className="text-muted-foreground">Identidade</dt><dd>{estado?.identidade ?? "—"}</dd>
        <dt className="text-muted-foreground">Último sinal ao Portal</dt><dd>{formatDateTime(estado?.ultimoSinal)}</dd>
        <dt className="text-muted-foreground">Endereço do Portal</dt><dd className="break-all">{estado?.portalConfigurado ?? "Indisponível"}</dd>
      </dl>
    </CardContent>
  </Card>;
}

function Console() {
  const [aba, setAba] = useState(0);
  const [estado, setEstado] = useState<Estado>();
  const titulo = useRef<HTMLHeadingElement>(null);
  const conteudo = useRef<HTMLElement>(null);
  const recente = useConsulta(consultar, "listar");

  useEffect(() => {
    const receber = (evento: MessageEvent<Estado | Resposta>) => {
      if ("maquina" in evento.data) setEstado(evento.data);
    };
    canal?.addEventListener("message", receber);
    canal?.postMessage("estado");
    return () => canal?.removeEventListener("message", receber);
  }, []);

  useEffect(() => {
    const tema = matchMedia("(prefers-color-scheme: dark)");
    const atualizar = () => document.documentElement.classList.toggle("dark", tema.matches);
    atualizar();
    tema.addEventListener("change", atualizar);
    return () => tema.removeEventListener("change", atualizar);
  }, []);

  const conectado = estado?.portal === "Conectado ao Portal";
  const rodando = estado?.agente === "Agent em execução";
  const contaConfirmada = recente?.estado === "ok";
  const emAndamento = contaConfirmada ? recente.ativas?.length ?? 0 : 0;
  const EstadoDoPortal = conectado ? Wifi : WifiOff;
  const AbaAtual = abas[aba].Icone;
  const abrirAba = (indice: number) => {
    setAba(indice);
    conteudo.current?.scrollTo(0, 0);
    titulo.current?.focus();
  };

  return (
    <div className="flex h-screen overflow-hidden bg-background">
      <aside className="flex w-16 shrink-0 flex-col bg-sidebar text-sidebar-foreground sm:w-56">
        <div className="flex h-16 shrink-0 items-center justify-center gap-3 border-b-2 border-nevoa/60 px-2 sm:justify-start sm:px-4">
          <MarcaPortalBiason className="size-9 shrink-0 rounded-[0.6rem] shadow-sm ring-1 ring-sidebar-primary/20" />
          <div className="hidden min-w-0 sm:block">
            <p className="font-bold leading-tight text-sidebar-foreground">Portal Biason</p>
            <p className="text-xs text-sidebar-foreground/65">Agent desta máquina</p>
          </div>
        </div>
        <nav aria-label="Console da máquina" className="space-y-1 p-2 sm:px-3 sm:py-4">
          {abas.map(({ nome, Icone }, indice) => (
            <Button
              key={nome}
              variant="ghost"
              size="icon"
              className={`relative h-11 w-full gap-3 rounded-xl sm:justify-start sm:px-3 ${indice === aba ? "bg-sidebar-primary font-bold text-sidebar hover:bg-sidebar-primary hover:text-sidebar" : "text-sidebar-foreground/85 hover:bg-sidebar-accent hover:text-sidebar-foreground"}`}
              aria-current={indice === aba ? "page" : undefined}
              aria-label={nome}
              title={nome}
              onClick={() => abrirAba(indice)}
            >
              <Icone aria-hidden="true" className="size-5 shrink-0" />
              <span className="hidden sm:inline">{nome}</span>
              {indice === 2 && emAndamento > 0 && <span aria-hidden
                className="absolute right-1 top-1 grid min-w-5 place-items-center rounded-full bg-success px-1 text-xs font-bold leading-5 text-success-foreground sm:static sm:ml-auto">
                {emAndamento}
              </span>}
            </Button>
          ))}
        </nav>
        <div className="mt-auto border-t border-sidebar-border p-2 sm:p-3">
          <div className="flex items-center justify-center gap-3 rounded-xl sm:justify-start sm:bg-sidebar-accent/60 sm:p-3"
            title={`${estado?.maquina ?? "Esta máquina"} · ${estado?.agente ?? "Consultando o Agent…"}`}>
            <span aria-hidden className="relative grid size-9 shrink-0 place-items-center rounded-lg bg-sidebar-accent text-sidebar-primary">
              <Monitor className="size-4" />
              <span className={`absolute -bottom-0.5 -right-0.5 size-3 rounded-full border-2 border-sidebar ${rodando ? "bg-success" : estado ? "bg-warning" : "bg-sidebar-foreground/50"}`} />
            </span>
            <div className="hidden min-w-0 sm:block">
              <p className="truncate text-sm font-bold text-sidebar-foreground">{estado?.maquina ?? "Esta máquina"}</p>
              <p className="truncate text-xs text-sidebar-foreground/65">{estado?.versao ? `Agent ${estado.versao}` : "Agent"}</p>
            </div>
          </div>
        </div>
      </aside>
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex min-h-16 shrink-0 flex-wrap items-center justify-between gap-x-4 gap-y-2 border-b bg-card px-3 py-2 sm:px-6">
          <div className="mr-auto flex min-w-0 items-center gap-3">
            <span aria-hidden className="hidden size-9 shrink-0 place-items-center rounded-xl bg-primary/10 text-primary sm:grid"><AbaAtual className="size-5" /></span>
            <div className="min-w-0">
              <p className="truncate text-xs font-bold uppercase tracking-wider text-muted-foreground">{estado?.maquina ?? "Esta máquina"}</p>
              <h1 ref={titulo} tabIndex={-1} className="truncate text-xl font-bold leading-tight text-titulo focus:outline-none">{abas[aba].nome}</h1>
            </div>
          </div>
          <div className="flex flex-wrap items-center gap-1.5 text-xs" role="status">
            <span className="inline-flex items-center gap-1.5 rounded-full border bg-background px-2.5 py-1">
              <span aria-hidden className={`size-2 rounded-full ${rodando ? "bg-success" : estado ? "bg-warning" : "bg-muted-foreground"}`} />
              {estado?.agente ?? "Consultando Agent…"}
            </span>
            <span className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 ${conectado ? "border-success/25 bg-success/10 text-success" : estado ? "border-warning/25 bg-warning/10 text-warning" : "bg-background"}`}>
              <EstadoDoPortal aria-hidden className="size-3.5 shrink-0" /> {estado?.portal ?? "Consultando Portal…"}
            </span>
          </div>
          {recente && <Button variant="outline" size="sm" onClick={() => abrirAba(DIAGNOSTICO)}>
            {contaConfirmada ? <ShieldCheck aria-hidden className="size-4 text-success" /> : <LogIn aria-hidden className="size-4" />}
            {contaConfirmada ? "Conta confirmada" : "Entrar"}
          </Button>}
        </header>
        <main ref={conteudo} className="min-w-0 flex-1 overflow-y-auto">
          <div key={aba} className="mx-auto max-w-screen-xl animate-fade-in space-y-4 px-3 pb-8 pt-5 sm:px-6">
            {aba === 0 && <>
              <CadastroDeNovo estado={estado} />
              <ResumoDaMaquina estado={estado} recente={recente} conectado={conectado} abrirAba={abrirAba} />
              <ExecucoesLocais consultar={consultar} recente={recente} visaoGeral abrirDiagnostico={() => abrirAba(DIAGNOSTICO)} />
              <div className={`grid items-start gap-4 ${contaConfirmada ? "lg:grid-cols-2" : ""}`}>
                {contaConfirmada && <AtividadeRecente recente={recente} abrirExecucoes={() => abrirAba(2)} />}
                <SaudeDaMaquina estado={estado} recente={recente} abrirDiagnostico={() => abrirAba(DIAGNOSTICO)} />
              </div>
            </>}
            {aba === 1 && <CatalogoLocal consultar={consultar} conectado={conectado} abrirDiagnostico={() => abrirAba(DIAGNOSTICO)} acompanhar={() => abrirAba(2)} />}
            {aba === 2 && <>
              <ExecucoesLocais consultar={consultar} recente={recente} visaoGeral={false} abrirDiagnostico={() => abrirAba(DIAGNOSTICO)} />
              <HistoricoDaMaquina consultar={consultar} />
            </>}
            {aba === ASSINAR && <AssinarVersoes consultar={consultar} conectado={conectado} abrirDiagnostico={() => abrirAba(DIAGNOSTICO)} />}
            {aba === DIAGNOSTICO && <div className="grid items-start gap-4 lg:grid-cols-2">
              <div className="space-y-4">
                <SaudeDaMaquina estado={estado} recente={recente} />
                <AcessoLocal acesso={contaConfirmada} expirou={recente?.estado === "expirado"} conectado={conectado} />
              </div>
              <div className="space-y-4">
                <CadastroDeNovo estado={estado} />
                <SituacaoDaMaquina estado={estado} />
              </div>
            </div>}
          </div>
        </main>
      </div>
    </div>
  );
}

createRoot(document.getElementById("console")!).render(<Console />);
