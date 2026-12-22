"use client";

import { useEffect, useMemo, useState } from "react";
import { CalendarDays, Clock3, Repeat, Timer } from "lucide-react";

import { ScheduleOccurrencesPreview } from "@/components/schedules/schedule-occurrences-preview";
import { Button } from "@/components/ui/button";
import { Field, Input, Label, Select } from "@/components/ui/input";
import { Sheet } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { Spinner } from "@/components/ui/spinner";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { duracaoExata } from "@/lib/fila";
import { createSchedule, updateSchedule } from "@/lib/schedule-api";
import { MISFIRE_POLICY_OPTIONS, OVERLAP_POLICY_OPTIONS } from "@/lib/schedule-policies";
import { cn } from "@/lib/utils";
import type { Automation } from "@/types/automation";
import type { FluxoAgendavel as Flow } from "@/types/schedule";
import type { MisfirePolicy, OverlapPolicy, RecurrenceType, Schedule, SchedulePreviewPayload, ScheduleWritePayload, TargetType } from "@/types/schedule";

/*
 * 22/12/2026: "Uma vez", "Repetir" e "A cada" no alto (o "Data específica" escondido dentro de Recorrência não era
 * achado); o intervalo em minutos ou horas; a duração prevista da automação (a mesma estimativa do Histórico e da
 * Agenda) e a hora em que deve terminar; fuso e políticas em "Mais opções".
 */
const REPETICOES: { value: RecurrenceType; label: string }[] = [
  { value: "daily", label: "Todo dia" },
  { value: "weekly", label: "Dias da semana" },
  { value: "monthly", label: "Todo mês" },
];
type Frequencia = "once" | "repeat" | "interval";
type Estimativa = { estimativa: { segundos: number | null; itens: number | null; janelas: number; base: string; texto: string } };

function frequenciaDe(form: FormState): Frequencia {
  if (form.mode === "interval") return "interval";
  return form.recurrence_type === "once" ? "once" : "repeat";
}

