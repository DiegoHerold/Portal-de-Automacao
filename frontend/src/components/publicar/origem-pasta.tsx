"use client";

import { useRef, useState } from "react";
import { FolderOpen } from "lucide-react";

import { LoadingState } from "@/components/shared/loading-state";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { lerPasta, type PastaLida, type Rascunho } from "@/lib/publicar";

/**
 * O botão que abre a escolha de uma pasta (``<input webkitdirectory>``) e lê a lista, mostrando o andamento.
 * Usado na origem e para retomar um envio depois de recarregar a página.
 */
export function EscolherPasta({ rotulo, onLida, desabilitado, testid, variante = "primary" }: {
  rotulo: string;
  onLida: (pasta: PastaLida) => Promise<void> | void;
  desabilitado?: boolean;
  testid: string;
  variante?: "primary" | "outline";
}) {
  const campo = useRef<HTMLInputElement | null>(null);
  const [lendo, setLendo] = useState<{ lidos: number; total: number } | null>(null);
  const [erro, setErro] = useState<string | null>(null);

  async function escolhida(lista: FileList | null) {
    if (!lista || lista.length === 0) return;
    setErro(null);
    setLendo({ lidos: 0, total: lista.length });
    try {
      const lida = await lerPasta(lista, (lidos, total) => setLendo({ lidos, total }));
      if (!lida.pasta || lida.arquivos.length === 0) throw new Error("A pasta escolhida está vazia.");
      setLendo(null);
      await onLida(lida);
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não deu para ler a pasta.");
    } finally {
      setLendo(null);
      if (campo.current) campo.current.value = "";
    }
  }

  return (
    <div className="space-y-2">
      <input
        ref={(el) => {
          campo.current = el;
          // webkitdirectory não está nos tipos do React: vai direto no elemento.
          el?.setAttribute("webkitdirectory", "");
          el?.setAttribute("directory", "");
        }}
        type="file"
        multiple
        className="hidden"
        data-testid={testid}
        onChange={(e) => void escolhida(e.target.files)}
      />
      <Button variant={variante} onClick={() => campo.current?.click()} disabled={desabilitado || lendo !== null}>
        {lendo ? <Spinner className="h-4 w-4" /> : <FolderOpen className="h-4 w-4" />} {rotulo}
      </Button>
      {lendo && (
        <p className="text-sm text-muted-foreground" aria-live="polite">
          Lendo a pasta: <span className="tabular">{lendo.lidos.toLocaleString("pt-BR")} de {lendo.total.toLocaleString("pt-BR")}</span> arquivos
        </p>
      )}
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
    </div>
  );
}

/** Origem "Pasta local": o navegador manda só a lista e os arquivos de regra; o Portal decide o que entra. */
export function OrigemPasta({ onPreparado }: { onPreparado: (r: Rascunho, locais: Map<string, File>) => void }) {
  const { token } = useAuth();
  const [lida, setLida] = useState<PastaLida | null>(null);
  const [preparando, setPreparando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function preparar(pasta: PastaLida) {
    if (!token) return;
    setLida(pasta);
    setPreparando(true);
    setErro(null);
    try {
      const r = await apiRequest<Rascunho>("/publicacao/rascunhos/pasta", {
        method: "POST", token, body: JSON.stringify({ pasta: pasta.pasta, arquivos: pasta.arquivos, textos: pasta.textos }),
      });
      onPreparado(r, pasta.locais);
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não deu para preparar.");
    } finally {
      setPreparando(false);
    }
  }

  return (
    <div className="space-y-4" data-testid="origem-pasta">
      <ul className="list-disc space-y-1.5 pl-5 text-sm text-muted-foreground">
        <li>Escolha a pasta da automação, a que tem o <span className="tabular">automation.yaml</span> na raiz.</li>
        <li>Primeiro vai só a lista de arquivos e as regras (<span className="tabular">.gitignore</span>, <span className="tabular">.deployignore</span>).
          O Portal decide o que entra e mostra o relatório; os arquivos só vão depois, quando você enviar.</li>
        <li>Ambientes Python, Git e caches nunca entram: vão somados numa linha só.</li>
      </ul>
      <EscolherPasta rotulo="Escolher a pasta" onLida={preparar} desabilitado={preparando} testid="escolher-pasta" />
      {lida && (
        <p className="text-sm" data-testid="pasta-lida">
          Pasta <b>{lida.pasta}</b>: <span className="tabular">{lida.total.toLocaleString("pt-BR")}</span> arquivos
          {lida.somadas > 0 ? ` · ${lida.somadas} ${lida.somadas === 1 ? "pasta que nunca entra somada" : "pastas que nunca entram somadas"}` : ""}
          {" · "}{Object.keys(lida.textos).length} arquivo(s) de regra lidos
        </p>
      )}
      {preparando && <LoadingState label="Montando o relatório…" />}
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
    </div>
  );
}
