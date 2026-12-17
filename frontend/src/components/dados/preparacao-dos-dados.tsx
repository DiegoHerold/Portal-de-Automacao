"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import {
  AlertTriangle, Check, CheckCircle2, Clock, Database, FileUp, HardDrive, Loader2, Monitor, PackageCheck, PackageOpen, Send, Server, WifiOff, X, XCircle,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Field, Input, Label, Select } from "@/components/ui/input";
import { useAuth } from "@/hooks/use-auth";
import {
  NOMES_DAS_OPERACOES,
  NOMES_DOS_ESTADOS,
  definirPreparacao,
  enviarDump,
  formatoDoDump,
  removerPreparacao,
  tamanho,
  tentarPreparacao,
  type CandidataDosDados,
  type CodigoDaEspera,
  type DadosDaAutomacao,
  type EnvioDeDump,
  type PreparacaoDosDados as Preparacao,
} from "@/lib/dados";
import { relativo } from "@/lib/fila";
import { esquecer } from "@/lib/memoria-da-sessao";
import { cn, formatDateTime } from "@/lib/utils";
import { montarZip } from "@/lib/zip-sem-compressao";

/*
 * Preparação inicial dos dados (ADR-073, 12/12/2026): no passo "Dados" do assistente de publicação e na aba Dados.
 * A pessoa escolhe a máquina que fica com os dados e como prepará-los antes de a versão chegar lá; quando ela fica
 * instalada, o Portal inicia a operação de sempre (o Agent confere e restaura; o Portal só coordena) e esta tela mostra
 * os passos reais. O dump se escolhe ou arrasta aqui (ADR-075, 15/12/2026): sobe cifrado, a máquina baixa, confere e
 * restaura, e o Portal apaga o arquivo; ou, se já está na máquina (ou numa pasta de rede), informa-se o caminho. Com os
 * dados já preparados (atualização), não há o que escolher: nada é restaurado.
 * 16/12/2026: uma trilha de três passos no alto (Máquina, Dados, Preparação); a máquina se escolhe num cartão que diz
 * se ela está conectada e se a versão já chegou lá (escolhida uma pronta, a preparação começa na hora); o motivo real
 * da espera aparece em destaque, com o que fazer; o andamento tem a barra dos passos feitos.
 * ADR-078 (16/12/2026): no assistente (`noAssistente`), a etapa Dados termina quando o dump chega ao Portal: as empresas
 * já entram no cadastro e a restauração na máquina acontece sozinha no passo Enviar e preparar nas máquinas, onde
 * aparece o andamento (`DadosNaMaquina`). Aqui não há espera nem "Tentar agora".
 */

const TIPOS: { valor: Preparacao["tipo"]; titulo: string; texto: string }[] = [
  { valor: "inicializar", titulo: "Banco novo, ou adotar o que já está na máquina",
    texto: "Cria o banco vazio; se a pasta de dados já tem os bancos, adota (grava a identidade dentro deles). Não apaga nada." },
  { valor: "importar", titulo: "Importar os dados (dump)",
    texto: "Escolha ou arraste os bancos (ou informe o caminho, se já estão na máquina). O Agent confere e restaura." },
  { valor: "restaurar", titulo: "Restaurar um backup",
    texto: "Um backup que o Portal Biason já registrou para esta automação." },
];
const DA_PREPARACAO = new Set(["inicializar", "importar", "restaurar"]);

