"use client";

import { useEffect, useRef, useState } from "react";
import { AlertTriangle, Upload } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest, apiUpload } from "@/lib/api";
import { pedirACasca } from "@/lib/casca";
import type { AutomationImportPreview } from "@/types/automation-import";
import type { Category } from "@/types/category";

type Pacote = { arquivo: string; zip_base64: string; tamanho: number; arquivos: number };

/**
 * "Publicar esta pasta" (Fase 5b): a janela da máquina zipa a pasta local (sem .git, ambientes, caches e .env) e a página
 * manda pelo mesmo Importar .zip do Catálogo. Vira uma versão nova da automação do automation.yaml, que só roda pelo
 * Portal depois de assinada (Publicação).
 */
export function PublicarPasta({ automationId, nome, fechar }: { automationId: number; nome: string; fechar: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const categorias = useApi<Category[]>("/categories");
  const [pacote, setPacote] = useState<Pacote | null>(null);
  const [previa, setPrevia] = useState<AutomationImportPreview | null>(null);
  const [erro, setErro] = useState<string | null>(null);
  const [categoria, setCategoria] = useState("");
  const [enviando, setEnviando] = useState(false);
  const pediu = useRef(false);

  useEffect(() => {
    if (pediu.current) return;
    pediu.current = true;
    void (async () => {
      try {
        const zip = await pedirACasca<Pacote>("empacotar_pasta", { automation_id: automationId }, 120_000);
        setPacote(zip);
        const bytes = Uint8Array.from(atob(zip.zip_base64), (c) => c.charCodeAt(0));
        const form = new FormData();
        form.append("file", new File([bytes], zip.arquivo, { type: "application/zip" }));
        setPrevia(await apiUpload<AutomationImportPreview>("/automations/import/upload", form, token));
      } catch (err) {
        setErro(err instanceof Error ? err.message : "Não deu para empacotar a pasta.");
      }
    })();
  }, [automationId, token]);

  async function descartar() {
    if (previa?.staging_id) {
      await apiRequest(`/automations/import/${previa.staging_id}`, { method: "DELETE", token }).catch(() => undefined);
    }
    fechar();
  }

  async function enviar() {
    if (!previa?.staging_id) return;
    setEnviando(true);
    try {
      await apiRequest(`/automations/import/${previa.staging_id}/confirm`, {
        method: "POST", token, body: JSON.stringify({ category_id: categoria ? Number(categoria) : null }) });
      toast({ title: `${previa.name} ${previa.version}: versão enviada`, kind: "success",
        description: "Falta assinar: abra a automação no Portal, em Publicação. Só depois ela roda pelo Portal." });
      fechar();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "O Portal não aceitou a versão.");
    } finally {
      setEnviando(false);
    }
  }

  const pronta = !!previa?.staging_id && previa.validation_status === "valid" && !previa.already_imported;
  return (
    <Modal open onClose={() => void descartar()} title={`Publicar ${nome}`} className="max-w-xl"
      description="A pasta vira uma versão nova da automação no Portal. Ela só roda pelo Portal depois de assinada."
      footer={<>
        <Button variant="ghost" onClick={() => void descartar()}>Cancelar</Button>
        <Button onClick={() => void enviar()} disabled={!pronta || enviando}>
          <Upload className="h-4 w-4" /> {enviando ? "Enviando…" : "Enviar versão"}
        </Button>
      </>}>
      <div className="space-y-4" data-testid="publicar-pasta">
        {erro && (
          <p className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-900 dark:border-red-900 dark:bg-red-950 dark:text-red-100">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" /> {erro}
          </p>
        )}
        {!previa && !erro && <div className="skeleton h-28 rounded-xl" />}
        {previa && (
          <>
            <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
              <dt className="text-muted-foreground">Automação</dt><dd className="font-medium">{previa.name}</dd>
              <dt className="text-muted-foreground">Chave</dt><dd className="font-mono text-xs">{previa.key}</dd>
              <dt className="text-muted-foreground">Versão</dt><dd>{previa.version}</dd>
              {pacote && (<><dt className="text-muted-foreground">Pacote</dt>
                <dd>{pacote.arquivos} arquivo(s), {(pacote.tamanho / 1024).toFixed(0)} KB</dd></>)}
            </dl>
            {previa.already_imported && (
              <p className="text-sm text-amber-800 dark:text-amber-200">Esta versão já está no Portal: mude a version do automation.yaml e tente de novo.</p>
            )}
            {previa.errors.length > 0 && (
              <ul className="list-disc space-y-1 pl-5 text-sm text-red-800 dark:text-red-200">
                {previa.errors.map((e) => <li key={e}>{e}</li>)}
              </ul>
            )}
            {pronta && (
              <label className="block text-sm">
                <span className="text-muted-foreground">Categoria (só se a automação for nova)</span>
                <select value={categoria} onChange={(e) => setCategoria(e.target.value)}
                  className="mt-1 block w-full rounded-lg border bg-background px-3 py-2">
                  <option value="">—</option>
                  {(categorias.data ?? []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
                </select>
              </label>
            )}
          </>
        )}
      </div>
    </Modal>
  );
}
