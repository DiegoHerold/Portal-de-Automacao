import type { Metadata } from "next";

import { PageTitle } from "@/components/shared/page-title";
import { AgentsManager } from "@/components/agents/agents-manager";
import { BotaoDasVersoes } from "@/components/agents/versoes-do-agent";

export const metadata: Metadata = { title: "Agents" };

export default function WorkersPage() {
  return (
    <div className="space-y-6">
      <PageTitle eyebrow="Infraestrutura" title="Agents" description="O Portal Biason de cada máquina: conexão, identidade e versão."
        actions={<BotaoDasVersoes />} />
      <AgentsManager />
    </div>
  );
}
