import type { Metadata } from "next";

import { ComecarDistribuicao } from "@/components/distribuicao/comecar-distribuicao";

export const metadata: Metadata = { title: "Distribuir versão" };

/** ADR-095: guarda o começo da distribuição e abre a aba temporária "Distribuição" da automação. */
export default async function DistribuirVersaoPage({ params, searchParams }: {
  params: Promise<{ id: string; versaoId: string }>; searchParams: Promise<{ maquina?: string | string[] }>;
}) {
  const { id, versaoId } = await params;
  const { maquina } = await searchParams;
  const maquinas = (Array.isArray(maquina) ? maquina : maquina ? [maquina] : []).filter(Boolean);
  return <ComecarDistribuicao automationId={id} versaoId={versaoId} maquinas={maquinas} />;
}
