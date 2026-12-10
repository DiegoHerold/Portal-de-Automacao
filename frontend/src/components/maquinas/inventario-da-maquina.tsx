"use client";

import { useEffect, useMemo, useState, type ReactNode } from "react";
import { AlertTriangle, ChevronDown, PackageSearch, Search } from "lucide-react";

import { ImplantacoesDaMaquina } from "@/components/maquinas/implantacoes-da-maquina";
import { EmptyState } from "@/components/shared/empty-state";
import { ErrorState } from "@/components/shared/error-state";
import { Badge } from "@/components/ui/badge";
import { Input } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { SkeletonText } from "@/components/ui/skeleton";
import { useAuth } from "@/hooks/use-auth";
import { ErroDaApi, apiRequest } from "@/lib/api";
import { grupoEAmbiente } from "@/lib/maquinas-api";
import { horario } from "@/lib/fila";
import { haQuanto } from "@/lib/tempo";
import { cn } from "@/lib/utils";

/*
 * Inventário da máquina (Fase 3, 09/12/2026): o que o Portal Biason dela contou por último (GET /maquinas/{id}/inventario).
 * Só o que é da máquina (HKLM): sem caminhos nem nomes de pessoas. O Portal usa isto para dizer, antes de distribuir,
 * se a máquina roda uma versão. Sem inventário, 404: a máquina ainda tem um Portal Biason antigo.
 */

type Disco = { nome: string; sistema_de_arquivos: string | null; total_mb: number; livre_mb: number };

export type Inventario = {
  maquina_id: string;
  observado_em: string | null;
  recebido_em: string | null;
  desatualizado: boolean;
  agent_versao: string | null;
  sistema: {
    nome: string | null; versao: string | null; build: string | null; arquitetura: string | null; processador: string | null;
    nucleos_logicos: number | null; memoria_mb: number | null; discos: Disco[]; sessao_interativa: boolean | null;
  } | null;
  inventario: {
    programas?: Array<{ nome: string; versao?: string; fabricante?: string; arquitetura?: string }>;
    executaveis?: Array<{ nome: string; versao?: string }>;
    runtimes?: Array<{ chave: string; versao: string; origem: "portal" | "maquina" }>;
    navegadores?: Array<{ chave: string; versao: string; origem?: "portal" | "maquina" }>;
    drivers_odbc?: string[];
    servicos?: Array<{ nome: string; estado?: string; inicio?: string }>;
    automacoes?: Array<{ chave: string; versao: string; pronta: boolean }>;
    conta_do_servico?: string;
    servico_e_administrador?: boolean;
    pasta_de_dados?: { livre_mb?: number; gravavel?: boolean };
  } | null;
};

const SEM_INVENTARIO = "Esta máquina ainda não mandou o inventário. Ela manda quando o Portal Biason dela for atualizado.";

const NAVEGADORES: Record<string, string> = { chrome: "Chrome", edge: "Edge", firefox: "Firefox", chromium: "Chromium" };
const ESTADO_DO_SERVICO: Record<string, string> = { executando: "Executando", parado: "Parado", outro: "Outro" };
const INICIO_DO_SERVICO: Record<string, string> = { automatico: "automático", manual: "manual", desativado: "desativado", outro: "outro" };

export function gb(mb: number | null | undefined): string {
  if (mb == null) return "—";
  return `${(mb / 1024).toLocaleString("pt-BR", { maximumFractionDigits: mb >= 102400 ? 0 : 1 })} GB`;
}

/** O detalhe de uma máquina num painel ao lado: onde ela fica, as implantações (Fase 4) e o inventário. */
export function DetalheDaMaquina({ maquina, fechar }: {
  maquina: { id: string; nome: string; grupo?: string | null; ambiente?: string | null }; fechar: () => void;
}) {
  return (
    <Sheet open onClose={fechar} title={maquina.nome} description={grupoEAmbiente(maquina)} widthClassName="w-full sm:max-w-3xl">
      <div className="space-y-8">
        <ImplantacoesDaMaquina maquinaId={maquina.id} />
        <InventarioDaMaquina maquinaId={maquina.id} />
      </div>
    </Sheet>
  );
}

