"use client";

import { useState } from "react";

import { useAuth } from "@/hooks/use-auth";
import { veDetalhesTecnicos } from "@/lib/permissions";
import { ArtefatosView } from "@/components/artefatos/artefatos-view";
import { PageTitle } from "@/components/shared/page-title";
import { StorageManager } from "@/components/storage/storage-manager";
import { Tabs } from "@/components/ui/tabs";

/** Artefatos (ADR-082): os arquivos entregues. Quem tem "Detalhes técnicos" também vê o armazenamento de antes. */
export function PaginaDeArtefatos() {
  const { user } = useAuth();
  const tecnica = veDetalhesTecnicos(user);
  const [aba, setAba] = useState("arquivos");
  return (
    <div className="space-y-6">
      <PageTitle eyebrow="Resultados" title="Artefatos"
        description="Os arquivos que as automações entregaram: planilhas, relatórios e documentos. Busque pelo nome ou pela empresa e baixe." />
      {tecnica && (
        <Tabs items={[{ value: "arquivos", label: "Arquivos" }, { value: "tecnico", label: "Armazenamento (técnico)" }]}
          value={aba} onValueChange={setAba} />
      )}
      {tecnica && aba === "tecnico" ? <StorageManager /> : <ArtefatosView />}
    </div>
  );
}
