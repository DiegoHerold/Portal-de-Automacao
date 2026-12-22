"use client";

import { useMemo, useRef, useState, type DragEvent } from "react";
import { AlertTriangle, CheckCircle2, Eye, EyeOff, FileUp, KeyRound, X } from "lucide-react";

import { useGuardaDeSaida } from "@/components/publicar/guarda-de-saida";

import type { Segredo } from "@/components/secrets/secrets-manager";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Input, Textarea } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import {
  exemploDoTipo, problemaNoValor, salvarRequisitos, variavelDoCampo, type Decisoes, type FonteDaVariavel, type RequisitosDaAutomacao, type VariavelDoPlano,
} from "@/lib/requisitos";
import { cn } from "@/lib/utils";

/*
 * O formulário do ambiente (12/12/2026): o passo "ENV e segredos" do assistente e o alto da aba Requisitos. Uma linha
 * por valor que a automação recebe (as variáveis e os campos dos segredos em uso), com o campo para digitar. Arrastar
 * ou escolher o .env preenche os campos na hora, aqui no navegador (o arquivo não sobe): as variáveis que a versão não
 * declara aparecem como novas, para incluir. Salvar grava tudo de uma vez no cofre, pelo mesmo caminho de sempre. Cada
 * linha tem o atalho para guardar o valor num segredo (um que existe ou um novo, criado no primeiro valor).
 * 16/12/2026: no alto, quantas obrigatórias já têm valor (e "Só o que falta"); obrigatórias antes das opcionais; cada
 * valor é conferido enquanto se digita, pelas regras do automation.yaml (as mesmas que o Portal confere ao salvar), e
 * valor com erro não deixa salvar. No assistente, trocar de passo com valores sem salvar pergunta antes
 * (`guarda-de-saida.tsx`); fechar ou recarregar a aba também avisa.
 * 22/12/2026: segredo e valor digitado não se misturam. A linha que vem de um segredo (os de reuso, da tela Segredos)
 * mostra só o nome do segredo e o campo, nunca o valor, e não tem campo para digitar: trocar o valor é na tela Segredos.
 * Valor digitado fica no cofre da automação (sai junto quando ela é apagada). O .env só preenche as linhas digitadas.
 */

type Trocar = (novo: RequisitosDaAutomacao | undefined) => void;
type Linha = {
  chave: string; nome: string; segredo: string; campo: string; proprio: boolean; oculto: boolean; obrigatorio: boolean;
  temValor: boolean; visivel: string; variavel?: VariavelDoPlano; porMaquina: boolean; padrao: string | null;
};
type Nova = { nome: string; valor: string; sensivel: boolean; incluir: boolean };

const SENSIVEL = /(senha|password|passwd|pwd|secret|segredo|token|chave|key|credencial)/i;
const NOME = /^[A-Za-z_][A-Za-z0-9_]{0,99}$/;

