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

/** O botão de baixar o Setup que vem no projeto (com o tamanho). */
function BotaoBaixar({ info, variante = "primary" }: { info: InstaladorDoAgent; variante?: "primary" | "outline" }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [baixando, setBaixando] = useState(false);
  const atual = info.atual;
  if (!atual) return null;
  return (
    <Button variant={variante} disabled={baixando} data-testid="baixar-instalador"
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
      <Download className="h-4 w-4" /> {baixando ? "Baixando…" : `Baixar o instalador (${megabytes(atual.tamanho_bytes)})`}
    </Button>
  );
}

/** Em Máquinas: como pôr uma máquina nova no Portal, com o botão de baixar o instalador. Quem gerencia Máquinas vê. */
export function InstalarAgentNumaMaquina() {
  const info = useApi<InstaladorDoAgent>(CAMINHO_DO_INSTALADOR);
  if (info.loading || info.error || !info.data) return null;
  const atual = info.data.atual;
  return (
    <Card className="space-y-4 p-5" data-testid="instalar-agent">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-1">
          <h2 className="titulo-condensado text-2xl">Instalar o Portal Biason numa máquina</h2>
          <p className="text-base text-muted-foreground">
            {atual ? <>O Agent do Portal de Automações. Versão <span className="tabular font-medium text-foreground">{atual.versao}</span>.</> : SEM_INSTALADOR}
          </p>
        </div>
        <BotaoBaixar info={info.data} />
      </div>
      {atual && (
        <ol className="grid gap-3 text-base sm:grid-cols-3">
          <Passo numero={1} titulo="Baixe">o instalador aqui e leve até a máquina.</Passo>
          <Passo numero={2} titulo="Instale">com uma conta de administrador (se faltar o .NET 10, ele instala junto). No fim, clique em Abrir: aparece o código de conferência.</Passo>
          <Passo numero={3} titulo="Aprove">a máquina nos pedidos de cadastro aqui embaixo, digitando o código que ela mostra.</Passo>
        </ol>
      )}
    </Card>
  );
}

function Passo({ numero, titulo, children }: { numero: number; titulo: string; children: React.ReactNode }) {
  return (
    <li className="flex gap-3 rounded-lg border border-border bg-muted/20 p-3">
      <span className="tabular flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-primary text-sm font-semibold text-primary-foreground">{numero}</span>
      <p><span className="font-semibold text-titulo">{titulo}</span> {children}</p>
    </li>
  );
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
