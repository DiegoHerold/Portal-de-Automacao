"use client";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { AlertCircle, ArrowLeft } from "lucide-react";

import { AVISO_SESSAO, VOLTAR_PARA } from "@/components/auth/auth-provider";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useAuth } from "@/hooks/use-auth";
import { ErroDaApi } from "@/lib/api";
import { caminhoInterno, trocarCodigoMicrosoft } from "@/lib/auth";

/*
 * Volta do login com conta Microsoft (27/11/2026). O Portal manda para cá com o código de troca no
 * fragmento (#c=..., vale 60 s e uma vez) ou com o motivo da recusa (#erro=...). O código sai da
 * barra de endereço antes de qualquer pedido e vira a mesma sessão do login por senha.
 */

const MOTIVOS: Record<string, string> = {
  sem_vinculo: "Esta conta Microsoft não tem usuário no Portal com o mesmo e-mail. Peça o convite a quem gerencia os usuários, ou entre com e-mail e senha e ligue a conta em Configurações > Conta e aparência.",
  conta_inativa: "Sua conta no Portal está inativa. Fale com quem gerencia os usuários.",
  tenant_errado: "Esta conta Microsoft é de outra organização. Use a sua conta da Biason.",
  estado_invalido: "O login com a Microsoft venceu ou foi aberto em outra janela. Tente de novo.",
  provedor_indisponivel: "Não foi possível entrar com a Microsoft agora. Tente de novo ou entre com e-mail e senha.",
  limite: "Muitas tentativas seguidas. Espere um minuto e tente de novo.",
};

export function mensagemDoMotivo(motivo: string | null | undefined): string {
  return MOTIVOS[motivo ?? ""] ?? MOTIVOS.estado_invalido;
}

export function LoginMicrosoft() {
  const router = useRouter();
  const { concluirLogin } = useAuth();
  const [erro, setErro] = useState<string | null>(null);
  const comecou = useRef(false);

  useEffect(() => {
    if (comecou.current) return;
    comecou.current = true;
    const fragmento = new URLSearchParams(window.location.hash.slice(1));
    const codigo = fragmento.get("c");
    const motivo = fragmento.get("erro");
    window.history.replaceState(null, "", "/login/microsoft");  // o código não fica na barra nem no histórico
    if (!codigo) {
      setErro(mensagemDoMotivo(motivo));
      return;
    }
    void (async () => {
      try {
        const sessao = await trocarCodigoMicrosoft(codigo);
        await concluirLogin(sessao.access_token);
        let volta: string | null = null;
        try {
          volta = caminhoInterno(window.sessionStorage.getItem(VOLTAR_PARA));
          window.sessionStorage.removeItem(VOLTAR_PARA);
          window.sessionStorage.removeItem(AVISO_SESSAO);
        } catch {
          /* sem armazenamento */
        }
        router.replace(caminhoInterno(sessao.destino) ?? volta ?? "/dashboard");
      } catch (err) {
        const motivoDaTroca = err instanceof ErroDaApi ? (err.dados?.motivo as string | undefined) : undefined;
        setErro(motivoDaTroca ? mensagemDoMotivo(motivoDaTroca) : "Não foi possível falar com o Portal agora. Tente de novo.");
      }
    })();
  }, [concluirLogin, router]);

  if (erro) {
    return (
      <div className="space-y-5" data-testid="login-microsoft-recusado">
        <div role="alert" className="flex items-start gap-2 rounded-lg border border-destructive/30 bg-destructive/5 px-3 py-2.5 text-sm text-destructive">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" /> {erro}
        </div>
        <Button asChild size="lg" className="w-full">
          <Link href="/login"><ArrowLeft className="h-4 w-4" /> Voltar ao login</Link>
        </Button>
      </div>
    );
  }
  return (
    <p className="flex items-center gap-2 text-base text-muted-foreground" data-testid="login-microsoft-entrando">
      <Spinner /> Entrando com a sua conta Microsoft…
    </p>
  );
}
