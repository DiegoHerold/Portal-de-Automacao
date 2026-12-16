import { SESSAO_EXPIRADA, SESSAO_RENOVADA, apiRequest, errorMessage } from "@/lib/api";
import { API_BASE_URL } from "@/lib/constants";
import { renovarSessao } from "@/lib/sessao-lembrada";

/*
 * Publicar automação (Fase 2, 09/12/2026): o rascunho que vai do GitHub ou da pasta local até a versão.
 * Rotas em ``backend/modules/catalog/api/rascunhos.py``; o que entra no pacote é decidido no Portal pelo mesmo
 * empacotador do SDK (``sdk/python/portal_automacoes/pacote.py``). Aqui ficam os tipos, a leitura da pasta escolhida
 * no navegador e o envio do ZIP em partes.
 */

export type SituacaoDoRascunho = "aguardando_envio" | "enviando" | "pronto" | "com_pendencias" | "publicado" | "descartado";

export type ArquivoIncluido = { caminho: string; tamanho: number; trazido_por: string | null };
export type ArquivoExcluido = {
  caminho: string;
  arquivos: number;
  tamanho: number;
  origem: string;
  motivo: string;
  regra: string | null;
  onde: string | null;
  sensivel: boolean;
};
export type MotivoDeFora = { origem: string; motivo: string; arquivos: number; tamanho: number; exemplos: string[] };
export type Pendencia = {
  codigo: string;
  gravidade: "erro" | "aviso";
  mensagem: string;
  arquivo: string | null;
  linha: number | null;
  sugestao: string | null;
  impacto: string | null;
  corrigivel: boolean;
};

/** Uma dependência Python que o Portal pôs no pacote (wheel para a máquina Windows). */
export type Dependencia = {
  nome: string;
  versao: string;
  arquivo: string;
  sha256: string;
  tamanho: number;
  fonte: "indice" | "sdk" | "repositorio";
  pedida: boolean;
};

export type Relatorio = {
  automacao: { id?: string; name?: string; version?: string };
  ok: boolean;
  erros: number;
  avisos: number;
  incluidos: { arquivos: number; tamanho: number; lista: ArquivoIncluido[]; cortados?: number };
  excluidos: { arquivos: number; tamanho: number; lista: ArquivoExcluido[]; cortados?: number };
  maiores: Array<{ caminho: string; tamanho: number }>;
  motivos: MotivoDeFora[];
  sensiveis: ArquivoExcluido[];
  pendencias: Pendencia[];
  pacote: { sha256: string; tamanho: number; arquivos: number; conteudo_sha256: string } | null;
  /** A versão de mesmo número no catálogo. ``substituivel``: nada a usou ainda (sem assinatura, envio nem execução) e
   * publicar põe este conteúdo no lugar dela; ``usada``: o que a prende (aí é erro: suba o número). */
  versao_existente: { id: number; mesmo_conteudo: boolean; substituivel?: boolean; usada?: string | null; situacao?: string } | null;
  automacao_existente: AutomacaoExistente | null;
  /** Só em automação Python com requirements.txt, depois que o Portal buscou as wheels. */
  dependencias?: Dependencia[] | null;
  /** Agent 0.5.0: o que a máquina vai precisar, lido do projeto pelo SDK (biason-requisitos/1). */
  requisitos?: AnaliseDeRequisitos | null;
};

export type AnaliseDeRequisitos = {
  formato: string;
  erro?: string;
  variaveis?: Array<{ nome: string; sensivel: boolean; obrigatorio: boolean | null; descricao: string | null; no_codigo: boolean;
    fornecida_por: Record<string, string> | null; na_execucao: boolean | null }>;
  segredos?: Array<{ chave: string; campos: string[]; declarado: boolean; obrigatorio: boolean | null }>;
  configuracao?: Array<{ chave: string; rotulo: string; obrigatorio: boolean | null }>;
  programas?: Array<{ id: string | null; caminho?: string; versao: string | null }>;
  acessos?: Array<{ endereco: string }>;
  python?: { usa?: boolean; exata?: string | null; dependencias?: number };
  divergencias?: Array<{ codigo: string; gravidade: "erro" | "aviso" | "info"; nome: string; mensagem: string }>;
};

