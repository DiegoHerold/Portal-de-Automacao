import Link from "next/link";
import { Archive, ArrowUpCircle, Pencil, Play, Send, Trash2 } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { SITUACOES } from "@/lib/acompanhar";
import { origemDoCartao, type ResumoDoCatalogo } from "@/lib/catalogo";
import { rotuloDaAberta, telaDaAbaDeDistribuicao, TOM_DA_ABERTA, type ResumoDaAberta } from "@/lib/distribuicao";
import { relativo } from "@/lib/fila";
import { cn } from "@/lib/utils";
import type { Automation } from "@/types/automation";

/*
 * Cartão do Catálogo (12/11/2026, refeito em 16/12/2026): o que importa para USAR a automação — nome, categoria, se
 * está rodando ou na fila, a descrição, de onde vem (repositório e ramo, pasta ou ZIP) com a versão publicada, se a
 * última verificação achou atualização, a última execução e o botão Executar. Os detalhes técnicos (executor,
 * prioridade, tempo limite, slug, pacote) ficam na aba Técnico da automação.
 */

export type UltimaExecucao = { execucao_id: string; status: string; quando: string | null };

export function AutomationCard({
  automation,
  categoryName,
  resumo,
  rodando = 0,
  naFila = 0,
  distribuicao,
  ultima,
  onExecutar,
  onEdit,
  onDelete,
  onRestore,
  onApagar,
}: {
  automation: Automation;
  categoryName?: string;
  /** Origem, versão e atualização (`GET /automations/catalogo`); sem ele, o cartão só não mostra essa linha. */
  resumo?: ResumoDoCatalogo;
  /** Execuções desta automação rodando agora (do Painel). */
  rodando?: number;
  /** Jobs desta automação esperando na Fila. */
  naFila?: number;
  /** ADR-095: a distribuição aberta (só para quem distribui); o selo leva à aba temporária. */
  distribuicao?: ResumoDaAberta | null;
  ultima?: UltimaExecucao | null;
  /** Só aparece para quem pode executar. */
  onExecutar?: (automation: Automation) => void;
  onEdit?: (automation: Automation) => void;
  /** Arquivar (volta pelas Arquivadas). */
  onDelete?: (automation: Automation) => void;
  onRestore?: (automation: Automation) => void;
  /** Apagar de vez (10/12/2026): some também das Arquivadas; quem chama pede a confirmação. */
  onApagar?: (automation: Automation) => void;
}) {
  const arquivada = automation.status === "archived";
  const situacao = ultima ? SITUACOES[ultima.status] ?? { texto: ultima.status, tom: "neutral" as const } : null;
  const origem = origemDoCartao(resumo);
  const parar = (e: React.MouseEvent) => { e.preventDefault(); e.stopPropagation(); };

  return (
    <article className={cn("cartao-do-catalogo group relative flex h-full flex-col rounded-xl border border-border bg-card shadow-sm",
      "transition-[border-color,box-shadow,transform] duration-200 hover:-translate-y-0.5 hover:border-primary/40 hover:shadow-md",
      "focus-within:border-primary/50 motion-reduce:transition-none motion-reduce:hover:translate-y-0", arquivada && "opacity-80")}
      data-automacao={automation.id}>
      <Link href={`/automations/${automation.id}`} className="absolute inset-0 z-0 rounded-xl focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        aria-label={`Abrir ${automation.name}`} />
      <div className="pointer-events-none relative flex flex-1 flex-col gap-3 p-5">
        <div className="flex items-start justify-between gap-3">
          <div className="min-w-0">
            {categoryName && <p className="truncate text-xs font-semibold uppercase tracking-[0.14em] text-muted-foreground">{categoryName}</p>}
            <h3 className="mt-0.5 line-clamp-2 text-lg font-semibold leading-snug text-titulo group-hover:underline">{automation.name}</h3>
          </div>
          {(onEdit || onDelete || onApagar) && (
            <div className="pointer-events-auto relative z-10 -mr-1.5 -mt-1 flex shrink-0 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100 max-md:opacity-100">
              {onEdit && (
                <button className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-foreground" aria-label={`Editar ${automation.name}`}
                  title="Editar" onClick={(e) => { parar(e); onEdit(automation); }}>
                  <Pencil className="h-4 w-4" />
                </button>
              )}
              {onDelete && (
                <button className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-destructive" aria-label={`Arquivar ${automation.name}`}
                  title="Arquivar" onClick={(e) => { parar(e); onDelete(automation); }}>
                  <Archive className="h-4 w-4" />
                </button>
              )}
              {onApagar && (
                <button className="rounded-md p-1.5 text-muted-foreground hover:bg-muted hover:text-destructive" aria-label={`Apagar ${automation.name}`}
                  title="Apagar de vez" onClick={(e) => { parar(e); onApagar(automation); }}>
                  <Trash2 className="h-4 w-4" />
                </button>
              )}
            </div>
          )}
        </div>

        {(arquivada || !automation.is_active || rodando > 0 || naFila > 0 || resumo?.atualizacao_disponivel || distribuicao) && (
          <div className="flex flex-wrap items-center gap-2">
            {arquivada && <Badge tone="neutral">Arquivada</Badge>}
            {!arquivada && !automation.is_active && <Badge tone="neutral">Inativa</Badge>}
            {rodando > 0 && (
              <span className="flex items-center gap-1.5 rounded-md bg-success/15 px-2 py-0.5 text-xs font-medium text-success" data-testid="rodando">
                <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-success motion-reduce:animate-none" /> Rodando{rodando > 1 ? ` (${rodando})` : ""}
              </span>
            )}
            {naFila > 0 && <Badge tone="info">{naFila} na fila</Badge>}
            {distribuicao && (
              <Link href={telaDaAbaDeDistribuicao(automation.id)} data-testid="selo-distribuicao" data-tipo={distribuicao.tipo}
                className="pointer-events-auto relative z-10 hover:underline" onClick={(e) => e.stopPropagation()}>
                <Badge tone={TOM_DA_ABERTA[distribuicao.tipo]}><Send className="h-3.5 w-3.5" aria-hidden /> {rotuloDaAberta(distribuicao)}</Badge>
              </Link>
            )}
            {resumo?.atualizacao_disponivel && !arquivada && (
              <span className="flex items-center gap-1 rounded-md bg-warning/15 px-2 py-0.5 text-xs font-medium text-warning" data-testid="atualizacao-disponivel"
                title="A última verificação achou um commit novo no GitHub. Publique a nova versão pela aba Técnico.">
                <ArrowUpCircle className="h-3.5 w-3.5" /> Atualização disponível
              </span>
            )}
          </div>
        )}

        <p className="line-clamp-2 text-sm text-muted-foreground">{automation.description || "Sem descrição."}</p>

        {(origem || resumo?.versao) && (
          <p className="flex min-w-0 items-center gap-2 text-sm text-muted-foreground" data-testid="origem-do-cartao">
            {origem && (
              <span className="flex min-w-0 items-center gap-1.5" title={origem.detalhe ? `${origem.rotulo} · ${origem.detalhe}` : origem.rotulo}>
                <origem.icone className="h-4 w-4 shrink-0" aria-hidden />
                <span className="truncate">{origem.rotulo}</span>
                {origem.detalhe && <span className="tabular shrink-0 text-xs">· {origem.detalhe}</span>}
              </span>
            )}
            {resumo?.versao && (
              <span className={cn("tabular ml-auto shrink-0 rounded-md border px-1.5 py-0.5 text-xs",
                resumo.versao_publicada ? "border-border text-foreground" : "border-dashed border-warning/50 text-warning")}
                title={resumo.versao_publicada ? "Versão publicada" : "Esta versão ainda espera assinatura: não vai às máquinas"}
                data-testid="versao-do-cartao">
                v{resumo.versao}{resumo.versao_publicada ? "" : " · a assinar"}
              </span>
            )}
          </p>
        )}

        <div className="mt-auto flex items-center justify-between gap-3 border-t border-border pt-3">
          <p className="min-w-0 truncate text-sm text-muted-foreground" data-testid="ultima-execucao">
            {ultima && situacao ? (
              <>Última {relativo(ultima.quando)} · <span className={situacao.tom === "destructive" ? "text-destructive" : undefined}>{situacao.texto}</span></>
            ) : "Ainda não rodou"}
          </p>
          {onRestore ? (
            <Button size="sm" variant="outline" className="pointer-events-auto relative z-10" onClick={(e) => { parar(e); onRestore(automation); }}>
              Restaurar
            </Button>
          ) : onExecutar && (
            <Button size="sm" className="pointer-events-auto relative z-10" onClick={(e) => { parar(e); onExecutar(automation); }}>
              <Play className="h-4 w-4" /> Executar
            </Button>
          )}
        </div>
      </div>
    </article>
  );
}

/** O cartão enquanto o Catálogo chega: o mesmo desenho (categoria, nome, descrição, origem, rodapé). */
export function AutomationCardSkeleton() {
  return (
    <div className="flex h-full flex-col gap-3 rounded-xl border border-border bg-card p-5 shadow-sm" aria-hidden data-testid="cartao-carregando">
      <Skeleton className="h-3 w-24" />
      <Skeleton className="h-5 w-3/4" />
      <div className="space-y-2 pt-1">
        <Skeleton className="h-3.5 w-full" />
        <Skeleton className="h-3.5 w-2/3" />
      </div>
      <div className="flex items-center justify-between pt-1">
        <Skeleton className="h-3.5 w-40" />
        <Skeleton className="h-5 w-12" />
      </div>
      <div className="mt-auto flex items-center justify-between border-t border-border pt-3">
        <Skeleton className="h-3.5 w-36" />
        <Skeleton className="h-8 w-24 rounded-md" />
      </div>
    </div>
  );
}
