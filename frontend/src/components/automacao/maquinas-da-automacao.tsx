"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, GripVertical, Plus, Star } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/input";
import { useToast } from "@/components/ui/toast";
import { useApi } from "@/hooks/use-api";
import { useAuth } from "@/hooks/use-auth";
import { telaDeDistribuir } from "@/lib/distribuicao";
import {
  MODOS,
  PRIORIDADES,
  SITUACAO,
  caminhoDasMaquinasDaAutomacao,
  gravarMaquinasDaAutomacao,
  mover,
  mudarPrioridadePadrao,
  removerMaquinaDaAutomacao,
  type MaquinasDaAutomacao,
  type ModoDoDespacho,
} from "@/lib/maquinas-da-automacao";
import { podeGerenciar } from "@/lib/permissions";
import { cn } from "@/lib/utils";
import type { AutomationVersionResponse } from "@/types/catalog";

/*
 * Técnico › Como roda (17/12/2026; ADR-079): as máquinas que executam a automação, em ordem de preferência.
 * A primeira habilitada é a preferencial; as outras, alternativas. Mudar a ordem (arrastar ou as setas), habilitar,
 * desabilitar, acrescentar e o modo ficam num rascunho até Salvar. Remover vale na hora e tira a automação da
 * máquina. A prioridade padrão grava ao escolher. A situação de cada máquina atualiza sozinha.
 */

type Linha = { id: string; nome: string; habilitada: boolean; tem_a_automacao: boolean };