export type Rascunho = {
  id: string;
  origem: "github" | "pasta";
  situacao: SituacaoDoRascunho;
  conexao: { id: number; nome: string } | null;
  repositorio: string | null;
  referencia: string | null;
  tipo_de_referencia: TipoDeReferencia | null;
  commit: string | null;
  /** GitHub: a pasta da automação no repositório ("" = raiz; ``null`` nos rascunhos de antes). */
  caminho?: string | null;
  pasta: string | null;
  chave: string | null;
  versao: string | null;
  relatorio: Relatorio | null;
  envio: { tamanho: number | null; sha256: string | null; recebido: number };
  automation_version_id: number | null;
  erro: string | null;
  criado_em: string;
  expira_em: string;
};

export type ResultadoDaPublicacao = { automation_version_id: number; automation_id?: number; ja_existia: boolean };

export const ESPERANDO_ENVIO: ReadonlySet<SituacaoDoRascunho> = new Set(["aguardando_envio", "enviando"]);

// -- GitHub: as automações de um repositório e o rascunho de cada uma --------------------------------------------------

export type TipoDeReferencia = "ramo" | "tag" | "commit";

/** A automação do catálogo com a mesma chave. ``arquivada``: apagada do catálogo (publicar traz de volta). */
export type AutomacaoExistente = { id: number; nome: string; arquivada?: boolean };

/** Um ``automation.yaml`` achado no commit. ``caminho``: a pasta dele ("" = raiz); ``erro``: não dá para conferir. */
export type AutomacaoNoRepositorio = {
  caminho: string;
  chave: string | null;
  nome: string | null;
  versao: string | null;
  erro: string | null;
  automacao_existente: AutomacaoExistente | null;
};

/** ``POST /publicacao/rascunhos/github/automacoes``: a raiz primeiro, depois pelo caminho. */
export type AutomacoesDoRepositorio = { commit: string; truncado: boolean; automacoes: AutomacaoNoRepositorio[] };

export type ReferenciaDoGithub = { conexao_id: number; dono: string; repositorio: string; referencia: string; tipo: TipoDeReferencia };

/**
 * O pedido de um rascunho do GitHub. ``caminho``: a pasta da automação ("" = raiz); ``commit`` (40 caracteres) fixa o
 * commit lido ao procurar as automações, para os rascunhos do mesmo lote saírem do mesmo commit. Sem ``commit``, o
 * Portal lê o commit mais novo da referência (é o que o "Preparar de novo" quer).
 */
export type PedidoDoGithub = ReferenciaDoGithub & { caminho?: string; commit?: string };

/** Lista as automações (cada ``automation.yaml``) de um commit do repositório. */
export function procurarAutomacoes(referencia: ReferenciaDoGithub, token: string,
  { atualizar = false, signal }: { atualizar?: boolean; signal?: AbortSignal } = {}): Promise<AutomacoesDoRepositorio> {
  // `atualizar`: lê de novo o commit mais novo da referência, sem a memória curta do Portal (depois de um push).
  return apiRequest<AutomacoesDoRepositorio>("/publicacao/rascunhos/github/automacoes", {
    method: "POST", token, signal, body: JSON.stringify(atualizar ? { ...referencia, atualizar: true } : referencia),
  });
}

/** Pede o rascunho ao Portal: ele baixa o commit exato e monta o relatório (pode levar alguns segundos). */
export function prepararDoGithub(pedido: PedidoDoGithub, token: string): Promise<Rascunho> {
  return apiRequest<Rascunho>("/publicacao/rascunhos/github", { method: "POST", token, body: JSON.stringify(pedido) });
}

/** "raiz do repositório" ou a pasta. */
export function nomeDaPasta(caminho: string | null | undefined): string {
  return caminho ? caminho : "raiz do repositório";
}

/** O nome que a tela mostra para um rascunho: o do automation.yaml, a chave ou a pasta. */
export function nomeDoRascunho(r: Rascunho): string {
  return r.relatorio?.automacao.name || r.chave || (r.caminho ? r.caminho : r.repositorio) || r.pasta || "Automação";
}

