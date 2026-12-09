"use client";

import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { Check, CheckCircle2, Lock } from "lucide-react";

import { DescartarRascunho, PublicarRascunho } from "@/components/publicar/acao-do-rascunho";
import { EnvioDoPacote } from "@/components/publicar/envio-do-pacote";
import { OrigemGithub, prepararDoGithub, type InicialDoGithub } from "@/components/publicar/origem-github";
import { OrigemPasta } from "@/components/publicar/origem-pasta";
import { RelatorioDoRascunho } from "@/components/publicar/relatorio-do-rascunho";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { LoadingState } from "@/components/shared/loading-state";
import { PageTitle } from "@/components/shared/page-title";
import { SectionCard } from "@/components/shared/section-card";
import { Button } from "@/components/ui/button";
import { Tabs } from "@/components/ui/tabs";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { podeGerenciar } from "@/lib/permissions";
import { ESPERANDO_ENVIO, type Rascunho, type ResultadoDaPublicacao } from "@/lib/publicar";
import { cn, formatDateTime } from "@/lib/utils";
import type { Automation } from "@/types/automation";
import type { AutomationSource } from "@/types/automation-import";

/*
 * Publicar automação (Fase 2, 09/12/2026): 1. Origem (GitHub ou pasta local) → 2. Relatório → 3. Envio (só pasta)
 * → 4. Publicar. O rascunho fica no endereço (``?rascunho=``): recarregou, a tela abre o mesmo rascunho e, na pasta,
 * pede a mesma pasta para continuar o envio. Vindo da aba Técnico (``?automacao=``), já sugere o repositório dela.
 */

type Aba = "github" | "pasta";
const ABAS = [
  { value: "github", label: "GitHub" },
  { value: "pasta", label: "Pasta local" },
];
const ABERTOS = new Set(["aguardando_envio", "enviando", "pronto", "com_pendencias"]);

