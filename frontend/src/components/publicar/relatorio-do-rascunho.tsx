"use client";

import type { ReactNode } from "react";
import { AlertTriangle, CheckCircle2, ChevronDown, FileStack, Info, KeyRound, Package, ShieldAlert, Upload, XCircle } from "lucide-react";

import { SectionCard } from "@/components/shared/section-card";
import { Badge } from "@/components/ui/badge";
import {
  ORIGEM_DO_MOTIVO, onde, tamanho, type AnaliseDeRequisitos, type Dependencia, type Pendencia, type Rascunho, type Relatorio,
} from "@/lib/publicar";
import { rascunhoDePublicacaoMeta } from "@/lib/status";
import { cn } from "@/lib/utils";

/*
 * O relatório antes de publicar: o que entra, o que fica fora e por quê, os sensíveis, os maiores arquivos e as
 * pendências (com arquivo, linha, impacto e como resolver). Os textos vêm do empacotador do SDK; a tela só capitaliza.
 * 16/12/2026: no alto, o veredito (pode publicar ou o que impede), os números (entram, ficam fora, dependências,
 * pacote) e um índice com a contagem de cada seção. Pendências separadas em "Impedem publicar" e "Alertas", com o
 * código técnico recolhido; dependências longas recolhidas; arquivos que entram e que ficam fora lado a lado.
 */

const TIPO_DE_REFERENCIA: Record<string, string> = { ramo: "ramo", tag: "tag", commit: "commit" };

function maiuscula(texto: string | null | undefined): string {
  if (!texto) return "";
  return texto.charAt(0).toUpperCase() + texto.slice(1);
}

function arquivos(n: number): string {
  return `${n.toLocaleString("pt-BR")} ${n === 1 ? "arquivo" : "arquivos"}`;
}

export function origemDoRascunho(r: Rascunho): string {
  if (r.origem === "pasta") return `Pasta ${r.pasta ?? ""}`.trim();
  const ref = r.referencia ? ` @ ${r.referencia}` : "";
  const tipo = r.tipo_de_referencia && r.tipo_de_referencia !== "commit" ? ` (${TIPO_DE_REFERENCIA[r.tipo_de_referencia]})` : "";
  const commit = r.commit && r.tipo_de_referencia !== "commit" ? ` · commit ${r.commit.slice(0, 7)}` : "";
  const pasta = r.caminho ? ` · pasta ${r.caminho}` : "";
  return `GitHub · ${r.repositorio ?? ""}${ref}${tipo}${commit}${pasta}`;
}

function Numero({ rotulo, valor, apoio, testid }: { rotulo: string; valor: ReactNode; apoio?: ReactNode; testid: string }) {
  return (
    <div className="rounded-lg border border-border p-4" data-testid={testid}>
      <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{rotulo}</p>
      <p className="titulo-condensado mt-1 text-2xl">{valor}</p>
      {apoio && <p className="mt-0.5 text-sm text-muted-foreground">{apoio}</p>}
    </div>
  );
}

export function RelatorioDoRascunho({ rascunho }: { rascunho: Rascunho }) {
  const r = rascunho.relatorio;
  const meta = rascunhoDePublicacaoMeta(rascunho.situacao);
  const nome = r?.automacao.name || rascunho.chave || "Automação";
  const versao = r?.automacao.version || rascunho.versao;
  return (
    <div className="min-w-0 space-y-6" data-testid="relatorio">
      <SectionCard
        title={versao ? `${nome} · versão ${versao}` : nome}
        description={`${origemDoRascunho(rascunho)}${rascunho.chave ? ` · chave ${rascunho.chave}` : ""}`}
        actions={<Badge tone={meta.tone} data-testid="situacao-do-rascunho">{meta.label}</Badge>}
      >
        {r ? <Resumo rascunho={rascunho} relatorio={r} /> : <p className="text-sm text-muted-foreground">O rascunho ainda não tem relatório.</p>}
      </SectionCard>
      {r && (
        <>
          <Pendencias lista={r.pendencias} />
          {r.requisitos && <OQueAMaquinaPrecisa analise={r.requisitos} />}
          {r.sensiveis.length > 0 && <Sensiveis relatorio={r} />}
          {r.dependencias && r.dependencias.length > 0 && <Dependencias lista={r.dependencias} />}
          <section id="analise-arquivos" className="grid scroll-mt-24 gap-6 2xl:grid-cols-2">
            <Entram relatorio={r} />
            <FicamFora relatorio={r} />
          </section>
        </>
      )}
    </div>
  );
}

