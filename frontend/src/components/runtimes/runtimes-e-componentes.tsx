"use client";

import { useEffect, useState } from "react";
import { Boxes, Puzzle } from "lucide-react";

import { ComponentesManager } from "@/components/runtimes/componentes-manager";
import { RuntimesManager } from "@/components/runtimes/runtimes-manager";
import { cn } from "@/lib/utils";

/** Runtimes em duas abas (Fase 3): os runtimes e as versões, e o catálogo de componentes. A aba fica no endereço. */
const ABAS = [
  { id: "runtimes", rotulo: "Runtimes", icone: Boxes },
  { id: "componentes", rotulo: "Componentes", icone: Puzzle },
] as const;
type Aba = (typeof ABAS)[number]["id"];

export function RuntimesEComponentes() {
  const [aba, setAba] = useState<Aba>("runtimes");

  useEffect(() => {
    const ler = () => {
      const hash = window.location.hash.replace("#", "");
      setAba(hash === "componentes" ? "componentes" : "runtimes");
    };
    ler();
    window.addEventListener("hashchange", ler);
    return () => window.removeEventListener("hashchange", ler);
  }, []);

  function abrir(nova: Aba) {
    setAba(nova);
    window.history.replaceState(null, "", `#${nova}`);
  }

  return (
    <div className="space-y-6">
      <nav aria-label="Seções de Runtimes" className="flex gap-1 overflow-x-auto border-b border-border">
        {ABAS.map(({ id, rotulo, icone: Icone }) => (
          <button key={id} type="button" onClick={() => abrir(id)} aria-current={aba === id ? "page" : undefined}
            className={cn("-mb-px flex shrink-0 items-center gap-2 border-b-2 px-4 py-2.5 font-medium transition-colors",
              aba === id ? "border-primary text-titulo" : "border-transparent text-muted-foreground hover:text-foreground")}>
            <Icone className="h-4 w-4" aria-hidden /> {rotulo}
          </button>
        ))}
      </nav>
      {aba === "runtimes" ? <RuntimesManager /> : <ComponentesManager />}
    </div>
  );
}