/** De onde veio o "fica fora" (``origem`` de cada exclusão), em palavras. */
export const ORIGEM_DO_MOTIVO: Record<string, string> = {
  seguranca: "Segurança",
  sempre_fora: "Sempre fora",
  padrao: "Padrão do Portal",
  ".gitignore": ".gitignore",
  ".deployignore": ".deployignore",
  "publicacao.excluir": "publicacao.excluir (automation.yaml)",
};

/** "1,5 MB", "820 KB", "12 bytes". */
export function tamanho(bytes: number | null | undefined): string {
  if (bytes == null || Number.isNaN(bytes)) return "—";
  if (bytes < 1024) return `${bytes} ${bytes === 1 ? "byte" : "bytes"}`;
  const unidades = ["KB", "MB", "GB"];
  let valor = bytes / 1024;
  let i = 0;
  while (valor >= 1024 && i < unidades.length - 1) {
    valor /= 1024;
    i += 1;
  }
  const casas = valor >= 100 ? 0 : 1;
  return `${valor.toLocaleString("pt-BR", { maximumFractionDigits: casas, minimumFractionDigits: 0 })} ${unidades[i]}`;
}

export function onde(p: Pick<Pendencia, "arquivo" | "linha">): string {
  if (!p.arquivo) return "";
  return p.linha ? `${p.arquivo}:${p.linha}` : p.arquivo;
}

// -- a pasta escolhida no navegador ----------------------------------------------------------------------------------

/** Pastas que nunca entram: vão somadas numa linha só (o Portal confere de novo; só deixa a lista pequena). */
export const PASTAS_SOMADAS = new Set([".git", ".hg", ".svn", ".venv", "venv", "node_modules", "__pycache__", ".pytest_cache",
  ".mypy_cache", ".ruff_cache", ".tox", ".nox"]);
const ARQUIVOS_DE_REGRA = new Set([".gitignore", ".deployignore"]);
const TEXTOS_DA_RAIZ = new Set(["automation.yaml", ".python-version", "requirements.txt"]);
const LIMITE_DO_TEXTO = 1024 * 1024;

export type ItemDaLista = { caminho: string; tamanho: number; quantos?: number };
export type PastaLida = {
  /** O nome da pasta escolhida (o primeiro pedaço do caminho). */
  pasta: string;
  arquivos: ItemDaLista[];
  textos: Record<string, string>;
  /** Cada arquivo que pode entrar no pacote, pelo caminho sem a pasta de cima. */
  locais: Map<string, File>;
  total: number;
  somadas: number;
};

type ArquivoDaPasta = Pick<File, "size" | "text"> & { webkitRelativePath: string; name: string };

/**
 * Lê a pasta escolhida em ``<input webkitdirectory>``: a lista (caminho e tamanho, sem a pasta de cima), as pastas que
 * nunca entram somadas numa linha (``<pasta>/…`` ou ``<pasta>/pyvenv.cfg``, como o ``listar`` do SDK) e o texto dos
 * arquivos de regra. ``aoLer`` conta o andamento.
 */
export async function lerPasta(arquivos: ArrayLike<ArquivoDaPasta>, aoLer?: (lidos: number, total: number) => void): Promise<PastaLida> {
  const todos = Array.from(arquivos);
  let pasta = "";
  const relativos: Array<{ partes: string[]; arquivo: ArquivoDaPasta }> = [];
  for (const arquivo of todos) {
    const partes = (arquivo.webkitRelativePath || arquivo.name).split("/").filter(Boolean);
    if (partes.length < 2) continue;
    pasta ||= partes[0];
    relativos.push({ partes: partes.slice(1), arquivo });
  }
  // Pastas com pyvenv.cfg são ambientes Python (com qualquer nome).
  const ambientes = new Set<string>();
  for (const { partes } of relativos) {
    if (partes.length > 1 && partes[partes.length - 1] === "pyvenv.cfg") ambientes.add(partes.slice(0, -1).join("/"));
  }
  const somadas = new Map<string, { tamanho: number; quantos: number }>();
  const lista: ItemDaLista[] = [];
  const textos: Record<string, string> = {};
  const locais = new Map<string, File>();
  for (let i = 0; i < relativos.length; i += 1) {
    const { partes, arquivo } = relativos[i];
    const marcador = pastaQueSoma(partes, ambientes);
    if (marcador) {
      const soma = somadas.get(marcador) ?? { tamanho: 0, quantos: 0 };
      soma.tamanho += arquivo.size;
      soma.quantos += 1;
      somadas.set(marcador, soma);
    } else {
      const caminho = partes.join("/");
      lista.push({ caminho, tamanho: arquivo.size });
      locais.set(caminho, arquivo as File);
      const nome = partes[partes.length - 1];
      if ((ARQUIVOS_DE_REGRA.has(nome) || TEXTOS_DA_RAIZ.has(caminho)) && arquivo.size <= LIMITE_DO_TEXTO) {
        textos[caminho] = await arquivo.text();
      }
    }
    if (aoLer && (i % 500 === 0 || i === relativos.length - 1)) aoLer(i + 1, relativos.length);
  }
  for (const [caminho, soma] of somadas) lista.push({ caminho, tamanho: soma.tamanho, quantos: soma.quantos });
  return { pasta, arquivos: lista, textos, locais, total: relativos.length, somadas: somadas.size };
}

