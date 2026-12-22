"use client";

import { useMemo, useRef, useState, type DragEvent, type KeyboardEvent } from "react";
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
  exemploDoTipo, problemaNoValor, revelarValor, salvarRequisitos, variavelDoCampo, type RequisitosDaAutomacao, type VariavelDoPlano,
} from "@/lib/requisitos";
import { cn } from "@/lib/utils";

/*
 * O formulário do ambiente (12/12/2026): o passo "ENV e segredos" do assistente e o alto da aba Requisitos. Uma linha
 * por valor que a automação recebe (as variáveis e os campos dos segredos em uso), com o campo para digitar. Arrastar
 * ou escolher o .env preenche os campos na hora, aqui no navegador (o arquivo não sobe): as variáveis que a versão não
 * declara aparecem como novas, para incluir. Salvar grava tudo de uma vez no cofre, pelo mesmo caminho de sempre.
 * 16/12/2026: no alto, quantas obrigatórias já têm valor (e "Só o que falta"); obrigatórias antes das opcionais; cada
 * valor é conferido enquanto se digita, pelas regras do automation.yaml (as mesmas que o Portal confere ao salvar), e
 * valor com erro não deixa salvar. No assistente, trocar de passo com valores sem salvar pergunta antes
 * (`guarda-de-saida.tsx`); fechar ou recarregar a aba também avisa.
 * 22/12/2026: segredo e valor digitado não se misturam. Valor digitado fica no cofre da automação (sai junto quando ela
 * é apagada); o de um segredo de reuso (tela Segredos) nunca aparece aqui. O .env só preenche as linhas digitadas.
 * 22/12/2026 (ADR-093): toda linha tem o campo. O valor salvo continua nele (o sensível, pelo olho, que pede ao Portal e
 * fica na auditoria). Digitar "\" no campo abre a lista dos segredos e dos campos de cada um; escolhido, o campo mostra
 * o nome do segredo (nunca o valor) e o X volta a digitar. Vale também para o segredo que a própria automação pede
 * (ex.: o GOB pede "gob"): o pedido dele na execução recebe o valor escolhido. Tudo só vale ao clicar em Salvar.
 */

