"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Lock, RotateCw } from "lucide-react";

import { DescartarRascunho, PublicarRascunho } from "@/components/publicar/acao-do-rascunho";
import { EnvioDoPacote } from "@/components/publicar/envio-do-pacote";
import { OrigemGithub, type InicialDoGithub } from "@/components/publicar/origem-github";
import { OrigemPasta } from "@/components/publicar/origem-pasta";
import { ConfigurarEImplantar, type Etapa } from "@/components/publicar/configurar-e-implantar";
import { PASSOS_DA_PASTA, PASSOS_DEPOIS, PASSOS_DO_GITHUB, Passos, passoDoRascunho } from "@/components/publicar/passos";
import { RelatorioDoRascunho } from "@/components/publicar/relatorio-do-rascunho";
import { TextoParaAIa } from "@/components/publicar/texto-para-a-ia";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { LoadingState } from "@/components/shared/loading-state";
import { PageTitle } from "@/components/shared/page-title";
import { SectionCard } from "@/components/shared/section-card";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { Tabs } from "@/components/ui/tabs";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { podeGerenciar } from "@/lib/permissions";
import { promptDeCorrecao } from "@/lib/prompt-de-correcao";
import {
  ESPERANDO_ENVIO,
  nomeDoRascunho,
  prepararDoGithub,
  type PedidoDoGithub,
  type Rascunho,
  type ResultadoDaPublicacao,
} from "@/lib/publicar";
import { rascunhoDePublicacaoMeta } from "@/lib/status";
import { cn, formatDateTime } from "@/lib/utils";
import type { Automation } from "@/types/automation";
import type { AutomationSource } from "@/types/automation-import";

/*
 * Publicar automação. GitHub (10/12/2026): um assistente — Conexão → Repositório → Ramo → Automações → Conferência →
 * Publicar. Um repositório pode ter várias automações (cada pasta com um automation.yaml): as escolhidas viram um
 * lote de rascunhos do mesmo commit, com uma troca no alto e o relatório de cada uma embaixo. Pasta local (Fase 2,
 * 09/12/2026): Origem → Relatório → Envio → Publicar. Os rascunhos ficam no endereço (``?rascunho=<atual>&lote=<ids>``):
 * recarregou, a tela abre os mesmos. Vindo da aba Técnico (``?automacao=``), já sugere a origem dela; ``?origem=pasta``
 * abre na Pasta.
 * 12/12/2026: publicada a versão, o assistente segue na mesma tela (ENV e segredos, Dados, Revisão, Publicação e
 * implantação; ``ConfigurarEImplantar``). O endereço passa a ``?automacao=<id>&publicada=<versão>&etapa=<passo>``:
 * recarregar ou voltar abre o mesmo passo, com o que já foi configurado (fica no Portal).
 */

type Aba = "github" | "pasta";
const ABAS = [
  { value: "github", label: "GitHub" },
  { value: "pasta", label: "Pasta deste PC" },
];
const ABERTOS = new Set(["aguardando_envio", "enviando", "pronto", "com_pendencias"]);
/** Dentro do passo Repositório, onde o assistente do GitHub está. */
const SUBPASSOS_DO_GITHUB = ["Conexão", "Projeto", "Ramo", "Automações"];

/** Os ids do lote no endereço, com o atual dentro e sem repetir. */
function idsDoLote(atual: string, lote: string | null): string[] {
  const ids = (lote ?? "").split(",").map((id) => id.trim()).filter(Boolean);
  if (!ids.includes(atual)) ids.unshift(atual);
  return [...new Set(ids)];
}

/** O que identifica o endereço: o rascunho atual e o lote (``doEndereco`` guarda o último que a própria tela pôs). */
function chaveDoEndereco(atual: string, lote: string | null): string {
  return `${atual}|${lote ?? ""}`;
}

