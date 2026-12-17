"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import {
  AlertTriangle, ArrowLeft, ArrowRight, Check, CheckCircle2, Database, FolderOpen, GitCommitHorizontal, Github, KeyRound, Package, Play, RotateCw, Settings2,
} from "lucide-react";

import { ExecutarAutomacao } from "@/components/automacao/executar-automacao";
import { AssinarVersao } from "@/components/automations/assinar-versao";
import { DadosNaMaquina, PreparacaoDosDados } from "@/components/dados/preparacao-dos-dados";
import { AcompanharDistribuicao } from "@/components/distribuicao/acompanhar-distribuicao";
import { DistribuirVersao } from "@/components/distribuicao/distribuir-versao";
import { GuardaDeSaidaContext, type Alteracoes, type GuardaDeSaida } from "@/components/publicar/guarda-de-saida";
import { Passos, type EstadoDoPasso } from "@/components/publicar/passos";
import { RequisitosDaAutomacaoView } from "@/components/requisitos/requisitos-da-automacao";
import { Button } from "@/components/ui/button";
import { Field, Input, Label } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { caminhoDosDados, NOMES_DAS_OPERACOES, type DadosDaAutomacao } from "@/lib/dados";
import { caminhoDaDistribuicao, caminhoDasDistribuicoes, type Distribuicao, type DistribuicaoResumo } from "@/lib/distribuicao";
import { podeGerenciar } from "@/lib/permissions";
import { enviarDeclaracao, type PublicacaoDaAutomacao } from "@/lib/publicacao";
import { caminhoDosRequisitos, frasesDoQueFalta, type RequisitosDaAutomacao } from "@/lib/requisitos";
import { tamanho } from "@/lib/publicar";
import { cn, formatDate } from "@/lib/utils";
import type { AutomationSource } from "@/types/automation-import";

/*
 * Depois de a versão entrar no catálogo (12/12/2026; refeito em 15/12/2026): o resto do assistente de Publicar automação,
 * um passo de cada vez — ENV e segredos, Dados (só com persistência) e Assinar e instalar —, com Anterior/Continuar no
 * alto e no pé. Assinar e instalar junta o que falta, a assinatura, o envio e o acompanhamento até "Pronta para
 * executar". Cada passo usa o
 * mecanismo de sempre (Requisitos e cofre, preparação dos dados, assinatura, distribuição e testes de prontidão), e o
 * que se configura fica no Portal: voltar a um passo, recarregar ou abrir depois pela automação mostra o mesmo. A
 * versão no catálogo ainda não vai às máquinas: só depois de assinada e distribuída.
 * 16/12/2026: os passos marcam o que pede atenção (ENV sem valor, dados sem preparação); trocar de passo com valores
 * digitados e não salvos pergunta antes (salvar e seguir, descartar ou ficar); Assinar e instalar abre com a revisão
 * do que vai ser instalado (automação, origem, commit, versão, pacote, dependências e o que falta) e termina com a
 * confirmação de "Pronta para executar" e os atalhos para executar, abrir a automação ou ajustar as variáveis.
 */

export type Etapa = "env" | "dados" | "implantacao";
const NOMES: Record<Etapa, string> = { env: "ENV e segredos", dados: "Dados", implantacao: "Assinar e instalar" };
const RELER_MS = 5000;
type ModoDeAssinar = "portal" | "cofre" | "pc";

