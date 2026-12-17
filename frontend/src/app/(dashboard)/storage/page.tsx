import type { Metadata } from "next";

import { PaginaDeArtefatos } from "@/components/artefatos/pagina-de-artefatos";

export const metadata: Metadata = { title: "Artefatos" };

export default function StoragePage() {
  return <PaginaDeArtefatos />;
}
