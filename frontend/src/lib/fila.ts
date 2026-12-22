/** Formato de `GET /fila` (backend/modules/dispatch/application/use_cases/queue.py::VerFila). */

export type Motivo = { codigo: string; texto: string };

export type JobNaFila = {
  posicao: number;
  job_id: string;
  execution_id: string;
  automation_id: number | null;
  automacao: string | null;
  pool: string;
  itens: string[];
  prioridade: number;
  /** A que a fila usa: sobe um nível a cada 30 minutos de espera, até Alta (17/12/2026). */
  prioridade_efetiva?: number;
  posicao_manual: number | null;
  maquina_prevista: string | null;
  maquina_prevista_nome: string | null;
  maquina_obrigatoria: string | null;
  /** A ordem que vale para o job: a do pedido (``ordem_do_pedido``) ou a da automação (Técnico › Como roda). */
  maquinas_em_ordem?: Array<{ id: string; nome: string | null }>;
  ordem_do_pedido?: boolean;
  aguardar_preferida?: boolean;
  inicio_previsto: string | null;
  termino_previsto: string | null;
  /** Soma das etapas quando todas têm base; senão null. */
  estimativa_s: number | null;
  /** Soma só das etapas com base, quando alguma não tem: "pelo menos". */
  estimativa_minima_s: number | null;
  etapas_sem_base: string[];
  motivos: Motivo[];
  enfileirado_em: string;
};

export type JobPerdido = {
  job_id: string;
  execution_id: string;
  automation_id: number | null;
  automacao: string | null;
  itens: Array<string | Record<string, unknown>>;
  maquina_id: string | null;
  maquina_nome: string | null;
  perdido_em: string | null;
  motivo: string | null;
  /** A automação guarda o progresso fora da máquina: "continuar" pode ir para qualquer máquina. */
  estado_central: boolean;
};

export type Rodando = {
  /** null para quem não é admin: vê que a máquina está ocupada, não por qual job. */
  job_id: string | null;
  pool: string;
  restante_s: number | null;
  motivo: string | null;
};

export type MaquinaNaFila = {
  id: string;
  nome: string | null;
  online: boolean;
  sessao_bloqueada: boolean;
  job_perdido: boolean;
  capacidade: Record<string, number>;
  rodando: Rodando[];
  vagas_tela: number;
};

/** ADR-082: execução de automação que a pessoa não vê. Só o lugar na fila e as previsões; nada de nome, item,
 * pessoa, id ou link. */
export type JobAnonimo = {
  posicao: number;
  anonima: true;
  situacao: "aguardando";
  inicio_previsto: string | null;
  termino_previsto: string | null;
};

/** O que roda agora (`em_execucao`). A de automação que a pessoa não vê vem com `anonima: true`. */
export type EmExecucao = {
  anonima?: boolean;
  execucao_id?: string;
  job_id?: string;
  automation_id?: number | null;
  automacao?: string | null;
  itens?: string[];
  situacao: "rodando";
  desde?: string | null;
  termino_previsto: string | null;
  maquina?: string | null;
};

export type VisaoFila = {
  gerado_em: string;
  /** Na visão simples (`simples: true`), os jobs vêm sem máquina, pool e ordem de máquinas, e o motivo só com o texto. */
  jobs: Array<JobNaFila | JobAnonimo>;
  perdidos: JobPerdido[];
  maquinas: MaquinaNaFila[];
  em_execucao?: EmExecucao[];
  /** ADR-082: a resposta para quem não tem "Detalhes técnicos". */
  simples?: boolean;
};

export function ehAnonimo(job: JobNaFila | JobAnonimo): job is JobAnonimo {
  return "anonima" in job && job.anonima === true;
}

/** Só os jobs que a pessoa vê (os anonimizados ficam de fora). */
export function jobsVisiveis(visao: VisaoFila | null | undefined): JobNaFila[] {
  return (Array.isArray(visao?.jobs) ? visao.jobs : []).filter((j): j is JobNaFila => !ehAnonimo(j));
}

export const POOLS: Record<string, string> = {
  interactive: "Tela",
  browser: "Navegador",
  background: "Segundo plano",
};

/** "~ 1 h 05 min", "~ 4 min", "< 1 min". Estimativa é sempre aproximada. */
export function duracao(segundos: number | null | undefined): string {
  if (segundos == null || Number.isNaN(segundos)) return "—";
  const s = Math.max(0, Math.round(segundos));
  if (s < 60) return "< 1 min";
  const min = Math.round(s / 60);
  if (min < 60) return `~ ${min} min`;
  const h = Math.floor(min / 60);
  const resto = min % 60;
  return `~ ${h} h ${String(resto).padStart(2, "0")} min`;
}

/** O tempo exato, para o que já aconteceu ou foi medido: "48 s", "4 min 12 s", "1 h 03 min". */
export function duracaoExata(segundos: number | null | undefined): string {
  if (segundos == null || Number.isNaN(segundos)) return "—";
  const s = Math.max(0, Math.round(segundos));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min${s % 60 ? ` ${String(s % 60).padStart(2, "0")} s` : ""}`;
  const min = Math.floor((s % 3600) / 60);
  return `${Math.floor(s / 3600)} h ${String(min).padStart(2, "0")} min`;
}

/** "14:32" hoje, "amanhã 08:10", "12/11 08:10" depois. */
export function horario(iso: string | null | undefined, agora: Date = new Date()): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "—";
  const hora = d.toLocaleTimeString("pt-BR", { hour: "2-digit", minute: "2-digit" });
  const dia = (x: Date) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const dias = Math.round((dia(d) - dia(agora)) / 86_400_000);
  if (dias === 0) return hora;
  if (dias === 1) return `amanhã ${hora}`;
  return `${d.toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" })} ${hora}`;
}

/** "em 12 min", "agora", "há 3 min". */
export function relativo(iso: string | null | undefined, agora: Date = new Date()): string {
  if (!iso) return "";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return "";
  const diff = Math.round((d.getTime() - agora.getTime()) / 60_000);
  if (diff === 0) return "agora";
  if (diff > 0) return diff < 60 ? `em ${diff} min` : `em ${duracao(diff * 60).replace("~ ", "")}`;
  const passado = -diff;
  return passado < 60 ? `há ${passado} min` : `há ${duracao(passado * 60).replace("~ ", "")}`;
}

export function rotuloItem(item: string | Record<string, unknown>): string {
  if (typeof item === "string") return item;
  const chave = item.chave ?? item.rotulo;
  return typeof chave === "string" ? chave : JSON.stringify(item);
}
