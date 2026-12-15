"use client";

import { useState } from "react";
import { AlertTriangle, ArchiveRestore, RotateCw, Send, Sparkles, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Field, Label, Select } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import type { Rascunho, ResultadoDaPublicacao } from "@/lib/publicar";
import type { Category } from "@/types/category";

/** O cartão ao lado do relatório quando o pacote está pronto (Publicar) ou com pendências (Preparar de novo). */
export function PublicarRascunho({ rascunho, alvo, onPublicado, onPrepararDeNovo, preparandoDeNovo, comTextoParaIa = false }: {
  rascunho: Rascunho;
  /** A automação de onde a pessoa veio (aba Técnico › Publicar nova versão), se veio de uma. */
  alvo: { id: number; name: string } | null;
  onPublicado: (resultado: ResultadoDaPublicacao) => void;
  onPrepararDeNovo: () => void;
  preparandoDeNovo: boolean;
  /** O relatório termina com o texto para a IA: o cartão leva até ele. */
  comTextoParaIa?: boolean;
}) {
  const { token } = useAuth();
  const r = rascunho.relatorio;
  const existente = r?.automacao_existente ?? null;
  const precisaCategoria = rascunho.situacao === "pronto" && !existente;
  const categorias = useApi<Category[]>(precisaCategoria ? "/categories" : null);
  const [categoria, setCategoria] = useState("");
  const [publicando, setPublicando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const versao = r?.automacao.version || rascunho.versao || "";

  async function publicar() {
    if (!token) return;
    setPublicando(true);
    setErro(null);
    try {
      const resultado = await apiRequest<ResultadoDaPublicacao>(`/publicacao/rascunhos/${rascunho.id}/publicar`, {
        method: "POST", token, body: JSON.stringify(precisaCategoria ? { category_id: Number(categoria) } : {}),
      });
      onPublicado(resultado);
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não deu para publicar.");
    } finally {
      setPublicando(false);
    }
  }

  if (rascunho.situacao === "com_pendencias") {
    const erros = r?.erros ?? 0;
    return (
      <div className="space-y-3" data-testid="com-pendencias">
        <h2 className="titulo-condensado text-xl">Corrija e prepare de novo</h2>
        <p className="text-sm text-muted-foreground">
          {erros === 1 ? "1 erro impede" : `${erros} erros impedem`} publicar esta versão.{" "}
          {rascunho.origem === "github"
            ? "Corrija no repositório, mande ao GitHub e prepare de novo: o Portal baixa o commit mais novo do ramo."
            : "Corrija na pasta e escolha a pasta de novo."}
        </p>
        <Button onClick={onPrepararDeNovo} disabled={preparandoDeNovo} data-testid="preparar-de-novo">
          {preparandoDeNovo ? <Spinner className="h-4 w-4" /> : <RotateCw className="h-4 w-4" />} Preparar de novo
        </Button>
        {comTextoParaIa && (
          <a href="#texto-para-a-ia" className="flex items-center gap-1.5 text-sm font-medium text-primary underline-offset-4 hover:underline"
            data-testid="ir-para-texto-da-ia">
            <Sparkles className="h-4 w-4" /> Copiar o texto para corrigir com a IA
          </a>
        )}
      </div>
    );
  }

  const outraAutomacao = alvo !== null && existente?.id !== alvo.id;
  const pode = rascunho.situacao === "pronto" && (!precisaCategoria || Boolean(categoria)) && !publicando;
  return (
    <div className="space-y-4" data-testid="publicar">
      <div className="space-y-1">
        <h2 className="titulo-condensado text-xl">Publicar</h2>
        {existente ? (
          <p className="text-sm text-muted-foreground">Nova versão de <b className="text-foreground">{existente.nome}</b>.</p>
        ) : (
          <p className="text-sm text-muted-foreground">Automação nova no catálogo: escolha a categoria (ela define quem vê e executa).</p>
        )}
      </div>
      {existente?.arquivada && (
        <p className="flex gap-2 rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm" data-testid="volta-ao-catalogo">
          <ArchiveRestore className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          {existente.nome} foi apagada do catálogo. Publicar traz a automação de volta ao catálogo, com o histórico e os itens dela.
        </p>
      )}
      {alvo && outraAutomacao && (
        <p className="flex gap-2 rounded-lg border border-warning/40 bg-warning/5 p-3 text-sm" data-testid="outra-automacao">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" />
          Este automation.yaml é da chave {rascunho.chave ?? "—"}, não de {alvo.name}. Publicar {existente ? `muda ${existente.nome}` : "cria uma automação nova"}.
        </p>
      )}
      {precisaCategoria && (
        <Field>
          <Label htmlFor="pub-categoria">Categoria</Label>
          {categorias.loading ? (
            <Skeleton className="h-10 rounded-md" />
          ) : categorias.error ? (
            <p role="alert" className="text-sm text-destructive">{categorias.error}</p>
          ) : (
            <Select id="pub-categoria" value={categoria} onChange={(e) => setCategoria(e.target.value)}>
              <option value="">Escolha a categoria</option>
              {(categorias.data ?? []).filter((c) => c.is_active !== false).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </Select>
          )}
        </Field>
      )}
      <ul className="list-disc space-y-1 pl-5 text-sm text-muted-foreground">
        <li>A versão entra no catálogo e ainda não vai às máquinas. Até ser assinada, publicar de novo com o mesmo número troca o conteúdo.</li>
        <li>Em seguida: variáveis e segredos, dados, revisão e, por fim, assinar e enviar às máquinas.</li>
      </ul>
      {erro && <p role="alert" className="text-sm text-destructive">{erro}</p>}
      <Button size="lg" className="w-full" onClick={() => void publicar()} disabled={!pode} data-testid="publicar-versao">
        {publicando ? <Spinner className="h-4 w-4" /> : <Send className="h-4 w-4" />}{" "}
        {r?.versao_existente?.substituivel ? `Publicar no lugar da versão ${versao}` : r?.versao_existente?.mesmo_conteudo ? `Continuar com a versão ${versao}` : `Publicar versão ${versao}`}
      </Button>
    </div>
  );
}

/** "Descartar": diz o que acontece antes de apagar o rascunho. */
export function DescartarRascunho({ rascunho, onDescartado }: { rascunho: Rascunho; onDescartado: () => void }) {
  const { token } = useAuth();
  const [aberto, setAberto] = useState(false);
  const [apagando, setApagando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function descartar() {
    if (!token) return;
    setApagando(true);
    setErro(null);
    try {
      await apiRequest(`/publicacao/rascunhos/${rascunho.id}`, { method: "DELETE", token });
      setAberto(false);
      onDescartado();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não deu para descartar.");
    } finally {
      setApagando(false);
    }
  }

  return (
    <>
      <Button variant="ghost" size="sm" onClick={() => setAberto(true)} data-testid="descartar">
        <Trash2 className="h-4 w-4" /> Descartar e voltar
      </Button>
      <Modal open={aberto} onClose={() => setAberto(false)} title="Descartar este rascunho?"
        footer={<>
          <Button variant="ghost" onClick={() => setAberto(false)} disabled={apagando}>Cancelar</Button>
          <Button variant="destructive" onClick={() => void descartar()} disabled={apagando} data-testid="confirmar-descartar">
            {apagando && <Spinner className="h-4 w-4" />} Descartar
          </Button>
        </>}>
        <ul className="list-disc space-y-1.5 pl-5 text-sm">
          <li>O relatório e o que já foi enviado saem do Portal.</li>
          <li>Nada é publicado; o catálogo não muda.</li>
          <li>Para publicar depois, comece de novo pela origem.</li>
        </ul>
        {erro && <p role="alert" className="mt-3 text-sm text-destructive">{erro}</p>}
      </Modal>
    </>
  );
}
