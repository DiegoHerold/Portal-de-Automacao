"use client";

import Link from "next/link";
import { CalendarClock } from "lucide-react";

import { useApi } from "@/hooks/use-api";
import { FUSO_PADRAO } from "@/lib/agenda";
import { horario, relativo } from "@/lib/fila";
import type { ScheduleCalendarItem } from "@/types/schedule";

type Calendario = { items: ScheduleCalendarItem[] };

function dia(d: Date): string {
  return new Intl.DateTimeFormat("en-CA", { timeZone: FUSO_PADRAO }).format(d);
}

/** As próximas execuções agendadas (7 dias) das automações que a pessoa vê, para o Painel geral. */
export function ProximosAgendamentos() {
  const hoje = new Date();
  const ate = new Date(hoje.getTime() + 7 * 24 * 3600 * 1000);
  const { data } = useApi<Calendario>(
    `/schedules/calendar?from=${dia(hoje)}&to=${dia(ate)}&timezone=${encodeURIComponent(FUSO_PADRAO)}&view=week&target_type=automation`,
    { pollMs: 120_000 });
  const proximos = (data?.items ?? [])
    .filter((i) => i.temporal_status.startsWith("future") || i.temporal_status === "awaiting_trigger")
    .sort((a, b) => a.planned_start.localeCompare(b.planned_start))
    .slice(0, 4);
  if (proximos.length === 0) return null;
  return (
    <section className="space-y-3" data-testid="secao-proximos-agendamentos">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 className="titulo-condensado text-2xl">Próximos agendamentos</h2>
        <Link href="/schedules" className="text-sm font-medium text-primary hover:underline">Abrir os Agendamentos</Link>
      </div>
      <ul className="divide-y divide-border overflow-hidden rounded-xl border border-border bg-card shadow-sm">
        {proximos.map((i) => (
          <li key={i.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 px-5 py-3.5">
            <CalendarClock className="h-5 w-5 shrink-0 text-muted-foreground" />
            <div className="min-w-0 flex-1">
              <p className="truncate font-semibold text-titulo">{i.target_name}</p>
              {i.schedule_name && i.schedule_name !== i.target_name && (
                <p className="truncate text-sm text-muted-foreground">{i.schedule_name}</p>
              )}
            </div>
            <span className="text-sm text-muted-foreground">{horario(i.planned_start)} · {relativo(i.planned_start)}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