type Trocar = (novo: RequisitosDaAutomacao | undefined) => void;
type Linha = {
  chave: string; nome: string; segredo: string; campo: string; proprio: boolean; oculto: boolean; obrigatorio: boolean;
  temValor: boolean; visivel: string; variavel?: VariavelDoPlano; porMaquina: boolean; padrao: string | null;
};
/** De onde vem o valor da linha: digitado (no cofre da automação) ou um campo de um segredo de reuso. */
type Fonte = { tipo: "valor" } | { tipo: "segredo"; segredo: string; campo: string };
type Opcao = { segredo: string; nome: string; campo: string };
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
  // O campo que a automação pede e a pessoa trocou por outra fonte não vira linha à parte: a variável já mostra.
  const trocados = new Set(r.plano.variaveis.filter((v) => v.usar && v.substitui).map((v) => `${v.substitui!.segredo}/${v.substitui!.campo}`));
  for (const s of r.plano.segredos.filter((x) => x.usar)) {
    const situacao = r.segredos[s.chave];
    for (const c of s.campos) {
      const v = variavelDoCampo(r, s, c.nome);
      if (!v && trocados.has(`${s.chave}/${c.nome}`)) continue;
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

/** A fonte salva da linha. */
function fonteSalva(l: Linha): Fonte {
  return l.proprio ? { tipo: "valor" } : { tipo: "segredo", segredo: l.segredo, campo: l.campo };
}

const mesmaFonte = (a: Fonte, b: Fonte) =>
  a.tipo === b.tipo && (a.tipo === "valor" || (b.tipo === "segredo" && a.segredo === b.segredo && a.campo === b.campo));

/** A linha pode trocar de fonte: variável do pacote, com um valor só (o de cada máquina vai em Por máquina). */
const podeTrocar = (l: Linha) => Boolean(l.variavel) && l.variavel?.origem !== "pessoa" && !l.porMaquina;

/** O que está errado no valor digitado (vazio não é erro aqui: quem diz o que falta é o resumo do alto). */
function problemaDaLinha(l: Linha, valor: string | undefined, base: string): string | null {
  if (!valor || !l.variavel || valor === base) return null;
  return problemaNoValor(l.variavel, valor);
}

export function FormularioDoAmbiente({ id, r, podeEditar, trocar }: { id: string; r: RequisitosDaAutomacao; podeEditar: boolean; trocar: Trocar }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const linhas = useMemo(() => montarLinhas(r), [r]);
  const padroes = r.plano.variaveis.filter((v) => v.usar && v.fonte === "padrao");
  const lista = useApi<{ segredos: Segredo[] }>(podeEditar ? "/segredos" : null);
  const opcoes = useMemo<Opcao[]>(() => (lista.data?.segredos ?? []).filter((s) => !s.chave.startsWith("ambiente."))
    .flatMap((s) => s.campos.map((c) => ({ segredo: s.chave, nome: s.nome, campo: c.nome }))), [lista.data]);
  const [valores, setValores] = useState<Record<string, string>>({});
  const [fontes, setFontes] = useState<Record<string, Fonte>>({});
  const [revelados, setRevelados] = useState<Record<string, string>>({});
  const [novas, setNovas] = useState<Nova[]>([]);
  const [lido, setLido] = useState<string | null>(null);
  const [colando, setColando] = useState(false);
  const [texto, setTexto] = useState("");
  const [arrastando, setArrastando] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const arquivo = useRef<HTMLInputElement>(null);

  const [soFaltando, setSoFaltando] = useState(false);
  const fonteDe = (l: Linha): Fonte => (l.variavel && fontes[l.variavel.nome]) || fonteSalva(l);
  const trocou = (l: Linha) => !mesmaFonte(fonteDe(l), fonteSalva(l));
  // O valor que já está salvo (o sensível, só depois do olho); numa linha que vinha de um segredo, nada.
  const baseDe = (l: Linha) => (l.proprio ? revelados[l.chave] ?? l.visivel : "");
  const digitado = (l: Linha) => fonteDe(l).tipo === "valor" && (valores[l.chave] ?? "") !== "" && valores[l.chave] !== baseDe(l);
  const mudadas = linhas.filter(digitado);
  const trocas = linhas.filter(trocou);
  const incluidas = novas.filter((n) => n.incluir && n.valor !== "");
  const pendentes = mudadas.length + trocas.filter((l) => !digitado(l)).length + incluidas.length;
  const comErro = mudadas.filter((l) => problemaDaLinha(l, valores[l.chave], baseDe(l)));
  // O resumo do alto: as obrigatórias (fora as de valor por máquina) com valor guardado ou escolhido agora.
  const obrigatorias = linhas.filter((l) => l.obrigatorio && !l.porMaquina);
  const temAlgo = (l: Linha) => (trocou(l) ? fonteDe(l).tipo === "segredo" || digitado(l) : l.temValor || digitado(l))
    && !problemaDaLinha(l, valores[l.chave], baseDe(l));
  const comValor = obrigatorias.filter(temAlgo);
  const faltam = obrigatorias.length - comValor.length;
  const vistas = soFaltando ? linhas.filter((l) => l.obrigatorio && !l.porMaquina && !temAlgo(l)) : linhas;
  function limpar() { setValores({}); setFontes({}); setNovas([]); setLido(null); }
  useGuardaDeSaida({ pendentes: () => pendentes, salvar: () => salvar(), descartar: limpar }, pendentes);

  function escolherFonte(l: Linha, fonte: Fonte) {
    if (!l.variavel) return;
    setFontes((a) => ({ ...a, [l.variavel!.nome]: fonte }));
    setValores((a) => Object.fromEntries(Object.entries(a).filter(([k]) => k !== l.chave)));
  }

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
      else if (linha && fonteDe(linha).tipo === "segredo") deSegredo += 1;  // a linha usa um segredo: fica como está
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

  async function lerArquivo(arquivos: FileList | null) {
    const f = arquivos?.[0];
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
        atual = await salvarRequisitos(token, id, { decisoes: { ...atual.decisoes, extras } });
      }
      // Primeiro de onde vem cada valor (salvar já liga à automação o segredo escolhido), depois os valores digitados.
      if (trocas.length) {
        const variaveis = { ...(atual.decisoes.variaveis ?? {}) };
        for (const l of trocas) variaveis[l.variavel!.nome] = { usar: true, fonte: fonteDe(l) };
        atual = await salvarRequisitos(token, id, { decisoes: { ...atual.decisoes, variaveis } });
      }
      const destino = new Map(montarLinhas(atual).filter((l) => l.variavel).map((l) => [l.variavel!.nome, l]));
      const porSegredo: Record<string, Record<string, string>> = {};
      const salvos: Record<string, string> = {};  // o que acabou de ser salvo continua no campo
      for (const l of mudadas) {
        const d = (l.variavel && destino.get(l.variavel.nome)) || l;
        if (!d.proprio) continue;
        (porSegredo[d.segredo] ??= {})[d.campo] = valores[l.chave];
        salvos[d.chave] = valores[l.chave];
      }
      for (const n of incluidas) {
        const l = destino.get(n.nome);
        if (l) (porSegredo[l.segredo] ??= {})[l.campo] = n.valor;
      }
      if (Object.keys(porSegredo).length) atual = await salvarRequisitos(token, id, { valores: porSegredo });
      trocar(atual);
      limpar();
      setRevelados((a) => ({ ...a, ...salvos }));
      toast({ title: "Variáveis salvas", kind: "success",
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
          Digite o valor de cada variável: ele fica no cofre desta automação e sai junto se ela for apagada. Para usar um
          {" "}<b className="text-foreground">segredo</b> da tela Segredos, digite{" "}
          <kbd className="rounded border border-border bg-muted px-1.5 font-mono text-foreground">\</kbd> no campo e escolha o
          segredo e o campo: aparece só o nome, nunca o valor.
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
            <LinhaDoAmbiente key={l.chave} id={id} r={r} l={l} fonte={fonteDe(l)} trocada={trocou(l)} base={baseDe(l)}
              valor={valores[l.chave] ?? baseDe(l)} podeEditar={podeEditar} trocar={trocar} opcoes={opcoes} carregando={lista.loading}
              problema={problemaDaLinha(l, valores[l.chave], baseDe(l))} primeiraOpcional={!l.obrigatorio && (i === 0 || vistas[i - 1].obrigatorio)}
              onValor={(v) => setValores((a) => ({ ...a, [l.chave]: v }))} onFonte={(f) => escolherFonte(l, f)}
              onRevelado={(v) => setRevelados((a) => ({ ...a, [l.chave]: v }))} />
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
                {comErro.length ? `${comErro.length} com erro · ` : ""}{pendentes === 1 ? "1 mudança para salvar" : `${pendentes} mudanças para salvar`}
              </span>
            )}
            <Button variant="ghost" disabled={!pendentes || salvando} onClick={() => { limpar(); setErro(null); }}>Desfazer</Button>
            <Button onClick={() => void salvar()} disabled={!pendentes || salvando || comErro.length > 0} data-testid="salvar-ambiente">
              {salvando ? "Salvando…" : "Salvar"}
            </Button>
          </div>
        )}
      </div>
    </section>
  );
}

