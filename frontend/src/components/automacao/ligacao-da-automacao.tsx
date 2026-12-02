"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { Check, Copy, Loader2, PlugZap } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import type { Formulario } from "@/lib/campos";
import { API_BASE_URL } from "@/lib/constants";
import { copiarTexto } from "@/lib/copiar";
import { horario, relativo } from "@/lib/fila";
import type { ExecucaoNoHistorico } from "@/lib/painel";
import { cn } from "@/lib/utils";

/*
 * Ligação de uma automação instalada numa máquina (modo direto): o comando para a máquina e o que
 * falta, conferido sozinho a cada poucos segundos. Usada logo depois de criar (Nova automação) e na
 * aba Técnico. O código gerado aqui já leva a máquina: a inscrição entra aprovada nela.
 */

/** ``portal``: com o Portal aberto por localhost, o endereço desta máquina na rede (o Portal descobre); senão null. */
export type CodigoGerado = { codigo: string; expira_em: string; maquina_id: string | null; portal?: string | null };
/** ``inicio``: como a automação inicia, lido pelo SDK do automation.yaml da pasta na inscrição (ou null). */
type Instancia = { id: string; status: string; maquina_nome: string | null; nome_informado: string | null;
  ultimo_sinal: string | null; versao: string | null; inicio?: string | null };
type Maquina = { id: string; nome: string; status: string };

/**
 * Endereço que a máquina usa: o mesmo da API, sem o /api/v1 (o SDK acrescenta). Com o Portal aberto por
 * localhost, o do navegador não serve lá (localhost seria a própria máquina): vale o que o Portal mandou com o código.
 */
export function enderecoDoPortal(doPortal?: string | null): string {
  return doPortal || API_BASE_URL.replace(/\/api\/v1\/?$/, "");
}

/** O endereço do comando ainda aponta para localhost (o Portal não descobriu o IP desta máquina). */
function enderecoLocal(endereco: string): boolean {
  try {
    return ["localhost", "127.0.0.1", "[::1]"].includes(new URL(endereco).hostname);
  } catch {
    return false;
  }
}

export function comandosDaMaquina(chave: string, codigo: string, doPortal?: string | null): string[] {
  const portal = enderecoDoPortal(doPortal);
  const http = portal.startsWith("http://") ? " --permitir-http" : "";
  return [
    `portal-automacoes inscrever --portal ${portal}${http} --codigo ${codigo} --nome ${chave}`,
    `portal-automacoes trabalhar --nome ${chave} -- <comando que roda a automação>`,
  ];
}

