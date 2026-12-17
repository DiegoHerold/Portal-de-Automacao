"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { Download, Eye, File as Arquivo, FileSpreadsheet, FileText, Image as Imagem, Search, SlidersHorizontal } from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import {
  baixarArtefato,
  podeVerNoNavegador,
  tamanho,
  TIPOS_DE_ARQUIVO,
  tipoLegivel,
  verArtefato,
  type Artefato,
  type PaginaDeArtefatos,
} from "@/lib/artefatos";
import { relativo } from "@/lib/fila";
import { formatDateTime } from "@/lib/utils";
import { ErrorState } from "@/components/shared/error-state";
import { Button } from "@/components/ui/button";
import { useToast } from "@/components/ui/toast";

const PERIODOS = [
  { valor: "", rotulo: "Qualquer data" },
  { valor: "1", rotulo: "Hoje" },
  { valor: "7", rotulo: "Últimos 7 dias" },
  { valor: "30", rotulo: "Últimos 30 dias" },
  { valor: "90", rotulo: "Últimos 90 dias" },
];

function Icone({ a }: { a: Pick<Artefato, "nome" | "tipo"> }) {
  const classe = "h-6 w-6 shrink-0 text-muted-foreground";
  const tipo = tipoLegivel(a.nome, a.tipo);
  if (tipo === "Planilha") return <FileSpreadsheet className={classe} />;
  if (tipo === "Texto" || tipo === "PDF") return <FileText className={classe} />;
  if (tipo === "Imagem") return <Imagem className={classe} />;
  return <Arquivo className={classe} />;
}

