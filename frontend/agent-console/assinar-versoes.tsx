import { useEffect, useState } from "react";
import { CircleAlert, CircleCheck, CircleX, FilePenLine, GitBranch, GitCommitHorizontal, KeyRound, RefreshCw, Tag } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader } from "@/components/ui/card";
import { formatDateTime } from "@/lib/utils";
import type { Consultar, Resposta } from "./execucoes-locais";

/** Uma versão que o "Publicar automação" do Portal deixou esperando assinatura (GET /janela/{agent}/versoes-para-assinar). */
type Versao = {
  versao_id: number;
  automation_id: number;
  automacao: string;
  versao: string;
  repositorio: string | null;
  commit: string | null;
  tag: string | null;
  ramo: string | null;
  pacote_sha256: string | null;
  criada_em: string | null;
};
type Lista = { pronta: boolean; versoes: Versao[] };
type Resultado = { versao: Versao; resposta: Resposta };

function mensagemDaLista(resposta: Resposta, conectado: boolean) {
  if (resposta.estado === "sem_acesso" || resposta.estado === "expirado")
    return "Confirme sua conta em Diagnóstico para ver as versões que você pode assinar.";
  if (!conectado) return "O Portal está indisponível. As versões aparecem aqui quando a conexão voltar.";
  return resposta.mensagem ?? "Não foi possível consultar o Portal. Verifique a conexão e tente novamente.";
}

/** O desfecho do "Assinar": assinada, cancelada, recusada (com o motivo do Portal ou da conferência) ou sem acesso. */
function Desfecho({ resultado, abrirDiagnostico }: { resultado: Resultado; abrirDiagnostico(): void }) {
  const { versao, resposta } = resultado;
  const nome = `${versao.automacao} ${versao.versao}`;
  if (resposta.estado === "ok") return <p role="status" className="flex items-start gap-2 rounded-xl border border-success/30 bg-success/5 p-3 text-sm font-bold text-success">
    <CircleCheck aria-hidden className="mt-0.5 size-4 shrink-0" />{resposta.mensagem ?? `${nome} assinada neste PC.`}
  </p>;
  if (resposta.estado === "cancelada") return <p role="status" className="rounded-xl border bg-muted p-3 text-sm">
    {resposta.mensagem ?? "Assinatura cancelada. Nada foi enviado ao Portal."}
  </p>;
  if (resposta.estado === "sem_acesso" || resposta.estado === "expirado") return <div role="alert"
    className="flex flex-wrap items-center gap-3 rounded-xl border border-warning/25 bg-warning/10 p-3 text-sm">
    <CircleAlert aria-hidden className="size-4 shrink-0 text-warning" />
    <p className="min-w-0 flex-1 basis-56">{resposta.mensagem ?? "Confirme sua conta em Diagnóstico. Para assinar, a conta precisa poder aprovar a automação."}</p>
    <Button variant="outline" size="sm" onClick={abrirDiagnostico}>Confirmar conta</Button>
  </div>;
  return <p role="alert" className="flex items-start gap-2 rounded-xl border border-destructive/25 bg-destructive/5 p-3 text-sm text-destructive">
    <CircleX aria-hidden className="mt-0.5 size-4 shrink-0" />
    <span className="min-w-0 break-words">
      {resposta.mensagem ? <><strong>{nome} não foi assinada.</strong> {resposta.mensagem}</>
        : `A janela não respondeu a tempo sobre ${nome}. Atualize a lista para conferir se a versão ainda espera assinatura.`}
    </span>
  </p>;
}

function Origem({ versao }: { versao: Versao }) {
  return <p className="mt-1 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted-foreground">
    <span className="break-all">{versao.repositorio ?? "Enviada pelo Portal, sem repositório"}</span>
    {versao.tag ? <span className="inline-flex items-center gap-1"><Tag aria-hidden className="size-3.5 shrink-0" />{versao.tag}</span>
      : versao.ramo && <span className="inline-flex items-center gap-1"><GitBranch aria-hidden className="size-3.5 shrink-0" />{versao.ramo}</span>}
    {versao.commit && <span className="inline-flex items-center gap-1 font-mono" title={versao.commit}>
      <GitCommitHorizontal aria-hidden className="size-3.5 shrink-0" />{versao.commit.slice(0, 7)}
    </span>}
    {versao.criada_em && <span>Criada em {formatDateTime(versao.criada_em)}</span>}
  </p>;
}

/**
 * "Assinar versões": as versões publicadas pelo Portal que esperam assinatura. O Assinar manda só o id à janela; ela
 * confere o pedido, mostra numa caixa do Windows o que vai assinar (commit inteiro, SHA-256 do pacote, hash do
 * manifesto) e pede a senha da chave na caixa dela. A senha e a chave nunca passam por esta página nem pelo Portal.
 */
