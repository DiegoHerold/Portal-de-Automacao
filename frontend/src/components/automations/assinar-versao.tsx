"use client";

import { useEffect, useState, type ReactNode } from "react";
import { KeyRound, ShieldAlert, ShieldCheck } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Spinner } from "@/components/ui/spinner";
import { useAuth } from "@/hooks/use-auth";
import { formatBytes } from "@/lib/catalog-utils";
import { ESTADOS, assinar, curto, prepararAssinatura, type AssinaturaDaVersao, type PreviaDaAssinatura } from "@/lib/publicacao";
import { formatDateTime } from "@/lib/utils";

/*
 * Publicação assinada (27/11/2026). A tela mostra ANTES o que vai ser assinado (o pedido fica fixo por
 * 10 minutos: o hash mostrado é o hash assinado) e só então leva ao login Microsoft da conta de
 * publicação. Quem assina é o Azure Key Vault; o Portal confere a assinatura antes de gravar.
 */

export function SeloDaAssinatura({ assinatura }: { assinatura?: AssinaturaDaVersao }) {
  if (!assinatura || assinatura.estado === "nao_se_aplica") return null;
  const { texto, tom } = ESTADOS[assinatura.estado];
  return (
    <Badge tone={tom} data-testid="selo-da-assinatura"
      title={assinatura.key_id ? `Assinada pela chave ${assinatura.key_id} em ${formatDateTime(assinatura.assinada_em)}` : undefined}>
      {assinatura.estado === "assinada" ? <ShieldCheck className="h-3.5 w-3.5" /> : <ShieldAlert className="h-3.5 w-3.5" />} {texto}
    </Badge>
  );
}

function Linha({ rotulo, children }: { rotulo: string; children: ReactNode }) {
  return (
    <div className="grid gap-1 py-2.5 sm:grid-cols-[11rem_minmax(0,1fr)] sm:gap-4">
      <dt className="text-sm text-muted-foreground">{rotulo}</dt>
      <dd className="min-w-0 font-medium">{children}</dd>
    </div>
  );
}

const TIPOS: Record<string, string> = { automacao: "Automação", agent: "Agent", runtime: "Runtime", navegador: "Navegador" };

export function AssinarVersao({ versaoId, versao, aberto, onFechar }: { versaoId: number; versao: string; aberto: boolean;
  onFechar: () => void }) {
  const { token } = useAuth();
  const [previa, setPrevia] = useState<PreviaDaAssinatura | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [indo, setIndo] = useState(false);

  useEffect(() => {
    if (!aberto || !token) return;
    let vivo = true;
    setPrevia(null);
    setErro(null);
    setIndo(false);
    prepararAssinatura(token, versaoId)
      .then((p) => vivo && setPrevia(p))
      .catch((e) => vivo && setErro(e instanceof Error ? e.message : "Não foi possível preparar a assinatura."));
    return () => { vivo = false; };
  }, [aberto, token, versaoId]);

  async function irParaAMicrosoft() {
    if (!token || !previa) return;
    setIndo(true);
    setErro(null);
    try {
      const { url } = await assinar(token, versaoId, previa.pedido);
      window.location.assign(url);
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível falar com a Microsoft agora.");
      setIndo(false);
    }
  }

  return (
    <Modal open={aberto} onClose={onFechar} title={`Assinar e publicar v${versao}`} className="max-w-3xl"
      description="Confira o que vai ser assinado. Depois, a Microsoft pede a senha e o Authenticator da conta de publicação."
      footer={
        <>
          <Button variant="ghost" onClick={onFechar} disabled={indo}>Cancelar</Button>
          <Button onClick={() => void irParaAMicrosoft()} disabled={!previa || indo} data-testid="ir-assinar">
            {indo ? <Spinner /> : <KeyRound className="h-4 w-4" />} Entrar com a conta de publicação e assinar
          </Button>
        </>
      }>
      <div className="space-y-4" data-testid="o-que-sera-assinado">
        {!previa && !erro && <p className="flex items-center gap-2 text-muted-foreground"><Spinner /> Montando o manifesto da versão…</p>}
        {erro && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-destructive">{erro}</p>}
        {previa && (
          <>
            <dl className="divide-y divide-border rounded-xl border border-border bg-card px-4">
              <Linha rotulo="Tipo">{TIPOS[previa.tipo] ?? previa.tipo}</Linha>
              <Linha rotulo="Chave">{previa.automacao} <span className="tabular text-sm text-muted-foreground">({previa.chave})</span></Linha>
              <Linha rotulo="Versão">v{previa.versao} <span className="text-sm text-muted-foreground">(mínima aceita: {previa.versao_minima})</span></Linha>
              <Linha rotulo="Commit">{previa.commit ? <span className="tabular break-all">{previa.commit}</span> : "Sem commit informado"}</Linha>
              <Linha rotulo="SHA-256 do pacote"><span className="tabular break-all text-sm" data-testid="sha-do-pacote">{previa.pacote.sha256}</span></Linha>
              <Linha rotulo="Pacote">{formatBytes(previa.pacote.tamanho)} · {previa.arquivos} arquivo(s) conferido(s) um a um</Linha>
              <Linha rotulo="Hash do manifesto"><span className="tabular break-all text-sm" data-testid="hash-do-manifesto">{previa.hash_do_manifesto}</span></Linha>
              <Linha rotulo="Chave do Key Vault">
                {previa.chave_do_cofre} <span className="text-sm text-muted-foreground">
                  (declarada: {previa.chaves_declaradas.map((k) => curto(k)).join(", ")}; declaração nº {previa.declaracao})</span>
              </Linha>
              <Linha rotulo="Vale até">{formatDateTime(previa.expira_em)} (depois disso, prepare de novo)</Linha>
            </dl>
            <details className="rounded-lg border border-border">
              <summary className="cursor-pointer px-4 py-2 text-sm text-muted-foreground">Ver o manifesto inteiro (JSON)</summary>
              <pre className="max-h-72 overflow-auto bg-muted p-4 text-xs">{JSON.stringify(previa.manifesto, null, 2)}</pre>
            </details>
          </>
        )}
      </div>
    </Modal>
  );
}
