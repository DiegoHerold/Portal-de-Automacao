import type { Metadata } from "next";

import { AcompanharDistribuicao } from "@/components/distribuicao/acompanhar-distribuicao";

export const metadata: Metadata = { title: "Distribuição" };

export default async function DistribuicaoPage({ params }: { params: Promise<{ id: string; distribuicaoId: string }> }) {
  const { id, distribuicaoId } = await params;
  return <AcompanharDistribuicao automationId={id} distribuicaoId={distribuicaoId} />;
}