/** Pode publicar, com alertas, ou o que impede: a primeira coisa que a pessoa lê. */
function Veredito({ rascunho, relatorio: r }: { rascunho: Rascunho; relatorio: Relatorio }) {
  const erros = r.pendencias.filter((p) => p.gravidade === "erro").length;
  const alertas = r.pendencias.length - erros;
  const esperandoEnvio = rascunho.origem === "pasta" && (rascunho.situacao === "aguardando_envio" || rascunho.situacao === "enviando");
  const [tom, Icone, titulo, texto] = erros > 0
    ? ["destructive", XCircle, erros === 1 ? "1 pendência impede publicar" : `${erros} pendências impedem publicar`,
      "Corrija na origem e prepare de novo. Cada uma diz o arquivo, a linha e como resolver."] as const
    : esperandoEnvio
      ? ["info", Upload, "Falta enviar os arquivos", "O relatório está pronto: envie a pasta para o Portal montar o pacote."] as const
      : alertas > 0
        ? ["warning", AlertTriangle, `Pode publicar · ${alertas === 1 ? "1 alerta" : `${alertas} alertas`}`,
          "Os alertas não impedem publicar, mas vale ler antes."] as const
        : ["success", CheckCircle2, "Tudo certo para publicar", "Nenhuma pendência: o pacote está montado e conferido."] as const;
  const cores = { destructive: "border-destructive/30 bg-destructive/5 text-destructive", info: "border-info/30 bg-info/5 text-info",
    warning: "border-warning/40 bg-warning/5 text-warning", success: "border-success/40 bg-success/10 text-success" }[tom];
  return (
    <div className={cn("flex items-start gap-3 rounded-lg border p-4", cores)} role="status" data-testid="veredito" data-tom={tom}>
      <Icone className="mt-0.5 h-5 w-5 shrink-0" aria-hidden />
      <div className="min-w-0">
        <p className="text-base font-semibold">{titulo}</p>
        <p className="text-sm text-foreground/80">{texto}</p>
      </div>
    </div>
  );
}

/** Os atalhos para cada seção, com a contagem: dá para ir direto ao que importa num relatório longo. */
function Indice({ relatorio: r }: { relatorio: Relatorio }) {
  const erros = r.pendencias.filter((p) => p.gravidade === "erro").length;
  const alertas = r.pendencias.length - erros;
  const itens = [
    { href: "#analise-pendencias", rotulo: "Impedem publicar", n: erros, tom: erros ? "text-destructive" : "" },
    { href: "#analise-pendencias", rotulo: "Alertas", n: alertas, tom: alertas ? "text-warning" : "" },
    ...(r.requisitos ? [{ href: "#analise-requisitos", rotulo: "O que a máquina precisa", n: null, tom: "" }] : []),
    ...(r.dependencias?.length ? [{ href: "#analise-dependencias", rotulo: "Dependências", n: r.dependencias.length, tom: "" }] : []),
    { href: "#analise-arquivos", rotulo: "Arquivos", n: r.incluidos.arquivos + r.excluidos.arquivos, tom: "" },
  ];
  return (
    <nav aria-label="Seções da análise" className="flex flex-wrap gap-2" data-testid="indice-da-analise">
      {itens.map((i) => (
        <a key={i.rotulo} href={i.href} className="flex items-center gap-1.5 rounded-full border border-border px-3 py-1 text-sm text-muted-foreground transition-colors hover:border-primary/50 hover:text-foreground">
          {i.rotulo}{i.n !== null && <span className={cn("tabular font-semibold", i.tom || "text-foreground")}>{i.n.toLocaleString("pt-BR")}</span>}
        </a>
      ))}
    </nav>
  );
}

