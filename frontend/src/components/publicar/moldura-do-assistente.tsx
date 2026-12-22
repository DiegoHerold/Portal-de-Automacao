import type { ReactNode } from "react";
import { Check, Lock } from "lucide-react";

import { cn } from "@/lib/utils";

/*
 * A moldura do assistente de Publicar automação (12/12/2026): à esquerda, os seis passos com o resumo do que já foi
 * feito em cada um; à direita, só o passo atual (título, o que se faz nele, o conteúdo e, no pé, voltar e continuar).
 * Passo feito é clicável; passo que ainda depende de outro fica com o cadeado.
 */

export const PASSOS = [
  { chave: "repositorio", titulo: "Repositório", texto: "De onde vem o código: o repositório do GitHub (ou uma pasta deste PC) e a versão." },
  { chave: "analise", titulo: "Análise", texto: "O Portal monta o pacote e lê o que a automação precisa. Confira e registre a versão." },
  { chave: "env", titulo: "ENV e segredos", texto: "As variáveis de ambiente e os segredos que a automação recebe ao rodar. Tudo fica no cofre do Portal." },
  { chave: "dados", titulo: "Dados", texto: "Onde ficam os bancos da automação e como prepará-los na máquina que vai ficar com eles." },
  { chave: "revisao", titulo: "Revisão", texto: "Confira o que foi configurado antes de publicar nas máquinas." },
  { chave: "implantacao", titulo: "Publicação e implantação", texto: "Assine a versão e escolha as máquinas. Cada uma baixa, prepara o ambiente e os dados e roda os testes." },
] as const;

export type ChaveDoPasso = (typeof PASSOS)[number]["chave"];
export type EstadoDoPasso = "feito" | "atual" | "pendente" | "travado";
export type PassoDaMoldura = { chave: ChaveDoPasso; estado: EstadoDoPasso; resumo?: ReactNode; onIr?: () => void };

export function MolduraDoAssistente({ passos, sub, acoes, children, rodape }: {
  passos: PassoDaMoldura[];
  /** Uma linha a mais sob o título do passo atual (por exemplo, onde o assistente do GitHub está). */
  sub?: ReactNode;
  /** No canto do título (por exemplo, GitHub ou pasta). */
  acoes?: ReactNode;
  children: ReactNode;
  rodape?: ReactNode;
}) {
  const visiveis = passos.filter((p) => PASSOS.some((d) => d.chave === p.chave));
  const atual = visiveis.find((p) => p.estado === "atual") ?? visiveis[0];
  const definicao = PASSOS.find((d) => d.chave === atual.chave)!;
  const numero = visiveis.indexOf(atual) + 1;
  return (
    <div className="grid gap-6 lg:grid-cols-[17rem_minmax(0,1fr)]" data-testid="assistente" data-passo={atual.chave}>
      <nav aria-label="Passos da publicação" className="lg:sticky lg:top-20 lg:self-start">
        <ol className="space-y-1" data-testid="passos">
          {visiveis.map((p, i) => {
            const d = PASSOS.find((x) => x.chave === p.chave)!;
            const clicavel = Boolean(p.onIr) && p.estado !== "atual" && p.estado !== "travado";
            const conteudo = (
              <>
                <span className={cn("tabular mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full text-xs font-semibold",
                  p.estado === "feito" ? "bg-success/15 text-success"
                    : p.estado === "atual" ? "bg-primary text-primary-foreground"
                    : "bg-muted text-muted-foreground")}>
                  {p.estado === "feito" ? <Check className="h-4 w-4" /> : p.estado === "travado" ? <Lock className="h-3.5 w-3.5" /> : i + 1}
                </span>
                <span className="min-w-0 flex-1">
                  <span className={cn("block text-sm", p.estado === "atual" ? "font-semibold text-foreground" : "font-medium text-foreground/80")}>{d.titulo}</span>
                  {p.resumo && <span className="mt-0.5 block truncate text-xs text-muted-foreground" data-testid="resumo-do-passo">{p.resumo}</span>}
                </span>
              </>
            );
            return (
              <li key={p.chave} aria-current={p.estado === "atual" ? "step" : undefined} data-estado={p.estado} data-chave={p.chave}>
                {clicavel ? (
                  <button type="button" onClick={p.onIr} className="flex w-full gap-3 rounded-lg px-3 py-2.5 text-left hover:bg-muted/60">{conteudo}</button>
                ) : (
                  <div className={cn("flex gap-3 rounded-lg px-3 py-2.5", p.estado === "atual" && "bg-primary/5 ring-1 ring-primary/30")}>{conteudo}</div>
                )}
              </li>
            );
          })}
        </ol>
      </nav>
      <section className="min-w-0 space-y-5" aria-labelledby="titulo-do-passo">
        <header className="flex flex-wrap items-start justify-between gap-4 border-b border-border pb-4">
          <div className="space-y-1">
            <p className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Passo {numero} de {visiveis.length}</p>
            <h2 id="titulo-do-passo" className="titulo-condensado text-2xl" data-testid="titulo-do-passo">{definicao.titulo}</h2>
            <p className="text-base text-muted-foreground">{definicao.texto}</p>
            {sub}
          </div>
          {acoes}
        </header>
        <div className="space-y-6">{children}</div>
        {rodape && (
          <footer className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-2 border-t border-border bg-background/95 px-1 py-3 backdrop-blur"
            data-testid="rodape-do-passo">
            {rodape}
          </footer>
        )}
      </section>
    </div>
  );
}