export function ConfigurarEImplantar({ automacaoId, versaoId, antes, etapa, onEtapa, onOutra, onVersao }: {
  automacaoId: number; versaoId: number;
  /** Os passos de antes da publicação (Repositório e Análise, ou os da pasta), já feitos. */
  antes: string[];
  etapa: Etapa | "revisao" | null; onEtapa: (etapa: Etapa) => void; onOutra: () => void;
  /** Seguir o assistente por outra versão (a que está em configuração agora). */
  onVersao?: (versaoId: number) => void;
}) {
  const id = String(automacaoId);
  const router = useRouter();
  const req = useApi<RequisitosDaAutomacao>(caminhoDosRequisitos(id));
  // Com dados declarados e ainda não validados na principal, relê sozinho: a importação termina enquanto a pessoa espera.
  const [dadosPendentes, setDadosPendentes] = useState(false);
  const dados = useApi<DadosDaAutomacao>(caminhoDosDados(id), { pollMs: dadosPendentes ? RELER_MS : undefined });
  useEffect(() => { setDadosPendentes(Boolean(dados.data && !dadosValidados(dados.data))); }, [dados.data]);
  const r = req.data;
  const d = dados.data;
  // Valores digitados e não salvos no passo aberto: trocar de passo pergunta antes.
  const alteracoes = useRef<Alteracoes | null>(null);
  const guarda = useMemo<GuardaDeSaida>(() => ({
    registrar: (a) => {
      alteracoes.current = a;
      return () => { if (alteracoes.current === a) alteracoes.current = null; };
    },
  }), []);
  const [saida, setSaida] = useState<{ rotulo: string; ir: () => void } | null>(null);
  const [salvandoParaSair, setSalvandoParaSair] = useState(false);
  const sairCom = useCallback((rotulo: string, ir: () => void) => {
    if ((alteracoes.current?.pendentes() ?? 0) > 0) setSaida({ rotulo, ir });
    else ir();
  }, []);
  if (!r || !d) {
    return (req.error || dados.error)
      ? <p role="alert" className="text-sm text-destructive">{req.error ?? dados.error}</p>
      : <EsqueletoDoPasso />;
  }
  // ENV e segredos sempre (o .env e as variáveis acrescentadas valem para qualquer automação); Dados só com persistência.
  const etapas: Etapa[] = ["env", ...(d.declaracao ? ["dados" as const] : []), "implantacao"];
  // O endereço antigo da Revisão (que saiu em 15/12/2026) cai em Assinar e instalar, onde está o resumo do que falta.
  const pedida = etapa === "revisao" ? "implantacao" : etapa;
  const atual: Etapa = pedida && etapas.includes(pedida) ? pedida : etapas[0];
  const indice = etapas.indexOf(atual);
  const ir = (nova: Etapa) => sairCom(NOMES[nova], () => {
    void req.refetch();
    void dados.refetch();
    onEtapa(nova);
  });
  const situacaoDosDados = resumoDosDados(d);
  const estados: Partial<Record<number, EstadoDoPasso>> = {};
  etapas.forEach((e, i) => {
    if (e === atual || e === "implantacao") return;
    if ((e === "env" && !r.pronto) || (e === "dados" && !situacaoDosDados.ok)) estados[antes.length + i] = "atencao";
  });

  if (r.versao?.id !== versaoId) {
    // A versão em configuração (a mais nova publicada ou aguardando assinatura) é outra: esta foi substituída, bloqueada
    // ou ficou para trás. O assistente segue pela que vale agora, sem beco sem saída.
    return (
      <div className="space-y-4 rounded-xl border border-border bg-card p-5" data-testid="configurar-outra-versao">
        <p role="status" className="text-base">
          {r.versao
            ? <>Esta versão não é mais a que vai às máquinas: a versão em configuração agora é a <b>{r.versao.versao}</b>.</>
            : <>Esta versão foi bloqueada ou substituída e a automação não tem outra para configurar. Publique de novo pelo GitHub ou pela pasta.</>}
        </p>
        <div className="flex flex-wrap gap-2">
          {r.versao && onVersao && (
            <Button onClick={() => onVersao(r.versao!.id)} data-testid="seguir-com-a-versao">
              Seguir com a versão {r.versao.versao} <ArrowRight className="h-4 w-4" />
            </Button>
          )}
          {!r.versao && <Button onClick={onOutra} data-testid="publicar-de-novo">Publicar de novo</Button>}
          <Button asChild variant="outline"><Link href={`/automations/${automacaoId}#requisitos`}>Abrir a automação</Link></Button>
        </div>
      </div>
    );
  }
  const anterior = indice > 0 ? etapas[indice - 1] : null;
  const proxima = indice < etapas.length - 1 ? etapas[indice + 1] : null;
  const navegacao = (onde: "topo" | "pe") => (
    <div className={cn("flex flex-wrap items-center gap-2", onde === "pe" && "border-t border-border pt-4")} data-testid={`navegacao-${onde}`}>
      {anterior && (
        <Button variant="outline" onClick={() => ir(anterior)} data-testid={onde === "pe" ? "etapa-anterior" : "etapa-anterior-topo"}>
          <ArrowLeft className="h-4 w-4" /> {NOMES[anterior]}
        </Button>
      )}
      {onde === "pe" && (
        <>
          <span className="flex-1" />
          <Button variant="ghost" asChild>
            <Link href={`/automations/${automacaoId}#tecnico`} data-testid="abrir-automacao"
              onClick={(e) => {
                if ((alteracoes.current?.pendentes() ?? 0) === 0) return;
                e.preventDefault();
                sairCom("a automação", () => router.push(`/automations/${automacaoId}#tecnico`));
              }}>Abrir a automação</Link>
          </Button>
          <Button variant="ghost" onClick={() => sairCom("outra publicação", onOutra)} data-testid="publicar-outra">Publicar outra</Button>
        </>
      )}
      {proxima && (
        <Button onClick={() => ir(proxima)} data-testid={onde === "pe" ? "proxima-etapa" : "proxima-etapa-topo"}>
          {NOMES[proxima]} <ArrowRight className="h-4 w-4" />
        </Button>
      )}
    </div>
  );
  async function salvarESair() {
    if (!saida || !alteracoes.current) return;
    setSalvandoParaSair(true);
    const ok = await alteracoes.current.salvar();
    setSalvandoParaSair(false);
    if (!ok) { setSaida(null); return; }  // o formulário mostra o motivo; a pessoa fica no passo
    const seguir = saida.ir;
    setSaida(null);
    seguir();
  }

  return (
    <GuardaDeSaidaContext.Provider value={guarda}>
    <div className="space-y-6" data-testid="configurar" data-etapa={atual}>
      <Passos nomes={[...antes, ...etapas.map((e) => NOMES[e])]} atual={antes.length + indice} estados={estados}
        podeIr={(i) => i >= antes.length} onIr={(i) => ir(etapas[i - antes.length])} />
      <div className="flex flex-wrap items-center justify-between gap-4 rounded-xl border border-border bg-card px-5 py-3">
        <p className="flex items-center gap-2 text-base" data-testid="publicado">
          <CheckCircle2 className="h-5 w-5 shrink-0 text-success" aria-hidden />
          <span>Versão {r.versao?.versao} publicada no catálogo. <span className="text-muted-foreground">Passo {indice + 1} de {etapas.length}: {NOMES[atual]}</span></span>
        </p>
        {navegacao("topo")}
      </div>

      {atual === "env" && <RequisitosDaAutomacaoView id={id} />}
      {atual === "dados" && <PassoDosDados id={id} d={d} trocar={(novo) => (novo ? dados.mutate({ ...novo, pode_mudar: d.pode_mudar }) : void dados.refetch())} recarregar={() => void dados.refetch()} />}
      {atual === "implantacao" && <Implantacao automacaoId={automacaoId} versaoId={versaoId} versao={r.versao?.versao ?? ""}
        nome={r.automacao.nome} r={r} d={d} etapas={etapas} ir={ir}
        trocarDados={(novo) => (novo ? dados.mutate({ ...novo, pode_mudar: d.pode_mudar }) : void dados.refetch())} />}

      {navegacao("pe")}

      <Modal open={Boolean(saida)} onClose={() => setSaida(null)} title="Há valores que ainda não foram salvos"
        description={saida ? `Você digitou valores neste passo. O que fazer antes de ir para ${saida.rotulo}?` : undefined}
        footer={<>
          <Button variant="ghost" onClick={() => setSaida(null)} disabled={salvandoParaSair} data-testid="ficar-no-passo">Ficar aqui</Button>
          <Button variant="outline" disabled={salvandoParaSair} data-testid="descartar-e-sair"
            onClick={() => { const seguir = saida?.ir; alteracoes.current?.descartar(); setSaida(null); seguir?.(); }}>Descartar</Button>
          <Button onClick={() => void salvarESair()} disabled={salvandoParaSair} data-testid="salvar-e-sair">
            {salvandoParaSair && <Spinner className="h-4 w-4" />} Salvar e continuar
          </Button>
        </>}>
        <p className="text-sm text-muted-foreground" data-testid="valores-sem-salvar">
          {(() => { const n = alteracoes.current?.pendentes() ?? 0; return n === 1 ? "1 valor sem salvar." : `${n} valores sem salvar.`; })()}{" "}
          Salvar guarda no cofre do Portal; descartar apaga o que foi digitado aqui.
        </p>
      </Modal>
    </div>
    </GuardaDeSaidaContext.Provider>
  );
}

