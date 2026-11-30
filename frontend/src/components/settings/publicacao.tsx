"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Download, KeyRound, Upload } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiDownload } from "@/lib/api";
import { MOTIVOS, enviarDeclaracao, prepararDeclaracao, resultadoNoEndereco, type SegredoDoEntra, type SituacaoDaPublicacao } from "@/lib/publicacao";
import { formatDate } from "@/lib/utils";

/*
 * Configurações > Publicação (só administrador; enxuta desde 30/11/2026): o que vence e quando renovar.
 * Os dois segredos do Entra (a data vem do .env, posta junto com o segredo) e a declaração das chaves
 * (assinada pela raiz do pendrive, uma vez por ano). Abaixo, o passo a passo de cada renovação.
 * A volta da Microsoft (Preparar declaração) chega em #publicacao&pedido=... ou &erro=...
 */

type Tom = "success" | "warning" | "destructive" | "neutral";

/** Faltando ≤ 30 dias: renovar. Negativo: já venceu. */
function prazo(dias: number): { texto: string; tom: Tom } {
  if (dias < 0) return { texto: `Venceu há ${-dias} ${-dias === 1 ? "dia" : "dias"}`, tom: "destructive" };
  if (dias === 0) return { texto: "Vence hoje", tom: "destructive" };
  if (dias <= 30) return { texto: `Renovar: faltam ${dias} ${dias === 1 ? "dia" : "dias"}`, tom: "warning" };
  return { texto: `Em dia: faltam ${dias} dias`, tom: "success" };
}

/** "2028-11-30" → "30/11/2028", sem passar por fuso (data pura do .env). */
function dataPura(valor: string): string {
  const [a, m, d] = valor.split("-");
  return `${d}/${m}/${a}`;
}

function Linha({ titulo, detalhe, data, estado, testid }: {
  titulo: string; detalhe: ReactNode; data: string | null; estado: { texto: string; tom: Tom }; testid: string;
}) {
  return (
    <li className="flex flex-wrap items-center justify-between gap-3 px-5 py-4" data-testid={testid}>
      <div className="min-w-0">
        <p className="font-semibold text-titulo">{titulo}</p>
        <p className="text-sm text-muted-foreground">{detalhe}</p>
      </div>
      <div className="flex items-center gap-3">
        {data && <span className="tabular text-muted-foreground">vence em {data}</span>}
        <Badge tone={estado.tom}>{estado.texto}</Badge>
      </div>
    </li>
  );
}

function estadoDoSegredo(s: SegredoDoEntra, variavel: string): { texto: string; tom: Tom } {
  if (s.data_invalida) return { texto: `${variavel} fora do formato AAAA-MM-DD`, tom: "destructive" };
  if (s.dias_restantes !== null) return prazo(s.dias_restantes);
  return s.ligado ? { texto: "Data não informada", tom: "warning" } : { texto: "Desligado", tom: "neutral" };
}

