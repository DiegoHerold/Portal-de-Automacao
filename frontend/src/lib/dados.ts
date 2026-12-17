import { apiRequest } from "@/lib/api";
import { API_BASE_URL } from "@/lib/constants";
import { enviarArquivoEmPartes } from "@/lib/publicar";

/*
 * Dados da automação (ADR-071): onde ficam os dados que a automação guarda entre execuções (banco, arquivos). O Portal
 * só registra: qual máquina tem os dados oficiais (a principal), as cópias, as operações e os backups. Os dados, dumps e
 * backups ficam nas máquinas, nunca no Portal; a transferência entre máquinas vai direto de um Agent ao outro.
 * Rotas: GET /automations/{id}/dados; PUT …/dados/maquinas/{machine_id}; POST …/dados/operacoes;
 * POST …/dados/operacoes/{op}/cancelar; PUT …/dados/backup-automatico.
 */

export type Papel = "principal" | "usa_principal" | "copia" | "antiga_principal";

export type MaquinaDosDados = {
  id: string;
  nome: string;
  papel: Papel;
  conectada: boolean;
  bloqueio: string | null;
  identidade: string | null;
  identidade_lida: string | null;
  estrutura: number | null;
  dados_presentes: boolean | null;
  validacao: string | null;
  validacao_codigo: string | null;
  validacao_detalhe: string | null;
  validado_em: string | null;
  versao_instalada: string | null;
  opcoes: Papel[];
};

export type PassoDaOperacao = {
  chave: string; acao: string; titulo: string; onde: "origem" | "destino" | "portal"; recuperacao: boolean;
  estado: string; detalhe: string | null; codigo: string | null;
};

export type CadastroDoBanco = { criados: number; alterados: number; iguais: number } | { erro: string };

export type OperacaoDeDados = {
  id: string; tipo: string; estado: string; automatica: boolean; origem: string | null; destino: string | null;
  versao: string | null; codigo: string | null; erro: string | null; criada_em: string; atualizada_em: string | null;
  terminada_em: string | null; passos: PassoDaOperacao[];
  /** O dump veio pela tela (ADR-075). */
  envio?: boolean;
  /** ADR-076: restaurado o dump, as empresas do empresas.db entraram no cadastro de itens do Portal (ou o porquê não). */
  cadastro?: CadastroDoBanco | null;
};

export type BackupDosDados = {
  id: string; tipo: string; maquina: string | null; maquina_nome: string | null; local: string | null; tamanho: number | null;
  sha256: string | null; estrutura: number | null; identidade: string | null; validacao: string | null;
  validado_em: string | null; criado_em: string; retencao_dias: number | null; tecnologia: string | null;
};

export type PoliticaDeBackup = { ativo: boolean; intervalo_horas: number; retencao_dias: number; testar: boolean; local?: string | null };

export type DadosDaAutomacao = {
  automacao: { id: number; nome: string };
  versao: { id: number; versao: string } | null;
  declaracao: {
    tipo: string; conjunto: string; tecnologia: string | null; estrutura: number | null; arquivos: string[];
    capacidades: Record<string, boolean>; rotinas: string[]; conexao: Record<string, unknown>;
  } | null;
  conjunto: {
    id: string; chave: string; identidade: string; tipo: string; tecnologia: string | null; estrutura: number | null;
    estrutura_da_versao: number | null; compatibilidade: "ok" | "migrar" | "incompativel" | "desconhecida";
    principal: string | null; principal_disponivel: boolean; conexao: Record<string, unknown> | null;
    politica_de_backup: PoliticaDeBackup | null; proximo_backup_em: string | null; replicacao: boolean;
    operacoes_possiveis: string[];
  } | null;
  maquinas: MaquinaDosDados[];
  operacoes: OperacaoDeDados[];
  backups: BackupDosDados[];
  pendencias: string[];
  pode_mudar?: boolean;
  /** Quem pode ficar com os dados (máquinas com o Portal Biason aprovado) e a preparação escolhida (ADR-073). */
  candidatas?: CandidataDosDados[];
  preparacao?: PreparacaoDosDados | null;
};

/** Uma máquina que pode ficar com os dados. 16/12/2026: a versão vinculada a ela e se a preparação já pode começar lá. */
export type CandidataDosDados = {
  id: string; nome: string; conectada: boolean;
  /** A versão da automação vinculada à máquina (a que ela instala); `null`: ainda não foi enviada. */
  versao?: string | null;
  /** A versão passou da instalação nela: escolhida esta máquina, a preparação começa já. */
  pronta_para_dados?: boolean;
};

/** Por que a preparação escolhida ainda não começou (16/12/2026), para a tela mostrar o estado certo. */
export type CodigoDaEspera = "nao_enviada" | "nao_principal" | "desconectada" | "outra_operacao" | "sem_versao" | "instalando" | "falha";

export type PreparacaoDosDados = {
  maquina_id: string; maquina_nome: string; tipo: "inicializar" | "importar" | "restaurar";
  caminho?: string; backup_id?: string; escolhida_em?: string; erro?: string;
  /** Por que ainda não começou (máquina desconectada, versão instalando, outra operação aberta); vazio: começa já. */
  espera?: string | null;
  espera_codigo?: CodigoDaEspera | null;
  /** ADR-078: as empresas do empresas.db do dump já entraram no cadastro do Portal na escolha (ou o porquê não). */
  cadastro?: CadastroDoBanco | null;
  /** O dump que subiu pela tela (ADR-075): fica cifrado no Portal até o restaurar. */
  envio_id?: string; envio_nome?: string; envio_tamanho?: number;
};

export type EnvioDeDump = {
  id: string; nome: string; tamanho: number; recebido: number; sha256: string | null; concluido: boolean; expira_em: string | null;
};