export function AssinarVersoes({ consultar, conectado, abrirDiagnostico }: {
  consultar: Consultar; conectado: boolean; abrirDiagnostico(): void;
}) {
  const [resposta, setResposta] = useState<Resposta>();
  const [recarregar, setRecarregar] = useState(0);
  const [assinando, setAssinando] = useState<number>();
  const [resultado, setResultado] = useState<Resultado>();

  useEffect(() => {
    const controle = new AbortController();
    let timer: number;
    async function carregar() {
      const lida = await consultar({ acao: "versoes_para_assinar" }, controle.signal);
      if (controle.signal.aborted) return;
      setResposta(lida);
      timer = window.setTimeout(carregar, 30000);
    }
    void carregar();
    return () => {
      controle.abort();
      window.clearTimeout(timer);
    };
  }, [consultar, recarregar]);

  async function assinar(versao: Versao) {
    if (assinando !== undefined) return;
    setAssinando(versao.versao_id);
    setResultado(undefined);
    const resposta = await consultar({ acao: "assinar_versao", versao_id: versao.versao_id });
    setResultado({ versao, resposta });
    setAssinando(undefined);
    setRecarregar(n => n + 1);
  }

  const lista = resposta?.estado === "ok" ? resposta.dados as Lista : undefined;
  const versoes = lista?.versoes ?? [];
  const acesso = resposta?.estado === "sem_acesso" || resposta?.estado === "expirado";
  return <Card className="rounded-2xl">
    <CardHeader className="gap-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h2 className="flex items-center gap-2 font-bold text-titulo">
          <FilePenLine aria-hidden className="size-4 text-primary" /> Versões esperando assinatura
          {versoes.length > 0 && <span className="rounded-full bg-muted px-2 py-0.5 text-xs text-muted-foreground">{versoes.length}</span>}
        </h2>
        <Button variant="ghost" size="sm" disabled={assinando !== undefined || !resposta} onClick={() => setRecarregar(n => n + 1)}>
          <RefreshCw aria-hidden className="size-4" /> Atualizar
        </Button>
      </div>
      <p className="text-sm text-muted-foreground">
        A assinatura acontece neste PC, com a senha da chave de assinatura, numa janela do Windows. O Portal nunca assina.
      </p>
    </CardHeader>
    <CardContent className="space-y-3">
      {resultado && <Desfecho resultado={resultado} abrirDiagnostico={abrirDiagnostico} />}
      {assinando !== undefined && <p role="status" className="flex items-start gap-2 rounded-xl border border-primary/20 bg-primary/5 p-3 text-sm">
        <KeyRound aria-hidden className="mt-0.5 size-4 shrink-0 text-primary" />
        Confira na janela do Windows o que vai ser assinado e, se estiver certo, digite a senha da chave de assinatura.
      </p>}
      {!resposta && <p role="status" className="text-sm text-muted-foreground">Consultando as versões esperando assinatura…</p>}
      {resposta && !lista && <div className="space-y-2">
        <p className="text-sm text-muted-foreground">{mensagemDaLista(resposta, conectado)}</p>
        {acesso ? <Button variant="outline" size="sm" onClick={abrirDiagnostico}>Confirmar conta</Button>
          : <Button variant="outline" size="sm" onClick={() => setRecarregar(n => n + 1)}>Tentar novamente</Button>}
      </div>}
      {lista && !lista.pronta && <p className="rounded-xl border border-warning/25 bg-warning/10 p-3 text-sm">
        O Portal ainda não tem uma declaração de chaves válida. Na primeira assinatura, um administrador cria a senha de
        assinatura neste PC e declara as chaves dele.
      </p>}
      {lista && !versoes.length && <div className="grid justify-items-center gap-2 py-8 text-center">
        <span aria-hidden className="grid size-12 place-items-center rounded-2xl bg-muted text-muted-foreground"><FilePenLine className="size-5" /></span>
        <h3 className="font-bold text-titulo">Nenhuma versão esperando assinatura</h3>
        <p className="max-w-md text-sm text-muted-foreground">
          Quando uma automação for publicada no Portal, a versão aparece aqui para ser assinada neste PC.
        </p>
      </div>}
      {versoes.length > 0 && <ul className="divide-y">
        {versoes.map(v => <li key={v.versao_id} className="flex flex-wrap items-center gap-x-4 gap-y-2 py-3.5">
          <span aria-hidden className="grid size-10 shrink-0 place-items-center rounded-xl bg-primary/10 text-primary"><FilePenLine className="size-5" /></span>
          <div className="min-w-0 flex-1 basis-56">
            <p className="break-words font-bold text-titulo">{v.automacao} <span className="font-normal text-muted-foreground">· versão {v.versao}</span></p>
            <Origem versao={v} />
          </div>
          <Button disabled={assinando !== undefined} onClick={() => void assinar(v)}>
            <KeyRound aria-hidden className="size-4" /> {assinando === v.versao_id ? "Assinando…" : "Assinar"}
          </Button>
        </li>)}
      </ul>}
    </CardContent>
  </Card>;
}
