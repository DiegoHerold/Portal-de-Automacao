import { useEffect, useRef, useState, type FormEvent } from "react";
import { ArrowLeft, ArrowRight, CheckCircle2, ChevronRight, Folder, HardDrive, History, ListOrdered, Package, Play, Search, SlidersHorizontal } from "lucide-react";
import { CampoDeEntrada } from "@/components/campos/campo-de-entrada";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { valoresIniciais, type Formulario } from "@/lib/campos";
import { formatDateTime } from "@/lib/utils";
import { useConsulta, type Consultar, type Resposta } from "./execucoes-locais";
import { ItensDaExecucao } from "./itens-da-execucao";

type Automacao = { id: number; nome: string; descricao?: string; pode_executar: boolean; pasta?: string; assinada?: string };
type Catalogo = { automacoes: Automacao[]; locais: Automacao[]; fila: { job_id: string; automacao: string | null; itens: string[] }[] };

const normalizar = (texto: string) => texto.normalize("NFD").replace(/\p{Diacritic}/gu, "").toLocaleLowerCase("pt-BR");

function mensagem(resposta: Resposta) {
  return resposta.mensagem ?? (resposta.estado === "sem_acesso"
    ? "Confira sua conta em Diagnóstico e as permissões desta automação."
    : "Não foi possível consultar o Portal. Verifique a conexão e tente novamente.");
}