/** Ver e Baixar de um arquivo, com o aviso de erro. */
export function useAcoesDoArtefato() {
  const { token } = useAuth();
  const { toast } = useToast();
  const [ocupado, setOcupado] = useState<string | null>(null);
  async function fazer(a: Artefato, acao: "ver" | "baixar") {
    setOcupado(`${acao}:${a.id}`);
    try {
      await (acao === "ver" ? verArtefato(a, token) : baixarArtefato(a, token));
    } catch (err) {
      toast({ title: acao === "ver" ? "Não foi possível abrir o arquivo" : "Não foi possível baixar o arquivo",
        description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setOcupado(null);
    }
  }
  return { fazer, ocupado };
}

/** Uma linha: o arquivo, de onde veio (automação, item, competência), quando e as ações. */
export function LinhaDoArtefato({ a, acoes, compacta = false }: {
  a: Artefato; acoes: ReturnType<typeof useAcoesDoArtefato>; compacta?: boolean;
}) {
  const item = a.item_nome ? `${a.item_nome}${a.item ? ` (${a.item})` : ""}` : a.item;
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5" data-testid="artefato">
      <Icone a={a} />
      <div className="min-w-0 flex-1">
        <p className="truncate text-base font-medium text-titulo">{a.nome}</p>
        <p className="text-sm text-muted-foreground">
          {[
            a.automacao,
            item,
            a.competencia ? `Competência ${a.competencia}` : null,
            compacta && a.quando ? relativo(a.quando) : null,
          ].filter(Boolean).join(" · ")}
        </p>
      </div>
      {!compacta && (
        <div className="hidden text-right text-sm text-muted-foreground sm:block">
          <p>{a.quando ? formatDateTime(a.quando) : "—"}</p>
          <p>{[tipoLegivel(a.nome, a.tipo), tamanho(a.bytes)].filter(Boolean).join(" · ")}</p>
        </div>
      )}
      <div className="flex shrink-0 gap-2">
        {podeVerNoNavegador(a) && (
          <Button variant="ghost" onClick={() => void acoes.fazer(a, "ver")} disabled={acoes.ocupado === `ver:${a.id}`}
            aria-label={`Ver ${a.nome}`}>
            <Eye className="h-4 w-4" /> Ver
          </Button>
        )}
        <Button variant="outline" onClick={() => void acoes.fazer(a, "baixar")} disabled={acoes.ocupado === `baixar:${a.id}`}
          aria-label={`Baixar ${a.nome}`}>
          <Download className="h-4 w-4" /> {acoes.ocupado === `baixar:${a.id}` ? "Baixando…" : "Baixar"}
        </Button>
      </div>
    </li>
  );
}

/**
 * Artefatos (ADR-082): os documentos que as automações entregaram, para achar pelo nome, pela empresa, pela
 * automação ou pela data. Só das automações em que a pessoa vê telas e logs; cada download fica na auditoria.
 */
export function ArtefatosView() {
  const acoes = useAcoesDoArtefato();
  const [busca, setBusca] = useState("");
  const [aplicada, setAplicada] = useState("");
  const [filtrosAbertos, setFiltrosAbertos] = useState(false);
  const [automacao, setAutomacao] = useState("");
  const [dias, setDias] = useState("");
  const [tipo, setTipo] = useState("");
  const [antes, setAntes] = useState<string | null>(null);
  const [linhas, setLinhas] = useState<Artefato[]>([]);

  useEffect(() => {
    const t = setTimeout(() => { setAplicada(busca.trim()); setAntes(null); }, 300);
    return () => clearTimeout(t);
  }, [busca]);
  useEffect(() => setAntes(null), [automacao, dias, tipo]);

  const params = new URLSearchParams({ limite: "50" });
  if (aplicada) params.set("busca", aplicada);
  if (automacao) params.set("automacao", automacao);
  if (dias) params.set("dias", dias);
  if (tipo) params.set("tipo", tipo);
  if (antes) params.set("antes", antes);
  const pagina = useApi<PaginaDeArtefatos>(`/artefatos?${params}`);
  useEffect(() => {
    if (pagina.data) setLinhas((atuais) => (antes ? [...atuais, ...pagina.data!.arquivos] : pagina.data!.arquivos));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pagina.data]);

  const ativos = [automacao, dias, tipo].filter(Boolean).length;
  const filtrado = Boolean(aplicada || ativos);
  if (pagina.error && linhas.length === 0) return <ErrorState message={pagina.error} onRetry={() => void pagina.refetch()} />;
  return (
    <section className="space-y-4" data-testid="artefatos">
      <div className="flex flex-wrap items-center gap-3">
        <label className="relative block min-w-[16rem] max-w-xl flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 h-5 w-5 -translate-y-1/2 text-muted-foreground" />
          <input value={busca} onChange={(e) => setBusca(e.target.value)} placeholder="Buscar pelo nome do arquivo ou pela empresa"
            className="h-12 w-full rounded-lg border border-input bg-card pl-11 pr-3 text-base" aria-label="Buscar arquivo" />
        </label>
        <Button variant={filtrosAbertos || ativos ? "secondary" : "outline"} onClick={() => setFiltrosAbertos((v) => !v)}
          aria-expanded={filtrosAbertos}>
          <SlidersHorizontal className="h-4 w-4" /> Filtros{ativos ? ` (${ativos})` : ""}
        </Button>
      </div>
      {filtrosAbertos && (
        <div className="grid gap-3 rounded-xl border border-border bg-card p-4 sm:grid-cols-3" data-testid="filtros-artefatos">
          <Escolha rotulo="Automação" valor={automacao} mudar={setAutomacao}
            opcoes={[{ valor: "", rotulo: "Todas" }, ...(pagina.data?.automacoes ?? []).map((a) => ({ valor: String(a.id), rotulo: a.nome }))]} />
          <Escolha rotulo="Período" valor={dias} mudar={setDias} opcoes={PERIODOS} />
          <Escolha rotulo="Tipo" valor={tipo} mudar={setTipo} opcoes={[{ valor: "", rotulo: "Todos" }, ...TIPOS_DE_ARQUIVO]} />
        </div>
      )}
      {!pagina.data && linhas.length === 0 ? (
        <div className="skeleton h-64 rounded-xl" />
      ) : linhas.length === 0 ? (
        <p className="rounded-xl border border-dashed border-border px-6 py-12 text-center text-lg text-muted-foreground">
          {filtrado ? "Nenhum arquivo encontrado com essa busca." : "As automações ainda não entregaram nenhum arquivo para você."}
        </p>
      ) : (
        <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-sm">
          {linhas.map((a) => <LinhaDoArtefato key={a.id} a={a} acoes={acoes} />)}
        </ul>
      )}
      {pagina.data?.cursor && (
        <Button variant="outline" onClick={() => setAntes(pagina.data!.cursor)}>Carregar mais</Button>
      )}
    </section>
  );
}

/** Os arquivos mais recentes, para o Painel. */
export function ArquivosRecentes() {
  const acoes = useAcoesDoArtefato();
  const { data } = useApi<PaginaDeArtefatos>("/artefatos?limite=4", { pollMs: 60_000 });
  if (!data || data.arquivos.length === 0) return null;
  return (
    <section className="space-y-3" data-testid="secao-arquivos-recentes">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="titulo-condensado text-2xl">Arquivos recentes</h2>
        <Link href="/storage" className="text-sm font-medium text-primary hover:underline">Ver todos os artefatos</Link>
      </div>
      <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-sm">
        {data.arquivos.map((a) => <LinhaDoArtefato key={a.id} a={a} acoes={acoes} compacta />)}
      </ul>
    </section>
  );
}

function Escolha({ rotulo, valor, mudar, opcoes }: {
  rotulo: string; valor: string; mudar: (v: string) => void; opcoes: ReadonlyArray<{ valor: string; rotulo: string }>;
}) {
  return (
    <label className="space-y-1.5 text-sm font-medium">
      <span>{rotulo}</span>
      <select value={valor} onChange={(e) => mudar(e.target.value)}
        className="h-11 w-full rounded-lg border border-input bg-card px-3 text-base">
        {opcoes.map((o) => <option key={o.valor} value={o.valor}>{o.rotulo}</option>)}
      </select>
    </label>
  );
}