export function PreparacaoDosDados({ id, d, podeMudar, trocar, noAssistente = false }: {
  id: string; d: DadosDaAutomacao; podeMudar: boolean; trocar: (novo: DadosDaAutomacao | undefined) => void;
  /** No assistente de publicação: a etapa termina com o dump recebido; a restauração aparece no envio às máquinas. */
  noAssistente?: boolean;
}) {
  const { token } = useAuth();
  const principal = d.maquinas.find((m) => m.papel === "principal") ?? null;
  const prontos = Boolean(principal && (principal.validacao === "ok" || principal.dados_presentes));
  const [editando, setEditando] = useState(false);
  const [maquina, setMaquina] = useState(d.preparacao?.maquina_id ?? principal?.id ?? "");
  // O foco é importar (15/12/2026): banco novo e backup ficam em "Outras formas de preparar".
  const [tipo, setTipo] = useState<Preparacao["tipo"]>(d.preparacao?.tipo ?? "importar");
  const [caminho, setCaminho] = useState(d.preparacao?.caminho ?? "");
  const [backup, setBackup] = useState(d.preparacao?.backup_id ?? "");
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  const [modoDoDump, setModoDoDump] = useState<"arquivo" | "caminho">(d.preparacao?.caminho ? "caminho" : "arquivo");
  useEffect(() => { if (!maquina && principal) setMaquina(principal.id); }, [principal, maquina]);

  if (!d.declaracao) return null;
  const operacao = d.operacoes.find((o) => DA_PREPARACAO.has(o.tipo));
  const tecnologia = d.declaracao.tecnologia;

  if (d.declaracao.tipo === "banco_externo") {
    return (
      <Cartao icone={Server} titulo="Banco externo">
        <p className="text-base">
          Os dados ficam no servidor do banco ({tecnologia ?? "tecnologia declarada"}). As máquinas usam a conexão das variáveis e do
          segredo da etapa ENV e segredos; não há banco a preparar nas máquinas.
        </p>
      </Cartao>
    );
  }

  async function salvar(extra?: { envio_id?: string }) {
    setSalvando(true);
    setErro(null);
    try {
      trocar(await definirPreparacao(token, id, { maquina_id: maquina, tipo,
        ...(tipo === "importar" ? (extra?.envio_id ? { envio_id: extra.envio_id } : { caminho: caminho.trim() }) : {}),
        ...(tipo === "restaurar" ? { backup_id: backup } : {}) }));
      setEditando(false);
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível salvar.");
    } finally {
      setSalvando(false);
    }
  }

  // Enviado o dump: salva a escolha, e as empresas do empresas.db já entram no cadastro (ADR-078). A lista de itens que
  // a sessão guardou fica velha: esquece, para o Executar ler a nova.
  async function enviado(envio: EnvioDeDump) {
    await salvar({ envio_id: envio.id });
    esquecer(`/automations/${id}/itens`);
  }

  async function tentar() {
    setSalvando(true);
    setErro(null);
    try {
      trocar(await tentarPreparacao(token, id));
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível tentar agora.");
    } finally {
      setSalvando(false);
    }
  }

  async function desfazer() {
    setSalvando(true);
    try {
      trocar(await removerPreparacao(token, id));
    } finally {
      setSalvando(false);
    }
  }

  const escolhida = d.preparacao;
  const formulario = podeMudar && !prontos && (editando || !escolhida) && !(operacao && operacao.estado === "em_andamento");
  // A trilha: a máquina, os dados (o dump ou outra forma) e a preparação na máquina.
  const andando = operacao && ["em_andamento", "recuperando"].includes(operacao.estado);
  const falhou = Boolean(escolhida?.erro) || (operacao && ["falhou", "cancelada"].includes(operacao.estado) && !prontos);
  const trilha: EstadoDaTrilha[] = prontos ? ["feito", "feito", "feito"]
    : andando ? ["feito", "feito", "atual"]
    : escolhida && !editando ? ["feito", "feito", falhou ? "erro" : noAssistente ? "no_envio" : "esperando"]
    : [maquina ? "feito" : "atual", maquina ? "atual" : "falta", falhou ? "erro" : noAssistente ? "no_envio" : "falta"];
  return (
    <Cartao icone={Database} titulo="Banco de dados da automação" testid="preparacao">
      <p className="text-sm text-muted-foreground">
        {d.declaracao.tipo === "banco_local" ? "Banco local" : d.declaracao.tipo} {tecnologia ? `(${tecnologia})` : ""}
        {d.declaracao.arquivos.length ? `: ${d.declaracao.arquivos.join(", ")}` : ""}. Os arquivos ficam na pasta de dados da automação na
        máquina principal; o Portal guarda só o registro.
      </p>
      <Trilha estados={trilha} />

      {prontos && principal ? (
        <p className="flex items-start gap-2 rounded-lg border border-success/40 bg-success/10 p-3 text-base" data-testid="dados-prontos">
          <CheckCircle2 className="mt-0.5 h-5 w-5 shrink-0 text-success" aria-hidden />
          Os dados já estão na principal ({principal.nome}). Numa versão nova eles continuam lá: nada é restaurado sozinho.
        </p>
      ) : escolhida && !editando ? (
        <div className="space-y-3 rounded-lg border border-border p-4" data-testid="preparacao-escolhida">
          <p className="flex flex-wrap items-baseline gap-x-2 text-base">
            <span><b>{TIPOS.find((t) => t.valor === escolhida.tipo)?.titulo}</b> em <b>{escolhida.maquina_nome}</b>.</span>
            {escolhida.escolhida_em && <span className="text-sm text-muted-foreground">Escolhida {relativo(escolhida.escolhida_em)}.</span>}
          </p>
          {escolhida.caminho && <Dump caminho={escolhida.caminho} tecnologia={tecnologia} />}
          {escolhida.envio_nome && (
            <p className="flex flex-wrap items-center gap-2 text-sm" data-testid="dump-enviado">
              <FileUp className="h-4 w-4 text-muted-foreground" aria-hidden />
              <span className="font-mono">{escolhida.envio_nome}</span>
              {escolhida.envio_tamanho != null && <Badge tone="neutral">{tamanho(escolhida.envio_tamanho)}</Badge>}
              <span className="text-muted-foreground">Fica cifrado no Portal até a máquina restaurar; depois é apagado.</span>
            </p>
          )}
          {escolhida.cadastro && <CadastroDaEscolha id={id} cadastro={escolhida.cadastro} />}
          {escolhida.erro ? (
            <p role="alert" className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive"
              data-testid="erro-da-preparacao">
              <XCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden /> <span>{escolhida.erro} Corrija e clique em Tentar agora, ou troque a escolha.</span>
            </p>
          ) : noAssistente ? (
            <p className="flex items-start gap-2 rounded-lg border border-success/40 bg-success/10 p-3 text-sm" role="status" data-testid="dados-recebidos">
              <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-success" aria-hidden />
              <span>
                <b>Dados recebidos.</b> A restauração em <b>{escolhida.maquina_nome}</b> acontece sozinha em <b>Assinar e instalar › Enviar e
                preparar nas máquinas</b>: a máquina recebe a versão, restaura e valida os dados, e só então fica pronta para executar. Não precisa
                voltar aqui.
              </span>
            </p>
          ) : (
            <Espera codigo={escolhida.espera_codigo ?? null} texto={escolhida.espera ?? null} id={id} />
          )}
          {erro && !editando && <p role="alert" className="text-sm text-destructive">{erro}</p>}
          {podeMudar && (
            <div className="flex gap-2 pt-1">
              {(!noAssistente || escolhida.erro) && (
                <Button size="sm" onClick={() => void tentar()} disabled={salvando} data-testid="tentar-preparacao">Tentar agora</Button>
              )}
              <Button size="sm" variant="outline" onClick={() => setEditando(true)} disabled={salvando}>Trocar</Button>
              <Button size="sm" variant="ghost" onClick={() => void desfazer()} disabled={salvando}>Desfazer a escolha</Button>
            </div>
          )}
        </div>
      ) : null}

      {prontos && !operacao?.cadastro && (
        <p className="text-sm text-muted-foreground" data-testid="cadastro-do-banco">
          As empresas para escolher ao executar ficam no cadastro do Portal:{" "}
          <Link className="font-medium underline" href={`/automations/${id}/itens`}>ver na aba Itens</Link>.
        </p>
      )}

      {formulario && (
        <div className="space-y-5">
          <EscolhaDaMaquina candidatas={d.candidatas ?? []} escolhida={maquina} onEscolher={setMaquina} versao={d.versao?.versao ?? null}
            principal={principal ? { id: principal.id, nome: principal.nome } : null} />

          {tipo === "importar" ? (
            <div className="space-y-3" data-testid="importar-dados">
              {modoDoDump === "arquivo" ? (
                <ImportarBancos id={id} arquivos={d.declaracao.arquivos} tecnologia={tecnologia} desabilitado={!maquina || salvando}
                  onEnviado={(e) => void enviado(e)} />
              ) : (
                <div className="space-y-3 rounded-xl border border-border p-4">
                  <Field>
                    <Label htmlFor="prep-caminho">Onde está o dump na máquina</Label>
                    <Input id="prep-caminho" value={caminho} onChange={(e) => setCaminho(e.target.value)} spellCheck={false}
                      placeholder="C:\Dumps\folha  (pasta com dados\empresas.db...)  ou  C:\Dumps\folha.zip" data-testid="prep-caminho" />
                    {caminho.trim() && <Dump caminho={caminho.trim()} tecnologia={tecnologia} />}
                  </Field>
                  <div className="flex justify-end">
                    <Button onClick={() => void salvar()} disabled={salvando || !maquina || !caminho.trim()} data-testid="prep-salvar">
                      {salvando ? "Salvando…" : "Salvar a escolha"}
                    </Button>
                  </div>
                </div>
              )}
              <button type="button" className="text-sm font-medium text-primary underline-offset-4 hover:underline" data-testid={modoDoDump === "arquivo" ? "dump-caminho" : "dump-arquivo"}
                onClick={() => setModoDoDump(modoDoDump === "arquivo" ? "caminho" : "arquivo")}>
                {modoDoDump === "arquivo" ? "Os arquivos já estão na máquina? Informe o caminho" : "Escolher ou arrastar os arquivos daqui"}
              </button>
            </div>
          ) : (
            <div className="space-y-3 rounded-xl border border-border p-4">
              <p className="text-base">{TIPOS.find((t) => t.valor === tipo)?.texto}</p>
              {tipo === "restaurar" && (
                <Field>
                  <Label htmlFor="prep-backup">Backup</Label>
                  <Select id="prep-backup" value={backup} onChange={(e) => setBackup(e.target.value)}>
                    <option value="">Escolha o backup</option>
                    {d.backups.map((b) => (
                      <option key={b.id} value={b.id}>{formatDateTime(b.criado_em)} · {b.maquina_nome ?? "?"} · {tamanho(b.tamanho)}</option>
                    ))}
                  </Select>
                </Field>
              )}
              <div className="flex justify-end">
                <Button onClick={() => void salvar()} data-testid="prep-salvar" disabled={salvando || !maquina || (tipo === "restaurar" && !backup)}>
                  {salvando ? "Salvando…" : "Salvar a escolha"}
                </Button>
              </div>
            </div>
          )}

          <details className="rounded-lg border border-border px-4 py-2" data-testid="outras-formas" open={tipo !== "importar"}>
            <summary className="cursor-pointer text-sm font-medium text-muted-foreground">Outras formas de preparar</summary>
            <fieldset className="mt-3 space-y-2 pb-2">
              <legend className="sr-only">Como preparar</legend>
              {TIPOS.filter((t) => t.valor !== "restaurar" || d.backups.length > 0).map((t) => (
                <label key={t.valor} className={cn("flex cursor-pointer gap-3 rounded-lg border p-3",
                  tipo === t.valor ? "border-primary bg-primary/5" : "border-border")}>
                  <input type="radio" name="prep-tipo" className="mt-1 h-4 w-4" checked={tipo === t.valor} onChange={() => setTipo(t.valor)}
                    data-testid={`prep-${t.valor}`} />
                  <span className="space-y-0.5">
                    <span className="block text-base font-medium">{t.titulo}</span>
                    <span className="block text-sm text-muted-foreground">{t.texto}</span>
                  </span>
                </label>
              ))}
            </fieldset>
          </details>
          {editando && <div className="flex justify-end"><Button variant="ghost" onClick={() => setEditando(false)}>Cancelar</Button></div>}
        </div>
      )}
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}

      {/* Com uma escolha nova esperando, a operação antiga (já terminada) sairia do assunto: só a em andamento aparece. */}
      {operacao && (!escolhida || editando || andando) && <Andamento id={id} operacao={operacao} />}
      {!prontos && (d.declaracao.capacidades?.replicacao || d.maquinas.length > 1) && (
        <p className="text-sm text-muted-foreground">
          Outras máquinas podem usar o banco da principal pela rede ou ter uma cópia: escolha na aba Dados depois que a versão chegar a elas.
        </p>
      )}
    </Cartao>
  );
}