/** ``NOME=valor`` (com ``export``, aspas e comentários), como o .env que a automação usa sem o Portal. */
export function lerEnv(texto: string): { pares: [string, string][]; problemas: string[] } {
  const pares = new Map<string, string>();
  const problemas: string[] = [];
  texto.replace(/^﻿/, "").split(/\r?\n/).forEach((linha, i) => {
    if (!linha.trim() || linha.trim().startsWith("#")) return;
    const achado = /^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$/.exec(linha);
    if (!achado) { problemas.push(`linha ${i + 1}: não está no formato NOME=valor`); return; }
    let valor = achado[2].trim();
    const aspas = valor[0];
    if (aspas === '"' || aspas === "'") {
      const fim = valor.lastIndexOf(aspas);
      if (fim <= 0) { problemas.push(`linha ${i + 1}: ${achado[1]} abre aspas e não fecha`); return; }
      valor = valor.slice(1, fim);
      if (aspas === '"') valor = valor.replace(/\\n/g, "\n").replace(/\\t/g, "\t").replace(/\\"/g, '"');
    } else {
      valor = valor.split(/\s+#/)[0].trim();
    }
    pares.delete(achado[1]);
    pares.set(achado[1], valor);
  });
  return { pares: [...pares.entries()], problemas };
}

function montarLinhas(r: RequisitosDaAutomacao): Linha[] {
  const linhas: Linha[] = [];
  for (const s of r.plano.segredos.filter((x) => x.usar)) {
    const situacao = r.segredos[s.chave];
    for (const c of s.campos) {
      const v = variavelDoCampo(r, s, c.nome);
      linhas.push({
        chave: `${s.chave}/${c.nome}`, nome: v?.nome ?? `${s.nome} · ${c.nome}`, segredo: s.chave, campo: c.nome, proprio: s.proprio,
        oculto: c.oculto, obrigatorio: v ? v.obrigatorio : s.obrigatorio, temValor: Boolean(situacao?.com_valor.includes(c.nome)),
        visivel: c.oculto ? "" : situacao?.visiveis?.[c.nome] ?? "", variavel: v, porMaquina: v?.escopo === "maquina", padrao: v?.padrao ?? null,
      });
    }
  }
  // Obrigatórias primeiro (na ordem do pacote), depois as opcionais.
  return [...linhas.filter((l) => l.obrigatorio), ...linhas.filter((l) => !l.obrigatorio)];
}

/** O que está errado no valor digitado (vazio não é erro aqui: quem diz o que falta é o resumo do alto). */
function problemaDaLinha(l: Linha, valor: string | undefined): string | null {
  if (!valor || !l.variavel || valor === l.visivel) return null;
  return problemaNoValor(l.variavel, valor);
}

export function FormularioDoAmbiente({ id, r, podeEditar, trocar }: { id: string; r: RequisitosDaAutomacao; podeEditar: boolean; trocar: Trocar }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const linhas = useMemo(() => montarLinhas(r), [r]);
  const padroes = r.plano.variaveis.filter((v) => v.usar && v.fonte === "padrao");
  const [valores, setValores] = useState<Record<string, string>>({});
  const [novas, setNovas] = useState<Nova[]>([]);
  const [lido, setLido] = useState<string | null>(null);
  const [colando, setColando] = useState(false);
  const [texto, setTexto] = useState("");
  const [arrastando, setArrastando] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const arquivo = useRef<HTMLInputElement>(null);

  const [soFaltando, setSoFaltando] = useState(false);
  const mudadas = linhas.filter((l) => l.proprio && (valores[l.chave] ?? "") !== "" && valores[l.chave] !== l.visivel);
  const incluidas = novas.filter((n) => n.incluir && n.valor !== "");
  const pendentes = mudadas.length + incluidas.length;
  const comErro = mudadas.filter((l) => problemaDaLinha(l, valores[l.chave]));
  // O resumo do alto: as obrigatórias (fora as de valor por máquina) com valor guardado ou digitado agora.
  const obrigatorias = linhas.filter((l) => l.obrigatorio && !l.porMaquina);
  const comValor = obrigatorias.filter((l) => l.temValor || ((valores[l.chave] ?? "") !== "" && !problemaDaLinha(l, valores[l.chave])));
  const faltam = obrigatorias.length - comValor.length;
  const vistas = soFaltando ? linhas.filter((l) => l.obrigatorio && !l.porMaquina && !l.temValor) : linhas;
  useGuardaDeSaida({
    pendentes: () => pendentes,
    salvar: () => salvar(),
    descartar: () => { setValores({}); setNovas([]); setLido(null); },
  }, pendentes);

  function aplicarEnv(conteudo: string, origem: string) {
    const { pares, problemas } = lerEnv(conteudo);
    const porNome = new Map(linhas.filter((l) => l.variavel).map((l) => [l.variavel!.nome, l]));
    const preenchidos: Record<string, string> = {};
    const outras: Nova[] = [];
    let porMaquina = 0;
    let padrao = 0;
    let deSegredo = 0;
    for (const [nome, valor] of pares) {
      const linha = porNome.get(nome);
      if (linha?.porMaquina) porMaquina += 1;
      else if (linha && !linha.proprio) deSegredo += 1;  // o valor de um segredo de reuso não se troca por aqui
      else if (linha) preenchidos[linha.chave] = valor;
      else if (padroes.some((v) => v.nome === nome)) padrao += 1;
      else if (NOME.test(nome)) outras.push({ nome, valor, sensivel: SENSIVEL.test(nome), incluir: valor !== "" });
    }
    setValores((atuais) => ({ ...atuais, ...preenchidos }));
    setNovas(outras);
    const partes = [`${Object.keys(preenchidos).length} preenchida(s) abaixo`];
    if (outras.length) partes.push(`${outras.length} nova(s) para incluir`);
    if (porMaquina) partes.push(`${porMaquina} com valor por máquina (preencha em Por máquina)`);
    if (padrao) partes.push(`${padrao} usando o padrão do automation.yaml`);
    if (deSegredo) partes.push(`${deSegredo} vêm de um segredo e ficam como estão`);
    if (problemas.length) partes.push(problemas.join("; "));
    setLido(`${origem}: ${pares.length} variável(is) lida(s) — ${partes.join(", ")}. Confira e clique em Salvar.`);
    setColando(false);
    setTexto("");
  }

  async function lerArquivo(lista: FileList | null) {
    const f = lista?.[0];
    if (!f) return;
    if (f.size > 64 * 1024) { setErro("O arquivo passa de 64 KB: confira se é o .env certo."); return; }
    aplicarEnv(await f.text(), f.name);
    if (arquivo.current) arquivo.current.value = "";
  }

  function soltar(e: DragEvent) {
    e.preventDefault();
    setArrastando(false);
    void lerArquivo(e.dataTransfer.files);
  }

  async function salvar(): Promise<boolean> {
    if (comErro.length) {
      setErro(`Corrija ${comErro.length === 1 ? "o valor marcado" : `os ${comErro.length} valores marcados`} antes de salvar.`);
      return false;
    }
    setSalvando(true);
    setErro(null);
    try {
      let atual = r;
      if (incluidas.length) {
        const extras = [...(r.decisoes.extras ?? []), ...incluidas.map((n) => ({ nome: n.nome, sensivel: n.sensivel, obrigatorio: true }))];
        atual = await salvarRequisitos(token, id, { decisoes: { ...r.decisoes, extras } });
      }
      const destino = new Map(montarLinhas(atual).filter((l) => l.variavel).map((l) => [l.variavel!.nome, l]));
      const porSegredo: Record<string, Record<string, string>> = {};
      for (const l of mudadas) (porSegredo[l.segredo] ??= {})[l.campo] = valores[l.chave];
      for (const n of incluidas) {
        const l = destino.get(n.nome);
        if (l) (porSegredo[l.segredo] ??= {})[l.campo] = n.valor;
      }
      if (Object.keys(porSegredo).length) atual = await salvarRequisitos(token, id, { valores: porSegredo });
      trocar(atual);
      setValores({});
      setNovas([]);
      setLido(null);
      toast({ title: "Valores salvos no cofre", kind: "success",
        description: "As máquinas recebem na hora dos testes e da execução; quem já tem a versão refaz os testes de prontidão." });
      return true;
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível salvar.");
      return false;
    } finally {
      setSalvando(false);
    }
  }

  return (
    <section className="rounded-xl border border-border bg-card shadow-sm" data-testid="formulario-do-ambiente">
      <div className="space-y-1 border-b border-border p-5">
        <h3 className="titulo-condensado text-xl">Variáveis de ambiente</h3>
        <p className="text-sm text-muted-foreground">
          Cada variável recebe um <b className="text-foreground">valor digitado</b> (fica no cofre desta automação e sai junto se ela for
          apagada) ou um <b className="text-foreground">segredo</b> (os de reuso, da tela Segredos: aqui aparece só o nome, nunca o valor).
          Arraste o .env para preencher os valores digitados; as sensíveis nunca vão para o pacote nem para os logs.
        </p>
      </div>
      <div className="space-y-5 p-5">
        {obrigatorias.length > 0 && (
          <div className="space-y-2" data-testid="progresso-do-ambiente" data-faltam={faltam}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className={cn("flex items-center gap-2 text-base font-medium", faltam ? "text-foreground" : "text-success")}>
                {faltam ? <AlertTriangle className="h-4 w-4 text-warning" aria-hidden /> : <CheckCircle2 className="h-4 w-4" aria-hidden />}
                {faltam ? `${comValor.length} de ${obrigatorias.length} obrigatórias com valor · falta${faltam === 1 ? "" : "m"} ${faltam}`
                  : `As ${obrigatorias.length} obrigatórias têm valor`}
              </p>
              {faltam > 0 && (
                <div className="inline-flex items-center gap-1 rounded-lg bg-muted p-1" role="group" aria-label="Quais mostrar">
                  {[{ so: false, rotulo: "Todas" }, { so: true, rotulo: "Só o que falta" }].map((o) => (
                    <button key={o.rotulo} type="button" aria-pressed={soFaltando === o.so} onClick={() => setSoFaltando(o.so)}
                      className={cn("rounded-md px-2.5 py-1 text-sm font-medium transition-colors",
                        soFaltando === o.so ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}>
                      {o.rotulo}
                    </button>
                  ))}
                </div>
              )}
            </div>
            <div className="h-1.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={obrigatorias.length}
              aria-valuenow={comValor.length} aria-label="Preenchimento do ambiente">
              <div className={cn("h-full rounded-full transition-[width] duration-300", faltam ? "bg-warning" : "bg-success")}
                style={{ width: `${(comValor.length / obrigatorias.length) * 100}%` }} />
            </div>
          </div>
        )}
        {podeEditar && (
          <div onDragOver={(e) => { e.preventDefault(); setArrastando(true); }} onDragLeave={() => setArrastando(false)} onDrop={soltar}
            className={cn("flex flex-wrap items-center gap-3 rounded-lg border-2 border-dashed p-4 transition-colors",
              arrastando ? "border-primary bg-primary/5" : "border-border")} data-testid="soltar-env">
            <FileUp className="h-6 w-6 text-muted-foreground" aria-hidden />
            <div className="min-w-0 flex-1">
              <p className="text-base font-medium">Arraste o arquivo .env aqui</p>
              <p className="text-sm text-muted-foreground">O arquivo é lido aqui no navegador; só os valores que você salvar vão para o cofre.</p>
            </div>
            <input ref={arquivo} type="file" className="sr-only" onChange={(e) => void lerArquivo(e.target.files)} data-testid="arquivo-env" />
            <Button variant="outline" size="sm" onClick={() => arquivo.current?.click()}>Escolher arquivo</Button>
            <Button variant="ghost" size="sm" onClick={() => setColando((c) => !c)}>Colar o conteúdo</Button>
          </div>
        )}
        {colando && (
          <div className="space-y-2">
            <Textarea rows={5} value={texto} onChange={(e) => setTexto(e.target.value)} spellCheck={false} autoComplete="off"
              className="font-mono text-sm" aria-label="Conteúdo do .env" placeholder={"AMBIENTE=producao\nEMAIL_ADMIN=ti@empresa.com"} data-testid="texto-env" />
            <div className="flex justify-end"><Button size="sm" onClick={() => aplicarEnv(texto, "Colado")} disabled={!texto.trim()} data-testid="ler-env">Ler</Button></div>
          </div>
        )}
        {lido && <p role="status" className="rounded-lg border border-primary/30 bg-primary/5 p-3 text-sm" data-testid="env-lido">{lido}</p>}

        <ul className="divide-y divide-border rounded-lg border border-border" data-testid="linhas-do-ambiente">
          {vistas.map((l, i) => (
            <LinhaDoAmbiente key={l.chave} id={id} r={r} l={l} valor={valores[l.chave] ?? l.visivel} podeEditar={podeEditar} trocar={trocar}
              problema={problemaDaLinha(l, valores[l.chave])} primeiraOpcional={!l.obrigatorio && (i === 0 || vistas[i - 1].obrigatorio)}
              onValor={(v) => setValores((a) => ({ ...a, [l.chave]: v }))} />
          ))}
          {soFaltando && vistas.length === 0 && (
            <li className="px-4 py-3 text-sm text-success">Nada falta: as obrigatórias já têm valor (salve o que digitou).</li>
          )}
          {!soFaltando && padroes.map((v) => (
            <li key={v.nome} className="flex flex-wrap items-center gap-3 px-4 py-3" data-testid="linha-padrao">
              <span className="w-64 shrink-0 font-mono text-sm font-medium">{v.nome}</span>
              <span className="text-sm text-muted-foreground">usa o padrão do automation.yaml: <b className="text-foreground">{v.padrao}</b></span>
            </li>
          ))}
          {linhas.length === 0 && padroes.length === 0 && novas.length === 0 && (
            <li className="px-4 py-3 text-sm text-muted-foreground">A versão não declara variáveis. Arraste o .env ou acrescente abaixo, se a automação lê alguma.</li>
          )}
        </ul>

        {novas.length > 0 && (
          <div className="space-y-2" data-testid="novas-do-env">
            <p className="text-sm font-medium text-titulo">Novas no .env (a versão não declara): marque as que a automação usa</p>
            <ul className="divide-y divide-border rounded-lg border border-border">
              {novas.map((n, i) => (
                <li key={n.nome} className="flex flex-wrap items-center gap-3 px-4 py-2.5" data-testid="nova-do-env" data-nome={n.nome}>
                  <input type="checkbox" className="h-4 w-4" checked={n.incluir} aria-label={`Incluir ${n.nome}`}
                    onChange={(e) => setNovas((a) => a.map((x, j) => (j === i ? { ...x, incluir: e.target.checked } : x)))} />
                  <span className="w-60 shrink-0 font-mono text-sm font-medium">{n.nome}</span>
                  <Input className="min-w-[12rem] flex-1" type={n.sensivel ? "password" : "text"} value={n.valor} autoComplete="off" spellCheck={false}
                    aria-label={`Valor de ${n.nome}`} onChange={(e) => setNovas((a) => a.map((x, j) => (j === i ? { ...x, valor: e.target.value } : x)))} />
                  <label className="flex items-center gap-1.5 text-sm">
                    <input type="checkbox" className="h-4 w-4" checked={n.sensivel}
                      onChange={(e) => setNovas((a) => a.map((x, j) => (j === i ? { ...x, sensivel: e.target.checked } : x)))} /> sensível
                  </label>
                </li>
              ))}
            </ul>
          </div>
        )}

        {podeEditar && (
          <div className="flex flex-wrap items-center justify-end gap-3 border-t border-border pt-4">
            {erro && <p role="alert" className="mr-auto text-sm text-destructive" data-testid="erro">{erro}</p>}
            {pendentes > 0 && (
              <span className={cn("text-sm", comErro.length ? "text-destructive" : "text-muted-foreground")} data-testid="pendentes-do-ambiente">
                {comErro.length ? `${comErro.length} com erro · ` : ""}{pendentes === 1 ? "1 valor para salvar" : `${pendentes} valores para salvar`}
              </span>
            )}
            <Button variant="ghost" disabled={!pendentes || salvando} onClick={() => { setValores({}); setNovas([]); setLido(null); setErro(null); }}>Desfazer</Button>
            <Button onClick={() => void salvar()} disabled={!pendentes || salvando || comErro.length > 0} data-testid="salvar-ambiente">
              {salvando ? "Salvando…" : "Salvar"}
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}

function LinhaDoAmbiente({ id, r, l, valor, podeEditar, trocar, onValor, problema, primeiraOpcional }: {
  id: string; r: RequisitosDaAutomacao; l: Linha; valor: string; podeEditar: boolean; trocar: Trocar; onValor: (v: string) => void;
  /** O que está errado no valor digitado (as regras do automation.yaml). */
  problema: string | null;
  /** A primeira das opcionais: ganha o título "Opcionais" acima. */
  primeiraOpcional: boolean;
}) {
  const { token } = useAuth();
  const [ver, setVer] = useState(false);
  const [segredoAberto, setSegredoAberto] = useState(false);
  const [ligando, setLigando] = useState(false);
  const [erroDaLinha, setErroDaLinha] = useState<string | null>(null);
  const decidida = l.variavel ? r.decisoes.variaveis?.[l.variavel.nome]?.fonte : undefined;
  // Escolhido pela pessoa (pode trocar ou voltar a digitar); sem decisão, quem pede o segredo é o código da automação.
  const escolhido = decidida?.tipo === "segredo";
  const situacao = r.segredos[l.segredo];
  const podeTrocar = podeEditar && Boolean(l.variavel) && l.variavel?.origem !== "pessoa" && !l.porMaquina && (l.proprio || escolhido);

  async function voltarADigitar() {
    if (!l.variavel) return;
    setErroDaLinha(null);
    try {
      const decisoes: Decisoes = { ...r.decisoes, variaveis: { ...(r.decisoes.variaveis ?? {}), [l.variavel.nome]: { usar: true, fonte: { tipo: "valor" } } } };
      trocar(await salvarRequisitos(token, id, { decisoes }));
    } catch (e) {
      setErroDaLinha(e instanceof Error ? e.message : "Não foi possível trocar.");
    }
  }

  async function ligar() {
    setLigando(true);
    setErroDaLinha(null);
    try {
      trocar(await salvarRequisitos(token, id, { valores: {} }));  // salvar liga à automação todo segredo em uso
    } catch (e) {
      setErroDaLinha(e instanceof Error ? e.message : "Não foi possível ligar.");
    } finally {
      setLigando(false);
    }
  }
  const espacos = !l.oculto && valor !== "" && valor !== l.visivel && valor !== valor.trim();
  const exemplo = l.variavel ? exemploDoTipo(l.variavel) : null;
  const idDoProblema = `problema-${l.chave.replace(/[^A-Za-z0-9_-]/g, "_")}`;
  return (
    <li className={cn("space-y-2 px-4 py-3", problema && "bg-destructive/5", primeiraOpcional && "border-t-2")} data-testid="linha-do-ambiente" data-nome={l.nome}
      data-problema={problema ? "sim" : undefined}>
      {primeiraOpcional && <p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">Opcionais</p>}
      <div className="flex flex-wrap items-center gap-3">
        <div className="w-64 shrink-0 space-y-1">
          <p className="font-mono text-sm font-medium">{l.nome}</p>
          <p className="flex flex-wrap gap-1">
            <Badge tone={l.obrigatorio ? "outline" : "neutral"}>{l.obrigatorio ? "obrigatória" : "opcional"}</Badge>
            {l.oculto && <Badge tone="warning">sensível</Badge>}
            {valor !== "" && valor !== l.visivel && !l.porMaquina ? <Badge tone={problema ? "destructive" : "info"}>{problema ? "com erro" : "a salvar"}</Badge>
              : l.temValor ? <Badge tone="success">com valor</Badge> : l.obrigatorio && !l.porMaquina ? <Badge tone="warning">falta</Badge> : null}
          </p>
        </div>
        {l.porMaquina ? (
          <p className="min-w-[12rem] flex-1 text-sm text-muted-foreground">Um valor por máquina: preencha em Por máquina, logo abaixo.</p>
        ) : !l.proprio ? (
          <div className="flex min-h-10 min-w-[12rem] flex-1 flex-wrap items-center gap-2 rounded-md border border-border bg-muted/40 px-3 py-2"
            data-testid="valor-do-segredo">
            <KeyRound className="h-4 w-4 text-muted-foreground" aria-hidden />
            <span className="text-base">segredo <b className="font-mono">{l.segredo}</b> · campo <b className="font-mono">{l.campo}</b></span>
            <span className={cn("text-sm", !situacao?.existe || situacao.ligado === false || !l.temValor ? "text-warning" : "text-muted-foreground")}>
              {!situacao?.existe ? "— não existe: crie na tela Segredos"
                : situacao.ligado === false ? "— ainda não ligado a esta automação"
                  : !l.temValor ? "— o segredo não tem este campo: complete na tela Segredos" : "— o valor fica no segredo"}
            </span>
            {podeEditar && situacao?.existe && situacao.ligado === false && (
              <Button size="sm" variant="outline" onClick={() => void ligar()} disabled={ligando} data-testid="ligar-segredo">
                {ligando ? "Ligando…" : "Ligar"}
              </Button>
            )}
          </div>
        ) : podeEditar ? (
          <div className="relative min-w-[12rem] flex-1">
            <Input type={l.oculto && !ver ? "password" : "text"} value={valor} onChange={(e) => onValor(e.target.value)} autoComplete="off" spellCheck={false}
              aria-label={`Valor de ${l.nome}`} className={cn(l.oculto && "pr-10", problema && "border-destructive focus-visible:ring-destructive")}
              aria-invalid={problema ? true : undefined} aria-describedby={problema ? idDoProblema : undefined}
              placeholder={l.oculto && l.temValor ? "guardado (digite para trocar)" : l.padrao != null ? `vazio: ${l.padrao}` : l.variavel?.descricao ?? exemplo ?? ""} />
            {l.oculto && (
              <button type="button" onClick={() => setVer((v) => !v)} aria-label={ver ? "Ocultar" : "Mostrar"}
                className="absolute inset-y-0 right-2 flex items-center text-muted-foreground hover:text-foreground">
                {ver ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            )}
          </div>
        ) : (
          <p className="min-w-[12rem] flex-1 text-base">{l.oculto ? (l.temValor ? "guardado" : "sem valor") : (l.visivel || (l.temValor ? "guardado" : "sem valor"))}</p>
        )}
        <span className="flex items-center gap-2 text-sm text-muted-foreground">
          {l.proprio ? "valor digitado" : escolhido ? null : "a automação pede este segredo"}
          {podeTrocar && (
            <Button size="sm" variant="ghost" onClick={() => setSegredoAberto((a) => !a)} data-testid="usar-segredo">
              {l.proprio ? "Usar um segredo" : "Trocar segredo"}
            </Button>
          )}
          {podeTrocar && !l.proprio && (
            <Button size="sm" variant="ghost" onClick={() => void voltarADigitar()} data-testid="digitar-valor">Digitar um valor</Button>
          )}
        </span>
      </div>
      {segredoAberto && l.variavel && (
        <EscolherSegredo id={id} r={r} v={l.variavel} trocar={trocar} fechar={() => setSegredoAberto(false)} />
      )}
      {erroDaLinha && <p role="alert" className="text-sm text-destructive">{erroDaLinha}</p>}
      {problema && <p id={idDoProblema} role="alert" className="text-sm text-destructive" data-testid="problema-do-valor">{problema}</p>}
      {!problema && espacos && <p className="text-sm text-warning">O valor começa ou termina com espaço: confira se é isso mesmo.</p>}
      {l.variavel?.descricao && !l.porMaquina && (
        <p className="text-sm text-muted-foreground">{l.variavel.descricao}{exemplo && podeEditar ? <span className="text-muted-foreground/80"> · {exemplo}</span> : null}</p>
      )}
    </li>
  );
}

/** Escolher um segredo que já existe (os de reuso, da tela Segredos) e o campo. O valor nunca aparece aqui. */
function EscolherSegredo({ id, r, v, trocar, fechar }: {
  id: string; r: RequisitosDaAutomacao; v: VariavelDoPlano; trocar: Trocar; fechar: () => void;
}) {
  const { token } = useAuth();
  const lista = useApi<{ segredos: Segredo[] }>("/segredos");
  const segredos = (lista.data?.segredos ?? []).filter((s) => !s.chave.startsWith("ambiente."));
  const [chave, setChave] = useState("");
  const [campo, setCampo] = useState("");
  const [erro, setErro] = useState<string | null>(null);
  const [salvando, setSalvando] = useState(false);
  const escolhido = segredos.find((s) => s.chave === chave);

  async function usar() {
    setSalvando(true);
    setErro(null);
    try {
      const fonte: FonteDaVariavel = { tipo: "segredo", segredo: chave, campo };
      const decisoes: Decisoes = { ...r.decisoes, variaveis: { ...(r.decisoes.variaveis ?? {}), [v.nome]: { usar: true, fonte } } };
      trocar(await salvarRequisitos(token, id, { decisoes }));  // salvar já liga o segredo à automação
      fechar();
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível usar o segredo.");
    } finally {
      setSalvando(false);
    }
  }

  return (
    <div className="space-y-3 rounded-lg border border-border bg-muted/30 p-3" data-testid="escolher-segredo">
      <div className="flex flex-wrap items-end gap-3">
        <label className="flex min-w-[12rem] flex-1 flex-col gap-1 text-sm">Segredo
          <select className="h-10 rounded-md border border-input bg-background px-3" value={chave} data-testid="segredo-escolhido"
            onChange={(e) => { setChave(e.target.value); setCampo(""); }}>
            <option value="">{lista.loading ? "Carregando…" : "Escolha"}</option>
            {segredos.map((s) => <option key={s.chave} value={s.chave}>{s.nome} ({s.chave})</option>)}
          </select>
        </label>
        <label className="flex w-48 flex-col gap-1 text-sm">Campo
          <select className="h-10 rounded-md border border-input bg-background px-3" value={campo} onChange={(e) => setCampo(e.target.value)}
            disabled={!escolhido} data-testid="campo-escolhido">
            <option value="">Escolha</option>
            {(escolhido?.campos ?? []).map((c) => <option key={c.nome} value={c.nome}>{c.nome}</option>)}
          </select>
        </label>
        <Button size="sm" onClick={() => void usar()} disabled={!chave || !campo || salvando} data-testid="aplicar-segredo">Usar</Button>
        <Button size="sm" variant="ghost" onClick={fechar} aria-label="Fechar"><X className="h-4 w-4" /></Button>
      </div>
      <p className="text-sm text-muted-foreground">
        {lista.data && segredos.length === 0 ? "Nenhum segredo cadastrado: crie na tela Segredos, para reusar em várias automações."
          : "O valor vem deste campo do segredo, sem cópia e sem aparecer aqui. Para trocar o valor, use a tela Segredos."}
      </p>
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
    </div>
  );
}