export function MaquinasDaAutomacao({ automationId, aoMudarPrioridade }: {
  automationId: number; aoMudarPrioridade?: () => void;
}) {
  const { token, user } = useAuth();
  const { toast } = useToast();
  const dados = useApi<MaquinasDaAutomacao>(caminhoDasMaquinasDaAutomacao(automationId), { pollMs: 15000 });
  const versoes = useApi<AutomationVersionResponse[]>(`/automations/${automationId}/versions`);
  const [rascunho, setRascunho] = useState<Linha[] | null>(null);
  const [modo, setModo] = useState<ModoDoDespacho | null>(null);
  const [arrastando, setArrastando] = useState<number | null>(null);
  const [nova, setNova] = useState("");
  const [enviando, setEnviando] = useState(false);
  const [removendo, setRemovendo] = useState<string | null>(null);
  const v = dados.data && Array.isArray(dados.data.maquinas) ? dados.data : null;

  // Sem mudanças pendentes, o rascunho acompanha o servidor (a situação das máquinas muda sozinha).
  const sujo = rascunho !== null || modo !== null;
  const linhas: Linha[] = useMemo(() => rascunho ?? (v?.maquinas ?? []).map((m) => (
    { id: m.id, nome: m.nome, habilitada: m.habilitada, tem_a_automacao: m.tem_a_automacao })), [rascunho, v]);
  const modoAtual = modo ?? v?.modo ?? "proxima";
  const porId = useMemo(() => new Map((v?.maquinas ?? []).map((m) => [m.id, m])), [v]);
  const preferencial = linhas.find((l) => l.habilitada)?.id ?? null;
  const publicada = useMemo(() => (Array.isArray(versoes.data) ? versoes.data : [])
    .filter((x) => x.status === "published").sort((a, b) => b.id - a.id)[0] ?? null, [versoes.data]);
  const gestorDeMaquinas = podeGerenciar(user, "maquinas");
  const candidatas = (v?.candidatas ?? []).filter((c) => !linhas.some((l) => l.id === c.id));

  if (dados.error && !v) return <p className="text-sm text-muted-foreground">Não foi possível ler as máquinas: {dados.error}</p>;
  if (!v) return <div className="skeleton h-40 rounded-lg" />;
  const editar = v.pode_editar;

  function mudar(lista: Linha[]) { setRascunho(lista); }

  async function salvar() {
    setEnviando(true);
    try {
      await gravarMaquinasDaAutomacao(token, automationId, modoAtual, linhas.map((l) => ({ id: l.id, habilitada: l.habilitada })));
      setRascunho(null);
      setModo(null);
      await dados.refetch();
      toast({ title: "Ordem das máquinas salva", kind: "success" });
    } catch (err) {
      toast({ title: "Não foi possível salvar", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setEnviando(false);
    }
  }

  async function remover(machineId: string) {
    setEnviando(true);
    try {
      await removerMaquinaDaAutomacao(token, automationId, machineId);
      setRascunho((r) => r?.filter((l) => l.id !== machineId) ?? null);
      setRemovendo(null);
      await dados.refetch();
      toast({ title: "Máquina removida", description: "A automação sai da máquina na próxima conferência do Agent.", kind: "success" });
    } catch (err) {
      toast({ title: "Não foi possível remover", description: err instanceof Error ? err.message : undefined, kind: "error" });
    } finally {
      setEnviando(false);
    }
  }

  async function prioridade(valor: string) {
    try {
      await mudarPrioridadePadrao(token, automationId, valor);
      await dados.refetch();
      aoMudarPrioridade?.();
      toast({ title: "Prioridade padrão alterada", description: "Vale para os próximos pedidos.", kind: "success" });
    } catch (err) {
      toast({ title: "Não foi possível mudar a prioridade", description: err instanceof Error ? err.message : undefined, kind: "error" });
    }
  }

  function acrescentar() {
    const c = v?.candidatas.find((x) => x.id === nova);
    if (!c) return;
    mudar([...linhas, { id: c.id, nome: c.nome, habilitada: true, tem_a_automacao: c.tem_a_automacao }]);
    setNova("");
  }

  return (
    <div className="space-y-4" data-testid="maquinas-da-automacao">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <label className="space-y-1 text-sm">
          <span className="block text-xs font-semibold uppercase tracking-wider text-muted-foreground">Prioridade padrão</span>
          <Select value={v.automacao.prioridade_padrao} disabled={!editar} onChange={(e) => void prioridade(e.target.value)}
            className="h-9 w-auto min-w-[9rem]" aria-label="Prioridade padrão" data-testid="prioridade-padrao">
            {PRIORIDADES.map((p) => <option key={p.valor} value={p.valor}>{p.texto}</option>)}
          </Select>
        </label>
        <p className="max-w-md text-xs text-muted-foreground">
          Na fila, sobe um nível a cada 30 minutos de espera, até Alta. Quem já está rodando não é interrompido.
        </p>
      </div>

      <div className="space-y-2">
        <p className="text-sm font-medium">Máquinas, em ordem de preferência</p>
        {linhas.length === 0 ? (
          <p className="text-sm text-muted-foreground" data-testid="sem-maquinas">
            Nenhuma máquina tem esta automação ainda. {editar ? "Acrescente uma abaixo." : ""}
          </p>
        ) : (
          <ol className="divide-y divide-border rounded-lg border border-border" data-testid="lista-de-maquinas">
            {linhas.map((l, i) => {
              const info = porId.get(l.id);
              const s = info ? SITUACAO[info.situacao] : null;
              const papel = !l.habilitada ? "Desabilitada" : l.id === preferencial ? "Preferencial" : "Alternativa";
              return (
                <li key={l.id} data-maquina={l.nome} data-papel={papel.toLowerCase()}
                  draggable={editar} onDragStart={() => setArrastando(i)} onDragEnd={() => setArrastando(null)}
                  onDragOver={(e) => { if (editar && arrastando !== null) e.preventDefault(); }}
                  onDrop={(e) => { e.preventDefault(); if (arrastando !== null) mudar(mover(linhas, arrastando, i)); setArrastando(null); }}
                  className={cn("flex flex-wrap items-center gap-3 px-3 py-2.5 text-sm", arrastando === i && "opacity-50",
                    !l.habilitada && "bg-muted/40 text-muted-foreground")}>
                  {editar && <GripVertical className="h-4 w-4 shrink-0 cursor-grab text-muted-foreground" aria-hidden />}
                  <span className="w-5 text-right tabular-nums text-muted-foreground">{i + 1}</span>
                  <span className="min-w-0 flex-1">
                    <span className="flex items-center gap-1.5 font-medium">
                      {l.id === preferencial && <Star className="h-4 w-4 fill-primary text-primary" aria-hidden />}
                      {l.nome}
                    </span>
                    <span className="block text-xs text-muted-foreground">
                      {papel}{info ? ` · ${info.detalhe}` : ""}
                      {!l.tem_a_automacao && " · ainda sem a automação"}
                      {info && !info.salva && !rascunho && " · recebeu a automação depois: entra no fim"}
                    </span>
                  </span>
                  {s && <Badge tone={s.tom}>{s.texto}</Badge>}
                  {!l.tem_a_automacao && gestorDeMaquinas && publicada && (
                    <Link href={`${telaDeDistribuir(automationId, publicada.id)}?maquina=${encodeURIComponent(l.id)}`}
                      className="text-xs font-medium text-primary hover:underline">Distribuir</Link>
                  )}
                  {editar && (
                    <span className="flex items-center gap-1">
                      <Button size="icon" variant="ghost" disabled={i === 0} onClick={() => mudar(mover(linhas, i, i - 1))}
                        aria-label={`Subir ${l.nome}`}><ArrowUp className="h-4 w-4" /></Button>
                      <Button size="icon" variant="ghost" disabled={i === linhas.length - 1} onClick={() => mudar(mover(linhas, i, i + 1))}
                        aria-label={`Descer ${l.nome}`}><ArrowDown className="h-4 w-4" /></Button>
                      <Button size="sm" variant="outline" onClick={() => mudar(linhas.map((x) => x.id === l.id ? { ...x, habilitada: !x.habilitada } : x))}>
                        {l.habilitada ? "Desabilitar" : "Habilitar"}
                      </Button>
                      {v.pode_remover && (removendo === l.id ? (
                        <>
                          <Button size="sm" variant="destructive" disabled={enviando} onClick={() => void remover(l.id)}>Confirmar</Button>
                          <Button size="sm" variant="ghost" onClick={() => setRemovendo(null)}>Voltar</Button>
                        </>
                      ) : (
                        <Button size="sm" variant="ghost" className="text-destructive" onClick={() => setRemovendo(l.id)}
                          title="Tira da lista e da máquina: a automação sai do estado desejado dela">Remover</Button>
                      ))}
                    </span>
                  )}
                </li>
              );
            })}
          </ol>
        )}
        {removendo && (
          <p className="text-xs text-muted-foreground" data-testid="aviso-remover">
            Remover tira a máquina da lista e a automação da máquina. Para só pular a máquina, use Desabilitar.
          </p>
        )}
        {editar && candidatas.length > 0 && (
          <div className="flex flex-wrap items-center gap-2">
            <Select value={nova} onChange={(e) => setNova(e.target.value)} className="h-9 w-auto min-w-[14rem]"
              aria-label="Acrescentar máquina" data-testid="acrescentar-maquina">
              <option value="">Acrescentar máquina…</option>
              {candidatas.map((c) => (
                <option key={c.id} value={c.id}>{c.nome}{c.tem_a_automacao ? "" : " (sem a automação)"}</option>
              ))}
            </Select>
            <Button size="sm" variant="outline" disabled={!nova} onClick={acrescentar}><Plus className="h-4 w-4" /> Acrescentar</Button>
          </div>
        )}
      </div>

      <fieldset className="space-y-2" disabled={!editar}>
        <legend className="text-sm font-medium">Se a preferencial estiver indisponível</legend>
        {MODOS.map((m) => (
          <label key={m.valor} className={cn("flex cursor-pointer gap-3 rounded-lg border border-border p-3 text-sm",
            modoAtual === m.valor && "border-primary bg-primary/5")}>
            <input type="radio" name={`modo-${automationId}`} value={m.valor} checked={modoAtual === m.valor}
              onChange={() => setModo(m.valor)} className="mt-0.5 accent-primary" />
            <span>
              <span className="block font-medium">{m.titulo}</span>
              <span className="block text-muted-foreground">{m.texto}</span>
            </span>
          </label>
        ))}
        <p className="text-xs text-muted-foreground">Sem nenhuma máquina habilitada e livre, o pedido espera na fila.</p>
      </fieldset>

      {editar && sujo && (
        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-border pt-3" data-testid="salvar-maquinas">
          <span className="mr-auto text-sm text-muted-foreground">Há mudanças não salvas.</span>
          <Button size="sm" variant="ghost" disabled={enviando} onClick={() => { setRascunho(null); setModo(null); }}>Descartar</Button>
          <Button size="sm" disabled={enviando} onClick={() => void salvar()}>Salvar</Button>
        </div>
      )}
    </div>
  );
}