function EsqueletoDoPasso() {
  return (
    <div className="space-y-4" aria-busy="true" aria-label="Carregando o passo">
      <Skeleton className="h-8 w-[36rem] max-w-full rounded-lg" />
      <Skeleton className="h-14 w-full rounded-xl" />
      <div className="space-y-3 rounded-xl border border-border bg-card p-5">
        <Skeleton className="h-6 w-56" />
        <Skeleton className="h-4 w-full" />
        {Array.from({ length: 4 }).map((_, i) => <Skeleton key={i} className="h-11 w-full" />)}
      </div>
    </div>
  );
}

/**
 * Os dados já estão validados na máquina principal (ou não há banco na máquina): só então a automação executa. O
 * Portal recusa executar antes disso (`bloqueio_para_executar`), e a tela não oferece Executar.
 */
function dadosValidados(d: DadosDaAutomacao): boolean {
  if (!d.declaracao || d.declaracao.tipo === "banco_externo") return true;
  return d.maquinas.some((m) => m.papel === "principal" && m.validacao === "ok");
}

/** Se os dados estão em ordem para instalar, e a frase que diz como estão. */
function resumoDosDados(d: DadosDaAutomacao): { ok: boolean; texto: string } {
  const principal = d.maquinas.find((m) => m.papel === "principal");
  const prontos = Boolean(principal && (principal.validacao === "ok" || principal.dados_presentes));
  const operacao = d.operacoes.find((o) => ["inicializar", "importar", "restaurar"].includes(o.tipo));
  const nomeDa = (tipo: string) => NOMES_DAS_OPERACOES[tipo] ?? tipo;
  const externo = d.declaracao?.tipo === "banco_externo";
  const andando = operacao?.estado === "em_andamento";
  const escolhida = d.preparacao && !d.preparacao.erro;
  const ok = !d.declaracao || externo || prontos || andando || Boolean(escolhida);
  const texto = externo ? "Dados no banco externo: as máquinas usam a conexão do ENV."
    : prontos ? `Dados prontos em ${principal?.nome}.`
    : andando && operacao ? `${nomeDa(operacao.tipo)} em ${principal?.nome ?? "a principal"}: em andamento.`
    : escolhida && d.preparacao ? `${nomeDa(d.preparacao.tipo)} em ${d.preparacao.maquina_nome}: dados recebidos; a máquina restaura no envio da versão.`
    : d.preparacao?.erro ? `A preparação dos dados não começou: ${d.preparacao.erro}`
    : operacao?.erro ? `A preparação dos dados falhou: ${operacao.erro}`
    : "Dados sem preparação: escolha a máquina e como preparar.";
  return { ok, texto };
}