export function PublicarAutomacao() {
  const { token, user } = useAuth();
  const router = useRouter();
  const pathname = usePathname() ?? "/automations/publicar";
  const params = useSearchParams();
  const idNoEndereco = params.get("rascunho");
  const loteNoEndereco = params.get("lote");
  const automacaoId = params.get("automacao");
  const publicadaNoEndereco = params.get("publicada");
  const etapaNoEndereco = params.get("etapa") as Etapa | null;
  const deOrigem = params.get("de") === "pasta" ? "pasta" : "github";
  const [etapa, setEtapa] = useState<Etapa | null>(null);
  const alvoApi = useApi<Automation>(automacaoId ? `/automations/${automacaoId}` : null);
  const origens = useApi<AutomationSource[]>(automacaoId ? `/automations/${automacaoId}/sources` : null);
  const [aba, setAba] = useState<Aba>(params.get("origem") === "pasta" ? "pasta" : "github");
  const [passoDoAssistente, setPassoDoAssistente] = useState(0);
  const [lote, setLote] = useState<Rascunho[]>([]);
  const [atualId, setAtualId] = useState<string | null>(null);
  const [publicados, setPublicados] = useState<Record<string, ResultadoDaPublicacao>>({});
  const [falhas, setFalhas] = useState<string[]>([]);
  const [abrindo, setAbrindo] = useState(false);
  const [erroAoAbrir, setErroAoAbrir] = useState<string | null>(null);
  const [locais, setLocais] = useState<Map<string, File> | null>(null);
  const [preparandoDeNovo, setPreparandoDeNovo] = useState(false);
  const [erroDePreparar, setErroDePreparar] = useState<string | null>(null);
  const rascunho = lote.find((r) => r.id === atualId) ?? null;

  function endereco(atual: string | null, ids: string[]): string {
    const partes: string[] = [];
    if (automacaoId) partes.push(`automacao=${encodeURIComponent(automacaoId)}`);
    if (atual) partes.push(`rascunho=${encodeURIComponent(atual)}`);
    if (atual && ids.length > 1) partes.push(`lote=${ids.map(encodeURIComponent).join(",")}`);
    return partes.length ? `${pathname}?${partes.join("&")}` : pathname;
  }

  // Os rascunhos do endereço (a página recarregou ou o link foi aberto de novo). ``doEndereco`` guarda o endereço que a
  // própria tela pôs: o ``router.replace`` chega depois do estado novo, e sem ele a tela reabriria os rascunhos antigos.
  const doEndereco = useRef<string | null>(null);
  useEffect(() => {
    if (!token || !idNoEndereco) return;
    const chave = chaveDoEndereco(idNoEndereco, loteNoEndereco);
    if (chave === doEndereco.current) return;
    doEndereco.current = chave;
    const ids = idsDoLote(idNoEndereco, loteNoEndereco);
    let vivo = true;
    let terminou = false;
    setAbrindo(true);
    setErroAoAbrir(null);
    Promise.allSettled(ids.map((id) => apiRequest<Rascunho>(`/publicacao/rascunhos/${encodeURIComponent(id)}`, { token })))
      .then((lidos) => {
        if (!vivo) return;
        const doAtual = lidos[ids.indexOf(idNoEndereco)];
        if (doAtual.status === "rejected") {
          setErroAoAbrir(doAtual.reason instanceof Error ? doAtual.reason.message : "Não deu para abrir o rascunho.");
          return;
        }
        // Um rascunho do lote que não abre mais (vencido, apagado) sai da troca; os outros continuam.
        setLote(lidos.flatMap((l) => (l.status === "fulfilled" ? [l.value] : [])));
        setAtualId(idNoEndereco);
        setPublicados({});
        setFalhas([]);
        setLocais(null);
      })
      .finally(() => {
        terminou = true;
        if (vivo) setAbrindo(false);
      });
    return () => {
      vivo = false;
      if (terminou) return;
      // Interrompido antes de abrir (token renovado, efeito repetido em desenvolvimento): a próxima vez abre de novo.
      if (doEndereco.current === chave) doEndereco.current = null;
      setAbrindo(false);
    };
  }, [token, idNoEndereco, loteNoEndereco]);

  // A automação de onde a pessoa veio publica do GitHub: começa por lá; senão, pela pasta.
  useEffect(() => {
    if (origens.data) setAba(origens.data.some((o) => o.type === "github") ? "github" : origens.data.length ? "pasta" : "github");
  }, [origens.data]);

  /** Põe no endereço o rascunho atual e o lote, avisando o efeito de cima que foi a própria tela. */
  function irPara(atual: string | null, ids: string[]) {
    doEndereco.current = atual ? chaveDoEndereco(atual, ids.length > 1 ? ids.join(",") : null) : null;
    router.replace(endereco(atual, ids), { scroll: false });
  }

  function abrirLote(rascunhos: Rascunho[], falhasDoLote: string[] = [], arquivos?: Map<string, File>) {
    if (rascunhos.length === 0) return;
    setLote(rascunhos);
    setAtualId(rascunhos[0].id);
    setPublicados({});
    setFalhas(falhasDoLote);
    setLocais(arquivos ?? null);
    setErroDePreparar(null);
    setErroAoAbrir(null);
    irPara(rascunhos[0].id, rascunhos.map((r) => r.id));
  }

  function trocarPara(id: string) {
    setAtualId(id);
    setErroDePreparar(null);
    irPara(id, lote.map((r) => r.id));
  }

  /** O rascunho mudou no Portal (o envio terminou): a mesma posição do lote. */
  function atualizar(r: Rascunho) {
    setLote((atuais) => atuais.map((x) => (x.id === r.id ? r : x)));
  }

  function voltarAOrigem(nova?: Aba) {
    setLote([]);
    setAtualId(null);
    setPublicados({});
    setFalhas([]);
    setLocais(null);
    setErroAoAbrir(null);
    setErroDePreparar(null);
    if (nova) setAba(nova);
    irPara(null, []);
  }

  /** Um rascunho saiu (descartado): o lote continua com os outros; sem nenhum, volta à origem. */
  function semEste(r: Rascunho) {
    const resto = lote.filter((x) => x.id !== r.id);
    if (resto.length === 0) {
      voltarAOrigem(r.origem === "pasta" ? "pasta" : "github");
      return;
    }
    setLote(resto);
    setAtualId(resto[0].id);
    setErroDePreparar(null);
    irPara(resto[0].id, resto.map((x) => x.id));
  }

  function descartarSemPerguntar(r: Rascunho) {
    if (token) void apiRequest(`/publicacao/rascunhos/${r.id}`, { method: "DELETE", token }).catch(() => undefined);
  }

  /** De novo, com a mesma referência e a mesma pasta, sem fixar o commit: o Portal lê o commit mais novo (o do push). */
  async function prepararDeNovo() {
    if (!rascunho || !token) return;
    const antigo = rascunho;
    if (antigo.origem === "pasta" || !antigo.conexao || !antigo.repositorio) {
      descartarSemPerguntar(antigo);
      semEste(antigo);
      return;
    }
    const [dono, repositorio] = antigo.repositorio.split("/");
    const pedido: PedidoDoGithub = { conexao_id: antigo.conexao.id, dono, repositorio, referencia: antigo.referencia ?? "",
      tipo: antigo.tipo_de_referencia ?? "ramo" };
    if (antigo.caminho != null) pedido.caminho = antigo.caminho;
    setPreparandoDeNovo(true);
    setErroDePreparar(null);
    try {
      const novo = await prepararDoGithub(pedido, token);
      descartarSemPerguntar(antigo);
      const ids = lote.map((x) => (x.id === antigo.id ? novo.id : x.id));
      setLote((atuais) => atuais.map((x) => (x.id === antigo.id ? novo : x)));
      setAtualId(novo.id);
      irPara(novo.id, ids);
    } catch (err) {
      setErroDePreparar(err instanceof Error ? err.message : "Não deu para preparar de novo.");
    } finally {
      setPreparandoDeNovo(false);
    }
  }

  function publicou(resultado: ResultadoDaPublicacao) {
    if (!rascunho) return;
    setPublicados((atuais) => ({ ...atuais, [rascunho.id]: resultado }));
    atualizar({ ...rascunho, situacao: "publicado", automation_version_id: resultado.automation_version_id });
    setLocais(null);
    setEtapa(null);
    // Sozinho, o assistente segue pelo endereço da versão publicada (recarregar abre o mesmo passo); no lote, os outros
    // rascunhos continuam lá e a configuração aparece no lugar do relatório deste.
    const idDaAutomacao = resultado.automation_id ?? rascunho.relatorio?.automacao_existente?.id;
    if (lote.length <= 1 && idDaAutomacao != null) {
      setLote([]);
      setAtualId(null);
      irParaEtapa(idDaAutomacao, resultado.automation_version_id, null, rascunho.origem === "pasta" ? "pasta" : "github");
    }
  }

  function irParaEtapa(idDaAutomacao: number, versao: number, nova: Etapa | null, de: "pasta" | "github" = deOrigem) {
    doEndereco.current = null;
    const partes = [`automacao=${idDaAutomacao}`, `publicada=${versao}`, ...(de === "pasta" ? ["de=pasta"] : []), ...(nova ? [`etapa=${nova}`] : [])];
    router.replace(`${pathname}?${partes.join("&")}`, { scroll: false });
  }

  const alvo = alvoApi.data ? { id: alvoApi.data.id, name: alvoApi.data.name } : null;
  const github = (origens.data ?? []).find((o) => o.type === "github");
  const inicial: InicialDoGithub | undefined = github
    ? { conexao: github.integration_id ?? null, automacaoId: automacaoId ? Number(automacaoId) : null,
        repositorio: github.owner && github.repository ? `${github.owner}/${github.repository}` : null, referencia: github.branch ?? null }
    : automacaoId ? { automacaoId: Number(automacaoId) } : undefined;

  let conteudo: React.ReactNode;
  if (podeGerenciar(user, "automacoes") && publicadaNoEndereco && automacaoId && !rascunho) {
    // Depois de publicar (ou recarregado nesse ponto): os passos que a versão pede, com o que já está no Portal.
    conteudo = (
      <ConfigurarEImplantar automacaoId={Number(automacaoId)} versaoId={Number(publicadaNoEndereco)}
        antes={deOrigem === "pasta" ? PASSOS_DA_PASTA : PASSOS_DO_GITHUB} etapa={etapaNoEndereco}
        onEtapa={(nova) => irParaEtapa(Number(automacaoId), Number(publicadaNoEndereco), nova)}
        onVersao={(outra) => irParaEtapa(Number(automacaoId), outra, etapaNoEndereco)}
        onOutra={() => router.replace(pathname, { scroll: false })} />
    );
  } else if (!podeGerenciar(user, "automacoes")) {
    conteudo = <EmptyState icon={Lock} title="Só quem gerencia automações publica" description="Peça acesso a quem administra o Portal, em Papéis." />;
  } else if (abrindo || (automacaoId && origens.loading)) {
    conteudo = <LoadingState label="Abrindo…" />;
  } else if (erroAoAbrir) {
    conteudo = (
      <div className="space-y-3">
        <ErrorState message={erroAoAbrir} />
        <Button variant="outline" onClick={() => voltarAOrigem()}>Começar de novo</Button>
      </div>
    );
  } else if (!rascunho) {
    conteudo = (
      <>
        <Passos atual={0} nomes={[...(aba === "pasta" ? PASSOS_DA_PASTA
          : [`${PASSOS_DO_GITHUB[0]} · ${SUBPASSOS_DO_GITHUB[passoDoAssistente] ?? ""}`, ...PASSOS_DO_GITHUB.slice(1)]), ...PASSOS_DEPOIS]} />
        <SectionCard title="De onde vem a automação"
          description={aba === "pasta" ? "A pasta da automação, com o automation.yaml na raiz." : "Escolha a conexão, o repositório e o ramo: o Portal acha cada automation.yaml."}
          actions={<Tabs items={ABAS} value={aba} onValueChange={(v) => setAba(v as Aba)} />} data-testid="origem">
          {aba === "github"
            ? <OrigemGithub inicial={inicial} onPasso={setPassoDoAssistente} onPreparados={(rascunhos, f) => abrirLote(rascunhos, f)} />
            : <OrigemPasta onPreparado={(r, arquivos) => abrirLote([r], [], arquivos)} />}
        </SectionCard>
      </>
    );
  } else {
    const resultado = publicados[rascunho.id];
    const antes = rascunho.origem === "pasta" ? PASSOS_DA_PASTA : PASSOS_DO_GITHUB;
    const nomes = [...antes, ...PASSOS_DEPOIS];
    const idDaAutomacao = resultado ? (resultado.automation_id ?? rascunho.relatorio?.automacao_existente?.id ?? null) : null;
    const aberto = ABERTOS.has(rascunho.situacao);
    const prompt = aberto ? promptDeCorrecao(rascunho) : null;
    conteudo = (
      <>
        {!resultado && <Passos nomes={nomes} atual={passoDoRascunho(rascunho)} />}
        {falhas.length > 0 && (
          <div role="alert" className="flex gap-2 rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm" data-testid="falhas-do-lote">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
            <div>
              <p className="font-medium">Não deu para conferir {falhas.length === 1 ? "uma automação" : `${falhas.length} automações`}:</p>
              <ul className="mt-1 space-y-0.5">{falhas.map((f) => <li key={f}>{f}</li>)}</ul>
            </div>
          </div>
        )}
        {lote.length > 1 && <TrocaDeRascunho lote={lote} atual={rascunho.id} onTrocar={trocarPara} />}
        {resultado && idDaAutomacao != null ? (
          <ConfigurarEImplantar key={rascunho.id} automacaoId={idDaAutomacao} versaoId={resultado.automation_version_id}
            antes={antes} etapa={etapa} onEtapa={setEtapa} onOutra={() => voltarAOrigem()}
            onVersao={(outra) => irParaEtapa(idDaAutomacao, outra, etapa, rascunho.origem === "pasta" ? "pasta" : "github")} />
        ) : resultado ? (
          <p className="text-base" data-testid="publicado">
            Versão publicada no catálogo. Abra a automação para configurar as variáveis, os dados e enviar às máquinas.
          </p>
        ) : (
          <div className="grid gap-6 xl:grid-cols-[minmax(0,1.7fr)_minmax(20rem,1fr)]">
            <div className="min-w-0 space-y-6">
              <RelatorioDoRascunho rascunho={rascunho} />
              {prompt && (
                <TextoParaAIa titulo="Texto para corrigir com a IA" texto={prompt}
                  descricao="Copie e cole na IA que edita o código: o texto já leva o contexto e cada pendência, os erros primeiro."
                  rodape={(
                    <div className="flex flex-wrap items-center gap-3 border-t border-border pt-4">
                      <p className="text-sm">
                        {rascunho.origem === "github" ? "Depois do push, clique em Preparar de novo." : "Depois de corrigir, clique em Preparar de novo e escolha a pasta outra vez."}
                      </p>
                      <Button variant="outline" size="sm" onClick={() => void prepararDeNovo()} disabled={preparandoDeNovo} data-testid="preparar-de-novo-da-ia">
                        {preparandoDeNovo ? <Spinner className="h-4 w-4" /> : <RotateCw className="h-4 w-4" />} Preparar de novo
                      </Button>
                    </div>
                  )} />
              )}
            </div>
            <aside className="space-y-3 xl:sticky xl:top-20 xl:self-start">
              <section className="space-y-4 rounded-xl border border-border bg-card p-5 shadow-sm" data-testid="acao-do-rascunho">
                {rascunho.origem === "pasta" && ESPERANDO_ENVIO.has(rascunho.situacao) ? (
                  <EnvioDoPacote rascunho={rascunho} locais={locais} onLocais={setLocais} onConcluido={atualizar} />
                ) : rascunho.situacao === "pronto" || rascunho.situacao === "com_pendencias" ? (
                  <PublicarRascunho rascunho={rascunho} alvo={alvo} onPublicado={publicou} onPrepararDeNovo={() => void prepararDeNovo()}
                    preparandoDeNovo={preparandoDeNovo} comTextoParaIa={Boolean(prompt)} />
                ) : (
                  <div className="space-y-3">
                    <p className="text-base">
                      {rascunho.situacao === "publicado" ? "Este rascunho já foi publicado." : "Este rascunho foi descartado ou venceu (24 h sem publicar)."}
                    </p>
                    <Button variant="outline" onClick={() => voltarAOrigem()}>Começar de novo</Button>
                  </div>
                )}
                {erroDePreparar && <p role="alert" className="text-sm text-destructive">{erroDePreparar}</p>}
                {aberto && (
                  <div className="border-t border-border pt-3">
                    <DescartarRascunho rascunho={rascunho} onDescartado={() => semEste(rascunho)} />
                  </div>
                )}
              </section>
              {aberto && (
                <p className="px-1 text-sm text-muted-foreground">O rascunho vale até <span className="tabular">{formatDateTime(rascunho.expira_em)}</span>.</p>
              )}
            </aside>
          </div>
        )}
      </>
    );
  }

  return (
    <div className="space-y-6">
      <PageTitle
        eyebrow="Catálogo"
        title="Publicar automação"
        description={publicadaNoEndereco
          ? "A versão já está no catálogo. Configure o que ela precisa para rodar e envie às máquinas; o que você configura fica salvo."
          : alvo
          ? `Nova versão de ${alvo.name}. Antes de publicar, o Portal mostra o que entra no pacote, o que fica fora e as pendências.`
          : "Do GitHub ou de uma pasta deste PC. Antes de publicar, o Portal mostra o que entra no pacote, o que fica fora e as pendências."}
      />
      {conteudo}
    </div>
  );
}

/** A troca entre os rascunhos do lote (várias automações do mesmo repositório), com a situação de cada um. */
function TrocaDeRascunho({ lote, atual, onTrocar }: { lote: Rascunho[]; atual: string; onTrocar: (id: string) => void }) {
  return (
    <nav aria-label="Automações conferidas" className="flex flex-wrap items-center gap-2" data-testid="lote">
      {lote.map((r) => {
        const meta = rascunhoDePublicacaoMeta(r.situacao);
        const ativo = r.id === atual;
        return (
          <button key={r.id} type="button" onClick={() => onTrocar(r.id)} aria-current={ativo ? "true" : undefined} data-testid="lote-item"
            className={cn("flex max-w-full items-center gap-2 rounded-full border px-4 py-2 text-sm transition-colors",
              ativo ? "border-primary bg-primary/5 font-medium text-foreground" : "border-border text-muted-foreground hover:border-primary/50 hover:text-foreground")}>
            <span className="max-w-[18rem] truncate">{nomeDoRascunho(r)}</span>
            <Badge tone={meta.tone}>{meta.label}</Badge>
          </button>
        );
      })}
    </nav>
  );
}