function Ficha({ automacao, consultar, voltar, acompanhar }: {
  automacao: Automacao; consultar: Consultar; voltar(): void; acompanhar(): void;
}) {
  const [resposta, setResposta] = useState<Resposta>();
  const [valores, setValores] = useState<Record<string, unknown>>({});
  const [escolhidos, setEscolhidos] = useState<string[]>([]);
  const [filiais, setFiliais] = useState(true);
  const [enviando, setEnviando] = useState(false);
  const [pedido, setPedido] = useState<Resposta>();
  const [executar, setExecutar] = useState(false);
  const [recarregar, setRecarregar] = useState(0);
  const focoFormulario = useRef<HTMLHeadingElement>(null);
  const focoFicha = useRef<HTMLHeadingElement>(null);
  const formulario = resposta?.estado === "ok" ? resposta.dados as Formulario : undefined;
  const campos = formulario?.entrada.filter(c => !c.fora_de_uso) ?? [];
  const id = automacao.id;

  useEffect(() => {
    const controle = new AbortController();
    void consultar({ acao: "formulario", automacao: id }, controle.signal).then(resultado => {
      if (controle.signal.aborted) return;
      setResposta(resultado);
      if (resultado.estado === "ok")
        setValores(valoresIniciais((resultado.dados as Formulario).entrada.filter(c => !c.fora_de_uso)));
    });
    return () => controle.abort();
  }, [consultar, id, recarregar]);

  useEffect(() => {
    if (executar) focoFormulario.current?.focus();
  }, [executar]);
  useEffect(() => focoFicha.current?.focus({ preventScroll: true }), []);

  async function enviar(evento: FormEvent) {
    evento.preventDefault();
    if (enviando || pedido?.estado === "ok" || !automacao.pode_executar || (formulario?.item && !escolhidos.length)) return;
    setEnviando(true);
    const resultado = await consultar({
      acao: "executar", automacao: id, chaves: escolhidos, parametros: valores, com_filiais: filiais,
    });
    setPedido(resultado);
    setEnviando(false);
  }

  return (
    <Card className="min-w-0 overflow-hidden rounded-2xl">
      <CardHeader className="gap-3 border-b bg-primary/5">
        <Button onClick={voltar} variant="ghost" size="sm" className="-ml-2 self-start lg:hidden">
          <ArrowLeft aria-hidden className="size-4" /> Automações
        </Button>
        <div className="flex flex-wrap items-start justify-between gap-x-5 gap-y-3">
          <div className="min-w-0 flex-1 basis-48">
            <h2 ref={focoFicha} tabIndex={-1} className="text-xl font-bold leading-snug text-titulo">{automacao.nome}</h2>
            {automacao.descricao && <p className="mt-1 text-sm leading-relaxed text-muted-foreground">{automacao.descricao}</p>}
          </div>
          {formulario && !executar && automacao.pode_executar &&
            <Button onClick={() => setExecutar(true)}><Play aria-hidden className="size-4" /> Executar</Button>}
        </div>
        {automacao.pasta && <p className="flex items-start gap-2 break-all text-sm text-muted-foreground">
          <Folder aria-hidden className="mt-0.5 size-4 shrink-0" />{automacao.pasta}
        </p>}
      </CardHeader>
      <CardContent className="space-y-4 pt-5">
        {!resposta && <p role="status" className="text-sm text-muted-foreground">Carregando configurações…</p>}
        {resposta && !formulario && <div className="space-y-2">
          <p role="status">{mensagem(resposta)}</p>
          <Button variant="outline" size="sm" onClick={() => { setResposta(undefined); setRecarregar(n => n + 1); }}>Tentar novamente</Button>
        </div>}
        {formulario && !executar && <>
          <h3 className="flex items-center gap-2 font-bold text-titulo"><SlidersHorizontal aria-hidden className="size-4 text-primary" /> Configurações de execução</h3>
          {formulario.item && <p className="text-sm text-muted-foreground">Seleção de {formulario.item.nome}</p>}
          {campos.length ? <dl className="divide-y rounded-xl border">
            {campos.map(c => <div key={c.chave} className="px-4 py-3 text-sm">
              <dt className="flex flex-wrap items-baseline justify-between gap-x-2 font-bold text-titulo">{c.rotulo}
                <span className="text-xs font-normal text-muted-foreground">{c.obrigatorio ? "Obrigatório" : "Opcional"}</span>
              </dt>
              <dd className="text-xs text-muted-foreground">{formulario.tipos.find(tipo => tipo.tipo === c.tipo)?.rotulo ?? c.tipo}</dd>
              {c.ajuda && <dd className="mt-1 text-muted-foreground">{c.ajuda}</dd>}
              {c.opcoes.length > 0 && <dd className="mt-1 text-xs text-muted-foreground">Opções · {c.opcoes.join(", ")}</dd>}
            </div>)}
          </dl> : <p className="text-sm text-muted-foreground">Esta automação não pede parâmetros adicionais.</p>}
          {formulario.colunas.some(c => !c.fora_de_uso) && <p className="text-sm text-muted-foreground">
            Campos dos itens · {formulario.colunas.filter(c => !c.fora_de_uso).map(c => c.rotulo).join(", ")}
          </p>}
          {!automacao.pode_executar && <p className="text-sm text-muted-foreground">Sua conta tem acesso de consulta a esta automação.</p>}
        </>}
        {formulario && executar && pedido?.estado === "ok" && <div className="space-y-3 rounded-xl border border-success/30 bg-success/5 p-4">
          <p role="status" className="flex items-center gap-2 font-bold text-success">
            <CheckCircle2 aria-hidden className="size-5" /> Pedido recebido pelo Portal
          </p>
          <Button onClick={acompanhar}>Acompanhar em Execuções <ArrowRight aria-hidden className="size-4" /></Button>
        </div>}
        {formulario && executar && pedido?.estado !== "ok" && <form onSubmit={enviar} className="space-y-4">
          <h3 ref={focoFormulario} tabIndex={-1} className="text-lg font-bold text-titulo">Executar nesta máquina</h3>
          {formulario.item && <ItensDaExecucao automacao={id} rotulo={formulario.item.nome} grupo={!!formulario.item.grupo}
            escolhidos={escolhidos} filiais={filiais} bloqueado={enviando} consultar={consultar} incluirFiliais={setFiliais}
            escolher={(chave, marcada) => setEscolhidos(atuais => marcada ? [...atuais, chave] : atuais.filter(item => item !== chave))} />}
          {campos.length > 0 && <fieldset className="grid min-w-0 gap-3 rounded-2xl border p-4 xl:grid-cols-2" disabled={enviando}>
            <legend className="px-2 font-bold text-titulo">Parâmetros</legend>
            {campos.map(c => <CampoDeEntrada key={c.chave} campo={c} valor={valores[c.chave]} erro={pedido?.campos?.[c.chave]}
              mudar={valor => {
                setValores(atuais => ({ ...atuais, [c.chave]: valor }));
                if (pedido?.campos?.[c.chave]) setPedido({ ...pedido, campos: Object.fromEntries(Object.entries(pedido.campos).filter(([nome]) => nome !== c.chave)) });
              }} />)}
          </fieldset>}
          {pedido && (!pedido.campos || Object.keys(pedido.campos).length > 0) && <p role="alert" className="rounded-lg border border-destructive/25 bg-destructive/5 p-3 text-sm text-destructive">
            {Object.keys(pedido.campos ?? {}).length ? "Confira os campos destacados." : mensagem(pedido)}
          </p>}
          <div className="flex flex-wrap justify-between gap-2 border-t pt-4">
            <Button variant="ghost" disabled={enviando} onClick={() => { setExecutar(false); setPedido(undefined); }}>Voltar às configurações</Button>
            <Button type="submit" disabled={enviando || !automacao.pode_executar || (!!formulario.item && !escolhidos.length)}>
              {enviando ? "Aguardando confirmação…" : "Solicitar execução"}
            </Button>
          </div>
        </form>}
      </CardContent>
    </Card>
  );
}

