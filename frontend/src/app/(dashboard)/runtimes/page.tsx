import type { Metadata } from "next";

import { RuntimesEComponentes } from "@/components/runtimes/runtimes-e-componentes";
import { PageTitle } from "@/components/shared/page-title";

export const metadata: Metadata = { title: "Runtimes" };

export default function RuntimesPage() {
  return (
    <div className="space-y-6">
      <PageTitle
        eyebrow="Catálogo"
        title="Runtimes"
        description="Runtimes e versões publicadas, e os componentes que as automações pedem das máquinas."
      />
      <RuntimesEComponentes />
    </div>
  );
}