export function LigacaoDaAutomacao({ automationId, chave, codigoInicial = null }: {
  automationId: number;
  chave: string;
  codigoInicial?: CodigoGerado | null;
}) {
  const [codigo, setCodigo] = useState<CodigoGerado | null>(codigoInicial);
  const instancias = useApi<{ instancias: Instancia[] }>(`/automations/${automationId}/instancias-diretas`, { pollMs: 5000 });
  const lista = (Array.isArray(instancias.data?.instancias) ? instancias.data.instancias : []).filter((i) => i.status !== "revogada");
  const aprovada = lista.find((i) => i.status === "aprovada");
  const conectada = !!aprovada?.ultimo_sinal;
  const form = useApi<Formulario>(`/automations/${automationId}/formulario`, { pollMs: conectada ? 10000 : undefined });
  const itens = useApi<{ contagem: number }>(`/automations/${automationId}/itens?limite=1`, { pollMs: conectada ? 10000 : undefined });
  const proposta = useApi<{ total: number } | null>(`/automations/${automationId}/itens/proposta`, { pollMs: conectada ? 10000 : undefined });
  const historico = useApi<{ execucoes: ExecucaoNoHistorico[] }>(`/historico?automacao=${automationId}&limite=1`,
    { pollMs: conectada ? 10000 : undefined });

  const pede = (form.data?.entrada ?? []).filter((c) => !c.fora_de_uso).map((c) => c.rotulo);
  const contagem = typeof itens.data?.contagem === "number" ? itens.data.contagem : 0;
  const apresentou = form.data?.origem === "portal" || contagem > 0;
  const ultima = historico.data?.execucoes?.[0] ?? null;
  const vencido = !!codigo && new Date(codigo.expira_em).getTime() < Date.now();
  const inscrita = lista[0] ?? null;
  // Sem nenhuma inscrição e sem código válido: primeiro gerar o código.
  const precisaCodigo = !inscrita && (!codigo || vencido);
  // Os passos na máquina ficam à vista até ela conectar (o "trabalhar" vem depois da inscrição).
  const mostrarPassos = !conectada && !precisaCodigo;

  const passos: Array<{ titulo: string; feito: boolean; detalhe: React.ReactNode }> = [
    {
      titulo: "Máquina inscrita",
      feito: !!aprovada,
      detalhe: aprovada ? `${aprovada.maquina_nome ?? aprovada.nome_informado ?? "máquina"}, aprovada`
        : lista.some((i) => i.status === "pendente") ? <>Inscrita, esperando aprovação em <Link href="/maquinas" className="text-primary hover:underline">Máquinas</Link>.</>
          : "Esperando a máquina usar o código.",
    },
    {
      titulo: "Conectada",
      feito: conectada,
      detalhe: conectada ? `Último sinal ${relativo(aprovada?.ultimo_sinal)}${aprovada?.versao ? ` · SDK ${aprovada.versao}` : ""}`
        : "Esperando o trabalhar ligar na máquina.",
    },
    {
      titulo: "Automação se apresentou",
      feito: apresentou,
      detalhe: apresentou ? (
        <>
          {pede.length ? `Pede: ${pede.join(", ")}` : "Não pede nenhuma informação"}
          {form.data?.item && ` · ${contagem} ${form.data.item.nome.toLowerCase()}(s) no cadastro`}
          {proposta.data && <> · <Link href={`/automations/${automationId}#itens`} className="text-primary hover:underline">{proposta.data.total} esperando aprovação em Itens</Link></>}
        </>
      ) : "Ela informa o que pede e os itens quando o trabalhar conecta.",
    },
    {
      titulo: "Primeiro teste",
      feito: !!ultima,
      detalhe: ultima ? `Rodou ${relativo(ultima.iniciada_em ?? ultima.concluida_em)}: ${ultima.status === "succeeded" ? "concluída" : ultima.status}`
        : <>Execute uma vez, com um item só, pela <Link href={`/automations/${automationId}`} className="text-primary hover:underline">página da automação</Link>.</>,
    },
  ];

  return (
    <div className="space-y-5" data-testid="ligacao">
      {precisaCodigo && <GerarCodigo automationId={automationId} vencido={vencido} gerado={setCodigo} />}
      {mostrarPassos && (
        <PassosNaMaquina chave={chave} codigo={vencido ? null : codigo}
          inscrita={inscrita ? { nome: inscrita.maquina_nome ?? inscrita.nome_informado ?? "máquina", aprovada: inscrita.status === "aprovada",
            inicio: inscrita.inicio ?? null } : null} />
      )}
      <section className="space-y-4 rounded-xl border border-border bg-card p-4 sm:p-5">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h3 className="text-base font-semibold text-titulo">Acompanhamento</h3>
          <span className="text-sm text-muted-foreground">
            {passos.every((p) => p.feito) ? "Tudo certo" : `${passos.filter((p) => p.feito).length} de ${passos.length} · confere sozinho`}
          </span>
        </div>
        <ol aria-label="O que falta para ligar">
          {passos.map((p, n) => {
            const atual = !p.feito && passos.slice(0, n).every((a) => a.feito);
            const ultimo = n === passos.length - 1;
            return (
              <li key={p.titulo} className="relative flex gap-3 pb-5 last:pb-0" data-feito={p.feito ? "sim" : "nao"}>
                {!ultimo && <span aria-hidden className={cn("absolute left-3.5 top-8 -bottom-0 w-px -translate-x-1/2", p.feito ? "bg-success/60" : "bg-border")} />}
                <span className={cn("relative flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-sm font-semibold",
                  p.feito ? "bg-success text-white" : atual ? "bg-primary/15 text-primary ring-2 ring-primary/40" : "bg-muted text-muted-foreground")}>
                  {p.feito ? <Check className="h-4 w-4" /> : atual ? <Loader2 className="h-4 w-4 animate-spin" /> : n + 1}
                </span>
                <div className="min-w-0 pt-0.5">
                  <p className={cn("font-medium", p.feito ? "text-titulo" : atual ? "text-foreground" : "text-muted-foreground")}>
                    {p.titulo}{atual && <span className="ml-2 text-xs font-normal text-primary">aguardando…</span>}
                  </p>
                  <p className="text-sm text-muted-foreground">{p.detalhe}</p>
                </div>
              </li>
            );
          })}
        </ol>
      </section>
    </div>
  );
}

// Até a Fase 2 (SDK servido pelo próprio Portal), o SDK vem do repositório.
// Instala ou atualiza: sem cache, porque a URL é sempre a mesma e o pip reaproveitaria o download antigo. Sem
// --force-reinstall: ele subiria todas as dependências e quebraria as da automação (ex.: cryptography do presidio).
const INSTALAR_SDK = 'python -m pip install --upgrade --no-cache-dir "portal-automacoes-sdk[direto,imagens] @ ' +
  'https://github.com/DiegoHerold/PortalAutoma--o/archive/refs/heads/master.zip#subdirectory=sdk/python"';
