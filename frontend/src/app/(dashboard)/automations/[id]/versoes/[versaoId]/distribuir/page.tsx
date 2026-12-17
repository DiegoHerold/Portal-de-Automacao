import type { Metadata } from "next";

import { DistribuirVersao } from "@/components/distribuicao/distribuir-versao";

export const metadata: Metadata = { title: "Distribuir versão" };

export default async function DistribuirVersaoPage({ params, searchParams }: {
  params: Promise<{ id: string; versaoId: string }>; searchParams: Promise<{ maquina?: string | string[] }>;
}) {
  const { id, versaoId } = await params;
  const { maquina } = await searchParams;
  const maquinas = (Array.isArray(maquina) ? maquina : maquina ? [maquina] : []).filter(Boolean);
  return <DistribuirVersao automationId={id} versaoId={versaoId} maquinasIniciais={maquinas} />;
}