function LinhaDoAmbiente({ id, r, l, fonte, trocada, base, valor, podeEditar, trocar, opcoes, carregando, onValor, onFonte, onRevelado,
  problema, primeiraOpcional }: {
  id: string; r: RequisitosDaAutomacao; l: Linha;
  /** De onde vem o valor agora (o escolhido, ainda sem salvar, ou o salvo) e se mudou. */
  fonte: Fonte; trocada: boolean;
  /** O valor salvo que o campo mostra (o sensível, só depois do olho). */
  base: string;
  valor: string; podeEditar: boolean; trocar: Trocar; opcoes: Opcao[]; carregando: boolean;
  onValor: (v: string) => void; onFonte: (f: Fonte) => void; onRevelado: (v: string) => void;
  /** O que está errado no valor digitado (as regras do automation.yaml). */
  problema: string | null;
  /** A primeira das opcionais: ganha o título "Opcionais" acima. */
  primeiraOpcional: boolean;
}) {
  const { token } = useAuth();
  const [ver, setVer] = useState(false);
  const [revelando, setRevelando] = useState(false);
  const [procura, setProcura] = useState<string | null>(null);  // depois do "\": o texto que filtra os segredos
  const [destaque, setDestaque] = useState(0);
  const [ligando, setLigando] = useState(false);
  const [erroDaLinha, setErroDaLinha] = useState<string | null>(null);
  const campo = useRef<HTMLInputElement>(null);
  const trocavel = podeEditar && podeTrocar(l);
  const situacao = fonte.tipo === "segredo" ? r.segredos[fonte.segredo] : undefined;
  const termo = (procura ?? "").trim().toLowerCase();
  const achadas = opcoes.filter((o) => !termo || `${o.segredo}.${o.campo}`.includes(termo) || o.nome.toLowerCase().includes(termo)).slice(0, 40);
  // O segredo que a própria automação pede para esta variável (ex.: gob.senha), quando a linha vale no lugar dele.
  const pedido = l.variavel?.substitui ?? null;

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

  async function alternarVer() {
    if (!ver && l.oculto && l.proprio && l.temValor && !trocada && base === "" && l.variavel) {
      setRevelando(true);
      setErroDaLinha(null);
      try {
        onRevelado(await revelarValor(token, id, l.variavel.nome));
      } catch (e) {
        setErroDaLinha(e instanceof Error ? e.message : "Não foi possível mostrar o valor.");
        return;
      } finally {
        setRevelando(false);
      }
    }
    setVer((v) => !v);
  }

  function escolher(o: Opcao) {
    setProcura(null);
    onFonte({ tipo: "segredo", segredo: o.segredo, campo: o.campo });
  }

  function teclas(e: KeyboardEvent<HTMLInputElement>) {
    if (procura === null) return;
    if (e.key === "ArrowDown") { e.preventDefault(); setDestaque((d) => Math.min(d + 1, achadas.length - 1)); }
    else if (e.key === "ArrowUp") { e.preventDefault(); setDestaque((d) => Math.max(d - 1, 0)); }
    else if (e.key === "Enter") { e.preventDefault(); if (achadas[destaque]) escolher(achadas[destaque]); }
    else if (e.key === "Escape") { e.preventDefault(); setProcura(null); }
  }

  function digitar(texto: string) {
    if (trocavel && texto.startsWith("\\")) {
      setProcura(texto.slice(1));
      setDestaque(0);
      return;
    }
    setProcura(null);
    onValor(texto);
  }

  const espacos = !l.oculto && valor !== "" && valor !== base && valor !== valor.trim();
  const exemplo = l.variavel ? exemploDoTipo(l.variavel) : null;
  const idDoProblema = `problema-${l.chave.replace(/[^A-Za-z0-9_-]/g, "_")}`;
  const mudou = trocada || (fonte.tipo === "valor" && valor !== "" && valor !== base);
  const aviso = fonte.tipo !== "segredo" || trocada ? null
    : !situacao?.existe ? "não existe: crie na tela Segredos"
      : situacao.ligado === false ? "ainda não ligado a esta automação"
        : !l.temValor ? "o segredo não tem este campo: complete na tela Segredos" : null;
  return (
    <li className={cn("space-y-2 px-4 py-3", problema && "bg-destructive/5", primeiraOpcional && "border-t-2")} data-testid="linha-do-ambiente" data-nome={l.nome}
      data-fonte={fonte.tipo} data-problema={problema ? "sim" : undefined}>
      {primeiraOpcional && <p className="text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">Opcionais</p>}
      <div className="flex flex-wrap items-center gap-3">
        <div className="w-64 shrink-0 space-y-1">
          <p className="font-mono text-sm font-medium">{l.nome}</p>
          <p className="flex flex-wrap gap-1">
            <Badge tone={l.obrigatorio ? "outline" : "neutral"}>{l.obrigatorio ? "obrigatória" : "opcional"}</Badge>
            {l.oculto && <Badge tone="warning">sensível</Badge>}
            {mudou && !l.porMaquina ? <Badge tone={problema ? "destructive" : "info"}>{problema ? "com erro" : "a salvar"}</Badge>
              : l.temValor ? <Badge tone="success">com valor</Badge> : l.obrigatorio && !l.porMaquina ? <Badge tone="warning">falta</Badge> : null}
          </p>
        </div>
        {l.porMaquina ? (
          <p className="min-w-[12rem] flex-1 text-sm text-muted-foreground">Um valor por máquina: preencha em Por máquina, logo abaixo.</p>
        ) : fonte.tipo === "segredo" ? (
          <div className="flex min-h-10 min-w-[12rem] flex-1 flex-wrap items-center gap-2 rounded-md border border-input bg-muted/40 px-3 py-1.5"
            data-testid="valor-do-segredo">
            <KeyRound className="h-4 w-4 text-primary" aria-hidden />
            <span className="rounded bg-primary/10 px-2 py-0.5 font-mono text-sm text-foreground">
              <b>{fonte.segredo}</b><span className="text-muted-foreground"> · </span>{fonte.campo}
            </span>
            {aviso && <span className="text-sm text-warning">{aviso}</span>}
            {podeEditar && situacao?.existe && situacao.ligado === false && !trocada && (
              <Button size="sm" variant="outline" onClick={() => void ligar()} disabled={ligando} data-testid="ligar-segredo">
                {ligando ? "Ligando…" : "Ligar"}
              </Button>
            )}
            {trocavel && (
              <button type="button" className="ml-auto rounded p-1 text-muted-foreground hover:bg-muted hover:text-foreground"
                aria-label={`Digitar um valor em ${l.nome}`} title="Digitar um valor" data-testid="tirar-segredo"
                onClick={() => { onFonte({ tipo: "valor" }); requestAnimationFrame(() => campo.current?.focus()); }}>
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
        ) : podeEditar ? (
          <div className="relative min-w-[12rem] flex-1">
            <Input ref={campo} type={l.oculto && !ver && procura === null ? "password" : "text"} value={procura !== null ? `\\${procura}` : valor}
              onChange={(e) => digitar(e.target.value)} onKeyDown={teclas} onBlur={() => setProcura(null)}
              autoComplete="off" spellCheck={false} role={trocavel ? "combobox" : undefined} aria-expanded={trocavel ? procura !== null : undefined}
              aria-label={`Valor de ${l.nome}`} className={cn(l.oculto && "pr-10", problema && "border-destructive focus-visible:ring-destructive")}
              aria-invalid={problema ? true : undefined} aria-describedby={problema ? idDoProblema : undefined}
              placeholder={l.oculto && l.temValor && !trocada ? "guardado: o olho mostra" : l.padrao != null ? `vazio: ${l.padrao}`
                : trocavel ? "digite o valor, ou \\ para usar um segredo" : l.variavel?.descricao ?? exemplo ?? ""} />
            {l.oculto && procura === null && (
              <button type="button" onClick={() => void alternarVer()} aria-label={ver ? "Ocultar" : "Mostrar"} disabled={revelando}
                className="absolute inset-y-0 right-2 flex items-center text-muted-foreground hover:text-foreground" data-testid="ver-valor">
                {ver ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            )}
            {procura !== null && (
              <ul role="listbox" aria-label="Segredos" data-testid="lista-de-segredos"
                className="absolute left-0 right-0 top-full z-20 mt-1 max-h-64 overflow-auto rounded-md border border-border bg-card py-1 shadow-lg">
                {carregando ? <li className="px-3 py-2 text-sm text-muted-foreground">Carregando os segredos…</li>
                  : achadas.length === 0 ? (
                    <li className="px-3 py-2 text-sm text-muted-foreground">
                      {opcoes.length ? "Nenhum segredo com esse nome." : "Nenhum segredo cadastrado: crie na tela Segredos."}
                    </li>
                  ) : achadas.map((o, i) => (
                    <li key={`${o.segredo}/${o.campo}`} role="option" aria-selected={i === destaque} data-testid="opcao-de-segredo"
                      onMouseDown={(e) => { e.preventDefault(); escolher(o); }} onMouseEnter={() => setDestaque(i)}
                      className={cn("flex cursor-pointer items-center gap-2 px-3 py-1.5 text-sm", i === destaque && "bg-primary/10")}>
                      <KeyRound className="h-3.5 w-3.5 text-muted-foreground" aria-hidden />
                      <span className="font-mono"><b>{o.segredo}</b><span className="text-muted-foreground"> · </span>{o.campo}</span>
                      {o.nome !== o.segredo && <span className="truncate text-muted-foreground">{o.nome}</span>}
                    </li>
                  ))}
              </ul>
            )}
          </div>
        ) : (
          <p className="min-w-[12rem] flex-1 text-base">{l.oculto ? (l.temValor ? "guardado" : "sem valor") : (l.visivel || (l.temValor ? "guardado" : "sem valor"))}</p>
        )}
      </div>
      {pedido && fonte.tipo === "valor" && !trocada && (
        <p className="text-sm text-muted-foreground" data-testid="no-lugar-do-segredo">
          A automação pede o segredo <b className="font-mono">{pedido.segredo}</b> · {pedido.campo}: este valor vale no lugar dele.
        </p>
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