function Resumo({ rascunho, relatorio: r }: { rascunho: Rascunho; relatorio: Relatorio }) {
  const pacote = r.pacote
    ? { valor: <span className="tabular" title={r.pacote.sha256}>{r.pacote.sha256.slice(0, 12)}…</span>, apoio: `${tamanho(r.pacote.tamanho)} · SHA-256` }
    : rascunho.origem === "pasta" && (rascunho.situacao === "aguardando_envio" || rascunho.situacao === "enviando")
      ? { valor: "Depois do envio", apoio: "O Portal monta o pacote com os arquivos enviados." }
      : { valor: "Não montado", apoio: "Corrija os erros e prepare de novo." };
  const dependencias = r.dependencias ?? [];
  return (
    <div className="space-y-4">
      <Veredito rascunho={rascunho} relatorio={r} />
      <div className="grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
        <Numero testid="resumo-entram" rotulo="Entram" valor={arquivos(r.incluidos.arquivos)} apoio={tamanho(r.incluidos.tamanho)} />
        <Numero testid="resumo-fora" rotulo="Ficam fora" valor={arquivos(r.excluidos.arquivos)}
          apoio={`${tamanho(r.excluidos.tamanho)}${r.sensiveis.length ? ` · ${r.sensiveis.length} sensível(is)` : ""}`} />
        <Numero testid="resumo-dependencias" rotulo="Dependências" valor={dependencias.length.toLocaleString("pt-BR")}
          apoio={dependencias.length ? tamanho(dependencias.reduce((soma, d) => soma + d.tamanho, 0)) : "nenhuma biblioteca no pacote"} />
        <Numero testid="resumo-pacote" rotulo="Pacote" valor={pacote.valor} apoio={pacote.apoio} />
      </div>
      {r.versao_existente?.mesmo_conteudo && (
        <p className="flex gap-2 rounded-lg border border-info/30 bg-info/5 p-3 text-sm" data-testid="mesma-versao">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-info" />
          Esta versão já está no catálogo com exatamente este conteúdo. Publicar continua dela, com o que já foi configurado; nada muda nas máquinas.
        </p>
      )}
      {r.versao_existente?.substituivel && (
        <p className="flex gap-2 rounded-lg border border-info/30 bg-info/5 p-3 text-sm" data-testid="substitui-versao">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-info" />
          A versão {r.automacao.version} já está no catálogo com outro conteúdo, mas ainda não foi assinada nem enviada. Publicar põe
          este conteúdo no lugar dela, sem mudar o número; ENV, segredos, dados e configuração continuam.
        </p>
      )}
      <Indice relatorio={r} />
    </div>
  );
}

function Pendencias({ lista }: { lista: Pendencia[] }) {
  const erros = lista.filter((p) => p.gravidade === "erro");
  const alertas = lista.filter((p) => p.gravidade !== "erro");
  return (
    <SectionCard title="Pendências" data-testid="pendencias" id="analise-pendencias"
      description={lista.length === 0 ? undefined : `${erros.length} ${erros.length === 1 ? "erro" : "erros"} · ${alertas.length} ${alertas.length === 1 ? "aviso" : "avisos"}. Erro impede publicar; aviso não.`}>
      {lista.length === 0 ? (
        <p className="flex items-center gap-2 text-sm text-success"><CheckCircle2 className="h-4 w-4" /> Nenhuma pendência.</p>
      ) : (
        <div className="space-y-5">
          {erros.length > 0 && <GrupoDePendencias titulo="Impedem publicar" tom="destructive" lista={erros} />}
          {alertas.length > 0 && <GrupoDePendencias titulo="Alertas" tom="warning" lista={alertas} />}
        </div>
      )}
    </SectionCard>
  );
}

