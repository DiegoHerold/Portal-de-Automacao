"use client";

import { useEffect, useState } from "react";
import { Boxes, PackageCheck, Puzzle } from "lucide-react";

import { ComponentesManager } from "@/components/runtimes/componentes-manager";
import { PythonDasMaquinasManager } from "@/components/runtimes/python-das-maquinas";
import { RuntimesManager } from "@/components/runtimes/runtimes-manager";
import { cn } from "@/lib/utils";

/** Runtimes em três abas: os runtimes e as versões, o Python das máquinas (Agent 0.5.0: preparar, assinar, quem usa) e o
 * catálogo de componentes. A aba fica no endereço. */
const ABAS = [
  { id: "runtimes", rotulo: "Runtimes", icone: Boxes },
  { id: "python", rotulo: "Python das máquinas", icone: PackageCheck },
  { id: "componentes", rotulo: "Componentes", icone: Puzzle },
] as const;
type Aba = (typeof ABAS)[number]["id"];

export function RuntimesEComponentes() {
  const [aba, setAba] = useState<Aba>("runtimes");

  useEffect(() => {
    const ler = () => {
      const hash = window.location.hash.replace("#", "");
      setAba(hash === "componentes" || hash === "python" ? hash : "runtimes");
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
      {aba === "runtimes" ? <RuntimesManager /> : aba === "python" ? <PythonDasMaquinasManager /> : <ComponentesManager />}
    </div>
  );
}