export function CatalogoLocal({ consultar, conectado, abrirDiagnostico, acompanhar }: {
  consultar: Consultar; conectado: boolean; abrirDiagnostico(): void; acompanhar(): void;
}) {
  const portal = useConsulta(consultar, "catalogo_portal", undefined, undefined, 15000);
  const local = useConsulta(consultar, "catalogo", undefined, undefined, 15000);
  const [selecionada, setSelecionada] = useState<number>();
  const [busca, setBusca] = useState("");
  const campoBusca = useRef<HTMLInputElement>(null);
  const dados = portal?.estado === "ok" ? portal.dados as Catalogo : undefined;
  const automacoes = [...(dados?.locais ?? []), ...(dados?.automacoes ?? []).filter(a => !dados?.locais.some(p => p.id === a.id))];
  const ficha = automacoes.find(a => a.id === selecionada);
  const termo = normalizar(busca.trim());
  const encontrados = automacoes.filter(a => normalizar(a.nome).includes(termo));
  const pastas = (local?.pastas ?? []).filter(p => !automacoes.some(a => a.id === p.automation_id));
  const pacotes = local?.pacotes ?? [];
  return <div className="grid min-w-0 items-start gap-4 lg:grid-cols-[minmax(17rem,1fr)_minmax(0,1.5fr)]">
    <div className={`min-w-0 space-y-4 ${ficha ? "hidden lg:block" : ""}`}>
    <Card className="rounded-2xl">
      <CardHeader className="gap-3">
        <h2 className="flex items-center gap-2 font-bold text-titulo"><Package aria-hidden className="size-4 text-primary" /> Automações desta máquina
          {automacoes.length > 0 && <span className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">{automacoes.length}</span>}</h2>
        {automacoes.length > 0 && <label className="relative block">
          <Search aria-hidden className="pointer-events-none absolute left-3 top-3 size-4 text-muted-foreground" />
          <input ref={campoBusca} type="search" aria-label="Buscar automações" placeholder="Buscar automações"
            value={busca} onChange={e => setBusca(e.target.value)}
            className="h-10 w-full rounded-lg border bg-background/55 pl-9 pr-3 text-sm focus-visible:outline focus-visible:outline-ring" />
        </label>}
      </CardHeader>
      <CardContent className="space-y-3">
        {!portal && <p role="status" className="text-sm text-muted-foreground">Consultando automações desta máquina…</p>}
        {portal && !dados && <div className="space-y-2">
          <p className="text-sm text-muted-foreground">{conectado ? mensagem(portal) : "O Portal está indisponível. Você ainda pode consultar o inventário local."}</p>
          {conectado && portal.estado === "sem_acesso" && <Button variant="outline" size="sm" onClick={abrirDiagnostico}>Confirmar conta</Button>}
        </div>}
        {dados && !encontrados.length && <p className="text-sm text-muted-foreground">{termo ? "Nenhuma automação encontrada." : "Nenhuma automação disponível para sua conta nesta máquina."}</p>}
        <ul className="space-y-1.5">
          {encontrados.map(a => <li key={a.id}>
            <button type="button" aria-pressed={selecionada === a.id}
              onClick={() => setSelecionada(a.id)}
              className="group flex w-full items-center gap-2 rounded-xl border border-transparent px-2.5 py-2.5 text-left focus-visible:ring-2 focus-visible:ring-ring hover:bg-muted aria-pressed:border-primary/20 aria-pressed:bg-primary/10">
              <span aria-hidden className="grid size-8 shrink-0 place-items-center rounded-lg bg-primary/10 text-primary">
                {a.pasta ? <Folder className="size-4" /> : <Package className="size-4" />}
              </span>
              <span className="min-w-0 flex-1"><strong className="block break-words text-sm leading-snug text-titulo">{a.nome}</strong><span className="mt-1 block text-xs text-muted-foreground">
                {a.pasta ? (a.assinada ? `Pasta assinada · ${a.assinada}` : "Pasta vinculada") : "Disponível nesta máquina"}
              </span></span>
              <ChevronRight aria-hidden className="size-4 shrink-0 text-muted-foreground" />
            </button>
          </li>)}
        </ul>
      </CardContent>
    </Card>
    {(!local || local.estado !== "ok" || pastas.length > 0 || pacotes.length > 0 || !dados) && <Card className="rounded-2xl">
      <CardHeader><h2 className="flex items-center gap-2 font-bold text-titulo"><HardDrive aria-hidden className="size-4 text-primary" /> Inventário local</h2></CardHeader>
      <CardContent className="text-sm text-muted-foreground">
        {!local ? <p>Consultando o Agent…</p> : local.estado !== "ok" ? <p>O Agent não respondeu à consulta de inventário.</p>
          : !pacotes.length && !pastas.length ? <p>Nenhum pacote preparado ou pasta adicional vinculada.</p>
          : <ul className="space-y-2 text-sm">
            {pacotes.map(p => <li key={`${p.chave}/${p.versao}`} className="flex items-start gap-2"><Package aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" /><span className="min-w-0 break-words"><strong className="text-titulo">{p.chave}</strong> · {p.versao} · Pacote preparado</span></li>)}
            {pastas.map(p => <li key={p.automation_id} className="flex items-start gap-2 break-all">
              <Folder aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" /><strong className="text-titulo">{p.caminho.split(/[\\/]/).filter(Boolean).at(-1) ?? p.caminho}</strong> · {p.existe ? "Pasta vinculada" : "Pasta indisponível"}
            </li>)}
          </ul>}
      </CardContent>
    </Card>}
    </div>
    {ficha ? <Ficha key={ficha.id} automacao={ficha} consultar={consultar} acompanhar={acompanhar}
      voltar={() => { setSelecionada(undefined); requestAnimationFrame(() => campoBusca.current?.focus()); }} />
      : automacoes.length > 0 && <Card className="hidden rounded-2xl lg:block">
      <CardContent className="grid min-h-60 content-center justify-items-center gap-3 p-5 pt-5 text-center">
        <span className="grid size-12 place-items-center rounded-2xl bg-primary/10 text-primary"><Package aria-hidden className="size-5" /></span>
        <h3 className="font-bold text-titulo">Selecione uma automação</h3>
      </CardContent>
    </Card>}
  </div>;
}

const situacoes: Record<string, string> = {
  succeeded: "Concluída", partially_succeeded: "Concluída parcialmente", failed: "Com falha", cancelled: "Cancelada",
  running: "Em andamento", queued: "Na fila", pending: "Pendente", timed_out: "Tempo esgotado", lost: "Execução perdida",
};
type Historico = { execucoes: { execucao_id: string; automacao: string; status: string; inicio: string | null; fim: string | null; jobs: number }[] };

export function HistoricoDaMaquina({ consultar }: { consultar: Consultar }) {
  const catalogo = useConsulta(consultar, "catalogo_portal", undefined, undefined, 10000);
  const fila = catalogo?.estado === "ok" ? (catalogo.dados as Catalogo).fila : undefined;
  const resposta = useConsulta(consultar, "historico_portal", undefined, undefined, 10000);
  const historico = resposta?.estado === "ok" ? (resposta.dados as Historico).execucoes : undefined;
  return <div className="grid items-start gap-4 xl:grid-cols-2">
    <Card className="rounded-2xl">
      <CardHeader><h2 className="flex items-center gap-2 font-bold text-titulo"><ListOrdered aria-hidden className="size-4 text-primary" /> Fila desta máquina
        {fila && fila.length > 0 && <span className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">{fila.length}</span>}</h2></CardHeader>
      <CardContent>
        {!catalogo ? <p className="text-sm text-muted-foreground">Carregando fila…</p> : !fila ? <p className="text-sm text-muted-foreground">{mensagem(catalogo)}</p>
          : !fila.length ? <p className="text-sm text-muted-foreground">Nenhuma tarefa aguardando.</p> : <ul className="divide-y">
            {fila.map(job => <li key={job.job_id} className="flex items-center justify-between gap-2 py-3 text-sm">
              <strong className="text-titulo">{job.automacao ?? "Tarefa na fila"}</strong> <span className="shrink-0 rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">{job.itens.length ? `${job.itens.length} item(ns)` : "Sem itens"}</span>
            </li>)}
          </ul>}
      </CardContent>
    </Card>
    <Card className="rounded-2xl">
    <CardHeader>
      <h2 className="flex items-center gap-2 font-bold text-titulo"><History aria-hidden className="size-4 text-primary" /> Histórico da máquina</h2>
      <p className="text-sm text-muted-foreground">Últimos 30 dias</p>
    </CardHeader>
    <CardContent>
      {!resposta ? <p className="text-sm text-muted-foreground">Carregando histórico…</p> : !historico ? <p className="text-sm text-muted-foreground">{mensagem(resposta)}</p>
        : !historico.length ? <p className="text-sm text-muted-foreground">Nenhuma execução registrada neste período.</p> : <ul className="divide-y">
          {historico.map(e => <li key={e.execucao_id} className="flex flex-wrap justify-between gap-2 py-3 text-sm">
            <div><strong className="text-titulo">{e.automacao}</strong>
              <p className="text-muted-foreground">{e.inicio ? formatDateTime(e.inicio) : "Aguardando início"} · {e.jobs} {e.jobs === 1 ? "tarefa" : "tarefas"}</p>
            </div>
            <span className={`self-start rounded-full px-2 py-0.5 text-xs font-bold ${e.status === "succeeded" ? "bg-success/10 text-success" :
              e.status === "failed" || e.status === "timed_out" || e.status === "lost" ? "bg-destructive/10 text-destructive" : "bg-muted text-muted-foreground"}`}>
              {situacoes[e.status] ?? e.status}
            </span>
          </li>)}
        </ul>}
    </CardContent>
    </Card>
  </div>;
}