/** A pasta mais alta do caminho que nunca entra, já no formato da linha somada; ``null`` se nenhuma. */
function pastaQueSoma(partes: string[], ambientes: Set<string>): string | null {
  for (let fim = 1; fim < partes.length; fim += 1) {
    const pasta = partes.slice(0, fim).join("/");
    if (ambientes.has(pasta)) return `${pasta}/pyvenv.cfg`;
    if (PASTAS_SOMADAS.has(partes[fim - 1])) return `${pasta}/…`;
  }
  return null;
}

export type ArquivoAprovado = { caminho: string; tamanho: number };

/**
 * A lista inteira do que entra. O relatório mostra no máximo 2.000 arquivos (`cortados` diz quantos ficaram de fora
 * da lista); acima disso, a lista vem de `GET /publicacao/rascunhos/{id}/arquivos`.
 */
export async function listaAprovada(rascunho: Rascunho, token: string): Promise<ArquivoAprovado[]> {
  const relatorio = rascunho.relatorio;
  if (!relatorio) return [];
  if (!relatorio.incluidos.cortados) return relatorio.incluidos.lista;
  const resposta = await apiRequest<{ arquivos: ArquivoAprovado[] }>(`/publicacao/rascunhos/${rascunho.id}/arquivos`, { token });
  return resposta.arquivos;
}

/**
 * Os arquivos que o relatório aprovou, tirados da pasta escolhida. Recusa (com o motivo) quando a pasta não é a mesma:
 * falta um arquivo ou o tamanho mudou.
 */
export function arquivosAprovados(lista: ArquivoAprovado[], locais: Map<string, File>): Array<{ caminho: string; arquivo: File }> {
  return lista.map((item) => {
    const arquivo = locais.get(item.caminho);
    if (!arquivo) throw new Error(`A pasta escolhida não tem ${item.caminho}: escolha a mesma pasta do relatório.`);
    if (arquivo.size !== item.tamanho) {
      throw new Error(`${item.caminho} mudou de tamanho depois do relatório: comece de novo para ver o relatório certo.`);
    }
    return { caminho: item.caminho, arquivo };
  });
}

// -- envio do ZIP em partes ------------------------------------------------------------------------------------------

export const TAMANHO_DA_PARTE = 8 * 1024 * 1024;
const TENTATIVAS = 3;

class ErroDoEnvio extends Error {
  constructor(mensagem: string, readonly repetir: boolean) {
    super(mensagem);
  }
}

function esperar(ms: number, sinal?: AbortSignal): Promise<void> {
  return new Promise((resolve, reject) => {
    const id = setTimeout(resolve, ms);
    sinal?.addEventListener("abort", () => {
      clearTimeout(id);
      reject(new DOMException("Envio cancelado.", "AbortError"));
    }, { once: true });
  });
}

type Sessao = { token: string };