export function PublicacaoConfig() {
  const { token } = useAuth();
  const { toast } = useToast();
  const situacao = useApi<SituacaoDaPublicacao>("/publicacao/situacao");
  const [pedidoPronto, setPedidoPronto] = useState<string | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [indo, setIndo] = useState(false);
  const [enviando, setEnviando] = useState(false);
  const arquivo = useRef<HTMLInputElement>(null);

  // A volta da Microsoft (Preparar declaração): o pedido pronto para baixar, ou o motivo da recusa.
  useEffect(() => {
    const volta = resultadoNoEndereco("publicacao");
    if (volta?.pedido) setPedidoPronto(volta.pedido);
    if (volta?.erro) setErro(MOTIVOS[volta.erro] ?? "A Microsoft ou o Key Vault recusou. Tente de novo.");
  }, []);

  async function preparar() {
    if (!token) return;
    setErro(null);
    setIndo(true);
    try {
      const { url } = await prepararDeclaracao(token);
      window.location.assign(url);
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível falar com a Microsoft agora.");
      setIndo(false);
    }
  }

  async function baixar(id: string) {
    try {
      await apiDownload(`/publicacao/declaracao/pedidos/${id}`, token, "pedido-de-declaracao.json");
    } catch (e) {
      toast({ title: "Não foi possível baixar o pedido", description: e instanceof Error ? e.message : undefined, kind: "error" });
    }
  }

  async function enviar(escolhido: File | undefined) {
    if (!token || !escolhido) return;
    setErro(null);
    setEnviando(true);
    try {
      const r = await enviarDeclaracao(token, escolhido);
      toast({ title: r.situacao === "recebida" ? `Declaração nº ${r.sequencia} valendo` : "Esta declaração já estava valendo",
        description: `Vale até ${formatDate(r.valida_ate)}.`, kind: "success" });
      setPedidoPronto(null);
      await situacao.refetch();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "A declaração foi recusada.");
    } finally {
      setEnviando(false);
      if (arquivo.current) arquivo.current.value = "";
    }
  }

  const s = situacao.data;
  if (situacao.loading && !s) return <p className="flex items-center gap-2 text-muted-foreground"><Spinner /> Carregando…</p>;
  if (!s) return <p role="alert" className="text-destructive">{situacao.error ?? "Não foi possível ler a situação da publicação."}</p>;
  const d = s.declaracao;
  const estadoDaDeclaracao = !d
    ? { texto: "Nenhuma enviada", tom: (s.configurada ? "warning" : "neutral") as Tom }
    : !d.valida ? { texto: `Não vale (${d.codigo ?? "recusada"})`, tom: "destructive" as Tom } : prazo(d.dias_restantes);
  const renovarDeclaracao = Boolean(pedidoPronto || erro || (s.configurada && (!d || !d.valida || d.dias_restantes <= 30)));

  return (
    <div className="space-y-6" data-testid="publicacao">
      <div className="space-y-1">
        <h2 className="titulo-condensado text-2xl">Publicação</h2>
        <p className="text-muted-foreground">O que vence no Entra e na raiz de confiança. Renove antes da data.</p>
      </div>
      {erro && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-destructive">{erro}</p>}
      {(!s.configurada || !s.raiz.criada) && (
        <p className="rounded-lg border border-warning/30 bg-warning/5 p-3" data-testid="publicacao-desligada">
          {!s.configurada && <>Publicação assinada desligada. Falta no .env: <b>{s.faltando.join(", ")}</b>. </>}
          {!s.raiz.criada && <>Raiz de confiança não criada: nada é publicado até ela existir (manual, Parte 5).</>}
        </p>
      )}

      <ul className="divide-y divide-border rounded-xl border border-border bg-card shadow-sm" data-testid="vencimentos">
        <Linha testid="vence-login" titulo="Segredo do Login Microsoft"
          detalhe="Entra › Registros de aplicativo › Login › Certificados e segredos"
          data={s.segredos.login.vence_em && dataPura(s.segredos.login.vence_em)}
          estado={estadoDoSegredo(s.segredos.login, "MICROSOFT_LOGIN_SEGREDO_VENCE_EM")} />
        <Linha testid="vence-publicacao" titulo="Segredo da Publicação"
          detalhe="Entra › Registros de aplicativo › Publicação › Certificados e segredos"
          data={s.segredos.publicacao.vence_em && dataPura(s.segredos.publicacao.vence_em)}
          estado={estadoDoSegredo(s.segredos.publicacao, "MICROSOFT_PUBLICACAO_SEGREDO_VENCE_EM")} />
        <Linha testid="vence-declaracao" titulo="Declaração das chaves"
          detalhe="Assinada pela raiz do pendrive, uma vez por ano"
          data={d ? formatDate(d.valida_ate) : null} estado={estadoDaDeclaracao} />
      </ul>

      <details className="rounded-xl border border-border bg-card p-5 shadow-sm" data-testid="renovar-segredo">
        <summary className="cursor-pointer font-semibold text-titulo">Como renovar um segredo no Entra</summary>
        <ol className="mt-3 list-decimal space-y-2 pl-5">
          <li>No <b>entra.microsoft.com</b>, abra <b>Registros de aplicativo</b> › <b>Login</b> (ou <b>Publicação</b>) › <b>Certificados e segredos</b>.</li>
          <li><b>Novo segredo do cliente</b>, validade 24 meses. Copie o <b>Valor</b> na hora (não aparece de novo) e a data em <b>Expira</b>.</li>
          <li>
            No <code className="tabular">backend/.env</code>, troque o segredo e a data (AAAA-MM-DD):
            <code className="tabular mt-1 block break-all rounded bg-muted px-3 py-2 text-sm">
              MICROSOFT_LOGIN_CLIENT_SECRET=… · MICROSOFT_LOGIN_SEGREDO_VENCE_EM=2028-11-30
            </code>
            <span className="text-sm text-muted-foreground">Na Publicação: MICROSOFT_PUBLICACAO_CLIENT_SECRET e MICROSOFT_PUBLICACAO_SEGREDO_VENCE_EM.</span>
          </li>
          <li>Reinicie o Portal (<code className="tabular">portal.sh restart</code>) e teste um login ou uma publicação.</li>
          <li>Só então apague o segredo antigo no Entra.</li>
        </ol>
      </details>

      <details open={renovarDeclaracao || undefined} className="rounded-xl border border-border bg-card p-5 shadow-sm" data-testid="publicacao-declaracao">
        <summary className="cursor-pointer font-semibold text-titulo">Como renovar a declaração das chaves</summary>
        <ol className="mt-3 list-decimal space-y-4 pl-5">
          <li className="space-y-2">
            <p><b>Preparar.</b> Entre com a conta de publicação: o Portal lê as duas chaves do Key Vault e monta o pedido.</p>
            <Button onClick={() => void preparar()} disabled={!s.configurada || indo} data-testid="preparar-declaracao">
              {indo ? <Spinner /> : <KeyRound className="h-4 w-4" />} Preparar declaração
            </Button>
            <p className="text-sm text-muted-foreground" data-testid="pedido-neste-pc">
              Sem o Key Vault, o pedido sai do PC de quem monta o Portal Biason, com a chave guardada lá:
            </p>
            <code className="tabular block break-all rounded bg-muted px-3 py-2 text-sm">
              python tools\publicacao\publicacao.py pedido --sequencia {(d?.sequencia ?? 0) + 1}
            </code>
            {pedidoPronto && (
              <p className="flex flex-wrap items-center gap-3 rounded-lg border border-success/30 bg-success/5 p-3" data-testid="pedido-pronto">
                <span>Pedido pronto.</span>
                <Button size="sm" variant="outline" onClick={() => void baixar(pedidoPronto)}>
                  <Download className="h-4 w-4" /> Baixar pedido-de-declaracao.json
                </Button>
              </p>
            )}
          </li>
          <li>
            <p><b>Assinar no pendrive.</b> No computador com o pendrive da raiz:</p>
            <code className="tabular mt-1 block break-all rounded bg-muted px-3 py-2 text-sm">
              python raiz.py assinar --pedido pedido-de-declaracao.json --raiz E:\raiz-privada.pem --raiz-publica E:\raiz.pem
            </code>
          </li>
          <li className="space-y-2">
            <p><b>Enviar.</b> O Portal confere a declaração com a raiz antes de valer.</p>
            <input ref={arquivo} type="file" accept="application/json,.json" className="hidden" data-testid="arquivo-da-declaracao"
              onChange={(e) => void enviar(e.target.files?.[0])} />
            <Button variant="outline" onClick={() => arquivo.current?.click()} disabled={enviando}>
              {enviando ? <Spinner /> : <Upload className="h-4 w-4" />} Enviar declaração assinada
            </Button>
          </li>
        </ol>
      </details>
    </div>
  );
}