export const caminhoDosDados = (id: number | string) => `/automations/${id}/dados`;

export function definirPapel(token: string | null, id: number | string, machineId: string, papel: Papel) {
  return apiRequest<DadosDaAutomacao>(`${caminhoDosDados(id)}/maquinas/${encodeURIComponent(machineId)}`,
    { method: "PUT", token, body: JSON.stringify({ papel }) });
}

export type PedidoDeOperacao = {
  tipo: string; maquina_id?: string; destino_id?: string; caminho?: string; backup_id?: string; substituir?: boolean;
  estrutura_alvo?: number; local?: string; envio_id?: string;
};

export function iniciarOperacao(token: string | null, id: number | string, pedido: PedidoDeOperacao) {
  return apiRequest<OperacaoDeDados>(`${caminhoDosDados(id)}/operacoes`, { method: "POST", token, body: JSON.stringify(pedido) });
}

export function cancelarOperacao(token: string | null, id: number | string, operacaoId: string) {
  return apiRequest<DadosDaAutomacao>(`${caminhoDosDados(id)}/operacoes/${operacaoId}/cancelar`, { method: "POST", token });
}

export function salvarBackupAutomatico(token: string | null, id: number | string, politica: PoliticaDeBackup) {
  return apiRequest<DadosDaAutomacao>(`${caminhoDosDados(id)}/backup-automatico`, { method: "PUT", token, body: JSON.stringify(politica) });
}

export const NOMES_DOS_PAPEIS: Record<Papel, string> = {
  principal: "Principal",
  usa_principal: "Usa o banco da principal",
  copia: "Cópia independente",
  antiga_principal: "Antiga principal",
};

export const NOMES_DAS_OPERACOES: Record<string, string> = {
  validar: "Validar", inicializar: "Preparar os dados", backup: "Backup", testar_backup: "Testar backup",
  restaurar: "Restaurar backup", importar: "Importar dump", copiar: "Copiar para outra máquina",
  transferir_principal: "Transferir a principal", migrar: "Migrar a estrutura", diagnosticar: "Diagnosticar",
};

export const NOMES_DOS_ESTADOS: Record<string, string> = {
  em_andamento: "em andamento", concluida: "concluída", falhou: "falhou", recuperando: "desfazendo",
  recuperada: "desfeita", cancelada: "cancelada",
};

export function tamanho(bytes: number | null): string {
  if (bytes == null) return "";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 ** 2) return `${(bytes / 1024).toFixed(1)} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

/**
 * O dump escolhido ou arrastado na tela (ADR-075): sobe em partes de 8 MB (retoma de onde parou se a rede cair), o
 * Portal guarda cifrado e confere o tamanho e o SHA-256 no fim. ``aoAndar`` recebe os bytes já no Portal.
 */
export async function enviarDump(token: string, id: number | string, arquivo: File,
  aoAndar: (recebido: number) => void, sinal?: AbortSignal): Promise<EnvioDeDump> {
  const envio = await apiRequest<EnvioDeDump>(`${caminhoDosDados(id)}/envios`, {
    method: "POST", token, body: JSON.stringify({ nome: arquivo.name, tamanho: arquivo.size }),
  });
  await enviarArquivoEmPartes((inicio) => `${API_BASE_URL}${caminhoDosDados(id)}/envios/${encodeURIComponent(envio.id)}?inicio=${inicio}`,
    arquivo, 0, token, aoAndar, sinal);
  return apiRequest<EnvioDeDump>(`${caminhoDosDados(id)}/envios/${encodeURIComponent(envio.id)}/concluir`, { method: "POST", token });
}

export function definirPreparacao(token: string | null, id: number | string,
  pedido: { maquina_id: string; tipo: PreparacaoDosDados["tipo"]; caminho?: string; backup_id?: string; envio_id?: string }) {
  return apiRequest<DadosDaAutomacao>(`${caminhoDosDados(id)}/preparacao`, { method: "PUT", token, body: JSON.stringify(pedido) });
}

/** "Tentar agora": o Portal confere de novo e começa a preparação se nada mais a segura. */
export function tentarPreparacao(token: string | null, id: number | string) {
  return apiRequest<DadosDaAutomacao>(`${caminhoDosDados(id)}/preparacao/tentar`, { method: "POST", token });
}

export function removerPreparacao(token: string | null, id: number | string) {
  return apiRequest<DadosDaAutomacao>(`${caminhoDosDados(id)}/preparacao`, { method: "DELETE", token });
}

/** O formato de um dump pelo nome do arquivo e se combina com a tecnologia declarada (o Agent confere de verdade). */
export function formatoDoDump(caminho: string, tecnologia: string | null): { formato: string; compativel: boolean | null } {
  const ext = caminho.toLowerCase().split(/[\\/]/).pop()?.split(".").slice(1).pop() ?? "";
  const formatos: Record<string, [string, string[]]> = {
    db: ["arquivo SQLite", ["sqlite"]], sqlite: ["arquivo SQLite", ["sqlite"]], sqlite3: ["arquivo SQLite", ["sqlite"]],
    backup: ["backup do Portal Biason", ["sqlite", "postgresql", "sqlserver", "mysql"]],
    zip: ["pacote ZIP (backup ou pasta de bancos)", ["sqlite"]],
    sql: ["dump SQL", ["postgresql", "mysql", "sqlserver", "sqlite"]], dump: ["dump do PostgreSQL", ["postgresql"]],
    bak: ["backup do SQL Server", ["sqlserver"]],
  };
  const achado = formatos[ext];
  if (!achado) return { formato: ext ? `.${ext} (formato não reconhecido)` : "sem extensão", compativel: null };
  return { formato: achado[0], compativel: tecnologia ? achado[1].includes(tecnologia) : null };
}