/**
 * Importar os bancos (15/12/2026): a lista do que a automação guarda (``persistencia.arquivos``), um lugar para soltar ou
 * escolher um ou mais arquivos de uma vez (cada um vai para o declarado de mesmo nome) e um botão. A tela empacota num
 * .zip com os caminhos declarados e sobe como um envio só; o banco que não vier fica o da máquina (ou nasce vazio).
 */
export function ImportarBancos({ id, arquivos, tecnologia, desabilitado, onEnviado, rotulo = "Enviar e salvar" }: {
  id: string; arquivos: string[]; tecnologia: string | null; desabilitado: boolean;
  onEnviado: (envio: EnvioDeDump) => void | Promise<void>; rotulo?: string;
}) {
  const { token } = useAuth();
  const entrada = useRef<HTMLInputElement>(null);
  const cancelar = useRef<AbortController | null>(null);
  const declarados = arquivos.filter((a) => !a.endsWith("/"));
  const [escolhidos, setEscolhidos] = useState<Record<string, File>>({});
  const [fora, setFora] = useState<string[]>([]);
  const [recebido, setRecebido] = useState(0);
  const [total, setTotal] = useState(0);
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const [sobre, setSobre] = useState(false);
  useEffect(() => () => cancelar.current?.abort(), []);
  const nome = (caminho: string) => caminho.split("/").pop() ?? caminho;

  function receber(lista: FileList | File[]) {
    const novos = { ...escolhidos };
    const semLugar: string[] = [];
    for (const arquivo of Array.from(lista)) {
      const alvo = declarados.find((c) => nome(c).toLowerCase() === arquivo.name.toLowerCase()) ?? (declarados.length === 1 ? declarados[0] : undefined);
      if (alvo) novos[alvo] = arquivo;
      else semLugar.push(arquivo.name);
    }
    setEscolhidos(novos);
    setFora(semLugar);
    setErro(null);
  }

  async function enviar() {
    if (!token) return;
    const entradas = Object.entries(escolhidos).map(([caminho, arquivo]) => ({ caminho, arquivo }));
    if (!entradas.length) return;
    cancelar.current?.abort();
    const controle = new AbortController();
    cancelar.current = controle;
    setEnviando(true);
    setErro(null);
    setRecebido(0);
    try {
      const zip = await montarZip(entradas);
      setTotal(zip.tamanho);
      const arquivo = new File([zip.blob], "dados.zip", { type: "application/zip" });
      await onEnviado(await enviarDump(token, id, arquivo, setRecebido, controle.signal));
    } catch (e) {
      if (!controle.signal.aborted) setErro(e instanceof Error ? e.message : "Não deu para enviar os arquivos.");
    } finally {
      if (cancelar.current === controle) setEnviando(false);
    }
  }

  const quantos = Object.keys(escolhidos).length;
  const pct = total > 0 ? Math.min(100, Math.floor((recebido / total) * 100)) : 0;
  return (
    <div className="space-y-4 rounded-xl border border-primary/30 bg-primary/5 p-5" data-testid="importar-bancos">
      <div className="space-y-1">
        <p className="titulo-condensado text-xl">Importar os dados</p>
        <p className="text-sm text-muted-foreground">
          {declarados.length === 1 ? "Esta automação guarda 1 arquivo." : `Esta automação guarda ${declarados.length} arquivos.`} Solte ou escolha
          um ou mais de uma vez: cada um vai para o de mesmo nome. Sobem cifrados; a máquina confere e restaura, e o Portal apaga depois.
          As empresas do empresas.db entram no cadastro do Portal assim que o envio termina; a máquina restaura no envio da versão.
        </p>
      </div>
      <ul className="space-y-2" data-testid="bancos-declarados">
        {declarados.map((caminho) => {
          const arquivo = escolhidos[caminho];
          return (
            <li key={caminho} className="flex flex-wrap items-center gap-3 rounded-lg border border-border bg-background/60 px-3 py-2" data-caminho={caminho}
              data-escolhido={arquivo ? "sim" : "nao"}>
              {arquivo ? <CheckCircle2 className="h-5 w-5 text-success" aria-hidden /> : <Database className="h-5 w-5 text-muted-foreground" aria-hidden />}
              <span className="font-mono text-sm">{caminho}</span>
              <span className="min-w-0 flex-1 text-sm text-muted-foreground">
                {arquivo ? `${arquivo.name} · ${tamanho(arquivo.size)}` : "não escolhido: fica o da máquina (ou nasce vazio)"}
              </span>
              {arquivo && !enviando && (
                <Button size="sm" variant="ghost" onClick={() => setEscolhidos(({ [caminho]: _, ...resto }) => resto)}>Tirar</Button>
              )}
            </li>
          );
        })}
      </ul>
      <div onDragOver={(e) => { e.preventDefault(); setSobre(true); }} onDragLeave={() => setSobre(false)}
        onDrop={(e) => { e.preventDefault(); setSobre(false); if (e.dataTransfer.files?.length) receber(e.dataTransfer.files); }}
        className={cn("flex flex-wrap items-center gap-4 rounded-lg border-2 border-dashed p-5", sobre ? "border-primary bg-primary/10" : "border-border")}
        data-testid="soltar-dump">
        <FileUp className="h-7 w-7 text-muted-foreground" aria-hidden />
        <p className="min-w-0 flex-1 text-base">Arraste os arquivos aqui{tecnologia ? ` (${tecnologia})` : ""}</p>
        <input ref={entrada} type="file" multiple className="sr-only" data-testid="arquivo-do-dump"
          onChange={(e) => { if (e.target.files?.length) receber(e.target.files); e.target.value = ""; }} />
        <Button type="button" variant="outline" onClick={() => entrada.current?.click()} disabled={enviando}>Escolher arquivos</Button>
      </div>
      {fora.length > 0 && (
        <p role="alert" className="text-sm text-warning" data-testid="arquivos-fora">
          Não são arquivos desta automação (ficaram de fora): {fora.join(", ")}. Os nomes esperados: {declarados.map(nome).join(", ")}.
        </p>
      )}
      {enviando && (
        <div className="space-y-1" data-testid="progresso-do-dump">
          <progress aria-label="Envio dos dados" value={pct} max={100}
            className="block h-2 w-full overflow-hidden rounded-full bg-muted [&::-webkit-progress-bar]:bg-muted [&::-webkit-progress-value]:rounded-full [&::-webkit-progress-value]:bg-primary" />
          <p className="text-sm text-muted-foreground">{total && recebido >= total ? "Conferindo no Portal…" : `${pct}% · ${tamanho(recebido)} de ${tamanho(total)}`}</p>
        </div>
      )}
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      <div className="flex flex-wrap items-center justify-end gap-3">
        {desabilitado && !enviando && <span className="text-sm text-muted-foreground">Escolha a máquina primeiro.</span>}
        <Button size="lg" onClick={() => void enviar()} disabled={!quantos || desabilitado || enviando} data-testid="prep-enviar">
          {enviando ? <Loader2 className="h-4 w-4 animate-spin" /> : <FileUp className="h-4 w-4" />}
          {quantos ? ` ${rotulo} (${quantos} ${quantos === 1 ? "arquivo" : "arquivos"})` : ` ${rotulo}`}
        </Button>
      </div>
    </div>
  );
}