function GrupoDePendencias({ titulo, tom, lista }: { titulo: string; tom: "destructive" | "warning"; lista: Pendencia[] }) {
  const erro = tom === "destructive";
  return (
    <div className="space-y-2">
      <h3 className={cn("flex items-center gap-2 text-sm font-semibold uppercase tracking-[0.12em]", erro ? "text-destructive" : "text-warning")}>
        {erro ? <XCircle className="h-4 w-4" /> : <AlertTriangle className="h-4 w-4" />} {titulo} <span className="tabular">{lista.length}</span>
      </h3>
      <ul className={cn("divide-y rounded-lg border", erro ? "divide-destructive/20 border-destructive/30" : "divide-border border-border")}>
        {lista.map((p, i) => (
          <li key={`${p.codigo}-${i}`} className="space-y-1.5 px-4 py-3" data-testid="pendencia">
            <div className="flex flex-wrap items-center gap-2">
              <Badge tone={erro ? "destructive" : "warning"}>{erro ? "Erro" : "Aviso"}</Badge>
              {onde(p) && <span className="tabular text-sm font-medium">{onde(p)}</span>}
            </div>
            <p className="text-base text-foreground">{maiuscula(p.mensagem)}</p>
            {p.impacto && <p className="text-sm text-muted-foreground">{maiuscula(p.impacto)}.</p>}
            {p.sugestao && <p className="text-sm"><span className="font-semibold">Como resolver:</span> {p.sugestao}</p>}
            <details className="group text-xs text-muted-foreground">
              <summary className="flex cursor-pointer list-none items-center gap-1 hover:text-foreground">
                <ChevronDown className="h-3.5 w-3.5 transition-transform group-open:rotate-180" aria-hidden /> Detalhes técnicos
              </summary>
              <p className="mt-1 tabular">código {p.codigo}{p.corrigivel ? " · o Portal corrige sozinho ao preparar de novo" : ""}</p>
            </details>
          </li>
        ))}
      </ul>
    </div>
  );
}

const GRAVIDADE = { erro: "destructive", aviso: "warning", info: "neutral" } as const;

/** Agent 0.5.0: o resumo do que a máquina vai precisar, da análise do SDK. Os valores se preenchem depois, em Requisitos. */
function OQueAMaquinaPrecisa({ analise: a }: { analise: AnaliseDeRequisitos }) {
  if (a.erro) {
    return (
      <SectionCard title="O que a máquina vai precisar" data-testid="requisitos-do-rascunho" id="analise-requisitos">
        <p className="text-warning" data-testid="requisitos-erro">{maiuscula(a.erro)}. Os requisitos se ajustam depois, na aba Requisitos.</p>
      </SectionCard>
    );
  }
  const execucao = (a.variaveis ?? []).filter((v) => v.na_execucao !== false && !v.fornecida_por);
  const deSegredo = (a.variaveis ?? []).filter((v) => v.fornecida_por);
  const divergencias = (a.divergencias ?? []).filter((d) => d.gravidade !== "info");
  const linhas: Array<{ rotulo: string; valor: ReactNode; testid: string }> = [];
  if (a.python?.usa) {
    linhas.push({ rotulo: "Python", testid: "req-python", valor: a.python.exata
      ? <>Python {a.python.exata}{a.python.dependencias ? ` · ${a.python.dependencias} dependências` : ""}</>
      : <span className="text-destructive">sem a versão exata (.python-version)</span> });
  }
  if ((a.segredos ?? []).length) {
    linhas.push({ rotulo: "Segredos", testid: "req-segredos", valor: (
      <ul className="space-y-0.5">{a.segredos!.map((s) => (
        <li key={s.chave}><span className="font-mono">{s.chave}</span>
          {s.campos.length > 0 && <span className="text-muted-foreground"> ({s.campos.join(", ")})</span>}
          {s.obrigatorio === false && <span className="text-muted-foreground"> · opcional</span>}
        </li>))}</ul>) });
  }
  if (execucao.length) {
    linhas.push({ rotulo: "Variáveis", testid: "req-variaveis", valor: (
      <span>{execucao.map((v) => v.nome).join(", ")}
        {deSegredo.length > 0 && <span className="block text-sm text-muted-foreground">
          {deSegredo.map((v) => v.nome).join(", ")} vêm dos segredos acima.</span>}
      </span>) });
  }
  if ((a.configuracao ?? []).length) {
    linhas.push({ rotulo: "Configuração", testid: "req-configuracao", valor: a.configuracao!.map((c) => c.rotulo).join(", ") });
  }
  const programas = (a.programas ?? []).map((p) => p.id ?? p.caminho).filter(Boolean);
  if (programas.length) linhas.push({ rotulo: "Programas", testid: "req-programas", valor: programas.join(", ") });
  if ((a.acessos ?? []).length) linhas.push({ rotulo: "Acessos", testid: "req-acessos", valor: a.acessos!.map((x) => x.endereco).join(", ") });

  return (
    <SectionCard title="O que a máquina vai precisar" data-testid="requisitos-do-rascunho" id="analise-requisitos"
      description="Lido do projeto. No próximo passo (ENV e segredos) você preenche os valores, importa um .env ou acrescenta variáveis; os nomes já vêm prontos.">
      {linhas.length === 0 ? (
        <p className="text-muted-foreground" data-testid="sem-requisitos">Nada para preencher: a automação não pede segredo, variável nem configuração.</p>
      ) : (
        <dl className="divide-y divide-border">
          {linhas.map((l) => (
            <div key={l.rotulo} className="grid gap-1 py-2.5 sm:grid-cols-[10rem_1fr]" data-testid={l.testid}>
              <dt className="flex items-center gap-2 font-medium text-titulo">
                {l.rotulo === "Segredos" && <KeyRound className="h-4 w-4 text-muted-foreground" aria-hidden />}{l.rotulo}
              </dt>
              <dd>{l.valor}</dd>
            </div>
          ))}
        </dl>
      )}
      {divergencias.length > 0 && (
        <p className="mt-4 text-sm font-semibold text-titulo">Incompatibilidades entre o código e o automation.yaml</p>
      )}
      {divergencias.length > 0 && (
        <ul className="mt-2 space-y-2" data-testid="req-divergencias">
          {divergencias.map((d, i) => (
            <li key={`${d.codigo}-${i}`} className="flex items-start gap-2 text-sm" data-codigo={d.codigo}>
              <Badge tone={GRAVIDADE[d.gravidade]}>{d.gravidade === "erro" ? "Erro" : "Aviso"}</Badge> {maiuscula(d.mensagem)}
            </li>
          ))}
        </ul>
      )}
    </SectionCard>
  );
}

