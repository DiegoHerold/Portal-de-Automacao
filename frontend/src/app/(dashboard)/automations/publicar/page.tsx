import type { Metadata } from "next";
import { Suspense } from "react";

import { PublicarAutomacao } from "@/components/publicar/publicar-automacao";
import { LoadingState } from "@/components/shared/loading-state";

export const metadata: Metadata = { title: "Publicar automação" };

export default function PublicarAutomacaoPage() {
  return (
    <Suspense fallback={<LoadingState label="Abrindo…" />}>
      <PublicarAutomacao />
    </Suspense>
  );
}
