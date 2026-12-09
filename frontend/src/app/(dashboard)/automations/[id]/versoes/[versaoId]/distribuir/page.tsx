import type { Metadata } from "next";

import { DistribuirVersao } from "@/components/distribuicao/distribuir-versao";

export const metadata: Metadata = { title: "Distribuir versão" };

export default async function DistribuirVersaoPage({ params }: { params: Promise<{ id: string; versaoId: string }> }) {
  const { id, versaoId } = await params;
  return <DistribuirVersao automationId={id} versaoId={versaoId} />;
}