const SEM_COMANDO = "‹como a automação é iniciada›";

/*
 * Passo a passo na máquina: cada passo com o comando inteiro e um botão grande de copiar. Os passos
 * se marcam sozinhos: inscrita quando a instância aparece; o trabalhar some quando ela conecta.
 */
function PassosNaMaquina({ chave, codigo, inscrita }: {
  chave: string;
  codigo: CodigoGerado | null;
  inscrita: { nome: string; aprovada: boolean; inicio: string | null } | null;
}) {
  const [inicio, setInicio] = useState("");
  const doYaml = inscrita?.inicio ?? null;
  const trabalhar = `portal-automacoes trabalhar --nome ${chave} --`;
  return (
    <section className="space-y-4 rounded-xl border-2 border-primary/30 bg-card p-4 sm:p-5" data-testid="comandos-da-maquina">
      <div className="space-y-1">
        <h3 className="text-lg font-semibold text-titulo">Agora, na máquina</h3>
        <p className="text-sm text-muted-foreground">
          Abra o <strong className="font-medium text-foreground">PowerShell</strong> na máquina, na pasta da automação, e rode os
          comandos na ordem. Use o botão <strong className="font-medium text-foreground">Copiar comando</strong> e cole com o botão direito.
        </p>
      </div>

      <PassoDaMaquina numero={1} titulo="Instalar ou atualizar o SDK do Portal"
        ajuda="Rode no Python da automação (com a .venv dela ativa). Serve também para atualizar: instala por cima a versão mais nova.">
        <Comando texto={INSTALAR_SDK} testid="comando-sdk" />
      </PassoDaMaquina>

      <PassoDaMaquina numero={2} titulo="Inscrever a máquina" feito={inscrita?.aprovada}
        ajuda={inscrita ? (inscrita.aprovada ? `Feito: ${inscrita.nome} inscrita e aprovada.` : `${inscrita.nome} inscrita, esperando aprovação em Máquinas.`)
          : `Uma vez só. Deve responder "Inscrita e já aprovada".${codigo ? ` O código vale até ${horario(codigo.expira_em)}.` : ""}`}>
        {!inscrita && codigo && <Comando texto={comandosDaMaquina(chave, codigo.codigo, codigo.portal)[0]} testid="comando-inscrever" />}
        {!inscrita && codigo && enderecoLocal(enderecoDoPortal(codigo.portal)) && (
          <p className="text-sm text-warning">
            O Portal está aberto por localhost: na outra máquina, troque localhost pelo IP ou nome desta máquina na rede.
          </p>
        )}
      </PassoDaMaquina>

      <PassoDaMaquina numero={3} titulo="Deixar trabalhando" ultimo
        ajuda="Fica esperando os pedidos do Portal e inicia a automação para cada um. Deixe a janela aberta (ou ponha no Agendador do Windows, ao entrar).">
        {doYaml ? (
          // A inscrição leu o automation.yaml da pasta: o comando já vem completo.
          <>
            <Comando texto={`${trabalhar} ${doYaml}`} testid="comando-trabalhar" />
            <p className="text-sm text-muted-foreground" data-testid="inicio-do-yaml">
              Inicia com <code className="font-mono text-foreground">{doYaml}</code>, do automation.yaml da pasta. Rode na mesma pasta da inscrição.
            </p>
          </>
        ) : (
          <>
            <label className="block space-y-1.5">
              <span className="text-sm font-medium">Como a automação é iniciada nesta máquina</span>
              <Input value={inicio} onChange={(e) => setInicio(e.target.value)} placeholder="Ex.: python -m minha_automacao"
                className="h-10 font-mono text-sm" />
            </label>
            <Comando texto={`${trabalhar} ${inicio.trim() || SEM_COMANDO}`} testid="comando-trabalhar"
              destaque={inicio.trim() ? undefined : SEM_COMANDO} />
            {inscrita && (
              <p className="text-sm text-muted-foreground">
                Com um automation.yaml na pasta da automação, a inscrição traz este comando sozinha.
              </p>
            )}
          </>
        )}
      </PassoDaMaquina>
    </section>
  );
}

