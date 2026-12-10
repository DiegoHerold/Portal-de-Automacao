"use client";

import { useRef, useState, type ReactNode } from "react";
import { Check, Copy, Sparkles } from "lucide-react";

import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";
import { copiarTexto } from "@/lib/copiar";
import { cn } from "@/lib/utils";

/**
 * O texto pronto para a IA (``lib/prompt-de-correcao.ts``): só leitura, com Copiar. O ``rodape`` diz o que fazer
 * depois (ex.: "Depois do push, clique em Preparar de novo.").
 */
export function TextoParaAIa({ titulo, descricao, texto, rodape, testid = "texto-para-a-ia" }: {
  titulo: string;
  descricao: string;
  texto: string;
  rodape?: ReactNode;
  testid?: string;
}) {
  const { toast } = useToast();
  const [copiado, setCopiado] = useState(false);
  const blocoRef = useRef<HTMLPreElement>(null);

  async function copiar() {
    if (await copiarTexto(texto)) {
      setCopiado(true);
      window.setTimeout(() => setCopiado(false), 2500);
      return;
    }
    // Navegador recusou: deixa o texto selecionado para o Ctrl+C.
    if (blocoRef.current) window.getSelection()?.selectAllChildren(blocoRef.current);
    toast({ title: "Não consegui copiar sozinho", description: "O texto ficou selecionado: use Ctrl+C.", kind: "warning" });
  }

  return (
    <section id="texto-para-a-ia" className="scroll-mt-24 rounded-xl border border-primary/30 bg-card shadow-sm" data-testid={testid}>
      <div className="flex flex-wrap items-start justify-between gap-4 border-b border-border p-5">
        <div className="min-w-0">
          <h2 className="titulo-condensado flex items-center gap-2 text-xl"><Sparkles className="h-5 w-5 text-primary" /> {titulo}</h2>
          <p className="mt-0.5 text-sm text-muted-foreground">{descricao}</p>
        </div>
        <Button type="button" variant={copiado ? "outline" : "primary"} onClick={() => void copiar()} data-testid="copiar-texto-para-a-ia"
          className={cn("min-w-[9rem]", copiado && "border-success text-success")}>
          {copiado ? <Check className="h-4 w-4" /> : <Copy className="h-4 w-4" />} {copiado ? "Copiado" : "Copiar"}
        </Button>
      </div>
      <div className="space-y-4 p-5">
        <pre ref={blocoRef} data-testid="texto-do-prompt" aria-label={titulo}
          className="max-h-[32rem] overflow-y-auto whitespace-pre-wrap break-words rounded-lg border border-border bg-muted/60 px-4 py-3 font-mono text-sm leading-relaxed">
          {texto}
        </pre>
        {rodape}
      </div>
    </section>
  );
}
