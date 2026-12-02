import type { ReactNode } from "react";

/*
 * O login dentro da janela do Portal Biason (a janela da máquina, ADR-033/040): sem o painel de apresentação do Portal,
 * um cartão só, com a marca do Portal Biason (o "P" da faixa de cima da janela) e o que acontece ao entrar. O
 * formulário é o mesmo do Portal.
 */
export function AcessoDaJanela({ children }: { children: ReactNode }) {
  return (
    <main className="flex min-h-screen items-center justify-center bg-background px-6 py-10" data-testid="acesso-da-janela">
      <div className="w-full max-w-md">
        <div className="rounded-2xl border border-b-4 border-b-nevoa bg-card p-8 shadow-sm">
          <div className="mb-6 flex items-center gap-3">
            <span className="flex h-11 w-11 items-center justify-center rounded-xl bg-sidebar text-xl font-bold text-white" aria-hidden>P</span>
            <div>
              <p className="eyebrow">Portal Biason</p>
              <p className="text-sm text-muted-foreground">Automações desta máquina</p>
            </div>
          </div>
          <h1 className="titulo-condensado text-2xl text-titulo">Entrar nesta máquina</h1>
          <div className="mt-6">{children}</div>
        </div>
        <p className="mt-4 text-center text-xs text-muted-foreground">
          Mesmo login do Portal. Depois de entrar, a janela fica conectada nesta conta do Windows por 30 dias;
          use Sair para desconectar.
        </p>
      </div>
    </main>
  );
}
