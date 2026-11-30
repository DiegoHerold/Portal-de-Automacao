"use client";

import { useState } from "react";
import { Download } from "lucide-react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { horario } from "@/lib/fila";
import { CAMINHO_DO_INSTALADOR, baixarInstalador, megabytes, type InstaladorDoAgent } from "@/lib/instalador-do-agent";

const SEM_INSTALADOR = "O projeto ainda não tem o instalador do Portal Biason (o Agent). Quem monta gera com agent\\build\\montar.ps1 -ParaOProjeto.";

/** O botão de baixar o Setup que vem no projeto (com o tamanho, ou com o rótulo dado e o tamanho na dica). */
function BotaoBaixar({ info, variante = "primary", rotulo }: { info: InstaladorDoAgent; variante?: "primary" | "outline"; rotulo?: string }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [baixando, setBaixando] = useState(false);
  const atual = info.atual;
  if (!atual) return null;
  return (
    <Button variant={variante} disabled={baixando} data-testid="baixar-instalador"
      title={rotulo ? `Versão ${atual.versao} · ${megabytes(atual.tamanho_bytes)}` : undefined}
      onClick={async () => {
        setBaixando(true);
        try {
          await baixarInstalador(token, atual.arquivo);
        } catch (erro) {
          toast({ title: "Não deu para baixar", description: erro instanceof Error ? erro.message : String(erro), kind: "error" });
        } finally {
          setBaixando(false);
        }
      }}>
      <Download className="h-4 w-4" /> {baixando ? "Baixando…" : rotulo ?? `Baixar o instalador (${megabytes(atual.tamanho_bytes)})`}
    </Button>
  );
}

/**
 * Em Máquinas (no topo, para quem gerencia): só o botão "Baixar o Portal Biason". Sem instalador no projeto, o botão
 * fica desligado e a dica diz como gerar.
 */
export function BaixarPortalBiason() {
  const info = useApi<InstaladorDoAgent>(CAMINHO_DO_INSTALADOR);
  if (info.loading || info.error || !info.data) return null;
  if (!info.data.atual) {
    return (
      <span title={SEM_INSTALADOR} data-testid="sem-instalador">
        <Button variant="outline" disabled aria-describedby="sem-instalador-dica">
          <Download className="h-4 w-4" /> Baixar o Portal Biason
        </Button>
        <span id="sem-instalador-dica" className="sr-only">{SEM_INSTALADOR}</span>
      </span>
    );
  }
  return <BotaoBaixar info={info.data} variante="outline" rotulo="Baixar o Portal Biason" />;
}

/** Em Agents: o instalador que vem no projeto (versão, para qual Portal ele aponta, SHA-256), para baixar. */
export function InstaladorNoPortal() {
  const info = useApi<InstaladorDoAgent>(CAMINHO_DO_INSTALADOR);
  const atual = info.data?.atual ?? null;
  return (
    <Card className="flex flex-col gap-3 p-5 lg:flex-row lg:items-center lg:justify-between" data-testid="instalador-no-portal">
      <div className="min-w-0 space-y-1">
        <p className="text-sm font-semibold text-titulo">Instalador do Portal Biason (o Agent)</p>
        {info.loading ? <p className="text-base">Carregando…</p> : atual ? (
          <>
            <p className="text-base">
              Versão <span className="tabular font-medium">{atual.versao}</span> · {megabytes(atual.tamanho_bytes)}
              {atual.montado_em && <> · montado {horario(atual.montado_em)}</>}
            </p>
            <p className="text-sm text-muted-foreground">Conecta em <span className="tabular">{atual.portal_url}</span></p>
            <p className="tabular truncate text-xs text-muted-foreground" title="SHA-256 do arquivo">SHA-256 {atual.sha256}</p>
          </>
        ) : <p className="text-base text-muted-foreground">{SEM_INSTALADOR}</p>}
      </div>
      {info.data && <BotaoBaixar info={info.data} variante="outline" />}
    </Card>
  );
}
