"use client";

import { useState } from "react";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toast";
import { useAuth } from "@/hooks/use-auth";
import { apagarAgent } from "@/lib/agent-api";

/**
 * Apagar um Agent revogado (só quem gerencia Máquinas). A janela diz o que acontece antes de chamar o Portal; o erro
 * aparece nela, sem fechar.
 */
export function ApagarAgent({ agent, fechar, apagado }: {
  agent: { id: string; name: string }; fechar: () => void; apagado: () => void;
}) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [enviando, setEnviando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function confirmar() {
    setEnviando(true);
    setErro(null);
    try {
      await apagarAgent(token, agent.id);
      toast({ title: `Agent ${agent.name} apagado`, kind: "success" });
      apagado();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Erro na comunicação com o Portal.");
      setEnviando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={`Apagar o Agent ${agent.name}?`}
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button variant="destructive" onClick={() => void confirmar()} disabled={enviando}>{enviando ? "Apagando…" : "Apagar"}</Button>
      </>}>
      <div className="space-y-4" data-testid="apagar-agent">
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          <li>Ele some das telas de Agents e Máquinas.</li>
          <li>O histórico das execuções e a auditoria ficam guardados.</li>
          <li>A chave desta máquina não pode pedir cadastro de novo. Para usar a máquina, abra a janela do Portal Biason nela e
            clique em Pedir cadastro de novo: sai uma chave nova, com um código novo para aprovar em Máquinas.</li>
        </ul>
        {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      </div>
    </Modal>
  );
}
