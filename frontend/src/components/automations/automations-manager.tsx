"use client";

import { useMemo, useState } from "react";
import { AlertTriangle, ArrowDownUp, Plus, Search, Workflow, X } from "lucide-react";

import { AutomationCard, AutomationCardSkeleton, type UltimaExecucao } from "@/components/automations/automation-card";
import { useDisparo } from "@/components/painel/disparo-rapido";
import { CAMINHO_DAS_ABERTAS, type ResumoDaAberta } from "@/lib/distribuicao";
import { podeGerenciar, veDetalhesTecnicos } from "@/lib/permissions";
import { jobsVisiveis, type VisaoFila } from "@/lib/fila";
import { AutomationForm, emptyAutomationForm, type AutomationFormState } from "@/components/automations/automation-form";
import { NewAutomationDialog } from "@/components/automations/new-automation-dialog";
import { EmptyState } from "@/components/shared/empty-state";
import { PageTitle } from "@/components/shared/page-title";
import { ErrorState } from "@/components/shared/error-state";
import { Button } from "@/components/ui/button";
import { Input, Select } from "@/components/ui/input";
import { Modal } from "@/components/ui/modal";
import { Skeleton } from "@/components/ui/skeleton";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAvisos } from "@/hooks/use-avisos";
import type { Painel } from "@/lib/painel";
import { useAuth } from "@/hooks/use-auth";
import { apiRequest } from "@/lib/api";
import { ORDENS, type Ordem, type ResumoDoCatalogo } from "@/lib/catalogo";
import { cn } from "@/lib/utils";
import { syncExecutionConfig } from "@/lib/automation-config";
import type { Automation } from "@/types/automation";
import type { Category } from "@/types/category";
import type { Trigger } from "@/types/trigger";
import type { Schedule } from "@/types/schedule";
import type { Worker, WorkerPreference } from "@/types/worker";

function toForm(
  automation: Automation,
  trigger: Trigger | undefined,
  schedule: Schedule | undefined,
  workerIds: number[],
): AutomationFormState {
  return {
    name: automation.name,
    slug: automation.slug,
    description: automation.description ?? "",
    category_id: String(automation.category_id),
    executor_type: automation.executor_type,
    package_url: automation.package_url ?? "",
    package_sha256: automation.package_sha256 ?? "",
    default_priority: automation.default_priority,
    timeout_seconds: automation.timeout_seconds,
    max_retries: automation.max_retries,
    is_active: automation.is_active,
    execution_mode: schedule ? "scheduled" : trigger ? "webhook" : "manual",
    schedule_recurrence_type: schedule?.recurrence_type ?? emptyAutomationForm.schedule_recurrence_type,
    schedule_time_of_day: schedule?.time_of_day ?? emptyAutomationForm.schedule_time_of_day,
    schedule_weekdays: schedule?.weekdays ?? emptyAutomationForm.schedule_weekdays,
    schedule_day_of_month: schedule?.day_of_month ?? emptyAutomationForm.schedule_day_of_month,
    schedule_specific_date: schedule?.specific_date ?? emptyAutomationForm.schedule_specific_date,
    schedule_timezone: schedule?.timezone ?? emptyAutomationForm.schedule_timezone,
    worker_ids: workerIds,
  };
}

