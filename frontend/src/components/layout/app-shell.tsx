"use client";

import { useState } from "react";
import type { PropsWithChildren } from "react";
import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { ShieldOff } from "lucide-react";

import { AppHeader } from "@/components/layout/app-header";
import { AppSidebar, MobileSidebar } from "@/components/layout/app-sidebar";
import { BotaoVoltar } from "@/components/layout/botao-voltar";
import { RealtimeStatusProvider } from "@/components/layout/realtime-provider";
import { useAuth } from "@/hooks/use-auth";
import { ALL_NAV_ITEMS } from "@/lib/navigation";
import { abaDaVisaoSimples, itemVisivel, veDetalhesTecnicos } from "@/lib/permissions";

/** Telas de trabalho em quadro (editor de fluxo e execução ao vivo): ocupam a área toda, sem margem nem "Voltar". */
export function ehAreaDeTrabalho(caminho: string): boolean {
  return /^\/flows\/(execucoes\/)?[^/]+$/.test(caminho) && caminho !== "/flows/execucoes";
}

export function AppShell({ children }: PropsWithChildren) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const area = ehAreaDeTrabalho(usePathname() ?? "/");

  return (
    <RealtimeStatusProvider>
      <div className="flex min-h-screen">
        <AppSidebar />
        <MobileSidebar open={mobileOpen} onClose={() => setMobileOpen(false)} />
        <div className="flex min-w-0 flex-1 flex-col">
          <AppHeader onOpenSidebar={() => setMobileOpen(true)} />
          {area ? (
            <main className="flex min-h-0 w-full flex-1 flex-col">
              <GuardaDaAba>{children}</GuardaDaAba>
            </main>
          ) : (
            <main className="mx-auto w-full max-w-[110rem] flex-1 space-y-8 px-5 py-7 sm:px-8 lg:px-12 lg:py-10">
              <BotaoVoltar />
              <GuardaDaAba>{children}</GuardaDaAba>
            </main>
          )}
        </div>
      </div>
    </RealtimeStatusProvider>
  );
}

/** A tela de uma funcionalidade fora do papel da pessoa não abre, nem pelo link (Papéis globais). */
function GuardaDaAba({ children }: PropsWithChildren) {
  const pathname = usePathname();
  const router = useRouter();
  const { user } = useAuth();
  const aba = [...ALL_NAV_ITEMS].sort((a, b) => b.href.length - a.href.length)
    .find((i) => pathname === i.href || pathname.startsWith(`${i.href}/`));
  // ADR-082: na visão simples, as abas técnicas (Máquinas, Agents, Execuções...) não abrem nem pelo endereço.
  const liberada = !user || !aba || (itemVisivel(aba, user) && (veDetalhesTecnicos(user) || abaDaVisaoSimples(aba.href)));
  // Quem não tem o Painel (a tela de entrada) vai para a primeira tela que o papel dá.
  const primeira = user && !liberada && pathname === "/dashboard"
    ? ALL_NAV_ITEMS.find((i) => i.funcionalidade && itemVisivel(i, user))?.href : undefined;
  useEffect(() => { if (primeira) router.replace(primeira); }, [primeira, router]);
  if (liberada) return <>{children}</>;
  return (
    <div className="flex items-start gap-4 rounded-xl border border-border bg-card p-8" data-testid="sem-acesso">
      <ShieldOff className="h-8 w-8 shrink-0 text-muted-foreground" />
      <div>
        <p className="titulo-condensado text-2xl">Sem acesso a {aba.label}</p>
        <p className="mt-1 text-muted-foreground">O seu papel não inclui esta aba. Peça a um administrador, em Papéis.</p>
      </div>
    </div>
  );
}
