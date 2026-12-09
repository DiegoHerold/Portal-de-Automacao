"use client";

import Link from "next/link";
import { useState } from "react";
import { ArrowLeft, FileArchive, Github, MonitorCog, PackageCheck } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Modal } from "@/components/ui/modal";
import { NovaInstalada } from "@/components/automations/nova-instalada";
import { ZipImportFlow } from "@/components/automations/zip-import-flow";
import { GithubImportFlow } from "@/components/automations/github-import-flow";
import type { Category } from "@/types/category";
import type { Worker } from "@/types/worker";

type Mode = "choose" | "instalada" | "zip" | "github";

export function NewAutomationDialog({
  open,
  onClose,
  categories,
  workers,
  onImported,
}: {
  open: boolean;
  onClose: () => void;
  categories: Category[];
  workers: Worker[];
  onImported: () => void;
}) {
  const [mode, setMode] = useState<Mode>("choose");

  function handleClose() {
    setMode("choose");
    onClose();
  }

  const titles: Record<Mode, { title: string; description: string }> = {
    choose: {
      title: "Nova automação",
      description: "Publique o pacote que o Agent roda, ou ligue uma automação já instalada numa máquina.",
    },
    instalada: {
      title: "Instalada numa máquina",
      description: "A automação já está na máquina e fala com o Portal pelo SDK.",
    },
    zip: { title: "Enviar pacote ZIP", description: "Envie um pacote com automation.yaml para validação e importação." },
    github: { title: "Importar do GitHub", description: "Conecte um repositório e selecione as automações a importar." },
  };

  return (
    <Modal open={open} onClose={handleClose} title={titles[mode].title} description={titles[mode].description} className="max-w-3xl">
      {mode !== "choose" && (
        <button
          onClick={() => setMode("choose")}
          className="mb-4 flex items-center gap-1.5 text-xs text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-3.5 w-3.5" /> Escolher outro método
        </button>
      )}

      {mode === "choose" && (
        <div className="space-y-3">
          <Link
            href="/automations/publicar"
            data-testid="publicar-do-github-ou-pasta"
            className="flex w-full items-start gap-4 rounded-lg border-2 border-primary/40 p-5 text-left transition-colors hover:border-primary hover:bg-primary/5"
          >
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-md bg-primary/10 text-primary">
              <PackageCheck className="h-6 w-6" />
            </span>
            <span className="space-y-1">
              <span className="flex flex-wrap items-center gap-2 text-lg font-semibold text-titulo">
                Publicar do GitHub ou de uma pasta <Badge tone="primary">Recomendado</Badge>
              </span>
              <span className="block text-sm text-muted-foreground">
                O Portal mostra o que entra no pacote, o que fica fora e as pendências antes de publicar. Depois, a
                versão é assinada no Portal Biason e vai para as máquinas pelo Agent.
              </span>
            </span>
          </Link>
          <button
            onClick={() => setMode("instalada")}
            className="flex w-full items-start gap-4 rounded-lg border border-border p-5 text-left transition-colors hover:border-primary hover:bg-primary/5"
          >
            <span className="flex h-11 w-11 shrink-0 items-center justify-center rounded-md bg-muted text-foreground">
              <MonitorCog className="h-6 w-6" />
            </span>
            <span className="space-y-1">
              <span className="block text-lg font-semibold text-titulo">Instalada numa máquina</span>
              <span className="block text-sm text-muted-foreground">
                Como a Integração Contábil: a automação fica na máquina e fala com o Portal pelo SDK. Você informa o
                nome e a máquina; o Portal gera o comando para ligar.
              </span>
            </span>
          </button>
          <p className="pt-2 text-xs font-medium uppercase tracking-wide text-muted-foreground">Importação antiga (pacote para o Agent)</p>
          <div className="grid gap-3 sm:grid-cols-2">
            <ChoiceCard
              icon={Github}
              title="Importar do GitHub"
              description="Descobre automation.yaml em um repositório conectado."
              onClick={() => setMode("github")}
            />
            <ChoiceCard
              icon={FileArchive}
              title="Enviar pacote ZIP"
              description="Envie manualmente um pacote com automation.yaml."
              onClick={() => setMode("zip")}
            />
          </div>
        </div>
      )}

      {mode === "instalada" && <NovaInstalada categories={categories} criada={onImported} />}

      {mode === "zip" && (
        <ZipImportFlow
          categories={categories}
          workers={workers}
          onImported={() => {
            onImported();
            handleClose();
          }}
        />
      )}

      {mode === "github" && (
        <GithubImportFlow
          categories={categories}
          workers={workers}
          onImported={() => {
            onImported();
          }}
        />
      )}
    </Modal>
  );
}

function ChoiceCard({
  icon: Icon,
  title,
  description,
  onClick,
}: {
  icon: React.ComponentType<{ className?: string }>;
  title: string;
  description: string;
  onClick: () => void;
}) {
  return (
    <button
      onClick={onClick}
      className="flex flex-col items-start gap-2 rounded-lg border border-border p-4 text-left transition-colors hover:border-primary hover:bg-primary/5"
    >
      <span className="flex h-9 w-9 items-center justify-center rounded-md bg-muted text-foreground">
        <Icon className="h-4.5 w-4.5" />
      </span>
      <span className="text-sm font-medium">{title}</span>
      <span className="text-xs text-muted-foreground">{description}</span>
    </button>
  );
}
