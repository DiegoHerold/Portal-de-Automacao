"use client";

import { useId } from "react";

import { Input, Label } from "@/components/ui/input";
import {
  DIAS_DA_SEMANA,
  HORARIO_SUGERIDO,
  SIMULTANEAS_MAXIMO,
  type CamposDaMaquina,
  type TipoDeMaquina,
} from "@/lib/maquinas-api";
import { cn } from "@/lib/utils";
import { ANEIS, type Anel } from "@/lib/versoes-do-agent";

const TIPOS: Array<{ tipo: TipoDeMaquina; nome: string; explica: string }> = [
  { tipo: "dedicada", nome: "Dedicada", explica: "Só do robô: ele entra sozinho e usa a tela a qualquer hora." },
  { tipo: "pc_funcionario", nome: "PC de funcionário", explica: "Uma pessoa trabalha nele: a tela fica livre no horário dela." },
];

/**
 * Tipo, horário da pessoa e limite em segundo plano. O mesmo bloco serve para cadastrar, editar
 * e aprovar o Agent de uma máquina. O horário só existe no PC de funcionário. O anel de atualização
 * só aparece quando vem ``anel`` (ao editar): ele é salvo à parte, em PUT /maquinas/{id}/anel.
 */
export function CamposDaMaquinaForm({ valor, onChange, anel, onAnel }: {
  valor: CamposDaMaquina;
  onChange: (campos: CamposDaMaquina) => void;
  anel?: Anel;
  onAnel?: (anel: Anel) => void;
}) {
  const id = useId();
  const horario = valor.horario_da_pessoa;

  function escolherTipo(tipo: TipoDeMaquina) {
    if (tipo === valor.tipo) return;
    onChange({ ...valor, tipo, horario_da_pessoa: tipo === "pc_funcionario" ? horario ?? HORARIO_SUGERIDO : null });
  }

  function mudarDia(dia: number, marcado: boolean) {
    const atual = horario ?? HORARIO_SUGERIDO;
    const dias = marcado ? [...atual.dias, dia] : atual.dias.filter((d) => d !== dia);
    onChange({ ...valor, horario_da_pessoa: { ...atual, dias: [...new Set(dias)].sort((a, b) => a - b) } });
  }

  return (
    <div className="space-y-5" data-testid="campos-da-maquina">
      <fieldset className="space-y-2">
        <legend className="text-sm font-semibold text-titulo">Tipo da máquina</legend>
        <div className="grid gap-2 sm:grid-cols-2">
          {TIPOS.map((t) => (
            <label key={t.tipo}
              className={cn("flex cursor-pointer gap-3 rounded-lg border p-3 transition-colors",
                valor.tipo === t.tipo ? "border-primary bg-primary/5 ring-1 ring-primary/30" : "border-border hover:bg-muted/40")}>
              <input type="radio" name={`${id}-tipo`} className="mt-1 h-4 w-4" checked={valor.tipo === t.tipo}
                onChange={() => escolherTipo(t.tipo)} aria-label={t.nome} />
              <span>
                <span className="block font-semibold text-titulo">{t.nome}</span>
                <span className="block text-sm text-muted-foreground">{t.explica}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      {valor.tipo === "pc_funcionario" && horario && (
        <fieldset className="space-y-3 rounded-lg border border-border p-4" data-testid="horario-da-pessoa">
          <legend className="px-1 text-sm font-semibold text-titulo">Horário da pessoa</legend>
          <p className="text-sm text-muted-foreground">Nesse horário o robô não usa a tela do PC. Em segundo plano ele roda a qualquer hora.</p>
          <div className="flex flex-wrap gap-2">
            {DIAS_DA_SEMANA.map((d) => {
              const marcado = horario.dias.includes(d.dia);
              return (
                <button key={d.dia} type="button" role="checkbox" aria-checked={marcado} aria-label={d.nome}
                  onClick={() => mudarDia(d.dia, !marcado)}
                  className={cn("select-none rounded-md border px-3 py-1.5 text-sm font-medium transition-colors",
                    marcado ? "border-primary bg-primary text-primary-foreground" : "border-border text-muted-foreground hover:bg-muted/40")}>
                  {d.curto}
                </button>
              );
            })}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-sm">
            <span>Das</span>
            <div className="w-36">
              <Input type="time" className="tabular" value={horario.inicio} aria-label="Início do horário da pessoa"
                onChange={(e) => onChange({ ...valor, horario_da_pessoa: { ...horario, inicio: e.target.value } })} />
            </div>
            <span>às</span>
            <div className="w-36">
              <Input type="time" className="tabular" value={horario.fim} aria-label="Fim do horário da pessoa"
                onChange={(e) => onChange({ ...valor, horario_da_pessoa: { ...horario, fim: e.target.value } })} />
            </div>
          </div>
        </fieldset>
      )}

      <div className="space-y-1.5">
        <Label htmlFor={`${id}-simultaneas`}>Em segundo plano ao mesmo tempo</Label>
        <div className="w-28">
          <Input id={`${id}-simultaneas`} type="number" min={1} max={SIMULTANEAS_MAXIMO} className="tabular"
            value={Number.isFinite(valor.simultaneas_segundo_plano) ? valor.simultaneas_segundo_plano : ""}
            onChange={(e) => onChange({ ...valor, simultaneas_segundo_plano: e.target.value === "" ? Number.NaN : Number(e.target.value) })} />
        </div>
        <p className="text-sm text-muted-foreground">Padrão 2. Automação de tela é sempre uma por vez.</p>
      </div>

      {anel && onAnel && (
        <fieldset className="space-y-2" data-testid="anel-da-maquina">
          <legend className="text-sm font-semibold text-titulo">Anel de atualização</legend>
          <p className="text-sm text-muted-foreground">Quando o Portal Biason desta máquina recebe uma versão nova.</p>
          <div className="grid gap-2 sm:grid-cols-2">
            {ANEIS.map((a) => (
              <label key={a.anel}
                className={cn("flex cursor-pointer gap-3 rounded-lg border p-3 transition-colors",
                  anel === a.anel ? "border-primary bg-primary/5 ring-1 ring-primary/30" : "border-border hover:bg-muted/40")}>
                <input type="radio" name={`${id}-anel`} className="mt-1 h-4 w-4" checked={anel === a.anel}
                  onChange={() => onAnel(a.anel)} aria-label={a.nome} />
                <span>
                  <span className="block font-semibold text-titulo">{a.nome}</span>
                  <span className="block text-sm text-muted-foreground">{a.explica}</span>
                </span>
              </label>
            ))}
          </div>
        </fieldset>
      )}
    </div>
  );
}