export function PublicarAutomacao() {
  const { token, user } = useAuth();
  const router = useRouter();
  const pathname = usePathname() ?? "/automations/publicar";
  const params = useSearchParams();
  const idNoEndereco = params.get("rascunho");
  const automacaoId = params.get("automacao");
  const alvoApi = useApi<Automation>(automacaoId ? `/automations/${automacaoId}` : null);
  const origens = useApi<AutomationSource[]>(automacaoId ? `/automations/${automacaoId}/sources` : null);
  const [aba, setAba] = useState<Aba>("github");
  const [rascunho, setRascunho] = useState<Rascunho | null>(null);
  const [abrindo, setAbrindo] = useState(false);
  const [erroAoAbrir, setErroAoAbrir] = useState<string | null>(null);
  const [locais, setLocais] = useState<Map<string, File> | null>(null);
  const [publicado, setPublicado] = useState<{ resultado: ResultadoDaPublicacao; rascunho: Rascunho } | null>(null);
  const [preparandoDeNovo, setPreparandoDeNovo] = useState(false);
  const [erroDePreparar, setErroDePreparar] = useState<string | null>(null);

  function endereco(rascunhoId: string | null): string {
    const busca = new URLSearchParams();
    if (automacaoId) busca.set("automacao", automacaoId);
    if (rascunhoId) busca.set("rascunho", rascunhoId);
    const texto = busca.toString();
    return texto ? `${pathname}?${texto}` : pathname;
  }

  // O rascunho do endereço (a página recarregou ou o link foi aberto de novo). ``doEndereco`` guarda o id que a própria
  // tela pôs no endereço: o ``router.replace`` chega depois do estado novo, e sem ele a tela reabriria o rascunho antigo.
  const doEndereco = useRef<string | null>(null);
  useEffect(() => {
    if (!token || !idNoEndereco || idNoEndereco === doEndereco.current) return;
    doEndereco.current = idNoEndereco;
    let vivo = true;
    let terminou = false;
    setAbrindo(true);
    setErroAoAbrir(null);
    apiRequest<Rascunho>(`/publicacao/rascunhos/${encodeURIComponent(idNoEndereco)}`, { token })
      .then((r) => vivo && setRascunho(r))
      .catch((err) => vivo && setErroAoAbrir(err instanceof Error ? err.message : "Não deu para abrir o rascunho."))
      .finally(() => {
        terminou = true;
        if (vivo) setAbrindo(false);
      });
    return () => {
      vivo = false;
      if (terminou) return;
      // Interrompido antes de abrir (token renovado, efeito repetido em desenvolvimento): a próxima vez abre de novo.
      if (doEndereco.current === idNoEndereco) doEndereco.current = null;
      setAbrindo(false);
    };
  }, [token, idNoEndereco]);

  // A automação de onde a pessoa veio publica do GitHub: começa por lá; senão, pela pasta.
  useEffect(() => {
    if (origens.data) setAba(origens.data.some((o) => o.type === "github") ? "github" : origens.data.length ? "pasta" : "github");
  }, [origens.data]);

  function abrir(r: Rascunho, arquivos?: Map<string, File>) {
    setRascunho(r);
    setLocais(arquivos ?? null);
    setPublicado(null);
    setErroDePreparar(null);
    setErroAoAbrir(null);
    doEndereco.current = r.id;
    router.replace(endereco(r.id), { scroll: false });
  }

  function voltarAOrigem(nova?: Aba) {
    setRascunho(null);
    setLocais(null);
    setErroAoAbrir(null);
    setErroDePreparar(null);
    if (nova) setAba(nova);
    doEndereco.current = null;
    router.replace(endereco(null), { scroll: false });
  }

  function descartarSemPerguntar(r: Rascunho) {
    if (token) void apiRequest(`/publicacao/rascunhos/${r.id}`, { method: "DELETE", token }).catch(() => undefined);
  }

  async function prepararDeNovo() {
    if (!rascunho || !token) return;
    const antigo = rascunho;
    if (antigo.origem === "pasta" || !antigo.conexao || !antigo.repositorio) {
      descartarSemPerguntar(antigo);
      voltarAOrigem(antigo.origem === "pasta" ? "pasta" : "github");
      return;
    }
    const [dono, repositorio] = antigo.repositorio.split("/");
    setPreparandoDeNovo(true);
    setErroDePreparar(null);
    try {
      const novo = await prepararDoGithub({ conexao_id: antigo.conexao.id, dono, repositorio, referencia: antigo.referencia ?? "",
        tipo: antigo.tipo_de_referencia ?? "ramo" }, token);
      descartarSemPerguntar(antigo);
      abrir(novo);
    } catch (err) {
      setErroDePreparar(err instanceof Error ? err.message : "Não deu para preparar de novo.");
    } finally {
      setPreparandoDeNovo(false);
    }
  }

  function publicou(resultado: ResultadoDaPublicacao) {
    if (!rascunho) return;
    setPublicado({ resultado, rascunho });
    setRascunho(null);
    setLocais(null);
    doEndereco.current = null;
    router.replace(endereco(null), { scroll: false });
  }

  const alvo = alvoApi.data ? { id: alvoApi.data.id, name: alvoApi.data.name } : null;
  const github = (origens.data ?? []).find((o) => o.type === "github");
  const inicial: InicialDoGithub | undefined = github
    ? { conexao: github.integration_id ?? null,
        repositorio: github.owner && github.repository ? `${github.owner}/${github.repository}` : null, referencia: github.branch ?? null }
    : undefined;

  let conteudo: React.ReactNode;
  if (!podeGerenciar(user, "automacoes")) {
    conteudo = <EmptyState icon={Lock} title="Só quem gerencia automações publica" description="Peça acesso a quem administra o Portal, em Papéis." />;
  } else if (publicado) {
    conteudo = <Publicado {...publicado} onOutra={() => setPublicado(null)} />;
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
        <Passos pasta={aba === "pasta"} atual={0} />
        <SectionCard title="De onde vem a automação" description="O automation.yaml fica na raiz do repositório ou da pasta."
          actions={<Tabs items={ABAS} value={aba} onValueChange={(v) => setAba(v as Aba)} />} data-testid="origem">
          {aba === "github" ? <OrigemGithub inicial={inicial} onPreparado={(r) => abrir(r)} /> : <OrigemPasta onPreparado={abrir} />}
        </SectionCard>
      </>
    );
  } else {
    conteudo = (
      <>
        <Passos pasta={rascunho.origem === "pasta"} atual={passoAtual(rascunho)} />
        <div className="grid gap-6 xl:grid-cols-[minmax(0,1.7fr)_minmax(20rem,1fr)]">
          <RelatorioDoRascunho rascunho={rascunho} />
          <aside className="space-y-3 xl:sticky xl:top-20 xl:self-start">
            <section className="space-y-4 rounded-xl border border-border bg-card p-5 shadow-sm" data-testid="acao-do-rascunho">
              {rascunho.origem === "pasta" && ESPERANDO_ENVIO.has(rascunho.situacao) ? (
                <EnvioDoPacote rascunho={rascunho} locais={locais} onLocais={setLocais} onConcluido={(r) => setRascunho(r)} />
              ) : rascunho.situacao === "pronto" || rascunho.situacao === "com_pendencias" ? (
                <PublicarRascunho rascunho={rascunho} alvo={alvo} onPublicado={publicou} onPrepararDeNovo={() => void prepararDeNovo()}
                  preparandoDeNovo={preparandoDeNovo} />
              ) : (
                <div className="space-y-3">
                  <p className="text-base">
                    {rascunho.situacao === "publicado" ? "Este rascunho já foi publicado." : "Este rascunho foi descartado ou venceu (24 h sem publicar)."}
                  </p>
                  <Button variant="outline" onClick={() => voltarAOrigem()}>Começar de novo</Button>
                </div>
              )}
              {erroDePreparar && <p role="alert" className="text-sm text-destructive">{erroDePreparar}</p>}
              {ABERTOS.has(rascunho.situacao) && (
                <div className="border-t border-border pt-3">
                  <DescartarRascunho rascunho={rascunho} onDescartado={() => voltarAOrigem()} />
                </div>
              )}
            </section>
            {ABERTOS.has(rascunho.situacao) && (
              <p className="px-1 text-sm text-muted-foreground">O rascunho vale até <span className="tabular">{formatDateTime(rascunho.expira_em)}</span>.</p>
            )}
          </aside>
        </div>
      </>
    );
  }

  return (
    <div className="space-y-6">
      <PageTitle
        eyebrow="Catálogo"
        title="Publicar automação"
        description={alvo
          ? `Nova versão de ${alvo.name}. Antes de publicar, o Portal mostra o que entra no pacote, o que fica fora e as pendências.`
          : "Do GitHub ou de uma pasta local. Antes de publicar, o Portal mostra o que entra no pacote, o que fica fora e as pendências."}
      />
      {conteudo}
    </div>
  );
}

