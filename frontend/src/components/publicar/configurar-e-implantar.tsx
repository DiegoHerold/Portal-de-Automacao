"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { AlertTriangle, ArrowLeft, ArrowRight, Check, CheckCircle2, KeyRound, RotateCw } from "lucide-react";

import { AssinarVersao } from "@/components/automations/assinar-versao";
import { PreparacaoDosDados } from "@/components/dados/preparacao-dos-dados";
import { AcompanharDistribuicao } from "@/components/distribuicao/acompanhar-distribuicao";
import { DistribuirVersao } from "@/components/distribuicao/distribuir-versao";
import { Passos } from "@/components/publicar/passos";
import { RequisitosDaAutomacaoView } from "@/components/requisitos/requisitos-da-automacao";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { caminhoDosDados, NOMES_DAS_OPERACOES, type DadosDaAutomacao } from "@/lib/dados";
import { podeGerenciar } from "@/lib/permissions";
import type { PublicacaoDaAutomacao } from "@/lib/publicacao";
import { caminhoDosRequisitos, frasesDoQueFalta, type RequisitosDaAutomacao } from "@/lib/requisitos";
import { cn, formatDate } from "@/lib/utils";

/*
 * Depois de a versão entrar no catálogo (12/12/2026): o resto do assistente de Publicar automação, um passo de cada
 * vez — ENV e segredos, Dados, Revisão, Publicação e implantação —, só os que a versão pede. Cada passo usa o
 * mecanismo de sempre (Requisitos e cofre, preparação dos dados, assinatura, distribuição e testes de prontidão), e o
 * que se configura fica no Portal: voltar a um passo, recarregar ou abrir depois pela automação mostra o mesmo. A
 * versão no catálogo ainda não vai às máquinas: só depois de assinada e distribuída.
 */

export type Etapa = "env" | "dados" | "revisao" | "implantacao";
const NOMES: Record<Etapa, string> = { env: "ENV e segredos", dados: "Dados", revisao: "Revisão", implantacao: "Publicação e implantação" };
const RELER_MS = 5000;
type ModoDeAssinar = "portal" | "cofre" | "pc";

