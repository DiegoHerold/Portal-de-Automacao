import type { Metadata } from "next";

import { ProtectedRoute } from "@/components/auth/protected-route";
import { JanelaDaMaquina } from "@/components/janela/janela-da-maquina";

export const metadata: Metadata = { title: "Esta máquina" };

/** A janela da máquina (ADR-033): sem o menu do Portal; o Portal Biason abre esta página na própria máquina. */
export default async function Page({ params }: { params: Promise<{ agentId: string }> }) {
  const { agentId } = await params;
  return (
    <ProtectedRoute>
      <JanelaDaMaquina agentId={agentId} />
    </ProtectedRoute>
  );
}