function Dump({ caminho, tecnologia }: { caminho: string; tecnologia: string | null }) {
  const { formato, compativel } = formatoDoDump(caminho, tecnologia);
  return (
    <p className="flex flex-wrap items-center gap-2 text-sm" data-testid="dump">
      <HardDrive className="h-4 w-4 text-muted-foreground" aria-hidden />
      <span className="font-mono">{caminho}</span>
      <Badge tone="neutral">{formato}</Badge>
      {compativel === true && <Badge tone="success">combina com {tecnologia}</Badge>}
      {compativel === false && <Badge tone="warning">não parece {tecnologia}</Badge>}
      <span className="text-muted-foreground">O tamanho e a integridade o Agent confere na máquina, antes de restaurar.</span>
    </p>
  );
}

export function Andamento({ id, operacao }: { id: string; operacao: DadosDaAutomacao["operacoes"][number] }) {
  const passos = operacao.passos.filter((p) => !p.recuperacao || p.estado !== "pendente");
  const feitos = passos.filter((p) => ["concluido", "pulado"].includes(p.estado)).length;
  const andando = ["em_andamento", "recuperando"].includes(operacao.estado);
  const atual = passos.find((p) => !["concluido", "pulado", "pendente", "falhou", "recusado"].includes(p.estado));
  const terminou = operacao.estado === "concluida";
  const deuErro = ["falhou", "cancelada"].includes(operacao.estado);
  return (
    <div className={cn("space-y-3 rounded-lg border p-4", terminou ? "border-success/40" : deuErro ? "border-destructive/30" : "border-border")}
      data-testid="andamento-da-preparacao" data-estado={operacao.estado}>
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <p className="text-sm font-medium">
          {NOMES_DAS_OPERACOES[operacao.tipo] ?? operacao.tipo}{operacao.automatica ? " (pela escolha)" : ""}:{" "}
          {NOMES_DOS_ESTADOS[operacao.estado] ?? operacao.estado}
        </p>
        <span className="tabular text-sm text-muted-foreground">
          {passos.length ? `${feitos} de ${passos.length} passos` : ""}
          {andando && operacao.atualizada_em ? ` · último aviso ${relativo(operacao.atualizada_em)}` : ""}
        </span>
      </div>
      {passos.length > 0 && (
        <div className="h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={passos.length}
          aria-valuenow={feitos} aria-label="Passos da preparação feitos">
          <div className={cn("h-full rounded-full transition-[width] duration-500", deuErro ? "bg-destructive" : terminou ? "bg-success" : "bg-primary")}
            style={{ width: `${(feitos / passos.length) * 100}%` }} />
        </div>
      )}
      <ol className="space-y-1">
        {passos.map((p) => (
          <li key={p.chave} className={cn("flex items-center gap-2 rounded-md px-1 text-sm", p === atual && "bg-primary/5 font-medium")}>
            {p.estado === "concluido" ? <CheckCircle2 className="h-4 w-4 text-success" aria-hidden />
              : p.estado === "falhou" || p.estado === "recusado" ? <XCircle className="h-4 w-4 text-destructive" aria-hidden />
              : p.estado === "pendente" || p.estado === "pulado" ? <span className="h-4 w-4 rounded-full border border-border" aria-hidden />
              : <Loader2 className="h-4 w-4 animate-spin text-primary motion-reduce:animate-none" aria-hidden />}
            <span>{p.titulo}</span>
            {p.detalhe && <span className="text-muted-foreground">· {p.detalhe}</span>}
            {p.estado === "pulado" && <span className="text-muted-foreground">· pulado</span>}
          </li>
        ))}
      </ol>
      {operacao.erro && <p role="alert" className="text-sm text-destructive">{operacao.erro}</p>}
      {deuErro && (
        <p className="text-sm text-muted-foreground">
          Os dados da máquina não mudaram sem um backup de proteção antes. Para tentar de novo, escolha outra vez acima ou use a{" "}
          <Link className="font-medium underline" href={`/automations/${id}#dados`}>aba Dados</Link>.
        </p>
      )}
      <CadastroDaOperacao id={id} operacao={operacao} />
    </div>
  );
}

