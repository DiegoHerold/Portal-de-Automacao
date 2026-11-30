"use client";

import { useEffect, useState } from "react";
import { Link2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { ligarContaMicrosoft, opcoesDeLogin } from "@/lib/auth";
import { formatDate } from "@/lib/utils";

/*
 * Conta Microsoft (27/11/2026): só aparece com o login Microsoft ligado no Portal. A própria pessoa,
 * já logada, liga a conta dela; daí em diante entra com "Entrar com Microsoft". Desligar fica com
 * quem gerencia os usuários. A Microsoft volta para /settings?microsoft=<resultado>#conta.
 */

const RECUSAS: Record<string, string> = {
  ja_ligada_a_outra_pessoa: "Esta conta Microsoft já está ligada a outra pessoa no Portal. Use a sua própria conta.",
  conta_ja_ligada: "Sua conta já está ligada a outra conta Microsoft. Para trocar, peça a quem gerencia os usuários para desligar.",
  tenant_errado: "Esta conta Microsoft é de outra organização. Use a sua conta da Biason.",
  conta_inativa: "Sua conta no Portal está inativa. Fale com quem gerencia os usuários.",
  provedor_indisponivel: "Não foi possível falar com a Microsoft agora. Tente de novo.",
  estado_invalido: "A ligação com a Microsoft venceu ou foi aberta em outra janela. Tente de novo.",
};

export function ContaMicrosoft() {
  const { token } = useAuth();
  const { toast } = useToast();
  const [disponivel, setDisponivel] = useState(false);
  const [recusa, setRecusa] = useState<string | null>(null);
  const [indo, setIndo] = useState(false);
  const conta = useApi<{ ligada: boolean; desde: string | null }>(disponivel ? "/auth/microsoft/conta" : null);

  useEffect(() => {
    let vivo = true;
    void opcoesDeLogin().then((o) => vivo && setDisponivel(o.microsoft));
    return () => { vivo = false; };
  }, []);

  // A volta da Microsoft: mostra o resultado e tira o "?microsoft=" do endereço.
  useEffect(() => {
    const busca = new URLSearchParams(window.location.search);
    const resultado = busca.get("microsoft");
    if (!resultado) return;
    busca.delete("microsoft");
    const resto = busca.toString();
    window.history.replaceState(null, "", `${window.location.pathname}${resto ? `?${resto}` : ""}${window.location.hash}`);
    if (resultado === "ligada") {
      toast({ title: "Conta Microsoft ligada", description: "Da próxima vez, use Entrar com Microsoft no login.", kind: "success" });
    } else {
      setRecusa(RECUSAS[resultado] ?? RECUSAS.estado_invalido);
    }
  }, [toast]);

  async function ligar() {
    if (!token) return;
    setRecusa(null);
    setIndo(true);
    try {
      const { url } = await ligarContaMicrosoft(token);
      window.location.assign(url);
    } catch (err) {
      setRecusa(err instanceof Error ? err.message : RECUSAS.provedor_indisponivel);
      setIndo(false);
    }
  }

  if (!disponivel) return null;
  const ligada = conta.data?.ligada === true;
  return (
    <section className="space-y-4" data-testid="conta-microsoft">
      <h2 className="titulo-condensado text-2xl">Conta Microsoft</h2>
      <div className="space-y-3 rounded-xl border border-border bg-card p-5 shadow-sm">
        {conta.loading ? (
          <p className="flex items-center gap-2 text-sm text-muted-foreground"><Spinner /> Carregando…</p>
        ) : ligada ? (
          <>
            <p className="flex items-center gap-2 font-medium text-titulo" data-testid="conta-microsoft-ligada">
              <Link2 className="h-4 w-4 text-success" /> Ligada desde {formatDate(conta.data?.desde)}
            </p>
            <p className="text-sm text-muted-foreground">
              No login, use <b>Entrar com Microsoft</b>. Para desligar, fale com quem gerencia os usuários.
            </p>
          </>
        ) : (
          <>
            <p className="text-sm">
              Ligue a sua conta Microsoft da Biason para entrar no Portal com ela, sem senha nem código por e-mail.
              A Microsoft vai pedir para você escolher a conta.
            </p>
            <Button onClick={() => void ligar()} disabled={indo || !token}>
              {indo && <Spinner />} Ligar conta Microsoft
            </Button>
          </>
        )}
        {recusa && <p role="alert" className="text-sm text-destructive">{recusa}</p>}
      </div>
    </section>
  );
}