function PassoDosDados({ id, d, trocar, recarregar }: {
  id: string; d: DadosDaAutomacao; trocar: (novo: DadosDaAutomacao | undefined) => void; recarregar: () => void;
}) {
  // A restauração acontece no envio às máquinas (ADR-078): aqui só relê enquanto uma operação dos dados anda.
  const esperando = d.operacoes.some((o) => o.estado === "em_andamento");
  useEffect(() => {
    if (!esperando) return;
    const t = window.setInterval(recarregar, 4000);
    return () => window.clearInterval(t);
  }, [esperando, recarregar]);
  return (
    <div className="space-y-4">
      <p className="text-base text-muted-foreground">
        A automação guarda dados entre execuções. Escolha a máquina que fica com eles e envie o dump: as empresas entram no cadastro do
        Portal na hora, e a máquina restaura e valida sozinha no envio da versão (passo Assinar e instalar).
      </p>
      <PreparacaoDosDados id={id} d={d} podeMudar={Boolean(d.pode_mudar)} trocar={trocar} noAssistente />
    </div>
  );
}

function explicarImpedimento(dados: PublicacaoDaAutomacao): string {
  switch (dados.impedimento_no_portal) {
    case "sem_raiz":
      return "A raiz de confiança da publicação precisa ser criada em Configurações › Publicação.";
    case "declaracao_invalida":
      return `Envie uma declaração de chaves válida em Configurações › Publicação${dados.declaracao_codigo ? ` (${dados.declaracao_codigo})` : ""}.`;
    case "chave_indisponivel":
      return "O Portal não conseguiu ler o par de chaves de conteúdo. Peça ao administrador para conferir os arquivos e as permissões da pasta da chave.";
    case "chave_fora_da_declaracao":
      return "A chave de conteúdo do servidor precisa constar na declaração vigente. Peça ao administrador para atualizar a declaração em Configurações › Publicação.";
    default:
      return "O Portal ainda não tem a chave de conteúdo. Peça ao administrador para configurar PUBLICACAO_PASTA_DA_CHAVE no servidor.";
  }
}

/** O que falta antes de instalar (o resumo que era a Revisão): cada linha leva ao passo que resolve. */
function AntesDeInstalar({ r, d, etapas, ir }: { r: RequisitosDaAutomacao; d: DadosDaAutomacao; etapas: Etapa[]; ir: (e: Etapa) => void }) {
  const faltaNasMaquinas = r.maquinas.filter((m) => m.faltando.length);
  const dadosDaMaquina = resumoDosDados(d);
  const linhas: { ok: boolean; texto: string; etapa: Etapa; testid: string }[] = [
    { ok: r.pronto, etapa: "env", testid: "antes-env",
      texto: r.pronto ? "Variáveis e segredos preenchidos."
        : `Falta preencher: ${[frasesDoQueFalta(r.faltando), ...faltaNasMaquinas.map((m) => `em ${m.nome}, ${frasesDoQueFalta(m.faltando)}`)].filter(Boolean).join("; ")}.` },
    ...(etapas.includes("dados") ? [{ ok: dadosDaMaquina.ok, etapa: "dados" as const, testid: "antes-dados", texto: dadosDaMaquina.texto }] : []),
  ];
  return (
    <ul className="space-y-2" data-testid="antes-de-instalar">
      {linhas.map((l) => (
        <li key={l.testid} className={cn("flex items-start gap-2 rounded-lg border p-3 text-sm", l.ok ? "border-border" : "border-warning/40 bg-warning/5")}
          data-testid={l.testid} data-ok={l.ok ? "sim" : "nao"}>
          {l.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden />
            : <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />}
          <span className="min-w-0 flex-1">{l.texto}</span>
          {!l.ok && <Button size="sm" variant="ghost" onClick={() => ir(l.etapa)} data-testid={`resolver-${l.etapa}`}>Resolver</Button>}
        </li>
      ))}
    </ul>
  );
}