type EstadoDaTrilha = "feito" | "atual" | "esperando" | "erro" | "falta" | "no_envio";
const PASSOS_DA_TRILHA = ["Máquina", "Dados", "Preparação na máquina"];

/** Onde a preparação está: a máquina, os dados (o dump ou outra forma) e a preparação na máquina. */
function Trilha({ estados }: { estados: EstadoDaTrilha[] }) {
  return (
    <ol className="flex flex-wrap items-center gap-2 text-sm" aria-label="Passos dos dados" data-testid="trilha-dos-dados">
      {PASSOS_DA_TRILHA.map((nome, i) => {
        const e = estados[i];
        return (
          <li key={nome} className="flex items-center gap-2" data-estado={e} aria-current={e === "atual" || e === "esperando" ? "step" : undefined}>
            <span className={cn("flex h-6 w-6 items-center justify-center rounded-full text-xs font-semibold",
              e === "feito" ? "bg-success/15 text-success" : e === "erro" ? "bg-destructive/15 text-destructive"
                : e === "esperando" ? "bg-warning/15 text-warning" : e === "atual" ? "bg-primary text-primary-foreground" : "bg-muted text-muted-foreground")}
              aria-hidden>
              {e === "feito" ? <Check className="h-3.5 w-3.5" /> : e === "erro" ? <X className="h-3.5 w-3.5" />
                : e === "esperando" ? <Clock className="h-3.5 w-3.5" /> : i + 1}
            </span>
            <span className={e === "atual" || e === "esperando" ? "font-medium text-foreground" : e === "feito" ? "text-foreground" : "text-muted-foreground"}>
              {nome}{e === "esperando" ? " · esperando" : e === "no_envio" ? " · no envio às máquinas" : ""}
            </span>
            {i < PASSOS_DA_TRILHA.length - 1 && <span className={cn("h-px w-6", e === "feito" ? "bg-success/50" : "bg-border")} aria-hidden />}
          </li>
        );
      })}
    </ol>
  );
}