type Estado = { dados: Inventario | null; erro: string | null; semInventario: boolean; carregando: boolean };

export function InventarioDaMaquina({ maquinaId }: { maquinaId: string }) {
  const { token } = useAuth();
  const [tentativa, setTentativa] = useState(0);
  const [estado, setEstado] = useState<Estado>({ dados: null, erro: null, semInventario: false, carregando: true });

  useEffect(() => {
    if (!token) return;
    let vivo = true;
    setEstado((e) => ({ ...e, carregando: true }));
    apiRequest<Inventario>(`/maquinas/${maquinaId}/inventario`, { token })
      .then((dados) => vivo && setEstado({ dados, erro: null, semInventario: false, carregando: false }))
      .catch((e: unknown) => {
        if (!vivo) return;
        if (e instanceof ErroDaApi && e.status === 404) setEstado({ dados: null, erro: null, semInventario: true, carregando: false });
        else setEstado({ dados: null, erro: e instanceof Error ? e.message : "Erro na comunicação com o Portal.", semInventario: false, carregando: false });
      });
    return () => { vivo = false; };
  }, [token, maquinaId, tentativa]);

  return (
    <section className="space-y-4" data-testid="inventario">
      <h3 className="titulo-condensado text-2xl">Inventário</h3>
      {estado.carregando && !estado.dados ? <SkeletonText lines={6} /> : estado.semInventario ? (
        <EmptyState icon={PackageSearch} title="Sem inventário" description={SEM_INVENTARIO} />
      ) : estado.erro ? (
        <ErrorState message={estado.erro} onRetry={() => setTentativa((n) => n + 1)} />
      ) : estado.dados ? (
        <ConteudoDoInventario inv={estado.dados} />
      ) : null}
    </section>
  );
}