/** A revisão final: o que vai ser instalado (de onde vem, o commit, a versão, o pacote e o que ela leva) e o que falta. */
function Revisao({ automacaoId, versaoId, r, d, etapas, ir }: {
  automacaoId: number; versaoId: number; r: RequisitosDaAutomacao; d: DadosDaAutomacao; etapas: Etapa[]; ir: (e: Etapa) => void;
}) {
  const origens = useApi<AutomationSource[]>(`/automations/${automacaoId}/sources`);
  const versao = useApi<{ source_commit_sha?: string | null; artifact_size?: number; runtime_id?: string; runtime_version?: string | null;
    source_path?: string | null }>(`/automation-versions/${versaoId}`);
  const origem = (Array.isArray(origens.data) ? origens.data : [])[0];
  const v = versao.data;
  const segredos = r.plano.segredos.filter((x) => x.usar).length;
  const variaveis = r.plano.variaveis.filter((x) => x.usar).length;
  const linhas: { rotulo: string; valor: ReactNode; icone?: ReactNode; testid: string }[] = [
    { rotulo: "Automação", testid: "rev-automacao", valor: <><b className="text-foreground">{r.automacao.nome}</b> · versão <span className="tabular">{r.versao?.versao}</span></> },
    { rotulo: "Origem", testid: "rev-origem", icone: origem?.type === "github" ? <Github className="h-4 w-4" /> : <FolderOpen className="h-4 w-4" />,
      valor: !origens.data ? <Skeleton className="h-4 w-48" /> : origem?.type === "github"
        ? <>{origem.owner}/{origem.repository}{origem.branch ? <span className="text-muted-foreground"> @ {origem.branch}</span> : null}{v?.source_path ? <span className="text-muted-foreground"> · pasta {v.source_path}</span> : null}</>
        : origem?.type === "pasta" ? "Pasta deste PC" : origem ? origem.type : "—" },
    { rotulo: "Commit", testid: "rev-commit", icone: <GitCommitHorizontal className="h-4 w-4" />,
      valor: !v ? <Skeleton className="h-4 w-24" /> : v.source_commit_sha ? <span className="tabular" title={v.source_commit_sha}>{v.source_commit_sha.slice(0, 7)}</span> : "—" },
    { rotulo: "Pacote", testid: "rev-pacote", icone: <Package className="h-4 w-4" />,
      valor: !v ? <Skeleton className="h-4 w-40" /> : <>{v.artifact_size ? tamanho(v.artifact_size) : "—"}{r.python?.exata ? ` · Python ${r.python.exata}` : ""}{r.python?.dependencias ? ` · ${r.python.dependencias} dependências` : ""}</> },
    { rotulo: "Configuração", testid: "rev-configuracao", icone: <Settings2 className="h-4 w-4" />,
      valor: <>{variaveis === 1 ? "1 variável" : `${variaveis} variáveis`} · {segredos === 1 ? "1 segredo" : `${segredos} segredos`}{etapas.includes("dados") ? " · banco de dados" : ""}</> },
  ];
  return (
    <section className="rounded-xl border border-border bg-card shadow-sm" data-testid="revisao">
      <div className="border-b border-border px-5 py-3">
        <h3 className="titulo-condensado text-xl">Revisão</h3>
        <p className="text-sm text-muted-foreground">O que vai para as máquinas, e o que ainda falta antes de instalar.</p>
      </div>
      <div className="grid gap-5 p-5 lg:grid-cols-[minmax(0,1.2fr)_minmax(0,1fr)]">
        <dl className="divide-y divide-border">
          {linhas.map((l) => (
            <div key={l.rotulo} className="grid grid-cols-[8rem_1fr] gap-2 py-2 text-sm" data-testid={l.testid}>
              <dt className="flex items-center gap-1.5 text-muted-foreground">{l.icone}{l.rotulo}</dt>
              <dd className="min-w-0 break-words">{l.valor}</dd>
            </div>
          ))}
        </dl>
        <div className="space-y-2">
          <p className="text-sm font-medium text-titulo">Antes de instalar</p>
          <AntesDeInstalar r={r} d={d} etapas={etapas} ir={ir} />
        </div>
      </div>
    </section>
  );
}