function PassoDaMaquina({ numero, titulo, etiqueta, ajuda, feito, ultimo, children }: {
  numero: number; titulo: string; etiqueta?: string; ajuda: string; feito?: boolean; ultimo?: boolean; children?: React.ReactNode;
}) {
  return (
    <div className="relative flex gap-3" data-passo={numero} data-feito={feito ? "sim" : "nao"}>
      {!ultimo && <span aria-hidden className="absolute bottom-[-1rem] left-4 top-9 w-px -translate-x-1/2 bg-border" />}
      <span className={cn("relative flex h-8 w-8 shrink-0 items-center justify-center rounded-full text-sm font-semibold",
        feito ? "bg-success text-white" : "bg-primary text-primary-foreground")}>
        {feito ? <Check className="h-4 w-4" /> : numero}
      </span>
      <div className="min-w-0 flex-1 space-y-2 pt-1">
        <div>
          <p className="flex flex-wrap items-center gap-2 font-semibold text-titulo">
            {titulo}
            {etiqueta && <span className="rounded-full bg-muted px-2 py-0.5 text-xs font-normal text-muted-foreground">{etiqueta}</span>}
          </p>
          <p className={cn("text-sm", feito ? "text-success" : "text-muted-foreground")}>{ajuda}</p>
        </div>
        {children}
      </div>
    </div>
  );
}

/** O comando inteiro (quebra só nos espaços) e, embaixo, o botão de copiar. ``destaque``: trecho a preencher. */
function Comando({ texto, testid, destaque }: { texto: string; testid: string; destaque?: string }) {
  const { toast } = useToast();
  const [copiado, setCopiado] = useState(false);
  const codigoRef = useRef<HTMLElement>(null);
  const antes = destaque ? texto.slice(0, texto.lastIndexOf(destaque)) : texto;

  async function copiar() {
    if (await copiarTexto(texto)) {
      setCopiado(true);
      window.setTimeout(() => setCopiado(false), 2500);
      return;
    }
    // Navegador recusou: deixa o comando selecionado para o Ctrl+C.
    const alvo = codigoRef.current;
    if (alvo) window.getSelection()?.selectAllChildren(alvo);
    toast({ title: "Não consegui copiar sozinho", description: "O comando ficou selecionado: use Ctrl+C.", kind: "warning" });
  }

  return (
    <div className="space-y-2">
      <code ref={codigoRef} data-testid={testid}
        className="block whitespace-pre-wrap break-words rounded-lg border border-border bg-muted/60 px-3 py-2.5 font-mono text-sm leading-relaxed">
        {antes}{destaque && <span className="rounded bg-warning/15 px-1 text-warning">{destaque}</span>}
      </code>
      <Button type="button" variant={copiado ? "outline" : "primary"} onClick={() => void copiar()}
        className={cn("min-w-[11rem]", copiado && "border-success text-success")}>
        {copiado ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {copiado ? "Copiado!" : "Copiar comando"}
      </Button>
    </div>
  );
}

function GerarCodigo({ automationId, vencido, gerado }: { automationId: number; vencido: boolean; gerado: (c: CodigoGerado) => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const maquinas = useApi<{ maquinas: Maquina[] }>("/maquinas");
  const ativas = (Array.isArray(maquinas.data?.maquinas) ? maquinas.data.maquinas : []).filter((m) => m.status === "ativa");
  const [maquina, setMaquina] = useState("");
  const [gerando, setGerando] = useState(false);

  async function gerar() {
    setGerando(true);
    try {
      gerado(await apiRequest<CodigoGerado>(`/automations/${automationId}/instancias-diretas/codigos`,
        { method: "POST", token, body: JSON.stringify({ maquina_id: maquina }) }));
    } catch (err) {
      toast({ title: "Não foi possível gerar o código", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setGerando(false);
    }
  }

  return (
    <div className="space-y-2" data-testid="gerar-codigo">
      <p className="font-medium">{vencido ? "O código venceu. Gere outro:" : "Em qual máquina ela vai rodar?"}</p>
      <div className="flex flex-wrap gap-2">
        <Select aria-label="Máquina" value={maquina} onChange={(e) => setMaquina(e.target.value)} className="h-11 min-w-[14rem] flex-1 text-base">
          <option value="">Escolha a máquina…</option>
          {ativas.map((m) => <option key={m.id} value={m.id}>{m.nome}</option>)}
        </Select>
        <Button onClick={() => void gerar()} disabled={!maquina || gerando}><PlugZap className="h-4 w-4" /> Gerar código</Button>
      </div>
      {maquinas.data && ativas.length === 0 && (
        <p className="text-sm text-muted-foreground">Nenhuma máquina cadastrada. Cadastre em <Link href="/maquinas" className="text-primary hover:underline">Máquinas</Link>.</p>
      )}
    </div>
  );
}
