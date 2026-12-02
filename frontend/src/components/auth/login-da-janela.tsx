"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { Globe } from "lucide-react";

import { AVISO_SESSAO, VOLTAR_PARA } from "@/components/auth/auth-provider";
import { LoginForm } from "@/components/auth/login-form";
import { Button } from "@/components/ui/button";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { naCasca, pedirACasca } from "@/lib/casca";

type RegistroDoAgent = { tenant: string; client_id: string };

/** Para onde voltar ao entrar sozinho: a vista em que a sessão venceu, se era desta janela. */
function voltaDaJanela(janela: string): string {
  const inicio = `/janela/${encodeURIComponent(janela)}`;
  try {
    const volta = window.sessionStorage.getItem(VOLTAR_PARA);
    window.sessionStorage.removeItem(VOLTAR_PARA);
    window.sessionStorage.removeItem(AVISO_SESSAO);
    if (volta && volta.startsWith(inicio)) return volta;
  } catch {
    /* sem armazenamento */
  }
  return inicio;
}

/** O logo do Windows (quatro quadrados), sem depender de imagem. */
function LogoDoWindows() {
  return (
    <svg viewBox="0 0 16 16" className="h-4 w-4" aria-hidden>
      <path fill="currentColor" d="M0 2.2 6.5 1.3v6.3H0zM7.3 1.2 16 0v7.6H7.3zM0 8.4h6.5v6.3L0 13.8zM7.3 8.4H16V16l-8.7-1.2z" />
    </svg>
  );
}

/**
 * O login da janela da máquina (Fase 5c, ADR-041): na janela do Portal Biason, primeiro a **conta do Windows** (o
 * gerenciador de contas do Windows; muitas vezes sem senha) e **pelo navegador**; e-mail e senha como alternativa. A
 * sessão que sai é só desta máquina. Fora da janela (navegador comum), só e-mail e senha.
 */
export function LoginDaJanela({ janela }: { janela: string }) {
  const router = useRouter();
  const { concluirLogin } = useAuth();
  const [registro, setRegistro] = useState<RegistroDoAgent | null>(null);
  const [casca, setCasca] = useState(false);
  const [indo, setIndo] = useState<"windows" | "navegador" | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  // Até saber se a janela guardou um lembrete, nada de formulário (no servidor e no navegador comum, sai logo).
  const [lembrando, setLembrando] = useState(true);
  const tentou = useRef(false);

  // ADR-044: a janela guardou um lembrete do último login (cifrado pela conta do Windows): entra sozinha. Uma vez só
  // (cada lembrete vale uma vez; o efeito pode rodar de novo).
  useEffect(() => {
    if (tentou.current) return;
    tentou.current = true;
    if (!naCasca()) {
      setLembrando(false);
      return;
    }
    (async () => {
      try {
        const guardado = await pedirACasca<{ lembrete: string } | null>("sessao_lembrada");
        if (guardado?.lembrete) {
          try {
            const sessao = await apiRequest<{ access_token: string; lembrete?: string }>("/auth/janela/renovar", {
              method: "POST", body: JSON.stringify({ lembrete: guardado.lembrete, janela }) });
            await concluirLogin(sessao.access_token, sessao.lembrete);
            router.replace(voltaDaJanela(janela));
            return;
          } catch {
            await pedirACasca("esquecer_sessao").catch(() => undefined); // venceu ou saiu: entra de novo
          }
        }
      } catch {
        /* janela sem o pedido (versão antiga): login normal */
      }
      setLembrando(false);
    })();
  }, [concluirLogin, janela, router]);

  useEffect(() => {
    setCasca(naCasca());
    let vivo = true;
    apiRequest<{ janela_microsoft?: RegistroDoAgent }>("/auth/opcoes")
      .then((o) => { if (vivo && o.janela_microsoft) setRegistro(o.janela_microsoft); })
      .catch(() => undefined);
    return () => { vivo = false; };
  }, []);

  async function entrar(modo: "windows" | "navegador") {
    if (!registro) return;
    setErro(null);
    setIndo(modo);
    try {
      const r = await pedirACasca<{ id_token: string } | null>("login_microsoft", { modo, ...registro }, 300_000);
      if (!r) return; // a pessoa fechou a caixa
      const sessao = await apiRequest<{ access_token: string; lembrete?: string }>("/auth/microsoft/janela", {
        method: "POST", body: JSON.stringify({ id_token: r.id_token, janela }) });
      await concluirLogin(sessao.access_token, sessao.lembrete);
      router.push(`/janela/${encodeURIComponent(janela)}`);
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não deu para entrar com a Microsoft.");
    } finally {
      setIndo(null);
    }
  }

  const comMicrosoft = casca && registro;
  if (lembrando) {
    return <p className="py-6 text-center text-sm text-muted-foreground" data-testid="entrando-sozinho">Entrando…</p>;
  }
  return (
    <div className="space-y-6">
      {comMicrosoft && (
        <div className="space-y-3" data-testid="entrar-pela-janela">
          <Button size="lg" className="w-full" onClick={() => void entrar("windows")} disabled={indo !== null}>
            <LogoDoWindows /> {indo === "windows" ? "Entrando…" : "Entrar com a conta do Windows"}
          </Button>
          <Button size="lg" variant="outline" className="w-full" onClick={() => void entrar("navegador")} disabled={indo !== null}>
            <Globe className="h-4 w-4" /> {indo === "navegador" ? "Termine no navegador…" : "Entrar pelo navegador"}
          </Button>
          {erro && <p className="rounded-lg border border-destructive/40 bg-destructive/10 px-3 py-2 text-sm text-foreground" role="alert">{erro}</p>}
          <div className="flex items-center gap-3 pt-2 text-xs uppercase tracking-[0.14em] text-muted-foreground">
            <span className="h-px flex-1 bg-border" /> ou com e-mail e senha <span className="h-px flex-1 bg-border" />
          </div>
        </div>
      )}
      <LoginForm janela={janela} />
    </div>
  );
}
