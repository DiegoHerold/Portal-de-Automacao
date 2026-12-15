"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, ArrowLeft, ArrowRight, Check, CheckCircle2, KeyRound, RotateCw } from "lucide-react";

import { ExecutarAutomacao } from "@/components/automacao/executar-automacao";
import { AssinarVersao } from "@/components/automations/assinar-versao";
import { PreparacaoDosDados } from "@/components/dados/preparacao-dos-dados";
import { AcompanharDistribuicao } from "@/components/distribuicao/acompanhar-distribuicao";
import { DistribuirVersao } from "@/components/distribuicao/distribuir-versao";
import { Passos } from "@/components/publicar/passos";
import { RequisitosDaAutomacaoView } from "@/components/requisitos/requisitos-da-automacao";
import { Button } from "@/components/ui/button";
import { Field, Input, Label } from "@/components/ui/input";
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
import { cn, formatDate } from "@/lib/utils";

/*
 * Depois de a versão entrar no catálogo (12/12/2026; refeito em 15/12/2026): o resto do assistente de Publicar automação,
 * um passo de cada vez — ENV e segredos, Dados (só com persistência) e Assinar e instalar —, com Anterior/Continuar no
 * alto e no pé. Assinar e instalar junta o que falta, a assinatura, o envio e o acompanhamento até "Pronta para
 * executar". Cada passo usa o
 * mecanismo de sempre (Requisitos e cofre, preparação dos dados, assinatura, distribuição e testes de prontidão), e o
 * que se configura fica no Portal: voltar a um passo, recarregar ou abrir depois pela automação mostra o mesmo. A
 * versão no catálogo ainda não vai às máquinas: só depois de assinada e distribuída.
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
  const req = useApi<RequisitosDaAutomacao>(caminhoDosRequisitos(id));
  const dados = useApi<DadosDaAutomacao>(caminhoDosDados(id));
  const r = req.data;
  const d = dados.data;
  if (!r || !d) {
    return (req.error || dados.error)
      ? <p role="alert" className="text-sm text-destructive">{req.error ?? dados.error}</p>
      : <Skeleton className="h-96 rounded-xl" />;
  }
  // ENV e segredos sempre (o .env e as variáveis acrescentadas valem para qualquer automação); Dados só com persistência.
  const etapas: Etapa[] = ["env", ...(d.declaracao ? ["dados" as const] : []), "implantacao"];
  // O endereço antigo da Revisão (que saiu em 15/12/2026) cai em Assinar e instalar, onde está o resumo do que falta.
  const pedida = etapa === "revisao" ? "implantacao" : etapa;
  const atual: Etapa = pedida && etapas.includes(pedida) ? pedida : etapas[0];
  const indice = etapas.indexOf(atual);
  const ir = (nova: Etapa) => {
    void req.refetch();
    void dados.refetch();
    onEtapa(nova);
  };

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
          <Button variant="ghost" asChild><Link href={`/automations/${automacaoId}#tecnico`} data-testid="abrir-automacao">Abrir a automação</Link></Button>
          <Button variant="ghost" onClick={onOutra} data-testid="publicar-outra">Publicar outra</Button>
        </>
      )}
      {proxima && (
        <Button onClick={() => ir(proxima)} data-testid={onde === "pe" ? "proxima-etapa" : "proxima-etapa-topo"}>
          {NOMES[proxima]} <ArrowRight className="h-4 w-4" />
        </Button>
      )}
    </div>
  );
  return (
    <div className="space-y-6" data-testid="configurar" data-etapa={atual}>
      <Passos nomes={[...antes, ...etapas.map((e) => NOMES[e])]} atual={antes.length + indice}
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
        nome={r.automacao.nome} r={r} d={d} etapas={etapas} ir={ir} />}

      {navegacao("pe")}
    </div>
  );
}

function PassoDosDados({ id, d, trocar, recarregar }: {
  id: string; d: DadosDaAutomacao; trocar: (novo: DadosDaAutomacao | undefined) => void; recarregar: () => void;
}) {
  const esperando = Boolean(d.preparacao && !d.preparacao.erro) || d.operacoes.some((o) => o.estado === "em_andamento");
  useEffect(() => {
    if (!esperando) return;
    const t = window.setInterval(recarregar, 4000);
    return () => window.clearInterval(t);
  }, [esperando, recarregar]);
  return (
    <div className="space-y-4">
      <p className="text-base text-muted-foreground">
        A automação guarda dados entre execuções. Escolha a máquina que fica com eles e como prepará-los: quando a versão estiver
        instalada lá, o Portal Biason dessa máquina prepara (o dump escolhido aqui sobe cifrado e é apagado depois de restaurado).
      </p>
      <PreparacaoDosDados id={id} d={d} podeMudar={Boolean(d.pode_mudar)} trocar={trocar} />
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
  const principal = d.maquinas.find((m) => m.papel === "principal");
  const prontos = Boolean(principal && (principal.validacao === "ok" || principal.dados_presentes));
  const operacao = d.operacoes.find((o) => ["inicializar", "importar", "restaurar"].includes(o.tipo));
  const nomeDa = (tipo: string) => NOMES_DAS_OPERACOES[tipo] ?? tipo;
  const externo = d.declaracao?.tipo === "banco_externo";
  const andando = operacao?.estado === "em_andamento";
  const escolhida = d.preparacao && !d.preparacao.erro;
  const dadosOk = externo || prontos || andando || Boolean(escolhida);
  const textoDosDados = externo ? "Dados no banco externo: as máquinas usam a conexão do ENV."
    : prontos ? `Dados prontos em ${principal?.nome}.`
    : andando && operacao ? `${nomeDa(operacao.tipo)} em ${principal?.nome ?? "a principal"}: em andamento.`
    : escolhida && d.preparacao ? `${nomeDa(d.preparacao.tipo)} em ${d.preparacao.maquina_nome}: começa quando a versão chegar lá.`
    : d.preparacao?.erro ? `A preparação dos dados não começou: ${d.preparacao.erro}`
    : operacao?.erro ? `A preparação dos dados falhou: ${operacao.erro}`
    : "Dados sem preparação: escolha a máquina e como preparar.";
  const linhas: { ok: boolean; texto: string; etapa: Etapa; testid: string }[] = [
    { ok: r.pronto, etapa: "env", testid: "antes-env",
      texto: r.pronto ? "Variáveis e segredos preenchidos."
        : `Falta preencher: ${[frasesDoQueFalta(r.faltando), ...faltaNasMaquinas.map((m) => `em ${m.nome}, ${frasesDoQueFalta(m.faltando)}`)].filter(Boolean).join("; ")}.` },
    ...(etapas.includes("dados") ? [{ ok: dadosOk, etapa: "dados" as const, testid: "antes-dados", texto: textoDosDados }] : []),
  ];
  return (
    <ul className="grid gap-2 sm:grid-cols-2" data-testid="antes-de-instalar">
      {linhas.map((l) => (
        <li key={l.testid} className="flex items-start gap-2 rounded-lg border border-border p-3 text-sm" data-testid={l.testid} data-ok={l.ok ? "sim" : "nao"}>
          {l.ok ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden />
            : <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />}
          <span className="min-w-0 flex-1">{l.texto}</span>
          {!l.ok && <Button size="sm" variant="ghost" onClick={() => ir(l.etapa)} data-testid={`resolver-${l.etapa}`}>Resolver</Button>}
        </li>
      ))}
    </ul>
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
function Implantacao({ automacaoId, versaoId, versao, nome, r, d, etapas, ir }: {
  automacaoId: number; versaoId: number; versao: string; nome: string;
  r: RequisitosDaAutomacao; d: DadosDaAutomacao; etapas: Etapa[]; ir: (e: Etapa) => void;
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
      <AntesDeInstalar r={r} d={d} etapas={etapas} ir={ir} />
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
            <AcompanharDistribuicao automationId={String(automacaoId)} distribuicaoId={distribuicaoId} embutido />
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
        <Etapa numero={3} titulo="Pronta para executar" feito={prontas.length > 0} testid="passo-pronta">
          {prontas.length > 0 ? (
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
