/*
 * Notificações (ADR-095): os avisos de cada pessoa (o sininho) e o que ela escolhe receber, evento por evento.
 * O e-mail sai pelo Microsoft Graph só para quem escolheu o canal e só com o envio ligado no Portal.
 */

export type EventoDeAviso =
  | "intervencao" | "concluida" | "falha" | "distribuicao" | "maquina_indisponivel" | "fila_sem_processamento" | "fluxo";

export type Aviso = {
  id: string;
  evento: EventoDeAviso | null;
  titulo: string;
  texto: string;
  link: string | null;
  quando: string;
  lida: boolean;
  automation_id?: number | null;
  execution_id?: string | null;
  /** Pendência que já não espera ninguém: "encerrada" (a execução terminou) ou "resolvida" (a espera acabou). */
  situacao_atual?: "encerrada" | "resolvida" | null;
};

export type Avisos = { avisos: Aviso[]; nao_lidas: number; cursor?: string | null };

export type EnvioPorEmail = "desligado" | "incompleto" | "ligado";

export type Abrangencia = "nenhuma" | "minhas" | "selecionadas" | "todas" | "receber";

export type Escolha = { abrangencia: Abrangencia; portal: boolean; email: boolean; automacoes: number[] };

export type EventoNaTela = {
  evento: EventoDeAviso;
  nome: string;
  descricao: string;
  abrangencias: Array<{ valor: Abrangencia; rotulo: string }>;
  escolha: Escolha;
  configurada: boolean;
};

export type PreferenciaDeAvisos = {
  grupos: Array<{ id: string; titulo: string; eventos: EventoNaTela[] }>;
  automacoes: Array<{ id: number; nome: string }>;
  email_da_conta: string | null;
  email_destino: string | null;
  envio_por_email: EnvioPorEmail;
};

export const ENVIO: Record<EnvioPorEmail, string> = {
  desligado: "O envio por e-mail ainda não está ligado no Portal: por enquanto os avisos chegam só pelo sininho.",
  incompleto: "O envio por e-mail foi ligado, mas falta configurar o Microsoft Graph: por enquanto, só o sininho.",
  ligado: "Os avisos por e-mail saem para o endereço abaixo, um por acontecimento.",
};

/** O que o botão da notificação diz, pelo evento. */
export const ACAO_DO_AVISO: Partial<Record<EventoDeAviso, string>> = {
  intervencao: "Ver pendência",
  concluida: "Ver resultado",
  falha: "Ver execução",
  distribuicao: "Ver distribuição",
  maquina_indisponivel: "Ver máquina",
  fila_sem_processamento: "Ver fila",
};

/** Tempo decorrido curto: "agora", "há 5 min", "há 3 h", "ontem", "12/12". */
export function decorrido(quando: string, agora = Date.now()): string {
  const s = Math.max(0, Math.floor((agora - new Date(quando).getTime()) / 1000));
  if (s < 60) return "agora";
  if (s < 3600) return `há ${Math.floor(s / 60)} min`;
  if (s < 86400) return `há ${Math.floor(s / 3600)} h`;
  if (s < 172800) return "ontem";
  return new Date(quando).toLocaleDateString("pt-BR", { day: "2-digit", month: "2-digit" });
}