export function AutomationsManager() {
  const { token } = useAuth();
  const { toast } = useToast();
  const automations = useApi<Automation[]>("/automations");
  // Origem, versão e atualização de cada uma (16/12/2026): uma consulta só, sem perguntar ao GitHub.
  const resumos = useApi<ResumoDoCatalogo[]>("/automations/catalogo");
  const resumoPor = useMemo(() => new Map((Array.isArray(resumos.data) ? resumos.data : []).map((r) => [r.automation_id, r])), [resumos.data]);
  const painel = useApi<Painel>("/painel", { pollMs: 30000 });
  useAvisos("/painel/avisos", () => painel.refetch(), 1500);
  const rodandoPor = new Map<number, number>();
  for (const e of painel.data?.execucoes ?? []) {
    if (e.automation_id != null) rodandoPor.set(e.automation_id, (rodandoPor.get(e.automation_id) ?? 0) + 1);
  }
  const { user } = useAuth();
  const gerencia = podeGerenciar(user, "automacoes");
  // Para os cartões: a última execução de cada uma, quantas na fila e quais a pessoa pode executar.
  const recentes = useApi<{ automacoes: Array<{ automation_id: number; ultima: UltimaExecucao }> }>("/painel/recentes?limite=200",
    { pollMs: 60000 });
  const fila = useApi<VisaoFila>("/fila", { pollMs: 30000 });
  // ADR-095: a distribuição aberta de cada automação (o Portal só devolve as de quem distribui).
  const distribuidor = podeGerenciar(user, "maquinas") && veDetalhesTecnicos(user);
  const abertas = useApi<Array<ResumoDaAberta & { automation_id: number }>>(distribuidor ? CAMINHO_DAS_ABERTAS : null, { pollMs: 15000 });
  const abertaPor = new Map((Array.isArray(abertas.data) ? abertas.data : []).map((d) => [d.automation_id, d]));
  const executaveis = useApi<{ automacoes: Array<{ id: number }> }>("/painel/executaveis");
  const ultimaPor = new Map<number, UltimaExecucao>();
  for (const r of Array.isArray(recentes.data?.automacoes) ? recentes.data.automacoes : []) ultimaPor.set(r.automation_id, r.ultima);
  const naFilaPor = new Map<number, number>();
  for (const j of jobsVisiveis(fila.data)) {
    if (j.automation_id != null) naFilaPor.set(j.automation_id, (naFilaPor.get(j.automation_id) ?? 0) + 1);
  }
  const podeExecutar = new Set((Array.isArray(executaveis.data?.automacoes) ? executaveis.data.automacoes : []).map((a) => a.id));
  const { disparar, janela } = useDisparo(() => { void fila.refetch(); void painel.refetch(); });
  const categories = useApi<Category[]>("/categories");
  const workers = useApi<Worker[]>("/workers");
  const schedules = useApi<Schedule[]>("/schedules");

  const [query, setQuery] = useState("");
  const [categoryFilter, setCategoryFilter] = useState("");
  const [verArquivadas, setVerArquivadas] = useState(false);
  const [ordem, setOrdem] = useState<Ordem>("nome");
  const [newDialogOpen, setNewDialogOpen] = useState(false);
  const [editModalOpen, setEditModalOpen] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [editing, setEditing] = useState<Automation | null>(null);
  const [apagando, setApagando] = useState<Automation | null>(null);

  const editingPreferences = useApi<WorkerPreference[]>(
    editing ? `/automations/${editing.id}/worker-preferences` : null,
  );

  const categoryName = useMemo(() => {
    const map = new Map<number, string>();
    categories.data?.forEach((c) => map.set(c.id, c.name));
    return map;
  }, [categories.data]);

  // Webhooks saíram do cadastro da automação (13/11/2026): ficam em Operação > Webhooks e na aba Técnico.
  const editingTrigger = useMemo<Trigger | undefined>(
    () => undefined,
    [],
  );
  const editingSchedule = useMemo(
    () => (editing ? schedules.data?.find((s) => s.automation_id === editing.id) : undefined),
    [schedules.data, editing],
  );

  const filtered = useMemo(() => {
    const list = automations.data ?? [];
    const q = query.trim().toLowerCase();
    const achadas = list.filter((a) => {
      const repositorio = resumoPor.get(a.id)?.repositorio?.toLowerCase() ?? "";
      const matchesQuery = !q || a.name.toLowerCase().includes(q) || a.slug.toLowerCase().includes(q)
        || (a.description ?? "").toLowerCase().includes(q) || repositorio.includes(q);
      const matchesCategory = !categoryFilter || String(a.category_id) === categoryFilter;
      const arquivada = a.status === "archived";
      return matchesQuery && matchesCategory && arquivada === verArquivadas;
    });
    const quando = (texto: string | null | undefined) => (texto ? new Date(texto).getTime() : 0);
    return [...achadas].sort((a, b) => {
      if (ordem === "ultima") return quando(ultimaPor.get(b.id)?.quando) - quando(ultimaPor.get(a.id)?.quando) || a.name.localeCompare(b.name, "pt-BR");
      if (ordem === "publicada") return quando(resumoPor.get(b.id)?.publicada_em) - quando(resumoPor.get(a.id)?.publicada_em) || a.name.localeCompare(b.name, "pt-BR");
      return a.name.localeCompare(b.name, "pt-BR");
    });
    // ultimaPor muda a cada render (Map novo), mas só os dados de recentes importam.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [automations.data, query, categoryFilter, verArquivadas, ordem, resumoPor, recentes.data]);
  const arquivadas = (automations.data ?? []).filter((a) => a.status === "archived").length;
  const noCatalogo = (automations.data ?? []).length - arquivadas;
  const comFiltro = Boolean(query.trim() || categoryFilter);

  function openCreate() {
    setNewDialogOpen(true);
  }

  function openEdit(automation: Automation) {
    setEditing(automation);
    setEditModalOpen(true);
  }

  async function saveEdit(form: AutomationFormState) {
    if (!token || !editing) return;
    setSubmitting(true);
    try {
      await apiRequest<Automation>(`/automations/${editing.id}`, {
        method: "PUT",
        token,
        body: JSON.stringify({
          name: form.name,
          slug: form.slug,
          description: form.description,
          category_id: Number(form.category_id),
          executor_type: form.executor_type,
          package_url: form.package_url || null,
          package_sha256: form.package_sha256 || null,
          default_priority: form.default_priority,
          timeout_seconds: form.timeout_seconds,
          max_retries: form.max_retries,
          is_active: form.is_active,
        }),
      });
      try {
        await syncExecutionConfig(token, editing.id, form.slug, form, editingTrigger, editingSchedule);
      } catch (syncErr) {
        toast({
          title: "Automação salva, mas houve falha ao salvar gatilho/agendamento/workers",
          description: syncErr instanceof Error ? syncErr.message : undefined,
          kind: "warning",
        });
      }
      toast({ title: "Automacao atualizada", kind: "success" });
      setEditing(null);
      setEditModalOpen(false);
      await Promise.all([automations.refetch(), schedules.refetch()]);
    } catch (err) {
      toast({ title: "Falha ao salvar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setSubmitting(false);
    }
  }

  async function deleteAutomation(automation: Automation) {
    if (!token) return;
    if (!window.confirm(`Arquivar "${automation.name}"?\n\nEla sai do Catálogo e não pode mais ser executada. O histórico, os itens e a auditoria continuam guardados, e dá para restaurar em "Arquivadas".`)) return;
    try {
      await apiRequest<void>(`/automations/${automation.id}`, { method: "DELETE", token });
      toast({ title: "Automação arquivada", description: "Para voltar, use Arquivadas > Restaurar.", kind: "success" });
      await automations.refetch();
    } catch (err) {
      const message = err instanceof Error ? err.message : undefined;
      const blocked = message?.toLowerCase().includes("cancele");
      toast({
        title: blocked ? "Automação tem execuções ativas" : "Não foi possível arquivar",
        description: blocked
          ? "Cancele as execuções em andamento ou aguardando na página de Execuções antes de arquivar esta automação."
          : message,
        kind: "error",
      });
    }
  }

  async function restaurar(automation: Automation) {
    if (!token) return;
    try {
      await apiRequest(`/automations/${automation.id}/restaurar`, { method: "POST", token });
      toast({ title: `${automation.name} de volta ao Catálogo`, kind: "success" });
      await automations.refetch();
    } catch (err) {
      toast({ title: "Não foi possível restaurar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    }
  }

  return (
    <div className="space-y-6">
      <PageTitle
        eyebrow="Catálogo"
        title="Automações"
        description="O que dá para rodar, por categoria, com a versão publicada e a última execução de cada uma."
        actions={gerencia ? (
          <Button size="lg" onClick={openCreate} className="shadow-sm" data-testid="nova-automacao">
            <Plus className="h-4 w-4" /> Nova automação
          </Button>
        ) : undefined}
      />

      <div className="space-y-3">
        <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
          <div className="relative min-w-0 flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
            <Input className="pl-9 pr-9" placeholder="Buscar por nome, descrição ou repositório" aria-label="Buscar automação"
              value={query} onChange={(e) => setQuery(e.target.value)} />
            {query && (
              <button type="button" onClick={() => setQuery("")} aria-label="Limpar a busca"
                className="absolute right-2 top-1/2 -translate-y-1/2 rounded-md p-1 text-muted-foreground hover:bg-muted hover:text-foreground">
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <Select value={categoryFilter} onChange={(e) => setCategoryFilter(e.target.value)} className="w-full sm:w-52" aria-label="Categoria">
              <option value="">Todas as categorias</option>
              {categories.data?.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </Select>
            <div className="relative w-full sm:w-52">
              <ArrowDownUp className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted-foreground" />
              <Select value={ordem} onChange={(e) => setOrdem(e.target.value as Ordem)} className="pl-9" aria-label="Ordenar por">
                {ORDENS.filter((o) => o.value !== "publicada" || veDetalhesTecnicos(user)).map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </Select>
            </div>
            <div className="inline-flex items-center gap-1 rounded-lg bg-muted p-1" role="group" aria-label="Catálogo ou arquivadas">
              {[{ arquivo: false, rotulo: `Catálogo${automations.data ? ` (${noCatalogo})` : ""}` },
                { arquivo: true, rotulo: `Arquivadas${arquivadas ? ` (${arquivadas})` : ""}` }].map((opcao) => (
                <button key={opcao.rotulo} type="button" aria-pressed={verArquivadas === opcao.arquivo} onClick={() => setVerArquivadas(opcao.arquivo)}
                  className={cn("rounded-md px-3 py-1.5 text-sm font-medium transition-colors",
                    verArquivadas === opcao.arquivo ? "bg-card text-foreground shadow-sm" : "text-muted-foreground hover:text-foreground")}>
                  {opcao.rotulo}
                </button>
              ))}
            </div>
          </div>
        </div>
        {automations.data && comFiltro && (
          <p className="text-sm text-muted-foreground" data-testid="resultado-da-busca">
            {filtered.length === 1 ? "1 automação" : `${filtered.length} automações`} com este filtro ·{" "}
            <button type="button" className="font-medium text-primary underline-offset-4 hover:underline"
              onClick={() => { setQuery(""); setCategoryFilter(""); }}>
              Limpar filtros
            </button>
          </p>
        )}
      </div>

      {automations.error && !automations.data ? (
        <ErrorState message={automations.error} onRetry={automations.refetch} />
      ) : automations.loading ? (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3" aria-busy="true" aria-label="Carregando o catálogo">
          {Array.from({ length: 6 }).map((_, i) => (
            <AutomationCardSkeleton key={i} />
          ))}
        </div>
      ) : filtered.length === 0 ? (
        <EmptyState
          icon={Workflow}
          title={verArquivadas && !comFiltro ? "Nenhuma automação arquivada" : comFiltro ? "Nada com este filtro" : "Nenhuma automação ainda"}
          description={verArquivadas && !comFiltro ? "Arquivar tira a automação do Catálogo sem apagar o histórico; ela aparece aqui para restaurar."
            : comFiltro ? "Tente outro termo ou limpe os filtros."
            : gerencia ? "Publique a primeira automação a partir do GitHub ou de uma pasta deste PC." : "Nenhuma automação foi liberada para você ainda."}
          action={
            comFiltro ? (
              <Button variant="outline" onClick={() => { setQuery(""); setCategoryFilter(""); }}>Limpar filtros</Button>
            ) : !verArquivadas && gerencia ? (
              <Button onClick={openCreate}>
                <Plus className="h-4 w-4" /> Nova automação
              </Button>
            ) : undefined
          }
        />
      ) : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {filtered.map((a) => (
            <AutomationCard
              key={a.id}
              automation={a}
              categoryName={categoryName.get(a.category_id)}
              resumo={resumoPor.get(a.id)}
              rodando={rodandoPor.get(a.id) ?? 0}
              naFila={naFilaPor.get(a.id) ?? 0}
              distribuicao={abertaPor.get(a.id) ?? null}
              ultima={ultimaPor.get(a.id) ?? null}
              onExecutar={a.status !== "archived" && a.is_active && podeExecutar.has(a.id)
                ? (x) => disparar({ id: x.id, nome: x.name }) : undefined}
              onEdit={a.status === "archived" || !gerencia ? undefined : openEdit}
              onDelete={a.status === "archived" || !gerencia ? undefined : deleteAutomation}
              onRestore={a.status === "archived" && gerencia ? restaurar : undefined}
              onApagar={gerencia ? setApagando : undefined}
            />
          ))}
        </div>
      )}

      {janela}

      {apagando && (
        <ApagarAutomacao automacao={apagando} fechar={() => setApagando(null)}
          apagada={() => { setApagando(null); void automations.refetch(); }} />
      )}

      <NewAutomationDialog
        open={newDialogOpen}
        onClose={() => setNewDialogOpen(false)}
        categories={categories.data ?? []}
        workers={workers.data ?? []}
        onImported={() => void Promise.all([automations.refetch(), schedules.refetch()])}
      />

      <Modal
        open={editModalOpen}
        onClose={() => setEditModalOpen(false)}
        title="Editar automacao"
        description="Atualize metadados, prioridade, executor, disparo e workers."
        className="max-w-2xl"
      >
        {editing && editingPreferences.loading ? (
          <Skeleton className="h-64 rounded-lg" />
        ) : (
        <AutomationForm
          key={editing?.id ?? "edit"}
          categories={categories.data ?? []}
          workers={workers.data ?? []}
          webhookPreview={editingTrigger?.route_path ?? null}
          onSubmit={saveEdit}
          submitting={submitting}
          initial={
            editing
              ? toForm(
                  editing,
                  editingTrigger,
                  editingSchedule,
                  (editingPreferences.data ?? []).sort((a, b) => a.priority_order - b.priority_order).map((p) => p.worker_id),
                )
              : undefined
          }
          submitLabel="Salvar automacao"
        />
        )}
      </Modal>
    </div>
  );
}

/** Apagar de vez (10/12/2026): diz o que acontece antes; com execução rodando, o Portal recusa e a janela mostra o motivo. */
function ApagarAutomacao({ automacao, fechar, apagada }: { automacao: Automation; fechar: () => void; apagada: () => void }) {
  const { token } = useAuth();
  const { toast } = useToast();
  const [apagando, setApagando] = useState(false);
  const [erro, setErro] = useState<string | null>(null);

  async function apagar() {
    setApagando(true);
    setErro(null);
    try {
      await apiRequest(`/automations/${automacao.id}/apagar`, { method: "POST", token });
      toast({ title: `${automacao.name} apagada`, kind: "success" });
      apagada();
    } catch (err) {
      setErro(err instanceof Error ? err.message : "Não foi possível apagar.");
    } finally {
      setApagando(false);
    }
  }

  return (
    <Modal open onClose={fechar} title={`Apagar ${automacao.name}`} className="max-w-xl"
      description="Definitivo: ela sai do Catálogo e das Arquivadas, e não dá para restaurar."
      footer={<>
        <Button variant="ghost" onClick={fechar}>Cancelar</Button>
        <Button variant="destructive" onClick={() => void apagar()} disabled={apagando}>
          {apagando ? "Apagando…" : "Apagar de vez"}
        </Button>
      </>}>
      <div className="space-y-3 text-sm" data-testid="apagar-automacao">
        <ul className="list-disc space-y-1 pl-5">
          <li>O que espera na fila é cancelado. Com execução rodando, não apaga: espere terminar ou pare antes.</li>
          <li>Agendamentos e webhooks dela são desligados, e as máquinas deixam de receber esta automação.</li>
          <li>Os valores digitados nas variáveis dela são apagados; os segredos da tela Segredos continuam.</li>
          <li>O histórico das execuções e a auditoria continuam guardados.</li>
          <li>Publicar a mesma automação de novo cria uma automação nova, sem o histórico desta.</li>
        </ul>
        {automacao.status !== "archived" && (
          <p className="text-muted-foreground">Quer só tirar do Catálogo, com volta? Use Arquivar.</p>
        )}
        {erro && (
          <p role="alert" className="flex items-start gap-2 rounded-md border border-destructive/30 bg-destructive/5 p-3">
            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-destructive" /> <span>{erro}</span>
          </p>
        )}
      </div>
    </Modal>
  );
}