function ConteudoDoInventario({ inv }: { inv: Inventario }) {
  const s = inv.sistema;
  const i = inv.inventario ?? {};
  const quando = inv.observado_em ?? inv.recebido_em;
  return (
    <div className="space-y-6">
      <p className="text-sm text-muted-foreground" data-testid="visto-em">
        Visto {haQuanto(quando)} ({horario(quando)}){inv.agent_versao ? ` · Portal Biason ${inv.agent_versao}` : ""}
      </p>
      {inv.desatualizado && (
        <p role="status" className="flex items-start gap-2 rounded-lg border border-warning/40 bg-warning/10 p-3 text-sm" data-testid="desatualizado">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-warning" aria-hidden />
          <span><b>Desatualizado:</b> mais de 24 h sem inventário novo. Ao distribuir, esta máquina aparece como Não verificada.</span>
        </p>
      )}

      {s && (
        <dl className="grid gap-4 sm:grid-cols-2" data-testid="sistema">
          <Dado rotulo="Sistema" valor={[s.nome, s.versao, s.build ? `build ${s.build}` : null].filter(Boolean).join(" · ") || "—"} />
          <Dado rotulo="Arquitetura" valor={s.arquitetura ?? "—"} />
          <Dado rotulo="Processador" valor={[s.processador, s.nucleos_logicos ? `${s.nucleos_logicos} núcleos` : null].filter(Boolean).join(" · ") || "—"} />
          <Dado rotulo="Memória" valor={gb(s.memoria_mb)} />
          <Dado rotulo="Tela" valor={s.sessao_interativa == null ? "—" : s.sessao_interativa
            ? "Tem sessão interativa: roda automações de tela e navegador" : "Sem sessão interativa: só segundo plano"} />
          <Dado rotulo="Portal Biason roda como" valor={i.conta_do_servico
            ? `${i.conta_do_servico}${i.servico_e_administrador == null ? "" : i.servico_e_administrador ? " (administrador)" : " (sem administrador)"}` : "—"} />
          {i.pasta_de_dados && (
            <Dado rotulo="Pasta de dados" valor={`${gb(i.pasta_de_dados.livre_mb)} livres${i.pasta_de_dados.gravavel === false ? " · sem permissão de gravar" : ""}`} />
          )}
          {(s.discos ?? []).length > 0 && (
            <div className="sm:col-span-2">
              <dt className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">Discos</dt>
              <dd className="mt-1 space-y-2">
                {s.discos.map((d) => {
                  const usado = d.total_mb ? Math.round(((d.total_mb - d.livre_mb) / d.total_mb) * 100) : 0;
                  return (
                    <div key={d.nome} className="flex flex-wrap items-center gap-3 text-sm">
                      <span className="w-12 font-medium">{d.nome}</span>
                      <div className="h-2 min-w-[8rem] flex-1 overflow-hidden rounded-full bg-muted">
                        <div className={cn("h-full rounded-full", usado >= 90 ? "bg-destructive" : "bg-primary/70")} style={{ width: `${usado}%` }} />
                      </div>
                      <span className="tabular-nums text-muted-foreground">{gb(d.livre_mb)} livres de {gb(d.total_mb)}{d.sistema_de_arquivos ? ` · ${d.sistema_de_arquivos}` : ""}</span>
                    </div>
                  );
                })}
              </dd>
            </div>
          )}
        </dl>
      )}

      <Grupo titulo="Runtimes" vazio="Nenhum runtime achado." testid="runtimes">
        {(i.runtimes ?? []).map((r) => (
          <Badge key={`${r.chave}-${r.versao}-${r.origem}`} tone={r.origem === "portal" ? "primary" : "outline"}>
            {r.chave} {r.versao} · {r.origem === "portal" ? "do Portal" : "da máquina"}
          </Badge>
        ))}
      </Grupo>

      <Grupo titulo="Navegadores" vazio="Nenhum navegador achado." testid="navegadores">
        {(i.navegadores ?? []).map((n) => (
          <Badge key={`${n.chave}-${n.versao}`} tone="outline">{NAVEGADORES[n.chave] ?? n.chave} {n.versao}</Badge>
        ))}
      </Grupo>

      <div className="space-y-2" data-testid="automacoes-preparadas">
        <h4 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">Automações preparadas</h4>
        {(i.automacoes ?? []).length === 0 ? <p className="text-sm text-muted-foreground">Nenhuma automação preparada nesta máquina.</p> : (
          <ul className="divide-y divide-border rounded-lg border border-border">
            {(i.automacoes ?? []).map((a) => (
              <li key={`${a.chave}-${a.versao}`} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                <span><span className="font-mono">{a.chave}</span> <span className="tabular text-muted-foreground">v{a.versao}</span></span>
                <Badge tone={a.pronta ? "success" : "info"}>{a.pronta ? "Pronta" : "Preparando"}</Badge>
              </li>
            ))}
          </ul>
        )}
      </div>

      <ListaRecolhida titulo="Programas instalados" testid="programas" itens={i.programas ?? []} busca
        texto={(p) => `${p.nome} ${p.fabricante ?? ""} ${p.versao ?? ""}`}
        linha={(p) => (
          <>
            <span className="min-w-0 flex-1 truncate font-medium" title={p.nome}>{p.nome}</span>
            <span className="tabular text-muted-foreground">{p.versao ?? ""}</span>
            <span className="hidden w-40 truncate text-muted-foreground sm:block" title={p.fabricante}>{p.fabricante ?? ""}</span>
            <span className="w-10 text-right text-muted-foreground">{p.arquitetura ?? ""}</span>
          </>
        )} />
      <ListaRecolhida titulo="Executáveis" testid="executaveis" itens={i.executaveis ?? []} busca
        texto={(e) => e.nome}
        linha={(e) => (<><span className="min-w-0 flex-1 truncate font-mono">{e.nome}</span><span className="tabular text-muted-foreground">{e.versao ?? ""}</span></>)} />
      <ListaRecolhida titulo="Drivers ODBC" testid="drivers-odbc" itens={i.drivers_odbc ?? []}
        texto={(d) => d} linha={(d) => <span className="min-w-0 flex-1 truncate">{d}</span>} />
      <ListaRecolhida titulo="Serviços do Windows" testid="servicos" itens={i.servicos ?? []} busca
        texto={(s) => s.nome}
        linha={(sv) => (
          <>
            <span className="min-w-0 flex-1 truncate font-mono">{sv.nome}</span>
            <span className={cn(sv.estado === "executando" ? "text-success" : "text-muted-foreground")}>
              {[sv.estado ? ESTADO_DO_SERVICO[sv.estado] ?? sv.estado : null, sv.inicio ? `início ${INICIO_DO_SERVICO[sv.inicio] ?? sv.inicio}` : null].filter(Boolean).join(" · ")}
            </span>
          </>
        )} />
    </div>
  );
}