function hojeOuAmanha(horario: string): string {
  const d = new Date();
  const [h, m] = horario.split(":").map(Number);
  if (d.getHours() * 60 + d.getMinutes() >= (h || 0) * 60 + (m || 0)) d.setDate(d.getDate() + 1);
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

function somarAoHorario(horario: string, segundos: number): string {
  const [h, m] = horario.split(":").map(Number);
  const total = Math.round(((h || 0) * 3600 + (m || 0) * 60 + segundos) / 60);
  const dias = Math.floor(total / 1440);
  const resto = total % 1440;
  const texto = `${String(Math.floor(resto / 60)).padStart(2, "0")}:${String(resto % 60).padStart(2, "0")}`;
  return dias ? `${texto} do dia seguinte` : texto;
}

const OPCAO = "rounded-lg border px-3 py-2.5 text-sm font-medium transition-colors";
const ESCOLHIDA = "border-primary bg-primary/10 text-titulo";
const LIVRE = "border-input text-muted-foreground hover:border-primary/50 hover:text-foreground";

const WEEKDAY_BUTTON_LABELS = ["Seg", "Ter", "Qua", "Qui", "Sex", "Sáb", "Dom"];

type FormState = {
  target_type: TargetType;
  automation_id: string;
  flow_id: string;
  flow_version_id: string;
  name: string;
  timezone: string;
  is_active: boolean;
  mode: "recurrence" | "interval";
  recurrence_type: RecurrenceType;
  time_of_day: string;
  weekdays: number[];
  day_of_month: number;
  specific_date: string;
  interval_seconds: number;
  misfire_policy: MisfirePolicy;
  misfire_grace_seconds: number;
  max_catch_up_runs: number;
  overlap_policy: OverlapPolicy;
};

export type PrefillDoAgendamento = { targetType?: TargetType; specificDate?: string; automationId?: string; timeOfDay?: string };

function emptyForm(prefill?: PrefillDoAgendamento): FormState {
  return {
    target_type: prefill?.targetType ?? "automation",
    automation_id: prefill?.automationId ?? "",
    flow_id: "",
    flow_version_id: "",
    name: "",
    timezone: "America/Sao_Paulo",
    is_active: true,
    mode: "recurrence",
    recurrence_type: prefill?.specificDate ? "once" : "daily",
    time_of_day: prefill?.timeOfDay ?? "08:00",
    weekdays: [0, 1, 2, 3, 4],
    day_of_month: 1,
    specific_date: prefill?.specificDate ?? "",
    interval_seconds: 300,
    misfire_policy: "run_once_now",
    misfire_grace_seconds: 3600,
    max_catch_up_runs: 1,
    overlap_policy: "forbid",
  };
}

function scheduleToForm(schedule: Schedule): FormState {
  return {
    target_type: schedule.target_type,
    automation_id: schedule.automation_id != null ? String(schedule.automation_id) : "",
    flow_id: schedule.flow_id ?? "",
    flow_version_id: schedule.flow_version_id ?? "",
    name: schedule.name ?? "",
    timezone: schedule.timezone,
    is_active: schedule.is_active,
    mode: schedule.schedule_type === "interval" ? "interval" : "recurrence",
    recurrence_type: schedule.recurrence_type,
    time_of_day: schedule.time_of_day,
    weekdays: schedule.weekdays ?? [0, 1, 2, 3, 4],
    day_of_month: schedule.day_of_month ?? 1,
    specific_date: schedule.specific_date ?? "",
    interval_seconds: schedule.interval_seconds ?? 300,
    misfire_policy: (schedule.misfire_policy as MisfirePolicy) ?? "run_once_now",
    misfire_grace_seconds: schedule.misfire_grace_seconds ?? 3600,
    max_catch_up_runs: schedule.max_catch_up_runs ?? 1,
    overlap_policy: (schedule.overlap_policy as OverlapPolicy) ?? "forbid",
  };
}

function buildPayload(form: FormState): ScheduleWritePayload {
  return {
    target_type: form.target_type,
    automation_id: form.target_type === "automation" && form.automation_id ? Number(form.automation_id) : null,
    flow_id: form.target_type === "flow" ? form.flow_id || null : null,
    flow_version_id: form.target_type === "flow" ? form.flow_version_id || null : null,
    name: form.name.trim() ? form.name.trim() : null,
    timezone: form.timezone,
    is_active: form.is_active,
    schedule_type: form.mode === "interval" ? "interval" : null,
    recurrence_type: form.recurrence_type,
    time_of_day: form.time_of_day,
    weekdays: form.mode === "recurrence" && form.recurrence_type === "weekly" ? form.weekdays : null,
    day_of_month: form.mode === "recurrence" && form.recurrence_type === "monthly" ? form.day_of_month : null,
    specific_date: form.mode === "recurrence" && form.recurrence_type === "once" ? form.specific_date || null : null,
    interval_seconds: form.mode === "interval" ? form.interval_seconds : null,
    misfire_policy: form.misfire_policy,
    max_catch_up_runs: form.max_catch_up_runs,
    misfire_grace_seconds: form.misfire_grace_seconds,
    overlap_policy: form.overlap_policy,
  };
}

/**
 * Espelha as regras de ScheduleCreateRequest._check_recurrence_fields (backend/.../api/schemas.py)
 * para dar erro amigável antes do submit. O 422 do backend continua sendo a fonte da verdade —
 * esta validação é só uma conveniência de UX, não substitui a checagem do servidor.
 */
function validate(form: FormState): string[] {
  const errors: string[] = [];
  if (form.target_type === "automation" && !form.automation_id) errors.push("Selecione uma automação.");
  if (form.target_type === "flow" && !form.flow_version_id) errors.push("Selecione uma versão do fluxo.");
  if (form.mode === "interval") {
    if (!form.interval_seconds || form.interval_seconds < 60) errors.push("O intervalo deve ser de pelo menos 1 minuto.");
  } else if (form.recurrence_type === "weekly" && form.weekdays.length === 0) {
    errors.push("Selecione ao menos um dia da semana.");
  } else if (form.recurrence_type === "monthly" && (form.day_of_month === null || Number.isNaN(form.day_of_month))) {
    errors.push("Informe o dia do mês.");
  } else if (form.recurrence_type === "once" && !form.specific_date) {
    errors.push("Escolha o dia.");
  }
  return errors;
}

export function ScheduleFormSheet({
  open,
  onClose,
  editingId,
  prefill,
  automations,
  flows,
  onSaved,
}: {
  open: boolean;
  onClose: () => void;
  editingId: number | null;
  prefill?: PrefillDoAgendamento;
  automations: Automation[];
  flows: Flow[];
  onSaved: (schedule: Schedule) => void | Promise<void>;
}) {
  const { token } = useAuth();
  const { toast } = useToast();

  const editingQuery = useApi<Schedule>(editingId ? `/schedules/${editingId}` : null, { enabled: open && !!editingId });
  const editing = editingId ? (editingQuery.data ?? null) : null;

  const [form, setForm] = useState<FormState>(() => emptyForm(prefill));
  const [submitting, setSubmitting] = useState(false);
  const [showErrors, setShowErrors] = useState(false);

  useEffect(() => {
    if (!open) return;
    if (editingId && !editing) return; // aguarda o fetch do Schedule sendo editado
    setForm(editing ? scheduleToForm(editing) : emptyForm(prefill));
    setShowErrors(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, editingId, editing?.id]);

  function toggleWeekday(day: number) {
    setForm((f) => ({ ...f, weekdays: f.weekdays.includes(day) ? f.weekdays.filter((d) => d !== day) : [...f.weekdays, day].sort() }));
  }

  const errors = useMemo(() => validate(form), [form]);
  const frequencia = frequenciaDe(form);
  const intervalo = form.interval_seconds % 3600 === 0 && form.interval_seconds >= 3600
    ? { valor: form.interval_seconds / 3600, unidade: 3600 } : { valor: Math.round(form.interval_seconds / 60), unidade: 60 };
  const estimativa = useApi<Estimativa>(open && form.automation_id ? `/automations/${form.automation_id}/tempos/geral` : null);
  const segundos = estimativa.data?.estimativa.segundos;
  const termina = segundos != null && frequencia !== "interval" && /^\d\d:\d\d$/.test(form.time_of_day) ? somarAoHorario(form.time_of_day, segundos) : null;

  function escolherFrequencia(nova: Frequencia) {
    setForm((f) => {
      if (nova === "interval") return { ...f, mode: "interval" };
      if (nova === "once") return { ...f, mode: "recurrence", recurrence_type: "once", specific_date: f.specific_date || hojeOuAmanha(f.time_of_day) };
      return { ...f, mode: "recurrence", recurrence_type: f.recurrence_type === "once" ? "daily" : f.recurrence_type };
    });
  }

  const previewPayload = useMemo<SchedulePreviewPayload | null>(() => {
    if (errors.length > 0) return null;
    return {
      timezone: form.timezone,
      schedule_type: form.mode === "interval" ? "interval" : form.recurrence_type === "once" ? "once" : "cron",
      recurrence_type: form.recurrence_type,
      time_of_day: form.time_of_day,
      weekdays: form.mode === "recurrence" && form.recurrence_type === "weekly" ? form.weekdays : null,
      day_of_month: form.mode === "recurrence" && form.recurrence_type === "monthly" ? form.day_of_month : null,
      specific_date: form.mode === "recurrence" && form.recurrence_type === "once" ? form.specific_date || null : null,
      interval_seconds: form.mode === "interval" ? form.interval_seconds : null,
      count: 5,
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [form.timezone, form.mode, form.recurrence_type, form.time_of_day, form.weekdays, form.day_of_month, form.specific_date, form.interval_seconds, errors.length]);

  async function save() {
    if (!token) return;
    if (errors.length > 0) {
      setShowErrors(true);
      return;
    }
    setSubmitting(true);
    try {
      const payload = buildPayload(form);
      const saved = editing ? await updateSchedule(token, editing.id, payload) : await createSchedule(token, payload);
      toast({ title: editing ? "Agendamento atualizado" : "Agendamento criado", kind: "success" });
      await onSaved(saved);
      onClose();
    } catch (err) {
      toast({ title: "Falha ao salvar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <Sheet
      open={open}
      onClose={onClose}
      title={editingId ? "Editar agendamento" : "Novo agendamento"}
      widthClassName="w-full sm:max-w-2xl"
      footer={
        <>
          <Button variant="ghost" onClick={onClose}>
            Cancelar
          </Button>
          <Button onClick={save} disabled={submitting || (!!editingId && !editing)}>
            {submitting && <Spinner />} {editingId ? "Salvar" : "Criar"}
          </Button>
        </>
      }
    >
      {editingId && !editing ? (
        <div className="space-y-4">
          <Skeleton className="h-10 rounded-md" />
          <Skeleton className="h-24 rounded-md" />
          <Skeleton className="h-24 rounded-md" />
        </div>
      ) : (
      <div className="space-y-6">
        {showErrors && errors.length > 0 && (
          <div className="rounded-md border border-destructive/30 bg-destructive/5 p-3 text-sm text-destructive">
            <ul className="list-disc space-y-0.5 pl-4">
              {errors.map((e) => (
                <li key={e}>{e}</li>
              ))}
            </ul>
          </div>
        )}

        <section className="space-y-2">
          <Label htmlFor="s-automation" className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">Automação</Label>
          <Select id="s-automation" value={form.automation_id} onChange={(e) => setForm({ ...form, target_type: "automation", automation_id: e.target.value })}
            className="h-11 text-base">
            <option value="">Escolha a automação…</option>
            {automations.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
          </Select>
          {form.automation_id && (
            <p className="flex items-center gap-2 text-sm text-muted-foreground" data-testid="duracao-prevista">
              <Clock3 className="h-4 w-4" aria-hidden />
              {!estimativa.data ? "Calculando quanto costuma levar…"
                : estimativa.data.estimativa.segundos == null ? "Ainda sem execução para medir quanto leva."
                  : <>Costuma levar <b className="text-foreground">{duracaoExata(estimativa.data.estimativa.segundos)}</b>
                    {estimativa.data.estimativa.itens ? ` (${estimativa.data.estimativa.itens} item(ns) em ${estimativa.data.estimativa.janelas} janela(s))` : ""}.
                    A agenda acompanha: a duração muda a cada execução que termina.</>}
            </p>
          )}
        </section>

        <section className="space-y-4">
          <h3 className="text-sm font-semibold uppercase tracking-wider text-muted-foreground">Quando</h3>
          <div className="grid gap-2 sm:grid-cols-3" role="radiogroup" aria-label="Frequência">
            {([
              ["once", "Uma vez", "num dia e hora", CalendarDays],
              ["repeat", "Repetir", "todo dia, semana ou mês", Repeat],
              ["interval", "A cada", "minutos ou horas", Timer],
            ] as const).map(([valor, titulo, ajuda, Icone]) => (
              <button key={valor} type="button" role="radio" aria-checked={frequencia === valor} onClick={() => escolherFrequencia(valor)}
                data-testid={`frequencia-${valor}`}
                className={cn("flex items-center gap-3 rounded-xl border p-3 text-left transition-colors", frequencia === valor ? ESCOLHIDA : LIVRE)}>
                <Icone className="h-5 w-5 shrink-0" aria-hidden />
                <span>
                  <span className="block text-base font-semibold">{titulo}</span>
                  <span className="block text-sm text-muted-foreground">{ajuda}</span>
                </span>
              </button>
            ))}
          </div>

          {frequencia === "interval" ? (
            <Field>
              <Label htmlFor="s-interval">Roda a cada</Label>
              <div className="flex gap-2">
                <Input id="s-interval" type="number" min={1} className="tabular h-11 w-28 text-base" value={intervalo.valor}
                  onChange={(e) => setForm({ ...form, interval_seconds: Math.max(0, Number(e.target.value)) * intervalo.unidade })} />
                <Select aria-label="Unidade do intervalo" className="h-11 w-36 text-base" value={String(intervalo.unidade)}
                  onChange={(e) => setForm({ ...form, interval_seconds: intervalo.valor * Number(e.target.value) })}>
                  <option value="60">minutos</option>
                  <option value="3600">horas</option>
                </Select>
              </div>
              <p className="text-sm text-muted-foreground">No mínimo 1 minuto. Se a anterior ainda estiver rodando, a próxima é pulada.</p>
            </Field>
          ) : (
            <>
              {frequencia === "repeat" && (
                <div className="grid gap-2 sm:grid-cols-3">
                  {REPETICOES.map((r) => (
                    <button type="button" key={r.value} onClick={() => setForm({ ...form, recurrence_type: r.value })}
                      className={cn(OPCAO, form.recurrence_type === r.value ? ESCOLHIDA : LIVRE)}>
                      {r.label}
                    </button>
                  ))}
                </div>
              )}
              {frequencia === "repeat" && form.recurrence_type === "weekly" && (
                <div className="flex flex-wrap gap-1.5" role="group" aria-label="Dias da semana">
                  {WEEKDAY_BUTTON_LABELS.map((label, idx) => (
                    <button type="button" key={label} onClick={() => toggleWeekday(idx)} aria-pressed={form.weekdays.includes(idx)}
                      className={cn("h-10 w-12 rounded-lg border text-sm font-medium transition-colors", form.weekdays.includes(idx) ? ESCOLHIDA : LIVRE)}>
                      {label}
                    </button>
                  ))}
                </div>
              )}
              <div className="flex flex-wrap items-end gap-4">
                {frequencia === "once" && (
                  <Field>
                    <Label htmlFor="s-date">Dia</Label>
                    <Input id="s-date" type="date" className="tabular h-11 text-base" value={form.specific_date}
                      onChange={(e) => setForm({ ...form, specific_date: e.target.value })} />
                  </Field>
                )}
                {frequencia === "repeat" && form.recurrence_type === "monthly" && (
                  <Field>
                    <Label htmlFor="s-day">Dia do mês</Label>
                    <Input id="s-day" type="number" min={0} max={31} className="tabular h-11 w-24 text-base" value={form.day_of_month}
                      onChange={(e) => setForm({ ...form, day_of_month: Number(e.target.value) })} />
                  </Field>
                )}
                <Field>
                  <Label htmlFor="s-time">Horário</Label>
                  <Input id="s-time" type="time" className="tabular h-11 w-36 text-base" value={form.time_of_day}
                    onChange={(e) => setForm({ ...form, time_of_day: e.target.value })} />
                </Field>
              </div>
              {frequencia === "repeat" && form.recurrence_type === "monthly" && (
                <p className="text-sm text-muted-foreground">Use 0 para o último dia do mês (vale como dia 28).</p>
              )}
              {termina && (
                <p className="rounded-lg bg-muted/60 px-3 py-2 text-sm" data-testid="termina-por-volta">
                  Começa às <b>{form.time_of_day}</b> e deve terminar por volta das <b>{termina}</b>.
                </p>
              )}
            </>
          )}
        </section>

        <ScheduleOccurrencesPreview payload={previewPayload} />

        <section className="space-y-3">
          <Field>
            <Label htmlFor="s-name">Nome (opcional)</Label>
            <Input id="s-name" value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} placeholder="Ex.: DET de toda segunda" />
          </Field>
          <label className="flex items-center gap-2 text-sm">
            <input type="checkbox" checked={form.is_active} onChange={(e) => setForm({ ...form, is_active: e.target.checked })} className="h-4 w-4 accent-primary" />
            Ativo (desmarcado, fica na agenda sem disparar)
          </label>
        </section>

        <details className="group rounded-xl border border-border" data-testid="mais-opcoes-do-agendamento">
          <summary className="cursor-pointer list-none px-4 py-3 text-sm font-semibold text-muted-foreground hover:text-foreground">
            Mais opções <span className="font-normal">— fuso, atraso e sobreposição</span>
          </summary>
          <div className="space-y-5 border-t border-border p-4">
            <Field>
              <Label htmlFor="s-timezone">Fuso horário</Label>
              <Input id="s-timezone" className="tabular" value={form.timezone} onChange={(e) => setForm({ ...form, timezone: e.target.value })} />
            </Field>
            <div className="space-y-2">
              <p className="text-sm font-medium">Se o Portal estiver fora do ar no horário</p>
              <div className="grid gap-2 sm:grid-cols-2">
                {MISFIRE_POLICY_OPTIONS.map((opt) => (
                  <button type="button" key={opt.value} onClick={() => setForm({ ...form, misfire_policy: opt.value as MisfirePolicy })}
                    className={cn("rounded-lg border p-3 text-left text-sm transition-colors", form.misfire_policy === opt.value ? "border-primary bg-primary/5" : "border-input hover:border-primary/50")}>
                    <span className="block font-medium text-foreground">{opt.label}</span>
                    <span className="mt-0.5 block text-muted-foreground">{opt.description}</span>
                  </button>
                ))}
              </div>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field>
                  <Label htmlFor="s-grace">Tolerância de atraso (minutos)</Label>
                  <Input id="s-grace" type="number" min={0} className="tabular" value={Math.round(form.misfire_grace_seconds / 60)}
                    onChange={(e) => setForm({ ...form, misfire_grace_seconds: Math.max(0, Number(e.target.value)) * 60 })} />
                </Field>
                <Field>
                  <Label htmlFor="s-catchup">Máx. execuções de recuperação</Label>
                  <Input id="s-catchup" type="number" min={1} className="tabular" value={form.max_catch_up_runs}
                    onChange={(e) => setForm({ ...form, max_catch_up_runs: Number(e.target.value) })} />
                </Field>
              </div>
            </div>
            <div className="space-y-2">
              <p className="text-sm font-medium">Se a anterior ainda estiver rodando</p>
              <div className="grid gap-2 sm:grid-cols-2">
                {OVERLAP_POLICY_OPTIONS.map((opt) => (
                  <button type="button" key={opt.value} onClick={() => setForm({ ...form, overlap_policy: opt.value as OverlapPolicy })}
                    className={cn("rounded-lg border p-3 text-left text-sm transition-colors", form.overlap_policy === opt.value ? "border-primary bg-primary/5" : "border-input hover:border-primary/50")}>
                    <span className="block font-medium text-foreground">{opt.label}</span>
                    <span className="mt-0.5 block text-muted-foreground">{opt.description}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </details>
      </div>
      )}
    </Sheet>
  );
}
