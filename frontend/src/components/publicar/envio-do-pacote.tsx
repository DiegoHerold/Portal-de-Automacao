"use client";

import { useEffect, useRef, useState } from "react";
import { RotateCw, Square, Upload } from "lucide-react";

import { EscolherPasta } from "@/components/publicar/origem-pasta";
import { Button } from "@/components/ui/button";
import { Spinner } from "@/components/ui/spinner";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { arquivosAprovados, enviarEmPartes, listaAprovada, tamanho, type PastaLida, type Rascunho } from "@/lib/publicar";
import { montarZip, sha256DoBlob } from "@/lib/zip-sem-compressao";

/*
 * Envio da pasta (só pasta local): o navegador monta o ZIP sem compressão com exatamente os arquivos aprovados,
 * calcula o SHA-256, combina o envio com o Portal e manda partes de 8 MB. Recarregou a página? Escolha a mesma pasta:
 * o ZIP sai igual, com o mesmo SHA-256, e o Portal diz de onde continuar.
 */

type Fase =
  | { tipo: "parado" }
  | { tipo: "conferindo"; feitos: number; total: number }
  | { tipo: "calculando" }
  | { tipo: "enviando"; enviados: number; total: number }
  | { tipo: "concluindo" }
  | { tipo: "erro"; mensagem: string };

function porcento(parte: number, total: number): number {
  return total > 0 ? Math.min(100, Math.floor((parte / total) * 100)) : 0;
}