function Dado({ rotulo, valor }: { rotulo: string; valor: ReactNode }) {
  return (
    <div>
      <dt className="text-xs font-semibold uppercase tracking-wider text-muted-foreground">{rotulo}</dt>
      <dd className="mt-1 font-medium">{valor}</dd>
    </div>
  );
}

function Grupo({ titulo, vazio, testid, children }: { titulo: string; vazio: string; testid: string; children: ReactNode[] }) {
  return (
    <div className="space-y-2" data-testid={testid}>
      <h4 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">{titulo}</h4>
      {children.length === 0 ? <p className="text-sm text-muted-foreground">{vazio}</p> : <div className="flex flex-wrap gap-2">{children}</div>}
    </div>
  );
}

/** Lista longa recolhida, com a quantidade no título e, quando ``busca``, um campo para achar. */
function ListaRecolhida<T>({ titulo, itens, texto, linha, busca = false, testid }: {
  titulo: string; itens: T[]; texto: (item: T) => string; linha: (item: T) => ReactNode; busca?: boolean; testid: string;
}) {
  const [aberta, setAberta] = useState(false);
  const [termo, setTermo] = useState("");
  const achados = useMemo(() => {
    const t = termo.trim().toLowerCase();
    return t ? itens.filter((x) => texto(x).toLowerCase().includes(t)) : itens;
  }, [itens, termo, texto]);
  return (
    <div className="rounded-lg border border-border" data-testid={testid}>
      <button type="button" onClick={() => setAberta((v) => !v)} aria-expanded={aberta}
        className="flex w-full items-center justify-between gap-3 px-4 py-3 text-left font-semibold text-titulo hover:bg-muted/40">
        <span>{titulo} <span className="font-normal tabular-nums text-muted-foreground">({itens.length})</span></span>
        <ChevronDown className={cn("h-4 w-4 transition-transform", aberta && "rotate-180")} aria-hidden />
      </button>
      {aberta && (
        <div className="space-y-2 border-t border-border p-3">
          {busca && itens.length > 0 && (
            <div className="relative">
              <Search className="absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" aria-hidden />
              <Input className="pl-9" placeholder={`Buscar em ${titulo.toLowerCase()}`} aria-label={`Buscar em ${titulo.toLowerCase()}`}
                value={termo} onChange={(e) => setTermo(e.target.value)} />
            </div>
          )}
          {itens.length === 0 ? <p className="px-1 text-sm text-muted-foreground">Nenhum.</p> : achados.length === 0 ? (
            <p className="px-1 text-sm text-muted-foreground">Nada com “{termo}”.</p>
          ) : (
            <ul className="max-h-80 divide-y divide-border overflow-auto text-sm">
              {achados.map((x, n) => <li key={`${texto(x)}-${n}`} className="flex items-center gap-3 px-1 py-1.5">{linha(x)}</li>)}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
