import { apiRequest } from "@/lib/api";
import { normalizeCatalogKey } from "@/lib/catalog-utils";

/*
 * Catálogo de componentes (Fase 3, 09/12/2026; Runtimes › Componentes). Um componente é o que uma automação pede da
 * máquina (Excel, Chrome, um driver ODBC, o Python...) e as regras que dizem como achar no inventário. Ver:
 * `runtimes.ver`; mudar: `runtimes.gerenciar`. O Portal confere as regras (422 com a mensagem); o Agent usa as
 * mesmas (contracts/desired-state/v1/README.md).
 */

export type TipoDeComponente = "programa" | "runtime" | "navegador" | "driver" | "servico";
export type TipoDeRegra = "programa" | "executavel" | "servico" | "odbc" | "runtime";
export type Instalacao = "portal" | "manual";

export type RegraDeDeteccao = { tipo: TipoDeRegra; padrao: string };

export type Componente = {
  chave: string;
  nome: string;
  tipo: TipoDeComponente;
  descricao: string | null;
  regras: RegraDeDeteccao[];
  instalacao: Instalacao;
  runtime_chave: string | null;
  instrucoes: string | null;
  origem_oficial: string | null;
  licenca: string | null;
  precisa_admin: boolean;
  precisa_reiniciar: boolean;
  politica_de_atualizacao: string | null;
  sistemas: string[];
  arquiteturas: string[];
  ativo: boolean;
  criado_em?: string | null;
  atualizado_em?: string | null;
  /** Versões publicadas que pedem o componente: com alguma, não se apaga (desativa). */
  usado_por: number;
};

/** O que o formulário edita (sem as datas nem o ``usado_por``, que são do Portal). */
export type FormularioDeComponente = Omit<Componente, "criado_em" | "atualizado_em" | "usado_por">;

export const TIPOS_DE_COMPONENTE: Array<{ tipo: TipoDeComponente; nome: string }> = [
  { tipo: "programa", nome: "Programa" },
  { tipo: "navegador", nome: "Navegador" },
  { tipo: "runtime", nome: "Runtime" },
  { tipo: "driver", nome: "Driver" },
  { tipo: "servico", nome: "Serviço" },
];

export const TIPOS_DE_REGRA: Array<{ tipo: TipoDeRegra; nome: string; ajuda: string; exemplo: string }> = [
  { tipo: "executavel", nome: "Executável", ajuda: "O nome exato do executável registrado no Windows.", exemplo: "excel.exe" },
  { tipo: "programa", nome: "Programa instalado", ajuda: "Expressão regular no nome da lista de programas.", exemplo: "^Microsoft Office" },
  { tipo: "servico", nome: "Serviço do Windows", ajuda: "O nome curto do serviço, exato.", exemplo: "Spooler" },
  { tipo: "odbc", nome: "Driver ODBC", ajuda: "Expressão regular no nome do driver.", exemplo: "SQL Server" },
  { tipo: "runtime", nome: "Runtime", ajuda: "A chave do runtime.", exemplo: "python" },
];

export const ARQUITETURAS = ["x64", "x86", "arm64"];
export const MAXIMO_DE_REGRAS = 10;
export const PADRAO_MAXIMO = 200;

export const COMPONENTE_NOVO: FormularioDeComponente = {
  chave: "", nome: "", tipo: "programa", descricao: "", regras: [{ tipo: "executavel", padrao: "" }], instalacao: "manual",
  runtime_chave: null, instrucoes: "", origem_oficial: "", licenca: "", precisa_admin: false, precisa_reiniciar: false,
  politica_de_atualizacao: "", sistemas: ["windows"], arquiteturas: ["x64"], ativo: true,
};

export function rotuloDoTipoDeComponente(tipo: string): string {
  return TIPOS_DE_COMPONENTE.find((t) => t.tipo === tipo)?.nome ?? tipo;
}

export function rotuloDaRegra(tipo: string): string {
  return TIPOS_DE_REGRA.find((t) => t.tipo === tipo)?.nome ?? tipo;
}

/** "Executável excel.exe": a regra numa frase curta. */
export function descreverRegra(r: RegraDeDeteccao): string {
  return `${rotuloDaRegra(r.tipo)} ${r.padrao}`;
}

