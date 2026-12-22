"use client";

import { useEffect, useState } from "react";
import { ImageOff, RotateCw } from "lucide-react";

import { useAuth } from "@/hooks/use-auth";
import { API_BASE_URL } from "@/lib/constants";
import { cn } from "@/lib/utils";

type Tamanho = "miniatura" | "media" | "cheia";

/*
 * A imagem do passo só sai da API com o token no cabeçalho e a permissão de telas e logs.
 * Não existe URL pública: o navegador recebe os bytes e mostra por um `blob:` local.
 * A mesma imagem nunca muda, então fica guardada na memória da aba.
 *
 * O passo e a imagem chegam ao Portal por caminhos separados (no modo agente, o Agent sobe a imagem depois do
 * evento). A tela costuma pedir antes de a imagem chegar, e com várias janelas ao mesmo tempo isso é a regra:
 * a resposta é 404 e a imagem é tentada de novo, sem virar "indisponível" de cara.
 */
const guardadas = new Map<string, Promise<string>>();
const LIMITE = 300;
/** Esperas entre as tentativas (s): cerca de 2 min ao todo, o bastante para o Agent subir a imagem. */
const ESPERAS_S = [1, 2, 3, 5, 8, 12, 15, 20, 25, 30];

class FalhaDaImagem extends Error {
  constructor(readonly status: number) {
    super(String(status));
  }
}

function buscar(execucao: string, imagem: string, tamanho: Tamanho, token: string): Promise<string> {
  const chave = `${execucao}/${imagem}/${tamanho}`;
  const existente = guardadas.get(chave);
  if (existente) return existente;
  const pedido = fetch(`${API_BASE_URL}/execucoes/${encodeURIComponent(execucao)}/imagens/${encodeURIComponent(imagem)}?tamanho=${tamanho}`, {
    headers: { Authorization: `Bearer ${token}` },
  }).then(async (resposta) => {
    if (!resposta.ok) throw new FalhaDaImagem(resposta.status);
    return URL.createObjectURL(await resposta.blob());
  });
  pedido.catch(() => guardadas.delete(chave));
  guardadas.set(chave, pedido);
  if (guardadas.size > LIMITE) {
    const [antiga] = guardadas.keys();
    const promessa = guardadas.get(antiga);
    guardadas.delete(antiga);
    void promessa?.then((url) => URL.revokeObjectURL(url)).catch(() => undefined);
  }
  return pedido;
}

/** 404 (ainda não chegou), 503 (Portal ocupado) e queda de rede passam; sem permissão ou apagada, não adianta tentar. */
function valeTentarDeNovo(erro: unknown): boolean {
  return !(erro instanceof FalhaDaImagem) || ![401, 403, 410, 422].includes(erro.status);
}

export function ImagemDoPasso({
  execucao,
  imagem,
  tamanho,
  alt,
  className,
  recusada,
  pronta,
}: {
  execucao: string;
  imagem: string | null;
  tamanho: Tamanho;
  alt: string;
  className?: string;
  /** Por que não há imagem: recusada pelo portal ou apagada pela retenção (ver ``semImagem``). */
  recusada?: string | null;
  /** O Portal já registrou a imagem: ao virar ``true``, uma tentativa que tinha desistido busca de novo. */
  pronta?: boolean;
}) {
  const { token } = useAuth();
  const [url, setUrl] = useState<string | null>(null);
  const [falhou, setFalhou] = useState(false);
  const [chegando, setChegando] = useState(false);
  const [rodada, setRodada] = useState(0);

  useEffect(() => {
    let vivo = true;
    let espera: ReturnType<typeof setTimeout> | null = null;
    setFalhou(false);
    setChegando(false);
    if (!imagem || !token || recusada) {
      setUrl(null);
      return;
    }
    const tentar = (n: number) => {
      buscar(execucao, imagem, tamanho, token)
        .then((u) => {
          if (!vivo) return;
          setUrl(u);
          setChegando(false);
        })
        .catch((erro: unknown) => {
          if (!vivo) return;
          if (n < ESPERAS_S.length && valeTentarDeNovo(erro)) {
            setChegando(true);
            espera = setTimeout(() => tentar(n + 1), ESPERAS_S[n] * 1000);
          } else {
            setChegando(false);
            setFalhou(true);
          }
        });
    };
    tentar(0);
    return () => {
      vivo = false;
      if (espera) clearTimeout(espera);
    };
  }, [execucao, imagem, tamanho, token, recusada, pronta, rodada]);

  if (!imagem || recusada || falhou) {
    const podeTentar = Boolean(imagem && !recusada && falhou);
    return (
      <div className={cn("flex flex-col items-center justify-center gap-1 bg-muted text-center text-xs text-muted-foreground", className)}>
        <ImageOff className="h-5 w-5" />
        <span>{recusada ?? (!imagem ? "Passo sem imagem" : "Imagem indisponível")}</span>
        {podeTentar && (
          // Dentro de um quadro clicável (a tela de uma janela): o clique aqui não escolhe a janela.
          <span role="button" tabIndex={0} className="inline-flex items-center gap-1 font-medium text-primary hover:underline"
            onClick={(e) => { e.stopPropagation(); setRodada((r) => r + 1); }}
            onKeyDown={(e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); e.stopPropagation(); setRodada((r) => r + 1); } }}>
            <RotateCw className="h-3 w-3" /> Tentar de novo
          </span>
        )}
      </div>
    );
  }
  if (!url) {
    return (
      <div className={cn("skeleton flex items-end justify-center", className)} aria-label={chegando ? "Imagem chegando" : "Carregando imagem"}>
        {chegando && tamanho !== "miniatura" && <span className="mb-2 text-xs text-muted-foreground">Imagem chegando…</span>}
      </div>
    );
  }
  // eslint-disable-next-line @next/next/no-img-element -- blob: local, o next/image não se aplica
  return <img src={url} alt={alt} className={cn("object-contain", className)} draggable={false} />;
}