export function EnvioDoPacote({ rascunho, locais, onLocais, onConcluido }: {
  rascunho: Rascunho;
  locais: Map<string, File> | null;
  onLocais: (locais: Map<string, File>) => void;
  onConcluido: (r: Rascunho) => void;
}) {
  const { token } = useAuth();
  const [fase, setFase] = useState<Fase>({ tipo: "parado" });
  const parar = useRef<AbortController | null>(null);
  const relatorio = rascunho.relatorio;
  const jaNoPortal = rascunho.envio.recebido ?? 0;
  const ocupado = fase.tipo !== "parado" && fase.tipo !== "erro";

  useEffect(() => () => parar.current?.abort(), []);

  async function enviar(arquivos: Map<string, File>) {
    if (!token || !relatorio) return;
    const controle = new AbortController();
    parar.current = controle;
    try {
      const aprovados = arquivosAprovados(await listaAprovada(rascunho, token), arquivos);
      setFase({ tipo: "conferindo", feitos: 0, total: aprovados.length });
      const zip = await montarZip(aprovados, (feitos, total) => setFase({ tipo: "conferindo", feitos, total }));
      setFase({ tipo: "calculando" });
      const sha256 = await sha256DoBlob(zip.blob);
      const combinado = await apiRequest<Rascunho>(`/publicacao/rascunhos/${rascunho.id}/envio`, {
        method: "POST", token, body: JSON.stringify({ tamanho: zip.tamanho, sha256 }),
      });
      setFase({ tipo: "enviando", enviados: combinado.envio.recebido, total: zip.tamanho });
      await enviarEmPartes(rascunho.id, zip.blob, combinado.envio.recebido, token,
        (enviados) => setFase({ tipo: "enviando", enviados, total: zip.tamanho }), controle.signal);
      setFase({ tipo: "concluindo" });
      const final = await apiRequest<Rascunho>(`/publicacao/rascunhos/${rascunho.id}/envio/concluir`, { method: "POST", token });
      setFase({ tipo: "parado" });
      onConcluido(final);
    } catch (err) {
      if (controle.signal.aborted) {
        setFase({ tipo: "erro", mensagem: "Envio parado. O que já foi ao Portal fica: continue quando quiser." });
      } else {
        setFase({ tipo: "erro", mensagem: err instanceof Error ? err.message : "O envio falhou." });
      }
    } finally {
      if (parar.current === controle) parar.current = null;
    }
  }

  async function pastaDeNovo(pasta: PastaLida) {
    if (!relatorio || !token) return;
    try {
      arquivosAprovados(await listaAprovada(rascunho, token), pasta.locais);  // outra pasta: avisa e deixa escolher de novo
    } catch (err) {
      setFase({ tipo: "erro", mensagem: err instanceof Error ? err.message : "Esta não é a pasta do relatório." });
      return;
    }
    onLocais(pasta.locais);
    await enviar(pasta.locais);
  }

  if (!relatorio) return null;
  const entram = `${relatorio.incluidos.arquivos.toLocaleString("pt-BR")} ${relatorio.incluidos.arquivos === 1 ? "arquivo" : "arquivos"} · ${tamanho(relatorio.incluidos.tamanho)}`;

  return (
    <div className="space-y-4" data-testid="envio">
      <div className="space-y-1">
        <h2 className="titulo-condensado text-xl">Enviar o pacote</h2>
        <p className="text-sm text-muted-foreground">
          Vão só os arquivos que entram ({entram}), sem compressão, em partes de 8 MB. Se a conexão cair, o envio continua de onde parou.
        </p>
      </div>

      {jaNoPortal > 0 && fase.tipo === "parado" && rascunho.envio.tamanho ? (
        <p className="text-sm" data-testid="ja-no-portal">
          Já no Portal: <span className="tabular">{tamanho(jaNoPortal)} de {tamanho(rascunho.envio.tamanho)}</span> ({porcento(jaNoPortal, rascunho.envio.tamanho)}%).
        </p>
      ) : null}

      <Andamento fase={fase} />

      {!locais ? (
        <div className="space-y-2">
          <p className="text-sm">
            Escolha de novo a pasta <b>{rascunho.pasta}</b> para {jaNoPortal > 0 ? "continuar o envio" : "enviar"}. O pacote sai igual ao do relatório.
          </p>
          <EscolherPasta rotulo="Escolher a pasta" onLida={pastaDeNovo} desabilitado={ocupado} testid="escolher-pasta-de-novo" />
        </div>
      ) : (
        <div className="flex flex-wrap gap-2">
          {ocupado ? (
            <Button variant="outline" onClick={() => parar.current?.abort()} disabled={fase.tipo !== "enviando"} data-testid="parar-envio">
              <Square className="h-4 w-4" /> Parar o envio
            </Button>
          ) : (
            <Button onClick={() => void enviar(locais)} data-testid="enviar-pacote">
              {fase.tipo === "erro" ? <RotateCw className="h-4 w-4" /> : <Upload className="h-4 w-4" />}
              {fase.tipo === "erro" ? "Enviar de novo" : jaNoPortal > 0 ? "Continuar o envio" : "Enviar o pacote"}
            </Button>
          )}
        </div>
      )}
    </div>
  );
}

function Andamento({ fase }: { fase: Fase }) {
  if (fase.tipo === "parado") return null;
  if (fase.tipo === "erro") return <p role="alert" className="text-sm text-destructive" data-testid="erro-do-envio">{fase.mensagem}</p>;
  if (fase.tipo === "enviando") {
    const pct = porcento(fase.enviados, fase.total);
    return (
      <div className="space-y-1.5" data-testid="progresso-do-envio">
        <div className="h-2.5 overflow-hidden rounded-full bg-muted" role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}
          aria-label="Envio do pacote">
          <div className="h-full rounded-full bg-primary transition-[width] duration-300" style={{ width: `${pct}%` }} />
        </div>
        <p className="tabular text-sm text-muted-foreground">
          {tamanho(fase.enviados)} de {tamanho(fase.total)} · {pct}%
        </p>
      </div>
    );
  }
  const texto = fase.tipo === "conferindo"
    ? `Conferindo os arquivos: ${fase.feitos.toLocaleString("pt-BR")} de ${fase.total.toLocaleString("pt-BR")}`
    : fase.tipo === "calculando" ? "Calculando o SHA-256 do pacote…" : "O Portal está conferindo o pacote e montando o relatório final…";
  return (
    <p className="flex items-center gap-2 text-sm text-muted-foreground" aria-live="polite">
      <Spinner className="h-4 w-4" /> {texto}
    </p>
  );
}