/** Uma parte: ``PUT <endereço>?inicio=N`` com os bytes crus. Devolve de onde continuar. */
async function mandarParte(endereco: (inicio: number) => string, zip: Blob, inicio: number, sessao: Sessao, sinal?: AbortSignal): Promise<number> {
  // Os bytes da parte já lidos (até 8 MB): o corpo vai pronto, sem depender de o arquivo continuar legível no meio do envio.
  let fatia: ArrayBuffer;
  try {
    fatia = await zip.slice(inicio, Math.min(inicio + TAMANHO_DA_PARTE, zip.size)).arrayBuffer();
  } catch {
    throw new ErroDoEnvio("Não deu para ler os arquivos da pasta: escolha a pasta de novo.", false);
  }
  let renovou = false;
  for (;;) {
    let resposta: Response;
    try {
      resposta = await fetch(endereco(inicio), {
        method: "PUT",
        headers: { Authorization: `Bearer ${sessao.token}`, "Content-Type": "application/octet-stream" },
        body: fatia,
        cache: "no-store",
        signal: sinal,
      });
    } catch (erro) {
      if (sinal?.aborted) throw erro;
      throw new ErroDoEnvio("Sem resposta do Portal.", true);
    }
    if (resposta.ok) {
      const dados = (await resposta.json()) as { recebido: number };
      return dados.recebido;
    }
    if (resposta.status === 409) {
      // Fora de ordem: o Portal diz quantos bytes já tem (``{detail, recebido}``); continua dali.
      const dados = (await resposta.json().catch(() => null)) as { recebido?: unknown } | null;
      if (dados && typeof dados.recebido === "number") return dados.recebido;
      throw new ErroDoEnvio(await errorMessage(resposta), false);
    }
    if (resposta.status === 401 && !renovou) {
      renovou = true;
      const novo = await renovarSessao();
      if (novo) {
        window.dispatchEvent(new CustomEvent(SESSAO_RENOVADA, { detail: novo }));
        sessao.token = novo;
        continue;
      }
      window.dispatchEvent(new CustomEvent(SESSAO_EXPIRADA));
      throw new ErroDoEnvio("Sua sessão expirou. Entre de novo.", false);
    }
    const repetir = resposta.status >= 500 || resposta.status === 429;
    throw new ErroDoEnvio(await errorMessage(resposta), repetir);
  }
}

/**
 * Envia o ZIP em partes de 8 MB a partir de ``recebido``: cada parte é tentada até 3 vezes (espera 1 s, 2 s, 4 s) quando
 * a rede ou o Portal falham; ``409`` continua de onde o Portal diz. ``aoAndar`` recebe os bytes já no Portal.
 */
export async function enviarEmPartes(rascunho: string, zip: Blob, recebido: number, token: string,
  aoAndar: (recebido: number) => void, sinal?: AbortSignal): Promise<void> {
  return enviarArquivoEmPartes((inicio) => `${API_BASE_URL}/publicacao/rascunhos/${encodeURIComponent(rascunho)}/envio?inicio=${inicio}`,
    zip, recebido, token, aoAndar, sinal);
}

/** O mesmo envio em partes para qualquer rota que aceite ``PUT ...?inicio=N`` (o dump da etapa Dados, ADR-075). */
export async function enviarArquivoEmPartes(endereco: (inicio: number) => string, zip: Blob, recebido: number, token: string,
  aoAndar: (recebido: number) => void, sinal?: AbortSignal): Promise<void> {
  const sessao: Sessao = { token };
  let posicao = recebido;
  let semAvancar = 0;
  aoAndar(posicao);
  while (posicao < zip.size) {
    let tentativa = 0;
    const antes = posicao;
    for (;;) {
      try {
        posicao = await mandarParte(endereco, zip, posicao, sessao, sinal);
        break;
      } catch (erro) {
        if (sinal?.aborted || !(erro instanceof ErroDoEnvio) || !erro.repetir || tentativa >= TENTATIVAS) {
          throw erro instanceof ErroDoEnvio ? new Error(erro.message) : erro;
        }
        await esperar(1000 * 2 ** tentativa, sinal);
        tentativa += 1;
      }
    }
    // O Portal pode mandar voltar (409 com o que ele tem); sem avançar várias vezes seguidas, algo está errado.
    semAvancar = posicao > antes ? 0 : semAvancar + 1;
    if (semAvancar > 3 || posicao > zip.size) throw new Error("O envio não avança: comece o envio de novo.");
    aoAndar(posicao);
  }
}