/** Admin: sem declaração de chaves válida (servidor novo), envia o arquivo da declaração assinada pela raiz aqui mesmo. */
function EnviarDeclaracao({ codigo, onEnviada }: { codigo: string | null; onEnviada: () => void }) {
  const { token } = useAuth();
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [indo, setIndo] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function enviar() {
    if (!arquivo || !token) return;
    setIndo(true);
    setErro(null);
    try {
      await enviarDeclaracao(token, arquivo);
      onEnviada();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não deu para enviar a declaração.");
    } finally {
      setIndo(false);
    }
  }

  return (
    <div className="space-y-3 rounded-lg border border-warning/40 bg-warning/5 p-4" data-testid="enviar-declaracao">
      <p className="text-base">
        Este Portal ainda não tem a declaração de chaves{codigo ? ` (${codigo})` : ""}: é ela que diz quais chaves podem assinar. Escolha o
        arquivo da declaração (por exemplo, <code className="font-mono">declaracao-de-chaves-seq2.json</code>, assinado pela raiz); depois vem a chave.
        Deixado na pasta <code className="font-mono">local/</code> do Portal no servidor, ele é recebido sozinho.
      </p>
      <div className="grid gap-3 sm:grid-cols-[1fr_auto] sm:items-end">
        <Field>
          <Label htmlFor="declaracao-arquivo">Arquivo da declaração</Label>
          <Input id="declaracao-arquivo" type="file" accept=".json" onChange={(e) => setArquivo(e.target.files?.[0] ?? null)} data-testid="declaracao-arquivo" />
        </Field>
        <Button onClick={() => void enviar()} disabled={!arquivo || indo} data-testid="enviar-declaracao-confirmar">
          {indo ? <Spinner className="h-4 w-4" /> : <KeyRound className="h-4 w-4" />} Enviar a declaração
        </Button>
      </div>
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
    </div>
  );
}

/** Admin: põe no Portal a chave de conteúdo que assina (o arquivo cifrado e a senha dele), sem sair da etapa. */
function InstalarChave({ onInstalada }: { onInstalada: () => void }) {
  const { token } = useAuth();
  const [arquivo, setArquivo] = useState<File | null>(null);
  const [senha, setSenha] = useState("");
  const [indo, setIndo] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function instalar() {
    if (!arquivo || !senha || !token) return;
    setIndo(true);
    setErro(null);
    try {
      const chave = await arquivo.text();
      await apiRequest("/publicacao/chave-do-portal", { method: "POST", token, body: JSON.stringify({ chave, senha }) });
      setSenha("");
      onInstalada();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não deu para instalar a chave.");
    } finally {
      setIndo(false);
    }
  }

  return (
    <div className="space-y-3 rounded-lg border border-warning/40 bg-warning/5 p-4" data-testid="instalar-chave">
      <p className="text-base">
        Este Portal ainda não tem a chave que assina. Escolha o arquivo <code className="font-mono">chave-conteudo-privada.pem</code> (a
        chave de conteúdo, cifrada) e digite a senha dela: o Portal confere com a declaração de chaves e guarda a chave cifrada. A senha
        não fica gravada.
      </p>
      <div className="grid gap-3 sm:grid-cols-[1fr_1fr_auto] sm:items-end">
        <Field>
          <Label htmlFor="chave-arquivo">Arquivo da chave</Label>
          <Input id="chave-arquivo" type="file" accept=".pem" onChange={(e) => setArquivo(e.target.files?.[0] ?? null)} data-testid="chave-arquivo" />
        </Field>
        <Field>
          <Label htmlFor="chave-senha">Senha da chave</Label>
          <Input id="chave-senha" type="password" autoComplete="off" value={senha} onChange={(e) => setSenha(e.target.value)} data-testid="chave-senha" />
        </Field>
        <Button onClick={() => void instalar()} disabled={!arquivo || !senha || indo} data-testid="instalar-chave-confirmar">
          {indo ? <Spinner className="h-4 w-4" /> : <KeyRound className="h-4 w-4" />} Instalar a chave
        </Button>
      </div>
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
    </div>
  );
}

/**
 * Assinar e instalar: o que falta, a assinatura (com a chave do Portal; sem ela, o admin instala aqui), o envio às
 * máquinas e o acompanhamento ao vivo de cada uma (download, ambiente, variáveis, dados e testes de prontidão) até
 * "Pronta para executar", com o Executar agora. Recarregar retoma a distribuição desta versão.
 */