const ESPERAS: Record<CodigoDaEspera, { titulo: string; dica: string; icone: typeof Clock }> = {
  desconectada: { titulo: "A máquina está desconectada", icone: WifiOff,
    dica: "Abra o Portal Biason nessa máquina e confira se ele está conectado ao Portal. A preparação começa sozinha quando ela voltar." },
  instalando: { titulo: "Esperando a versão chegar à máquina", icone: PackageOpen,
    dica: "A máquina está baixando e preparando a versão. Acompanhe em Assinar e instalar; a preparação começa sozinha quando chegar à configuração." },
  sem_versao: { titulo: "A versão ainda não foi para essa máquina", icone: Send,
    dica: "Assine e envie a versão para ela em Assinar e instalar: a preparação começa quando a versão estiver instalada." },
  nao_enviada: { titulo: "A versão ainda não foi para essa máquina", icone: Send,
    dica: "Assine e envie a versão para ela em Assinar e instalar: a preparação começa quando a versão estiver instalada." },
  outra_operacao: { titulo: "Outra operação nos dados está aberta", icone: Clock,
    dica: "A preparação começa quando ela terminar. Se estiver parada há muito tempo, cancele na aba Dados." },
  falha: { titulo: "A última tentativa não começou", icone: AlertTriangle,
    dica: "O Portal tenta de novo sozinho em poucos segundos; se continuar, o motivo fica no registro do servidor (dados)." },
  nao_principal: { titulo: "Essa máquina não é a principal dos dados", icone: AlertTriangle,
    dica: "Troque a escolha para a principal, ou troque a principal na aba Dados." },
};

/** O motivo real da espera, em destaque, com o que fazer (o texto vem do Portal). */
export function Espera({ codigo, texto, id }: { codigo: CodigoDaEspera | null; texto: string | null; id: string }) {
  const meta = codigo ? ESPERAS[codigo] : null;
  const Icone = meta?.icone ?? Loader2;
  return (
    <div className={cn("flex items-start gap-3 rounded-lg border p-3", meta ? "border-warning/40 bg-warning/5" : "border-primary/30 bg-primary/5")}
      role="status" data-testid="espera-da-preparacao" data-codigo={codigo ?? "comecando"}>
      <Icone className={cn("mt-0.5 h-5 w-5 shrink-0", meta ? "text-warning" : "animate-spin text-primary motion-reduce:animate-none")} aria-hidden />
      <div className="min-w-0 space-y-1">
        <p className="text-base font-medium text-foreground">{meta?.titulo ?? "Começando"}</p>
        <p className="text-sm text-foreground/90">{texto ? `Esperando: ${texto}` : "Começando: o Portal está pedindo à máquina para restaurar e validar agora."}</p>
        {meta && <p className="text-sm text-muted-foreground">{meta.dica}</p>}
        {codigo === "outra_operacao" && (
          <Link className="text-sm font-medium text-primary underline-offset-4 hover:underline" href={`/automations/${id}#dados`}>Abrir a aba Dados</Link>
        )}
      </div>
    </div>
  );
}

