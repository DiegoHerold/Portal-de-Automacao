"use client";

import Link from "next/link";
import { useEffect, useState, type ReactNode } from "react";
import { Check, CheckCircle2, KeyRound, RotateCw, Send } from "lucide-react";

import { AssinarVersao } from "@/components/automations/assinar-versao";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { telaDeDistribuir } from "@/lib/distribuicao";
import { podeGerenciar } from "@/lib/permissions";
import type { PublicacaoDaAutomacao } from "@/lib/publicacao";
import { temRequisitosParaPreencher, type Rascunho, type ResultadoDaPublicacao } from "@/lib/publicar";
import { cn, formatDate } from "@/lib/utils";

/*
 * Depois de publicar (10/12/2026): os dois últimos passos até a versão rodar nas máquinas.
 * 1. Assinar: com a chave de conteúdo no Portal (Agent 0.5.0, ADR-066), o botão Assinar pede só a senha dela; sem ela,
 *    a assinatura é feita na janela do Portal Biason, neste PC. A tela relê ``GET /publicacao/automacoes/{id}`` a cada
 *    5 s enquanto a versão espera.
 * 2. Enviar para as máquinas: a tela Distribuir, liberada quando a versão está assinada.
 */

const RELER_MS = 5000;

export function Publicado({ resultado, rascunho, onOutra }: { resultado: ResultadoDaPublicacao; rascunho: Rascunho; onOutra: () => void }) {
  const { user } = useAuth();
  const versao = rascunho.relatorio?.automacao.version || rascunho.versao || "";
  const automacaoId = resultado.automation_id ?? rascunho.relatorio?.automacao_existente?.id ?? null;
  const versaoId = resultado.automation_version_id;
  const [esperando, setEsperando] = useState(true);
  const [assinando, setAssinando] = useState(false);
  const publicacao = useApi<PublicacaoDaAutomacao>(automacaoId != null ? `/publicacao/automacoes/${automacaoId}` : null,
    { pollMs: esperando ? RELER_MS : undefined });
  const assinatura = publicacao.data?.versoes?.[String(versaoId)] ?? null;
  const estado = assinatura?.estado ?? null;
  const assinada = estado === "assinada";
  const semPacote = estado === "nao_se_aplica";

  // Relê só enquanto espera a assinatura; com erro, para e mostra "Tentar de novo".
  useEffect(() => {
    setEsperando(!publicacao.error && !assinada && !semPacote);
  }, [publicacao.error, assinada, semPacote]);

  const gerenciaMaquinas = podeGerenciar(user, "maquinas");
  const podePublicar = publicacao.data?.pode_publicar !== false;
  const assinaAqui = Boolean(publicacao.data?.assinar_no_portal && publicacao.data.pode_publicar);
  const motivo = !assinada
    ? "Fica liberado depois da assinatura."
    : !gerenciaMaquinas
      ? "Só quem gerencia máquinas envia versões para as máquinas."
      : !podePublicar
        ? "Você não publica versões desta automação."
        : null;

  return (
    <section className="rounded-xl border border-success/30 bg-card p-6 shadow-sm" data-testid="publicado">
      <div className="flex gap-4">
        <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-full bg-success/12 text-success">
          <CheckCircle2 className="h-6 w-6" />
        </span>
        <div className="min-w-0 flex-1 space-y-5">
          <div className="space-y-1">
            <p className="titulo-condensado text-2xl">
              {resultado.ja_existia ? `A versão ${versao} já estava no catálogo.` : `Versão ${versao} publicada no catálogo.`}
            </p>
            {resultado.ja_existia && (
              <p className="text-sm text-muted-foreground">O conteúdo é o mesmo: o rascunho só apontou para a versão que já existia.</p>
            )}
            {!semPacote && <p className="text-base text-muted-foreground">Faltam dois passos para ela rodar nas máquinas.</p>}
          </div>

          {automacaoId == null ? (
            <p className="text-base">Falta assinar: abra a automação no catálogo › <b>Técnico</b> e assine a versão. Só a versão assinada vai para as máquinas.</p>
          ) : semPacote ? (
            <p className="text-base" data-testid="sem-assinatura">Esta versão roda no modo direto: não tem pacote para assinar nem vai às máquinas pelo Portal Biason.</p>
          ) : (
            <ol className="space-y-3">
              <Etapa numero={1} titulo="Assinar" feito={assinada} testid="passo-assinar">
                {assinada ? (
                  <p className="text-base text-success" data-testid="assinada">
                    Assinada{assinatura?.assinada_em ? ` em ${formatDate(assinatura.assinada_em)}` : ""}.
                  </p>
                ) : (
                  <div className="space-y-2">
                    {assinaAqui ? (
                      <Button onClick={() => setAssinando(true)} data-testid="assinar-aqui"><KeyRound className="h-4 w-4" /> Assinar a v{versao}</Button>
                    ) : (
                      <p className="text-base" data-testid="sem-chave-no-portal">
                        O Portal ainda não tem a chave de conteúdo (<code>PUBLICACAO_PASTA_DA_CHAVE</code>), e quem configura é o administrador.
                        Até lá, assine a v{versao} em{" "}
                        <Link className="font-medium text-primary underline-offset-2 hover:underline" href={`/automations/${automacaoId}#tecnico`}>Técnico › Versões</Link>,
                        pelo pedido para assinar neste PC.
                      </p>
                    )}
                    {publicacao.error ? (
                      <div className="flex flex-wrap items-center gap-3">
                        <p role="alert" className="text-sm text-destructive">{publicacao.error}</p>
                        <Button variant="outline" size="sm" onClick={() => void publicacao.refetch()}><RotateCw className="h-4 w-4" /> Tentar de novo</Button>
                      </div>
                    ) : (
                      <p className="flex items-center gap-2 text-sm text-muted-foreground" aria-live="polite" data-testid="esperando-assinatura">
                        <Spinner className="h-4 w-4" /> Esperando a assinatura: a tela confere sozinha a cada 5 s.
                      </p>
                    )}
                  </div>
                )}
              </Etapa>
              <Etapa numero={2} titulo="Enviar para as máquinas" feito={false} testid="passo-enviar">
                <p className="text-sm text-muted-foreground">
                  Escolha as máquinas. O Portal Biason de cada uma baixa, confere, prepara o ambiente e roda os testes; a versão só fica
                  disponível para executar depois disso.
                </p>
                {automacaoId != null && temRequisitosParaPreencher(rascunho.relatorio?.requisitos) && (
                  <p className="text-sm" data-testid="preencher-requisitos">
                    A automação pede segredos ou variáveis: preencha os valores em{" "}
                    <Link className="font-medium text-primary underline-offset-2 hover:underline" href={`/automations/${automacaoId}#requisitos`}>
                      Requisitos
                    </Link>{" "}antes; sem eles a máquina fica aguardando a configuração.
                  </p>
                )}
                {motivo ? (
                  <div className="flex flex-wrap items-center gap-3">
                    <Button disabled data-testid="enviar-para-maquinas"><Send className="h-4 w-4" /> Enviar para as máquinas</Button>
                    <p className="text-sm text-muted-foreground" data-testid="motivo-de-enviar">{motivo}</p>
                  </div>
                ) : (
                  <Button asChild>
                    <Link href={telaDeDistribuir(automacaoId, versaoId)} data-testid="enviar-para-maquinas">
                      <Send className="h-4 w-4" /> Enviar para as máquinas
                    </Link>
                  </Button>
                )}
              </Etapa>
            </ol>
          )}

          <div className="flex flex-wrap gap-2 border-t border-border pt-4">
            {automacaoId != null && (
              <Button variant="outline" asChild>
                <Link href={`/automations/${automacaoId}#tecnico`} data-testid="abrir-automacao">Abrir a automação</Link>
              </Button>
            )}
            <Button variant="ghost" onClick={onOutra} data-testid="publicar-outra">Publicar outra</Button>
          </div>
        </div>
        {assinando && (
          <AssinarVersao versaoId={versaoId} versao={versao} aberto={assinando} noPortal
            onFechar={() => { setAssinando(false); void publicacao.refetch(); }} />
        )}
      </div>
    </section>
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
