"use client";

import { useEffect, useRef, useState, type ReactNode } from "react";
import { Download, KeyRound, ShieldAlert, ShieldCheck, Upload } from "lucide-react";

import { caminhoDosDestinos, EscolherDestinos, type DestinoDaVersao } from "@/components/automations/destinos-da-versao";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { formatBytes } from "@/lib/catalog-utils";
import {
  COMANDO_DE_ASSINAR,
  ESTADOS,
  assinar,
  baixarJson,
  curto,
  descreverEntrada,
  enviarAssinatura,
  prepararAssinatura,
  prepararAssinaturaNoPc,
  type AssinaturaDaVersao,
  type PreviaDaAssinatura,
} from "@/lib/publicacao";
import { formatDateTime } from "@/lib/utils";

/*
 * Publicação assinada (27/11/2026). A tela mostra ANTES o que vai ser assinado (o pedido fica fixo: o hash
 * mostrado é o hash assinado). Com o Key Vault, leva ao login Microsoft da conta de publicação e o Key Vault
 * assina. Sem ele (30/11/2026, Fase 5), assina-se no PC de quem publica, em três passos: baixar o pedido
 * (vale 24 h), rodar a ferramenta (pede SIM e a senha da chave de conteúdo) e enviar o manifesto assinado.
 * Nos dois, o Portal confere a assinatura com a chave declarada antes de gravar.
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

function Passo({ numero, titulo, children }: { numero: number; titulo: string; children: ReactNode }) {
  return (
    <li className="grid grid-cols-[2rem_minmax(0,1fr)] gap-3">
      <span className="flex h-8 w-8 items-center justify-center rounded-full bg-primary font-display text-sm text-primary-foreground">
        {numero}
      </span>
      <div className="min-w-0 space-y-2 pt-1">
        <p className="font-medium text-titulo">{titulo}</p>
        {children}
      </div>
    </li>
  );
}

const TIPOS: Record<string, string> = { automacao: "Automação", agent: "Agent", runtime: "Runtime", navegador: "Navegador" };
const NOME_DO_PEDIDO = "pedido-de-assinatura.json";

export function AssinarVersao({ versaoId, versao, aberto, noPc = false, podeEnviar = false, onFechar }: { versaoId: number; versao: string; aberto: boolean;
  /** Sem Key Vault: assinar neste PC (baixar o pedido, rodar a ferramenta, enviar). */
  noPc?: boolean;
  podeEnviar?: boolean;
  onFechar: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [previa, setPrevia] = useState<PreviaDaAssinatura | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [indo, setIndo] = useState(false);
  const [baixado, setBaixado] = useState(false);
  const [maquinas, setMaquinas] = useState<string[]>([]);
  const [revisado, setRevisado] = useState(false);
  const destinos = useApi<DestinoDaVersao[]>(aberto && !noPc && podeEnviar ? caminhoDosDestinos(versaoId) : null);
  const arquivo = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!aberto || !token) return;
    let vivo = true;
    setPrevia(null);
    setErro(null);
    setIndo(false);
    setBaixado(false);
    (noPc ? prepararAssinaturaNoPc(token, versaoId) : prepararAssinatura(token, versaoId, podeEnviar))
      .then((p) => vivo && setPrevia(p))
      .catch((e) => vivo && setErro(e instanceof Error ? e.message : "Não foi possível preparar a assinatura."));
    return () => { vivo = false; };
  }, [aberto, token, versaoId, noPc, podeEnviar]);

  async function irParaAMicrosoft() {
    if (!token || !previa) return;
    setIndo(true);
    setErro(null);
    try {
      const { url } = await assinar(token, versaoId, previa.pedido, maquinas, revisado);
      window.location.assign(url);
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível falar com a Microsoft agora.");
      setIndo(false);
    }
  }

  function baixarPedido() {
    if (!previa?.documento) return;
    baixarJson(previa.documento, NOME_DO_PEDIDO);
    setBaixado(true);
  }

  async function enviar(escolhido: File | undefined) {
    if (arquivo.current) arquivo.current.value = "";
    if (!token || !escolhido) return;
    setIndo(true);
    setErro(null);
    try {
      const r = await enviarAssinatura(token, versaoId, escolhido);
      toast({ title: "Versão assinada e publicada", description: `Assinada neste PC pela chave ${r.key_id}; o Portal conferiu a assinatura.`,
        kind: "success" });
      onFechar();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "O manifesto assinado foi recusado.");
    } finally {
      setIndo(false);
    }
  }

  const rodape = noPc ? (
    <Button variant="ghost" onClick={onFechar} disabled={indo}>Fechar</Button>
  ) : (
    <>
      <Button variant="ghost" onClick={onFechar} disabled={indo}>Cancelar</Button>
      <Button onClick={() => void irParaAMicrosoft()} disabled={!previa || indo || (maquinas.length > 0 && !revisado)} data-testid="ir-assinar">
        {indo ? <Spinner /> : <KeyRound className="h-4 w-4" />}
        {maquinas.length > 0 ? "Confirmar envio e assinar com a Microsoft" : "Entrar com a conta de publicação e assinar"}
      </Button>
    </>
  );

  return (
    <Modal open={aberto} onClose={onFechar} title={`Assinar e publicar v${versao}`} className="max-w-3xl"
      description={noPc
        ? "Confira o que vai ser assinado. A assinatura é feita neste PC, com a chave de conteúdo e a senha dela."
        : "Confira o que vai ser assinado. Depois, a Microsoft pede a senha e o Authenticator da conta de publicação."}
      footer={rodape}>
      <div className="space-y-4" data-testid="o-que-sera-assinado">
        {!previa && !erro && <p className="flex items-center gap-2 text-muted-foreground"><Spinner /> Montando o manifesto da versão…</p>}
        {erro && <p role="alert" className="rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-destructive">{erro}</p>}
        {previa && (
          <>
            {noPc && (
              <ol className="space-y-4 rounded-xl border border-border bg-card p-4" data-testid="assinar-no-pc">
                <Passo numero={1} titulo="Baixar o pedido">
                  <Button variant={baixado ? "outline" : "primary"} onClick={baixarPedido} disabled={indo} data-testid="baixar-pedido">
                    <Download className="h-4 w-4" /> Baixar pedido
                  </Button>
                </Passo>
                <Passo numero={2} titulo="Assinar neste PC">
                  <p className="text-sm text-muted-foreground">Na pasta do projeto, com o pedido ao lado. A ferramenta mostra o hash abaixo e pede
                    SIM e a senha da chave de conteúdo.</p>
                  <code className="tabular block break-all rounded bg-muted px-3 py-2 text-sm" data-testid="comando-de-assinar">
                    {COMANDO_DE_ASSINAR}
                  </code>
                </Passo>
                <Passo numero={3} titulo="Enviar a assinatura">
                  <input ref={arquivo} type="file" accept="application/json,.json" className="hidden" data-testid="arquivo-da-assinatura"
                    onChange={(e) => void enviar(e.target.files?.[0])} />
                  <Button variant={baixado ? "primary" : "outline"} onClick={() => arquivo.current?.click()} disabled={indo}
                    data-testid="enviar-assinatura">
                    {indo ? <Spinner /> : <Upload className="h-4 w-4" />} Enviar assinatura
                  </Button>
                </Passo>
              </ol>
            )}
            <dl className="divide-y divide-border rounded-xl border border-border bg-card px-4">
              <Linha rotulo="Tipo">{TIPOS[previa.tipo] ?? previa.tipo}</Linha>
              <Linha rotulo="Chave">{previa.automacao} <span className="tabular text-sm text-muted-foreground">({previa.chave})</span></Linha>
              <Linha rotulo="Versão">v{previa.versao} <span className="text-sm text-muted-foreground">(mínima aceita: {previa.versao_minima})</span></Linha>
              <Linha rotulo="Commit">{previa.commit ? <span className="tabular break-all">{previa.commit}</span> : "Sem commit informado"}</Linha>
              <Linha rotulo="SHA-256 do pacote"><span className="tabular break-all text-sm" data-testid="sha-do-pacote">{previa.pacote.sha256}</span></Linha>
              <Linha rotulo="Pacote">{formatBytes(previa.pacote.tamanho)} · {previa.arquivos} arquivo(s) conferido(s) um a um</Linha>
              {previa.entrada && (
                <Linha rotulo="Como roda"><span className="tabular break-all text-sm" data-testid="entrada">{descreverEntrada(previa.entrada)}</span></Linha>
              )}
              <Linha rotulo="Hash do manifesto"><span className="tabular break-all text-sm" data-testid="hash-do-manifesto">{previa.hash_do_manifesto}</span></Linha>
              {noPc ? (
                <Linha rotulo="Chave de conteúdo">
                  {previa.chaves_declaradas.map((k) => curto(k)).join(", ")} <span className="text-sm text-muted-foreground">
                    (declaração nº {previa.declaracao})</span>
                </Linha>
              ) : (
                <Linha rotulo="Chave do Key Vault">
                  {previa.chave_do_cofre} <span className="text-sm text-muted-foreground">
                    (declarada: {previa.chaves_declaradas.map((k) => curto(k)).join(", ")}; declaração nº {previa.declaracao})</span>
                </Linha>
              )}
              <Linha rotulo="Vale até">{formatDateTime(previa.expira_em)} (depois disso, prepare de novo)</Linha>
            </dl>
            <details className="rounded-lg border border-border">
              <summary className="cursor-pointer px-4 py-2 text-sm text-muted-foreground">Ver o manifesto inteiro (JSON)</summary>
              <pre className="max-h-72 overflow-auto bg-muted p-4 text-xs">{JSON.stringify(previa.manifesto, null, 2)}</pre>
            </details>
            {!noPc && podeEnviar && (
              <div className="space-y-3">
                <p className="text-sm text-muted-foreground">
                  O Portal conferiu a estrutura e os hashes do ZIP{previa.python_revisado ? ` e verificou o runtime Python ${previa.python_revisado}` : ""}.
                </p>
                {destinos.data && <EscolherDestinos maquinas={destinos.data} marcadas={maquinas} desabilitado={indo}
                  mudar={(ids) => { setMaquinas(ids); setRevisado(false); }} />}
                {destinos.loading && <p className="text-sm text-muted-foreground">Carregando máquinas…</p>}
                {destinos.error && <p role="alert" className="text-sm text-destructive">{destinos.error}</p>}
                {maquinas.length > 0 && <label className="flex items-start gap-2 text-sm">
                  <input type="checkbox" checked={revisado} onChange={(e) => setRevisado(e.target.checked)} />
                  Revisei a origem e o conteúdo do pacote e confirmo o envio para as máquinas selecionadas.
                </label>}
              </div>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}