/** A máquina que fica com os dados: um cartão por máquina, com a conexão e se a versão já chegou lá. */
function EscolhaDaMaquina({ candidatas, escolhida, onEscolher, versao, principal }: {
  candidatas: CandidataDosDados[]; escolhida: string; onEscolher: (id: string) => void; versao: string | null;
  principal: { id: string; nome: string } | null;
}) {
  return (
    <fieldset className="space-y-2" data-testid="prep-maquina">
      <legend className="text-sm font-medium text-titulo">Máquina que fica com os dados</legend>
      {candidatas.length === 0 ? (
        <p className="rounded-lg border border-dashed border-border p-4 text-sm text-muted-foreground">
          Nenhuma máquina com o Portal Biason aprovado. Aprove uma em Agents e volte aqui.
        </p>
      ) : (
        <div className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3" role="radiogroup">
          {candidatas.map((m) => {
            const marcada = escolhida === m.id;
            const travada = Boolean(principal && principal.id !== m.id);
            const situacao = m.pronta_para_dados ? { texto: `v${m.versao} instalada: começa na hora`, icone: PackageCheck, tom: "text-success" }
              : m.versao ? { texto: `v${m.versao} a caminho: começa quando chegar`, icone: PackageOpen, tom: "text-muted-foreground" }
              : { texto: versao ? `sem a v${versao} ainda: envie em Assinar e instalar` : "sem a versão ainda", icone: Send, tom: "text-muted-foreground" };
            return (
              <label key={m.id} data-maquina={m.id} className={cn("flex cursor-pointer items-start gap-3 rounded-lg border p-3 transition-colors",
                marcada ? "border-primary bg-primary/5 ring-1 ring-primary/30" : "border-border hover:border-primary/50",
                travada && "cursor-not-allowed opacity-60")}>
                <input type="radio" name="prep-maquina" className="mt-1 h-4 w-4 accent-primary" checked={marcada} disabled={travada}
                  onChange={() => onEscolher(m.id)} aria-label={m.nome} />
                <span className="min-w-0 flex-1 space-y-1">
                  <span className="flex items-center gap-2">
                    <Monitor className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden />
                    <span className="truncate text-base font-medium text-foreground">{m.nome}</span>
                    {principal?.id === m.id && <Badge tone="info">principal</Badge>}
                  </span>
                  <span className={cn("flex items-center gap-1.5 text-xs", m.conectada ? "text-success" : "text-warning")}>
                    {m.conectada ? <span className="h-2 w-2 rounded-full bg-success" aria-hidden /> : <WifiOff className="h-3.5 w-3.5" aria-hidden />}
                    {m.conectada ? "conectada" : "desconectada: espera ela voltar"}
                  </span>
                  <span className={cn("flex items-center gap-1.5 text-xs", situacao.tom)}>
                    <situacao.icone className="h-3.5 w-3.5 shrink-0" aria-hidden /> {situacao.texto}
                  </span>
                </span>
              </label>
            );
          })}
        </div>
      )}
      {principal && <p className="text-sm text-muted-foreground">A principal já é {principal.nome}; para trocar, use a aba Dados.</p>}
    </fieldset>
  );
}

/** ADR-078: as empresas que entraram no cadastro do Portal já na escolha do dump. */
function CadastroDaEscolha({ id, cadastro }: { id: string; cadastro: NonNullable<Preparacao["cadastro"]> }) {
  if ("erro" in cadastro) {
    return (
      <p role="alert" className="rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm" data-testid="cadastro-da-escolha">
        As empresas não foram para o cadastro do Portal: {cadastro.erro}{" "}
        <Link className="font-medium underline" href={`/automations/${id}/itens`}>Ver na aba Itens</Link>
      </p>
    );
  }
  return (
    <p className="flex flex-wrap items-center gap-2 text-sm" data-testid="cadastro-da-escolha">
      <CheckCircle2 className="h-4 w-4 text-success" aria-hidden />
      Empresas no cadastro do Portal: {cadastro.criados} nova(s), {cadastro.alterados} alterada(s), {cadastro.iguais} igual(is).
    </p>
  );
}

/**
 * Os dados de uma máquina, na linha dela em "Enviar e preparar nas máquinas" (ADR-078; 17/12/2026: por máquina). Na
 * principal: o porquê da espera, o andamento (gerar backup, restaurar, validar) e o fim. Nas outras: que ela não fica
 * com os dados. Enquanto nada segura a importação escolhida e ela ainda não começou, a tela pede ao Portal para começar
 * (o mesmo caminho de "Tentar agora"), sem clique, de poucos em poucos segundos.
 */