export function formularioDe(c: Componente | null): FormularioDeComponente {
  if (!c) return { ...COMPONENTE_NOVO, regras: [...COMPONENTE_NOVO.regras] };
  const resto: FormularioDeComponente = {
    chave: c.chave, nome: c.nome, tipo: c.tipo, descricao: c.descricao, regras: c.regras, instalacao: c.instalacao,
    runtime_chave: c.runtime_chave, instrucoes: c.instrucoes, origem_oficial: c.origem_oficial, licenca: c.licenca,
    precisa_admin: c.precisa_admin, precisa_reiniciar: c.precisa_reiniciar, politica_de_atualizacao: c.politica_de_atualizacao,
    sistemas: c.sistemas, arquiteturas: c.arquiteturas, ativo: c.ativo,
  };
  return {
    ...resto,
    descricao: resto.descricao ?? "", instrucoes: resto.instrucoes ?? "", origem_oficial: resto.origem_oficial ?? "",
    licenca: resto.licenca ?? "", politica_de_atualizacao: resto.politica_de_atualizacao ?? "",
    regras: (resto.regras ?? []).map((r) => ({ ...r })), sistemas: resto.sistemas?.length ? resto.sistemas : ["windows"],
    arquiteturas: resto.arquiteturas?.length ? resto.arquiteturas : ["x64"],
  };
}

const CHAVE = /^[a-z][a-z0-9._-]{0,63}$/;

export function normalizarChave(texto: string): string {
  return normalizeCatalogKey(texto).slice(0, 64);
}

/** O mínimo para mandar. O resto (expressão regular que não compila, por exemplo) o Portal confere e explica (422). */
export function problemaNoComponente(f: FormularioDeComponente): string | null {
  if (!CHAVE.test(f.chave)) return "Chave: comece com letra; só minúsculas, números, ponto, _ e - (até 64).";
  if (!f.nome.trim()) return "Dê um nome ao componente.";
  if (f.regras.length > MAXIMO_DE_REGRAS) return `No máximo ${MAXIMO_DE_REGRAS} regras.`;
  if (f.regras.some((r) => !r.padrao.trim())) return "Preencha o padrão de cada regra (ou tire a regra).";
  if (f.regras.some((r) => r.padrao.length > PADRAO_MAXIMO)) return `O padrão de uma regra passa de ${PADRAO_MAXIMO} caracteres.`;
  if (f.instalacao === "portal" && !f.runtime_chave?.trim()) return "Diga qual runtime o Portal Biason instala (ex.: python).";
  if (f.arquiteturas.length === 0) return "Escolha pelo menos uma arquitetura.";
  return null;
}

const ouNulo = (t: string | null | undefined) => (t && t.trim() ? t.trim() : null);

/** O corpo de POST /componentes e PUT /componentes/{chave}: o componente inteiro. */
export function corpoDoComponente(f: FormularioDeComponente) {
  return {
    chave: f.chave,
    nome: f.nome.trim(),
    tipo: f.tipo,
    descricao: ouNulo(f.descricao),
    regras: f.regras.map((r) => ({ tipo: r.tipo, padrao: r.padrao.trim() })),
    instalacao: f.instalacao,
    runtime_chave: f.instalacao === "portal" ? ouNulo(f.runtime_chave) : null,
    instrucoes: ouNulo(f.instrucoes),
    origem_oficial: ouNulo(f.origem_oficial),
    licenca: ouNulo(f.licenca),
    precisa_admin: f.precisa_admin,
    precisa_reiniciar: f.precisa_reiniciar,
    politica_de_atualizacao: ouNulo(f.politica_de_atualizacao),
    sistemas: f.sistemas,
    arquiteturas: f.arquiteturas,
    ativo: f.ativo,
  };
}

export const CAMINHO_DOS_COMPONENTES = "/componentes";

export function criarComponente(token: string | null, f: FormularioDeComponente) {
  return apiRequest<Componente>(CAMINHO_DOS_COMPONENTES, { method: "POST", token, body: JSON.stringify(corpoDoComponente(f)) });
}

export function salvarComponente(token: string | null, chave: string, f: FormularioDeComponente) {
  return apiRequest<Componente>(`${CAMINHO_DOS_COMPONENTES}/${encodeURIComponent(chave)}`, {
    method: "PUT", token, body: JSON.stringify(corpoDoComponente(f)),
  });
}

export function apagarComponente(token: string | null, chave: string) {
  return apiRequest<void>(`${CAMINHO_DOS_COMPONENTES}/${encodeURIComponent(chave)}`, { method: "DELETE", token });
}