function passoAtual(r: Rascunho): number {
  const pasta = r.origem === "pasta";
  if (r.situacao === "com_pendencias") return 1;
  if (ESPERANDO_ENVIO.has(r.situacao)) return pasta ? 2 : 1;
  if (r.situacao === "pronto") return pasta ? 3 : 2;
  return pasta ? 4 : 3;
}

function Passos({ pasta, atual }: { pasta: boolean; atual: number }) {
  const nomes = pasta ? ["Origem", "Relatório", "Envio", "Publicar"] : ["Origem", "Relatório", "Publicar"];
  return (
    <ol className="flex flex-wrap items-center gap-x-3 gap-y-2 text-sm" data-testid="passos" aria-label="Passos da publicação">
      {nomes.map((nome, i) => (
        <li key={nome} className="flex items-center gap-2" aria-current={i === atual ? "step" : undefined}>
          <span className={cn("tabular flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold",
            i < atual ? "bg-success/15 text-success" : i === atual ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}>
            {i < atual ? <Check className="h-3.5 w-3.5" /> : i + 1}
          </span>
          <span className={i === atual ? "font-medium text-foreground" : "text-muted-foreground"}>{nome}</span>
          {i < nomes.length - 1 && <span className="h-px w-6 bg-border" aria-hidden />}
        </li>
      ))}
    </ol>
  );
}

function Publicado({ resultado, rascunho, onOutra }: { resultado: ResultadoDaPublicacao; rascunho: Rascunho; onOutra: () => void }) {
  const versao = rascunho.relatorio?.automacao.version || rascunho.versao || "";
  const automacaoId = resultado.automation_id ?? rascunho.relatorio?.automacao_existente?.id ?? null;
  return (
    <section className="rounded-xl border border-success/30 bg-card p-6 shadow-sm" data-testid="publicado">
      <div className="flex gap-4">
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-success/12 text-success">
          <CheckCircle2 className="h-6 w-6" />
        </span>
        <div className="space-y-3">
          <p className="titulo-condensado text-2xl">
            {resultado.ja_existia ? `A versão ${versao} já estava no catálogo.` : `Versão ${versao} publicada no catálogo.`}
          </p>
          {resultado.ja_existia && (
            <p className="text-sm text-muted-foreground">O conteúdo é o mesmo: o rascunho só apontou para a versão que já existia.</p>
          )}
          <p className="text-base">
            {resultado.ja_existia ? "Se ela ainda não foi assinada: " : "Falta assinar: "}
            abra o Portal Biason neste PC › <b>Assinar versões</b>. Só a versão assinada vai para as máquinas.
          </p>
          <div className="flex flex-wrap gap-2">
            {automacaoId != null && (
              <Button asChild>
                <Link href={`/automations/${automacaoId}#tecnico`} data-testid="abrir-automacao">Abrir a automação</Link>
              </Button>
            )}
            <Button variant="ghost" onClick={onOutra}>Publicar outra</Button>
          </div>
        </div>
      </div>
    </section>
  );
}