export function DadosDaMaquina({ id, d, machineId, trocar }: {
  id: string; d: DadosDaAutomacao; machineId: string; trocar: (novo: DadosDaAutomacao | undefined) => void;
}) {
  const { token } = useAuth();
  const [tentando, setTentando] = useState(false);
  const principal = d.maquinas.find((m) => m.papel === "principal") ?? null;
  const escolhida = d.preparacao;
  const alvo = escolhida?.maquina_id ?? principal?.id ?? null;
  const operacao = d.operacoes.find((o) => DA_PREPARACAO.has(o.tipo) && (o.origem === machineId || !o.origem));
  const andando = operacao && ["em_andamento", "recuperando"].includes(operacao.estado);
  const daqui = alvo === machineId;
  // Pronta para começar (nada a segura, ou a última tentativa estourou): pede ao Portal, sem a pessoa clicar.
  const podeComecar = Boolean(daqui && escolhida && !escolhida.erro && !andando
    && (!escolhida.espera_codigo || escolhida.espera_codigo === "falha"));
  const trocarRef = useRef(trocar);
  trocarRef.current = trocar;
  useEffect(() => {
    if (!podeComecar || !token) return;
    let vivo = true;
    const pedir = () => {
      void tentarPreparacao(token, id)
        .then((novo) => { if (vivo && novo && Array.isArray(novo.maquinas)) trocarRef.current(novo); })
        .catch(() => undefined);
    };
    const primeiro = window.setTimeout(pedir, 3000);
    const depois = window.setInterval(pedir, 10000);
    return () => { vivo = false; window.clearTimeout(primeiro); window.clearInterval(depois); };
  }, [podeComecar, token, id]);
  if (!d.declaracao || d.declaracao.tipo === "banco_externo") return null;
  const membro = d.maquinas.find((m) => m.id === machineId);
  const validados = Boolean(membro && membro.papel === "principal" && membro.validacao === "ok");

  async function tentar() {
    setTentando(true);
    try {
      trocar(await tentarPreparacao(token, id));
    } finally {
      setTentando(false);
    }
  }

  let conteudo: React.ReactNode;
  if (!daqui && !(membro?.papel === "principal")) {
    const nomeDaPrincipal = principal?.nome ?? escolhida?.maquina_nome;
    conteudo = (
      <p className="text-sm text-muted-foreground">
        Não fica com os dados{nomeDaPrincipal ? `: esta automação executa na principal (${nomeDaPrincipal})` : ""}.
      </p>
    );
  } else if (validados) {
    conteudo = (
      <p className="flex items-center gap-2 text-sm text-success" data-testid="dados-validados">
        <CheckCircle2 className="h-4 w-4" aria-hidden /> Dados restaurados e validados nesta máquina.
      </p>
    );
  } else if (operacao && (andando || !escolhida)) {
    conteudo = <Andamento id={id} operacao={operacao} />;
  } else if (escolhida) {
    conteudo = escolhida.erro ? (
      <div className="space-y-2">
        <p role="alert" className="text-sm text-destructive">{escolhida.erro}</p>
        <Button size="sm" variant="outline" onClick={() => void tentar()} disabled={tentando} data-testid="tentar-dados-na-maquina">Tentar de novo</Button>
      </div>
    ) : (
      <Espera codigo={escolhida.espera_codigo ?? null} texto={escolhida.espera ?? null} id={id} />
    );
  } else {
    conteudo = <p className="text-sm text-muted-foreground">Sem dados para restaurar: a máquina prepara o banco ao receber a versão.</p>;
  }
  return (
    <div className="space-y-2 rounded-lg border border-border bg-background/40 p-3" data-testid="dados-da-maquina" data-maquina-dos-dados={machineId}>
      <p className="flex items-center gap-2 text-sm font-semibold text-titulo"><Database className="h-4 w-4" aria-hidden /> Dados</p>
      {conteudo}
    </div>
  );
}

/** ADR-076: o que o dump restaurado fez no cadastro de empresas do Portal (o Executar usa esse cadastro). */
export function CadastroDaOperacao({ id, operacao }: { id: string; operacao: DadosDaAutomacao["operacoes"][number] }) {
  const cadastro = operacao.cadastro;
  if (!cadastro) {
    if (!operacao.envio || !["em_andamento", "recuperando"].includes(operacao.estado)) return null;
    return (
      <p className="text-sm text-muted-foreground" data-testid="cadastro-do-banco">
        Restaurado na máquina, as empresas do empresas.db entram também no cadastro do Portal, para executar em seguida.
      </p>
    );
  }
  if ("erro" in cadastro) {
    return (
      <p role="alert" className="rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm" data-testid="cadastro-do-banco">
        As empresas não foram para o cadastro do Portal: {cadastro.erro}{" "}
        <Link className="font-medium underline" href={`/automations/${id}/itens`}>Ver na aba Itens</Link>
      </p>
    );
  }
  return (
    <p className="flex flex-wrap items-center gap-2 rounded-lg border border-success/40 bg-success/10 p-3 text-sm" data-testid="cadastro-do-banco">
      <CheckCircle2 className="h-4 w-4 text-success" aria-hidden />
      Empresas no cadastro do Portal: {cadastro.criados} nova(s), {cadastro.alterados} alterada(s), {cadastro.iguais} igual(is).
      Já aparecem no Executar.
    </p>
  );
}

function Cartao({ icone: Icone, titulo, testid, children }: {
  icone: typeof Database; titulo: string; testid?: string; children: React.ReactNode;
}) {
  return (
    <section className="space-y-4 rounded-xl border border-border bg-card p-5 shadow-sm" data-testid={testid}>
      <h3 className="flex items-center gap-2 titulo-condensado text-xl">
        <Icone className="h-5 w-5 text-muted-foreground" aria-hidden /> {titulo}
      </h3>
      {children}
    </section>
  );
}