function Implantacao({ automacaoId, versaoId, versao, nome, r, d, etapas, ir, trocarDados }: {
  automacaoId: number; versaoId: number; versao: string; nome: string;
  r: RequisitosDaAutomacao; d: DadosDaAutomacao; etapas: Etapa[]; ir: (e: Etapa) => void;
  trocarDados: (novo: DadosDaAutomacao | undefined) => void;
}) {
  const { user } = useAuth();
  const [assinando, setAssinando] = useState<ModoDeAssinar | null>(null);
  const [criada, setCriada] = useState<string | null>(null);
  const [executando, setExecutando] = useState(false);
  const [esperando, setEsperando] = useState(false);
  const gerenciaMaquinas = podeGerenciar(user, "maquinas");
  const publicacao = useApi<PublicacaoDaAutomacao>(`/publicacao/automacoes/${automacaoId}`, { pollMs: esperando ? RELER_MS : undefined });
  const assinatura = publicacao.data?.versoes?.[String(versaoId)] ?? null;
  const assinada = assinatura?.estado === "assinada";
  const semPacote = assinatura?.estado === "nao_se_aplica";
  const podeAguardarAssinatura = Boolean(!publicacao.error && assinatura?.pode_assinar && !assinada && !semPacote);
  useEffect(() => { setEsperando(podeAguardarAssinatura); }, [podeAguardarAssinatura]);
  // A distribuição desta versão (a criada agora ou a mais nova que já existe): recarregar retoma o acompanhamento.
  const lista = useApi<DistribuicaoResumo[]>(assinada && gerenciaMaquinas && !criada ? caminhoDasDistribuicoes(versaoId) : null);
  const existente = (Array.isArray(lista.data) ? lista.data : []).find((x) => x.situacao !== "cancelada") ?? null;
  const distribuicaoId = criada ?? (existente ? String(existente.id) : null);
  const [andando, setAndando] = useState(true);
  const dist = useApi<Distribuicao>(distribuicaoId ? caminhoDaDistribuicao(distribuicaoId) : null, { pollMs: andando ? RELER_MS : undefined });
  useEffect(() => { if (dist.data) setAndando(dist.data.situacao === "em_andamento"); }, [dist.data]);
  const prontas = (dist.data?.maquinas ?? []).filter((m) => m.estado === "pronta");
  // Instalada não basta: sem os dados validados na principal, a automação ainda não executa (e o Portal recusa).
  const comDados = dadosValidados(d);
  const dados = publicacao.data;
  const assinaAqui = dados?.assinar_no_portal;
  const usaCofre = dados?.configurada && (dados.assinar_no_pc ?? dados.declaracao_valida);
  const semChave = dados?.impedimento_no_portal === "sem_configuracao" || dados?.impedimento_no_portal === "chave_indisponivel";
  const admin = user?.role === "admin";

  if (semPacote) {
    return <p className="text-base" data-testid="sem-assinatura">Esta versão roda no modo direto: não tem pacote para assinar nem vai às máquinas pelo Portal Biason.</p>;
  }
  return (
    <div className="space-y-4">
      <Revisao automacaoId={automacaoId} versaoId={versaoId} r={r} d={d} etapas={etapas} ir={ir} />
      {prontas.length > 0 && !comDados && (
        <section className="flex flex-wrap items-center gap-4 rounded-xl border border-warning/40 bg-warning/5 p-5" data-testid="esperando-os-dados">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-warning/15 text-warning"><Database className="h-6 w-6" /></span>
          <div className="min-w-0 flex-1">
            <p className="titulo-condensado text-xl">Instalada em {prontas.map((m) => m.nome).join(", ")}, mas os dados ainda não chegaram</p>
            <p className="text-sm text-muted-foreground">
              A máquina restaura e valida os dados agora, sozinha (o andamento está em Enviar e preparar nas máquinas, logo abaixo). A automação
              só executa depois disso; esta tela libera sozinha quando terminar.
            </p>
          </div>
        </section>
      )}
      {prontas.length > 0 && comDados && (
        <section className="animar-entrada flex flex-wrap items-center gap-4 rounded-xl border border-success/40 bg-success/10 p-5" data-testid="sucesso">
          <span className="flex h-12 w-12 shrink-0 items-center justify-center rounded-full bg-success/20 text-success"><CheckCircle2 className="h-7 w-7" /></span>
          <div className="min-w-0 flex-1">
            <p className="titulo-condensado text-xl">{nome} v{versao} está pronta para executar</p>
            <p className="text-sm text-muted-foreground">
              Em {prontas.map((m) => m.nome).join(", ")}.{dist.data?.situacao === "em_andamento" ? " As outras máquinas continuam preparando aqui embaixo." : ""}
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <Button onClick={() => setExecutando(true)} data-testid="executar-agora-sucesso"><Play className="h-4 w-4" /> Executar agora</Button>
            <Button variant="outline" asChild><Link href={`/automations/${automacaoId}`}>Abrir a automação</Link></Button>
            <Button variant="ghost" onClick={() => ir("env")}>Ajustar variáveis</Button>
          </div>
        </section>
      )}
      <ol className="space-y-3">
        <Etapa numero={1} titulo="Assinar" feito={assinada} testid="passo-assinar">
          {assinada ? (
            <p className="text-base text-success" data-testid="assinada">Assinada{assinatura?.assinada_em ? ` em ${formatDate(assinatura.assinada_em)}` : ""}.</p>
          ) : publicacao.error ? (
            <div className="flex flex-wrap items-center gap-3">
              <p role="alert" className="text-sm text-destructive">{publicacao.error}</p>
              <Button variant="outline" size="sm" onClick={() => void publicacao.refetch()}><RotateCw className="h-4 w-4" /> Tentar de novo</Button>
            </div>
          ) : !dados ? (
            <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status"><Spinner /> Consultando a assinatura…</p>
          ) : !dados.pode_publicar ? (
            <p className="text-sm text-muted-foreground">Peça a assinatura a alguém com permissão para publicar esta automação.</p>
          ) : !assinatura?.pode_assinar ? (
            <p className="text-sm text-muted-foreground">Esta versão está indisponível para assinatura. Confira a situação dela em Técnico › Versões.</p>
          ) : assinaAqui || usaCofre ? (
            <div className="flex flex-wrap items-center gap-3">
              <Button onClick={() => setAssinando(assinaAqui ? "portal" : "cofre")} data-testid="assinar-aqui">
                <KeyRound className="h-4 w-4" /> {assinaAqui ? `Assinar a v${versao}` : "Assinar com a Microsoft"}
              </Button>
              <span className="text-sm text-muted-foreground">Pede a senha da chave de conteúdo; vale só para esta assinatura.</span>
            </div>
          ) : admin && dados.raiz_criada && !dados.declaracao_valida ? (
            <EnviarDeclaracao codigo={dados.declaracao_codigo ?? null} onEnviada={() => void publicacao.refetch()} />
          ) : semChave && admin ? (
            <InstalarChave onInstalada={() => void publicacao.refetch()} />
          ) : (
            <div className="space-y-2">
              <p className="text-base" data-testid="sem-chave-no-portal">
                {semChave ? "Este Portal ainda não tem a chave que assina: peça a um administrador para instalá-la aqui mesmo, nesta etapa." : explicarImpedimento(dados)}
              </p>
              {dados.assinar_no_pc && (
                <Button variant="outline" onClick={() => setAssinando("pc")} data-testid="abrir-assinatura-no-pc">
                  <KeyRound className="h-4 w-4" /> Assinar neste PC
                </Button>
              )}
            </div>
          )}
        </Etapa>
        <Etapa numero={2} titulo="Enviar e preparar nas máquinas" feito={dist.data?.situacao === "concluida"} testid="passo-enviar">
          {!assinada ? (
            <p className="text-sm text-muted-foreground" data-testid="motivo-de-enviar">Fica liberado depois da assinatura.</p>
          ) : !gerenciaMaquinas ? (
            <p className="text-sm text-muted-foreground" data-testid="motivo-de-enviar">Só quem gerencia máquinas envia versões para as máquinas.</p>
          ) : distribuicaoId ? (
            <div className="space-y-3">
              <AcompanharDistribuicao automationId={String(automacaoId)} distribuicaoId={distribuicaoId} embutido />
              <DadosNaMaquina id={String(automacaoId)} d={d} trocar={trocarDados} />
            </div>
          ) : lista.loading ? (
            <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status"><Spinner /> Procurando envios desta versão…</p>
          ) : (
            <div className="space-y-2" data-testid="enviar-para-maquinas">
              <p className="text-sm text-muted-foreground">
                Cada máquina baixa e confere o pacote, prepara o ambiente, recebe as variáveis e os segredos, prepara os dados e roda os testes
                de prontidão. Tudo aparece aqui, máquina por máquina.
              </p>
              <DistribuirVersao automationId={String(automacaoId)} versaoId={String(versaoId)} embutido onCriada={setCriada} />
            </div>
          )}
        </Etapa>
        <Etapa numero={3} titulo="Pronta para executar" feito={prontas.length > 0 && comDados} testid="passo-pronta">
          {prontas.length > 0 && !comDados ? (
            <p className="text-sm text-muted-foreground" data-testid="falta-os-dados">
              Instalada em {prontas.map((m) => m.nome).join(", ")}; falta preparar os dados. Executar fica liberado quando eles chegarem à máquina.
            </p>
          ) : prontas.length > 0 ? (
            <div className="flex flex-wrap items-center gap-3" data-testid="pronta">
              <p className="text-base text-success">
                Pronta em {prontas.map((m) => m.nome).join(", ")}.{dist.data?.situacao === "em_andamento" ? " As outras máquinas continuam preparando." : ""}
              </p>
              <Button onClick={() => setExecutando(true)} data-testid="executar-agora">Executar agora</Button>
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">Aparece aqui quando uma máquina passar nos testes de prontidão.</p>
          )}
        </Etapa>
      </ol>
      {assinando && (
        <AssinarVersao versaoId={versaoId} versao={versao} aberto noPortal={assinando === "portal"} noPc={assinando === "pc"}
          onFechar={() => { setAssinando(null); void publicacao.refetch(); }} />
      )}
      {executando && <ExecutarAutomacao id={String(automacaoId)} nome={nome} aberto fechar={() => setExecutando(false)} />}
    </div>
  );
}

function Etapa({ numero, titulo, feito, testid, children }: { numero: number; titulo: string; feito: boolean; testid: string; children: ReactNode }) {
  return (
    <li className="flex gap-3 rounded-lg border border-border p-4" data-testid={testid} data-feito={feito ? "sim" : "nao"}>
      <span className={cn("tabular flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-sm font-semibold",
        feito ? "bg-success/15 text-success" : "bg-primary text-primary-foreground")}>
        {feito ? <Check className="h-4 w-4" /> : numero}
      </span>
      <div className="min-w-0 flex-1 space-y-2">
        <p className="text-base font-semibold text-titulo">{titulo}</p>
        {children}
      </div>
    </li>
  );
}