function Sensiveis({ relatorio: r }: { relatorio: Relatorio }) {
  return (
    <section className="space-y-3 rounded-xl border border-warning/40 bg-warning/5 p-5" data-testid="sensiveis">
      <div>
        <h2 className="titulo-condensado flex items-center gap-2 text-xl"><ShieldAlert className="h-5 w-5 text-warning" /> Arquivos sensíveis</h2>
        <p className="mt-0.5 text-sm text-muted-foreground">Ficam fora sempre, sozinhos: o Portal nunca leva estes arquivos para as máquinas.</p>
      </div>
      <ul className="space-y-1.5">
        {r.sensiveis.map((s) => (
          <li key={s.caminho} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-sm">
            <span className="tabular font-medium text-foreground">{s.caminho}</span>
            <span className="text-muted-foreground">{maiuscula(s.motivo)}{s.arquivos > 1 ? ` · ${arquivos(s.arquivos)}` : ""}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}

const FONTE_DA_DEPENDENCIA: Record<Dependencia["fonte"], string> = {
  indice: "PyPI",
  sdk: "SDK do Portal",
  repositorio: "Do repositório",
};

function Dependencias({ lista }: { lista: Dependencia[] }) {
  const acrescentadas = lista.filter((d) => !d.pedida).length;
  const total = lista.reduce((soma, d) => soma + d.tamanho, 0);
  const VISIVEIS = 6;
  const linha = (d: Dependencia) => (
    <li key={d.nome} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-4 py-2 text-sm" data-testid="dependencia">
      <span className="font-medium text-foreground">{d.nome}</span>
      <span className="tabular text-muted-foreground">{d.versao}</span>
      <Badge tone={d.fonte === "sdk" ? "info" : "outline"}><Package className="h-3 w-3" /> {FONTE_DA_DEPENDENCIA[d.fonte]}</Badge>
      {!d.pedida && <Badge tone="warning">Acrescentada</Badge>}
      <span className="tabular ml-auto text-xs text-muted-foreground" title={d.sha256}>{tamanho(d.tamanho)} · {d.sha256.slice(0, 12)}…</span>
    </li>
  );
  return (
    <SectionCard title="Dependências" data-testid="dependencias" id="analise-dependencias"
      description={`${lista.length} ${lista.length === 1 ? "biblioteca" : "bibliotecas"} · ${tamanho(total)}. O Portal buscou a versão para Windows de cada uma, conferiu o SHA-256 e pôs no pacote: a máquina instala sem internet.${acrescentadas ? ` ${acrescentadas} ${acrescentadas === 1 ? "entrou por ser pedida" : "entraram por serem pedidas"} por outra.` : ""}`}>
      <ul className="divide-y divide-border rounded-lg border border-border">{lista.slice(0, VISIVEIS).map(linha)}</ul>
      {lista.length > VISIVEIS && (
        <details className="group mt-2" data-testid="mais-dependencias">
          <summary className="flex cursor-pointer list-none items-center gap-1.5 text-sm font-medium text-primary">
            <ChevronDown className="h-4 w-4 transition-transform group-open:rotate-180" aria-hidden /> Ver as outras {lista.length - VISIVEIS}
          </summary>
          <ul className="mt-2 divide-y divide-border rounded-lg border border-border">{lista.slice(VISIVEIS).map(linha)}</ul>
        </details>
      )}
    </SectionCard>
  );
}

function FicamFora({ relatorio: r }: { relatorio: Relatorio }) {
  return (
    <SectionCard title="Por que ficam fora" data-testid="motivos"
      description={r.motivos.length ? `${arquivos(r.excluidos.arquivos)} · ${tamanho(r.excluidos.tamanho)}` : undefined}>
      {r.motivos.length === 0 ? (
        <p className="text-sm text-muted-foreground">Nada fica fora: todos os arquivos entram no pacote.</p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {r.motivos.map((m) => (
            <li key={`${m.origem}-${m.motivo}`} className="space-y-1 px-4 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={m.origem === "seguranca" ? "warning" : "outline"}>{ORIGEM_DO_MOTIVO[m.origem] ?? m.origem}</Badge>
                <span className="text-sm text-foreground">{maiuscula(m.motivo)}</span>
                <span className="tabular text-sm text-muted-foreground">{arquivos(m.arquivos)} · {tamanho(m.tamanho)}</span>
              </div>
              {m.exemplos.length > 0 && <p className="tabular text-xs text-muted-foreground">{m.exemplos.join(", ")}</p>}
            </li>
          ))}
        </ul>
      )}
    </SectionCard>
  );
}

function Entram({ relatorio: r }: { relatorio: Relatorio }) {
  return (
    <SectionCard title="O que entra" data-testid="entram"
      description={`${arquivos(r.incluidos.arquivos)} · ${tamanho(r.incluidos.tamanho)}`}>
      <div className="space-y-4">
        {r.maiores.length > 0 && (
          <div className="space-y-2">
            <p className="text-sm font-medium">Maiores arquivos</p>
            <ul className="space-y-1" data-testid="maiores">
              {r.maiores.map((m) => (
                <li key={m.caminho} className="flex items-baseline justify-between gap-3 text-sm">
                  <span className="tabular truncate">{m.caminho}</span>
                  <span className="tabular shrink-0 text-muted-foreground">{tamanho(m.tamanho)}</span>
                </li>
              ))}
            </ul>
          </div>
        )}
        <details className="group rounded-lg border border-border" data-testid="lista-dos-incluidos">
          <summary className="flex cursor-pointer items-center gap-2 px-4 py-3 text-sm font-medium">
            <FileStack className="h-4 w-4 text-primary" /> Ver todos os arquivos que entram ({r.incluidos.arquivos.toLocaleString("pt-BR")})
          </summary>
          <ul className="max-h-[28rem] space-y-1 overflow-y-auto border-t border-border px-4 py-3">
            {r.incluidos.lista.map((a) => (
              <li key={a.caminho} className="flex flex-wrap items-baseline justify-between gap-x-3 text-sm">
                <span className="tabular min-w-0 break-all">
                  {a.caminho}
                  {a.trazido_por && <Badge tone="info" className="ml-2">trazido por {a.trazido_por}</Badge>}
                </span>
                <span className="tabular shrink-0 text-muted-foreground">{tamanho(a.tamanho)}</span>
              </li>
            ))}
            {Boolean(r.incluidos.cortados) && (
              <li className="pt-1 text-sm text-muted-foreground">
                e mais {arquivos(r.incluidos.cortados ?? 0)} (a lista mostra os primeiros {r.incluidos.lista.length.toLocaleString("pt-BR")}).
              </li>
            )}
          </ul>
        </details>
      </div>
    </SectionCard>
  );
}