export function ConfigurarEImplantar({ automacaoId, versaoId, antes, etapa, onEtapa, onOutra, onVersao }: {
  automacaoId: number; versaoId: number;
  /** Os passos de antes da publicação (Repositório e Análise, ou os da pasta), já feitos. */
  antes: string[];
  etapa: Etapa | null; onEtapa: (etapa: Etapa) => void; onOutra: () => void;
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
  const etapas: Etapa[] = ["env", ...(d.declaracao ? ["dados" as const] : []), "revisao", "implantacao"];
  const atual: Etapa = etapa && etapas.includes(etapa) ? etapa : etapas[0];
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
  return (
    <div className="space-y-6" data-testid="configurar" data-etapa={atual}>
      <Passos nomes={[...antes, ...etapas.map((e) => NOMES[e])]} atual={antes.length + indice}
        podeIr={(i) => i >= antes.length} onIr={(i) => ir(etapas[i - antes.length])} />
      <p className="flex items-center gap-2 text-base" data-testid="publicado">
        <CheckCircle2 className="h-5 w-5 text-success" aria-hidden />
        Versão {r.versao?.versao} publicada no catálogo. Ela só vai às máquinas depois de assinada e distribuída.
      </p>

      {atual === "env" && <RequisitosDaAutomacaoView id={id} />}
      {atual === "dados" && <PassoDosDados id={id} d={d} trocar={(novo) => (novo ? dados.mutate({ ...novo, pode_mudar: d.pode_mudar }) : void dados.refetch())} recarregar={() => void dados.refetch()} />}
      {atual === "revisao" && <Revisao r={r} d={d} etapas={etapas} ir={ir} versaoId={versaoId} automacaoId={automacaoId} />}
      {atual === "implantacao" && <Implantacao automacaoId={automacaoId} versaoId={versaoId} versao={r.versao?.versao ?? ""} />}

      <div className="flex flex-wrap items-center gap-2 border-t border-border pt-4">
        {indice > 0 && (
          <Button variant="outline" onClick={() => ir(etapas[indice - 1])} data-testid="etapa-anterior">
            <ArrowLeft className="h-4 w-4" /> {NOMES[etapas[indice - 1]]}
          </Button>
        )}
        <span className="flex-1" />
        <Button variant="ghost" asChild><Link href={`/automations/${automacaoId}#tecnico`} data-testid="abrir-automacao">Abrir a automação</Link></Button>
        <Button variant="ghost" onClick={onOutra} data-testid="publicar-outra">Publicar outra</Button>
        {indice < etapas.length - 1 && (
          <Button onClick={() => ir(etapas[indice + 1])} data-testid="proxima-etapa">
            {NOMES[etapas[indice + 1]]} <ArrowRight className="h-4 w-4" />
          </Button>
        )}
      </div>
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
        A automação guarda dados entre execuções. Escolha a máquina que fica com eles e como prepará-los: o Portal pede ao Portal
        Biason dessa máquina quando a versão estiver instalada lá, e o Agent confere e restaura. O dump nunca passa pelo Portal.
      </p>
      <PreparacaoDosDados id={id} d={d} podeMudar={Boolean(d.pode_mudar)} trocar={trocar} />
    </div>
  );
}

function Revisao({ r, d, etapas, ir, versaoId, automacaoId }: {
  r: RequisitosDaAutomacao; d: DadosDaAutomacao; etapas: Etapa[]; ir: (e: Etapa) => void; versaoId: number; automacaoId: number;
}) {
  const publicacao = useApi<PublicacaoDaAutomacao>(`/publicacao/automacoes/${automacaoId}`);
  const assinatura = publicacao.data?.versoes?.[String(versaoId)];
  const variaveis = r.plano.variaveis.filter((v) => v.usar);
  const sensiveis = variaveis.filter((v) => v.sensivel).length;
  const extras = (r.decisoes.extras ?? []).length;
  const principal = d.maquinas.find((m) => m.papel === "principal");
  const dadosProntos = Boolean(principal && (principal.validacao === "ok" || principal.dados_presentes));
  const preparando = d.operacoes.find((o) => ["inicializar", "importar", "restaurar"].includes(o.tipo));
  const faltaNasMaquinas = r.maquinas.filter((m) => m.faltando.length);
  return (
    <section className="space-y-3" data-testid="revisao">
      <h2 className="titulo-condensado text-2xl">Revisão</h2>
      <ul className="space-y-3">
        {etapas.includes("env") && (
          <Item ok={r.pronto} titulo="Variáveis e segredos" onAlterar={() => ir("env")} testid="revisao-env">
            {variaveis.length} variável(is) em uso ({sensiveis} sensível(is), guardadas no cofre){extras ? `, ${extras} acrescentada(s)` : ""};{" "}
            {r.plano.segredos.filter((s) => s.usar && !s.proprio).length} segredo(s) ligado(s).{" "}
            {r.pronto ? "Tudo preenchido." : `Falta: ${[frasesDoQueFalta(r.faltando), ...faltaNasMaquinas.map((m) => `em ${m.nome}, ${frasesDoQueFalta(m.faltando)}`)].filter(Boolean).join("; ")}.`}
            {(r.novidades ?? []).length > 0 && ` Novo nesta versão: ${(r.novidades ?? []).map((n) => n.nome).join(", ")}.`}
          </Item>
        )}
        {etapas.includes("dados") && (
          <Item ok={dadosProntos || Boolean(d.preparacao && !d.preparacao.erro) || d.declaracao?.tipo === "banco_externo"
            || preparando?.estado === "em_andamento"}
            titulo="Dados" onAlterar={() => ir("dados")} testid="revisao-dados">
            {d.declaracao?.tipo === "banco_externo" ? "Banco externo: as máquinas usam a conexão da etapa anterior."
              : dadosProntos ? `Os dados já estão na principal (${principal?.nome}); nada é restaurado.`
              : preparando ? `${NOMES_DAS_OPERACOES[preparando.tipo] ?? preparando.tipo} em ${principal?.nome ?? "a principal"}: ${preparando.estado === "em_andamento" ? "em andamento" : preparando.estado}${preparando.erro ? ` (${preparando.erro})` : ""}.`
              : d.preparacao ? `${NOMES_DAS_OPERACOES[d.preparacao.tipo === "inicializar" ? "inicializar" : d.preparacao.tipo]} em ${d.preparacao.maquina_nome}${d.preparacao.caminho ? ` (${d.preparacao.caminho})` : ""}: começa quando a versão estiver instalada lá.${d.preparacao.erro ? ` Não começou: ${d.preparacao.erro}` : ""}`
              : "Nada escolhido: a primeira máquina que receber a versão fica com os dados e você prepara na aba Dados."}
          </Item>
        )}
        <Item ok={assinatura?.estado === "assinada" || assinatura?.estado === "nao_se_aplica"} titulo="Assinatura" testid="revisao-assinatura">
          {assinatura?.estado === "assinada" ? "Assinada." : assinatura?.estado === "nao_se_aplica" ? "Modo direto: sem pacote para assinar."
            : "Assine a versão na próxima etapa, em Publicação e implantação."}
        </Item>
      </ul>
    </section>
  );
}

function Item({ ok, titulo, onAlterar, testid, children }: { ok: boolean; titulo: string; onAlterar?: () => void; testid: string; children: ReactNode }) {
  return (
    <li className="flex gap-3 rounded-lg border border-border p-4" data-testid={testid} data-ok={ok ? "sim" : "nao"}>
      {ok ? <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" aria-hidden />
        : <AlertTriangle className="mt-0.5 h-5 w-5 shrink-0 text-warning" aria-hidden />}
      <div className="min-w-0 flex-1 space-y-1">
        <p className="text-base font-semibold text-titulo">{titulo}</p>
        <p className="text-sm">{children}</p>
      </div>
      {onAlterar && <Button size="sm" variant="ghost" onClick={onAlterar}>Alterar</Button>}
    </li>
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

/** Assinar e distribuir, e acompanhar a implantação (download, ambiente, dados e testes de prontidão) sem sair daqui. */
function Implantacao({ automacaoId, versaoId, versao }: { automacaoId: number; versaoId: number; versao: string }) {
  const { user } = useAuth();
  const [assinando, setAssinando] = useState<ModoDeAssinar | null>(null);
  const [distribuicao, setDistribuicao] = useState<string | null>(null);
  const [esperando, setEsperando] = useState(false);
  const publicacao = useApi<PublicacaoDaAutomacao>(`/publicacao/automacoes/${automacaoId}`, { pollMs: esperando ? RELER_MS : undefined });
  const assinatura = publicacao.data?.versoes?.[String(versaoId)] ?? null;
  const assinada = assinatura?.estado === "assinada";
  const semPacote = assinatura?.estado === "nao_se_aplica";
  const podeAguardarAssinatura = Boolean(!publicacao.error && assinatura?.pode_assinar && !assinada && !semPacote);
  useEffect(() => { setEsperando(podeAguardarAssinatura); }, [podeAguardarAssinatura]);
  const dados = publicacao.data;
  const assinaAqui = dados?.assinar_no_portal;
  const usaCofre = dados?.configurada && (dados.assinar_no_pc ?? dados.declaracao_valida);
  const gerenciaMaquinas = podeGerenciar(user, "maquinas");

  if (semPacote) {
    return <p className="text-base" data-testid="sem-assinatura">Esta versão roda no modo direto: não tem pacote para assinar nem vai às máquinas pelo Portal Biason.</p>;
  }
  return (
    <ol className="space-y-3">
      <Etapa numero={1} titulo="Assinar" feito={assinada} testid="passo-assinar">
        {assinada ? (
          <p className="text-base text-success" data-testid="assinada">Assinada{assinatura?.assinada_em ? ` em ${formatDate(assinatura.assinada_em)}` : ""}.</p>
        ) : (
          <div className="space-y-2">
            {publicacao.error ? (
              <div className="flex flex-wrap items-center gap-3">
                <p role="alert" className="text-sm text-destructive">{publicacao.error}</p>
                <Button variant="outline" size="sm" onClick={() => void publicacao.refetch()}><RotateCw className="h-4 w-4" /> Tentar de novo</Button>
              </div>
            ) : !dados ? (
              <p className="flex items-center gap-2 text-sm text-muted-foreground" role="status"><Spinner /> Consultando a assinatura…</p>
            ) : !dados.pode_publicar ? (
              <p className="text-sm text-muted-foreground">Peça a assinatura a alguém com permissão para publicar esta automação.</p>
            ) : !assinatura ? (
              <p className="text-sm text-muted-foreground">A situação da assinatura desta versão está indisponível.</p>
            ) : !assinatura.pode_assinar ? (
              <p className="text-sm text-muted-foreground">Esta versão está indisponível para assinatura. Confira a situação dela em Técnico › Versões.</p>
            ) : assinaAqui || usaCofre ? (
              <Button onClick={() => setAssinando(assinaAqui ? "portal" : "cofre")} data-testid="assinar-aqui">
                <KeyRound className="h-4 w-4" /> {assinaAqui ? `Assinar a v${versao}` : "Assinar com a Microsoft"}
              </Button>
            ) : (
              <>
                <p className="text-base" data-testid="sem-chave-no-portal">{explicarImpedimento(dados)}</p>
                {dados.assinar_no_pc && (
                  <Button variant="outline" onClick={() => setAssinando("pc")} data-testid="abrir-assinatura-no-pc">
                    <KeyRound className="h-4 w-4" /> Assinar neste PC
                  </Button>
                )}
              </>
            )}
            {podeAguardarAssinatura && (
              <p className="text-sm text-muted-foreground" data-testid="esperando-assinatura">Aguardando assinatura. A etapa é atualizada automaticamente.</p>
            )}
          </div>
        )}
      </Etapa>
      <Etapa numero={2} titulo="Enviar para as máquinas" feito={Boolean(distribuicao)} testid="passo-enviar">
        {!assinada ? (
          <p className="text-sm text-muted-foreground" data-testid="motivo-de-enviar">Fica liberado depois da assinatura.</p>
        ) : !gerenciaMaquinas ? (
          <p className="text-sm text-muted-foreground" data-testid="motivo-de-enviar">Só quem gerencia máquinas envia versões para as máquinas.</p>
        ) : distribuicao ? (
          <AcompanharDistribuicao automationId={String(automacaoId)} distribuicaoId={distribuicao} embutido />
        ) : (
          <div className="space-y-2" data-testid="enviar-para-maquinas">
            <p className="text-sm text-muted-foreground">
              O Portal Biason de cada máquina baixa, confere, prepara o ambiente, recebe as variáveis, prepara os dados e roda os testes de
              prontidão; a versão só fica disponível para executar depois disso.
            </p>
            <DistribuirVersao automationId={String(automacaoId)} versaoId={String(versaoId)} embutido onCriada={setDistribuicao} />
          </div>
        )}
      </Etapa>
      {assinando && (
        <AssinarVersao versaoId={versaoId} versao={versao} aberto noPortal={assinando === "portal"} noPc={assinando === "pc"}
          onFechar={() => { setAssinando(null); void publicacao.refetch(); }} />
      )}
    </ol>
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
