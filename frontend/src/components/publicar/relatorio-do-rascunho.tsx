"use client";

import type { ReactNode } from "react";
import { CheckCircle2, FileStack, Info, Package, ShieldAlert } from "lucide-react";

import { SectionCard } from "@/components/shared/section-card";
import { Badge } from "@/components/ui/badge";
import { ORIGEM_DO_MOTIVO, onde, tamanho, type Dependencia, type Pendencia, type Rascunho, type Relatorio } from "@/lib/publicar";
import { rascunhoDePublicacaoMeta } from "@/lib/status";

/*
 * O relatório antes de publicar: o que entra, o que fica fora e por quê, os sensíveis, os maiores arquivos e as
 * pendências (com arquivo, linha, impacto e como resolver). Os textos vêm do empacotador do SDK; a tela só capitaliza.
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
          {r.sensiveis.length > 0 && <Sensiveis relatorio={r} />}
          {r.dependencias && r.dependencias.length > 0 && <Dependencias lista={r.dependencias} />}
          <FicamFora relatorio={r} />
          <Entram relatorio={r} />
        </>
      )}
    </div>
  );
}

function Resumo({ rascunho, relatorio: r }: { rascunho: Rascunho; relatorio: Relatorio }) {
  const pacote = r.pacote
    ? { valor: <span className="tabular" title={r.pacote.sha256}>{r.pacote.sha256.slice(0, 12)}…</span>, apoio: `${tamanho(r.pacote.tamanho)} · SHA-256` }
    : rascunho.origem === "pasta" && (rascunho.situacao === "aguardando_envio" || rascunho.situacao === "enviando")
      ? { valor: "Depois do envio", apoio: "O Portal monta o pacote com os arquivos enviados." }
      : { valor: "Não montado", apoio: "Corrija os erros e prepare de novo." };
  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-3">
        <Numero testid="resumo-entram" rotulo="Entram" valor={arquivos(r.incluidos.arquivos)} apoio={tamanho(r.incluidos.tamanho)} />
        <Numero testid="resumo-fora" rotulo="Ficam fora" valor={arquivos(r.excluidos.arquivos)} apoio={tamanho(r.excluidos.tamanho)} />
        <Numero testid="resumo-pacote" rotulo="Pacote" valor={pacote.valor} apoio={pacote.apoio} />
      </div>
      {r.versao_existente?.mesmo_conteudo && (
        <p className="flex gap-2 rounded-lg border border-info/30 bg-info/5 p-3 text-sm" data-testid="mesma-versao">
          <Info className="mt-0.5 h-4 w-4 shrink-0 text-info" />
          Esta versão já está publicada com exatamente este conteúdo. Publicar só aponta para ela; nada muda nas máquinas.
        </p>
      )}
    </div>
  );
}

function Pendencias({ lista }: { lista: Pendencia[] }) {
  const ordenadas = [...lista.filter((p) => p.gravidade === "erro"), ...lista.filter((p) => p.gravidade !== "erro")];
  const erros = lista.filter((p) => p.gravidade === "erro").length;
  return (
    <SectionCard title="Pendências" data-testid="pendencias"
      description={lista.length === 0 ? undefined : `${erros} ${erros === 1 ? "erro" : "erros"} · ${lista.length - erros} ${lista.length - erros === 1 ? "aviso" : "avisos"}. Erro impede publicar; aviso não.`}>
      {lista.length === 0 ? (
        <p className="flex items-center gap-2 text-sm text-success"><CheckCircle2 className="h-4 w-4" /> Nenhuma pendência.</p>
      ) : (
        <ul className="divide-y divide-border rounded-lg border border-border">
          {ordenadas.map((p, i) => {
            const erro = p.gravidade === "erro";
            return (
              <li key={`${p.codigo}-${i}`} className="space-y-1.5 px-4 py-3" data-testid="pendencia">
                <div className="flex flex-wrap items-center gap-2">
                  <Badge tone={erro ? "destructive" : "warning"}>{erro ? "Erro" : "Aviso"}</Badge>
                  <span className="tabular text-xs text-muted-foreground">{p.codigo}</span>
                  {onde(p) && <span className="tabular text-sm font-medium">{onde(p)}</span>}
                </div>
                <p className="text-base text-foreground">{maiuscula(p.mensagem)}</p>
                {p.impacto && <p className="text-sm text-muted-foreground">{maiuscula(p.impacto)}.</p>}
                {p.sugestao && <p className="text-sm"><span className="font-semibold">Como resolver:</span> {p.sugestao}</p>}
              </li>
            );
          })}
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
  return (
    <SectionCard title="Dependências" data-testid="dependencias"
      description={`${lista.length} ${lista.length === 1 ? "biblioteca" : "bibliotecas"} · ${tamanho(total)}. O Portal buscou a versão para Windows de cada uma, conferiu o SHA-256 e pôs no pacote: a máquina instala sem internet.${acrescentadas ? ` ${acrescentadas} ${acrescentadas === 1 ? "entrou por ser pedida" : "entraram por serem pedidas"} por outra.` : ""}`}>
      <ul className="divide-y divide-border rounded-lg border border-border">
        {lista.map((d) => (
          <li key={d.nome} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-4 py-2 text-sm" data-testid="dependencia">
            <span className="font-medium text-foreground">{d.nome}</span>
            <span className="tabular text-muted-foreground">{d.versao}</span>
            <Badge tone={d.fonte === "sdk" ? "info" : "outline"}><Package className="h-3 w-3" /> {FONTE_DA_DEPENDENCIA[d.fonte]}</Badge>
            {!d.pedida && <Badge tone="warning">Acrescentada</Badge>}
            <span className="tabular ml-auto text-xs text-muted-foreground" title={d.sha256}>{tamanho(d.tamanho)} · {d.sha256.slice(0, 12)}…</span>
          </li>
        ))}
      </ul>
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
