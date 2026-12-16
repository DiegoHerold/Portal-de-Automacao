import type { Metadata } from "next";

import { AutomationsManager } from "@/components/automations/automations-manager";

export const metadata: Metadata = { title: "Automações" };

/** O título e "Nova automação" ficam no gerenciador (o botão abre a janela dele). */
export default function AutomationsPage() {
  return <AutomationsManager />;
}
