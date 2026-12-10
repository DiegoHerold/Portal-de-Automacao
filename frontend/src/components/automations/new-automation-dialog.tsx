"use client";

import Link from "next/link";
import { useState, type ReactNode } from "react";
import { ArrowLeft, FolderOpen, Github, MonitorCog } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Modal } from "@/components/ui/modal";
import { NovaInstalada } from "@/components/automations/nova-instalada";
import { ZipImportFlow } from "@/components/automations/zip-import-flow";
import { cn } from "@/lib/utils";
import type { Category } from "@/types/category";
import type { Worker } from "@/types/worker";

/*
 * Nova automação (10/12/2026): um caminho só para o GitHub (o assistente de Publicar automação), a pasta deste PC e a
 * automação instalada numa máquina. O ZIP pronto fica num link discreto no pé.
 */

type Mode = "choose" | "instalada" | "zip";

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
      description: "De onde vem a automação?",
    },
    instalada: {
      title: "Instalada numa máquina",
      description: "A automação já está na máquina e fala com o Portal pelo SDK.",
    },
    zip: { title: "Enviar pacote ZIP", description: "Envie um pacote com automation.yaml para validação e importação." },
  };

  return (
    <Modal open={open} onClose={handleClose} title={titles[mode].title} description={titles[mode].description} className="max-w-3xl">
      {mode !== "choose" && (
        <button
          onClick={() => setMode("choose")}
          className="mb-4 flex items-center gap-1.5 text-sm text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="h-4 w-4" /> Escolher outro caminho
        </button>
      )}

      {mode === "choose" && (
        <div className="space-y-3">
          <Link href="/automations/publicar" data-testid="nova-do-github" className={cn(CARTAO, "border-2 border-primary/40")}>
            <Icone destaque><Github className="h-6 w-6" /></Icone>
            <Texto titulo={<>Do GitHub <Badge tone="primary">Recomendado</Badge></>}>
              Escolha a conexão, o repositório e o ramo. O Portal confere se a automação está no padrão, mostra o que corrigir
              (com o texto pronto para a IA) e, depois de publicada e assinada, envia para as máquinas.
            </Texto>
          </Link>
          <Link href="/automations/publicar?origem=pasta" data-testid="nova-da-pasta" className={cn(CARTAO, "border border-border")}>
            <Icone><FolderOpen className="h-6 w-6" /></Icone>
            <Texto titulo="De uma pasta deste PC">
              Para a automação que ainda não está no GitHub. O Portal confere a pasta e recebe só os arquivos que entram no pacote.
            </Texto>
          </Link>
          <button type="button" onClick={() => setMode("instalada")} className={cn(CARTAO, "border border-border")}>
            <Icone><MonitorCog className="h-6 w-6" /></Icone>
            <Texto titulo="Instalada numa máquina">
              Como a Integração Contábil: a automação fica na máquina e fala com o Portal pelo SDK. Você informa o nome e a
              máquina; o Portal gera o comando para ligar.
            </Texto>
          </button>
          <p className="pt-2 text-center text-sm text-muted-foreground">
            Já tem um pacote ZIP pronto?{" "}
            <button type="button" onClick={() => setMode("zip")} data-testid="enviar-zip"
              className="font-medium text-primary underline-offset-4 hover:underline">
              Enviar pacote ZIP
            </button>
          </p>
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
    </Modal>
  );
}

const CARTAO = "flex w-full items-start gap-4 rounded-lg p-5 text-left transition-colors hover:border-primary hover:bg-primary/5";

function Icone({ destaque = false, children }: { destaque?: boolean; children: ReactNode }) {
  return (
    <span className={cn("flex h-11 w-11 shrink-0 items-center justify-center rounded-md",
      destaque ? "bg-primary/10 text-primary" : "bg-muted text-foreground")}>
      {children}
    </span>
  );
}

function Texto({ titulo, children }: { titulo: ReactNode; children: ReactNode }) {
  return (
    <span className="space-y-1">
      <span className="flex flex-wrap items-center gap-2 text-lg font-semibold text-titulo">{titulo}</span>
      <span className="block text-sm text-muted-foreground">{children}</span>
    </span>
  );
}
