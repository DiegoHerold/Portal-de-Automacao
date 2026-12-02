"use client";

import { useState } from "react";
import { Button } from "@/components/ui/button";
import { Modal } from "@/components/ui/modal";
import { useAuth } from "@/hooks/use-auth";
import { useApi } from "@/hooks/use-api";
import { apiRequest } from "@/lib/api";

export type DestinoDaVersao = {
  id: string; nome: string; vinculada: boolean; elegivel: boolean; estado: string | null; erro: string | null;
};
export const caminhoDosDestinos = (id: number) => `/publicacao/versoes/${id}/destinos`;

const ESTADOS: Record<string, string> = {
  aguardando: "Aguardando Agent",
  preparando: "Preparando ambiente",
  ok: "Pronta",
  falhou: "Falha no preparo",
  indisponivel: "Indisponível",
};

export function EscolherDestinos({ maquinas, marcadas, mudar, desabilitado }: {
  maquinas: DestinoDaVersao[];
  marcadas: string[];
  mudar: (ids: string[]) => void;
  desabilitado: boolean;
}) {
  return (
    <fieldset className="space-y-2" disabled={desabilitado}>
      <legend className="text-sm font-medium">Máquinas de destino</legend>
      {maquinas.length === 0 ? <p className="text-sm text-muted-foreground">Nenhuma máquina com Agent aprovado.</p> : (
        <div className="max-h-48 divide-y divide-border overflow-auto rounded-lg border border-border">
          {maquinas.map((m) => (
            <label key={m.id} className="flex items-center gap-3 px-3 py-2 text-sm">
              <input type="checkbox" checked={marcadas.includes(m.id)} disabled={!m.elegivel && !marcadas.includes(m.id)}
                onChange={(e) => mudar(e.target.checked ? [...marcadas, m.id] : marcadas.filter((id) => id !== m.id))} />
              <span className="flex-1">{m.nome}</span>
              {m.estado && <span className={m.erro ? "text-destructive" : "text-muted-foreground"}>
                {ESTADOS[m.estado] ?? m.estado}{m.erro ? ` · ${m.erro}` : ""}
              </span>}
            </label>
          ))}
        </div>
      )}
    </fieldset>
  );
}

export function DestinosDaVersao({ id, versao, sha256, fechar }: { id: number; versao: string; sha256: string; fechar: () => void }) {
  const { token } = useAuth();
  const consulta = useApi<DestinoDaVersao[]>(caminhoDosDestinos(id), { pollMs: 5000 });
  const [escolhidas, setEscolhidas] = useState<string[] | null>(null);
  const [revisado, setRevisado] = useState(false);
  const [salvando, setSalvando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);
  const vinculadas = consulta.data?.filter((m) => m.vinculada).map((m) => m.id) ?? [];
  const marcadas = escolhidas ?? vinculadas;
  const mudou = marcadas.length !== vinculadas.length || marcadas.some((m) => !vinculadas.includes(m));

  async function enviar() {
    setSalvando(true);
    setErro(null);
    try {
      const data = await apiRequest<DestinoDaVersao[]>(caminhoDosDestinos(id), {
        method: "PUT", token, body: JSON.stringify({ maquinas: marcadas, revisado }),
      });
      consulta.mutate(data);
      setEscolhidas(null);
      setRevisado(false);
    } catch (e) {
      setErro(e instanceof Error ? e.message : "Não foi possível salvar os destinos.");
    } finally {
      setSalvando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={`Enviar e acompanhar v${versao}`}
      description="As máquinas selecionadas preparam o pacote e o ambiente para a próxima execução."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Fechar</Button>
        <Button onClick={() => void enviar()} disabled={!consulta.data || !mudou || !revisado || salvando}>Salvar destinos</Button>
      </>}>
      <div className="space-y-3">
        <p className="break-all text-xs text-muted-foreground">SHA-256 do pacote assinado <span className="font-mono">{sha256}</span></p>
        {consulta.data && <EscolherDestinos maquinas={consulta.data} marcadas={marcadas} desabilitado={salvando}
          mudar={(ids) => { setEscolhidas(ids); setRevisado(false); }} />}
        {consulta.loading && <p className="text-sm text-muted-foreground">Carregando máquinas…</p>}
        {(erro || consulta.error) && <p role="alert" className="text-sm text-destructive">{erro || consulta.error}</p>}
        {mudou && <label className="flex items-start gap-2 text-sm">
          <input type="checkbox" checked={revisado} onChange={(e) => setRevisado(e.target.checked)} />
          Confirmo a versão assinada e as máquinas selecionadas.
        </label>}
      </div>
    </Modal>
  );
}
