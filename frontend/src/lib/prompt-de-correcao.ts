import type { Pendencia, Rascunho, TipoDeReferencia } from "@/lib/publicar";

/*
 * O texto pronto para corrigir com a IA (10/12/2026). No fim do relatório de Publicar automação, a pessoa copia um
 * texto com o contexto (automação, repositório, referência, commit e pasta), todas as pendências (os erros primeiro,
 * com código, arquivo:linha, o que acontece e como resolver) e o que a IA deve fazer: seguir o padrão do Portal,
 * conferir com o validador, subir a versão quando ela já está no catálogo e mandar ao mesmo ramo.
 * Funções puras (sem tela nem API): testadas em ``e2e/prompt-de-correcao.spec.ts``.
 */

/** O repositório onde o Portal procurou (o texto para criar o ``automation.yaml``, quando não achou nenhum). */
export type RepositorioProcurado = {
  repositorio: string;
  referencia: string;
  tipo: TipoDeReferencia;
  commit: string | null;
};

const curto = (commit: string) => commit.slice(0, 7);

/**
 * Ponto no fim e, quando a frase abre a linha, a primeira letra maiúscula (os textos do validador vêm em minúscula e
 * sem ponto; depois de "Impacto:" ou "Como resolver:", continuam em minúscula, como na tela).
 */
function frase(texto: string, abreALinha = true): string {
  const limpo = texto.trim();
  if (!limpo) return "";
  const comeco = abreALinha ? limpo.charAt(0).toUpperCase() + limpo.slice(1) : limpo;
  return /[.!?:]$/.test(comeco) ? comeco : `${comeco}.`;
}

function plural(n: number, um: string, varios: string): string {
  return `${n} ${n === 1 ? um : varios}`;
}

/** "1.2.0" → "1.2.1"; ``null`` quando a versão não é número.número.número. */
export function proximaVersao(versao: string | null | undefined): string | null {
  const partes = /^(\d+)\.(\d+)\.(\d+)$/.exec((versao ?? "").trim());
  if (!partes) return null;
  return `${partes[1]}.${partes[2]}.${Number(partes[3]) + 1}`;
}

function linhaDaReferencia(tipo: TipoDeReferencia, referencia: string, commit: string | null): string {
  const doCommit = commit ? ` (commit ${curto(commit)})` : "";
  if (tipo === "tag") return `- Tag: ${referencia}${doCommit}`;
  if (tipo === "commit") return `- Commit: ${referencia}`;
  return `- Ramo: ${referencia}${doCommit}`;
}

function linhaDoPush(tipo: TipoDeReferencia, referencia: string): string {
  if (tipo === "tag") return `- Faça o commit e o push no ramo de onde saiu a tag ${referencia}.`;
  if (tipo === "commit") return `- Faça o commit e o push no ramo de onde saiu o commit ${curto(referencia)}.`;
  return `- Faça o commit e o push no mesmo ramo (${referencia}).`;
}

const REGRAS_DE_SEGURANCA = [
  "- Nunca ponha senha, token ou dado de cliente no repositório: os segredos vêm do Portal (a.segredo).",
  "- Mantenha os testes seguros: nenhum teste faz operação real e irreversível (enviar, transmitir, apagar, pagar).",
];

function pendenciaNumerada(p: Pendencia, n: number): string {
  const onde = p.arquivo ? ` — ${p.linha ? `${p.arquivo}:${p.linha}` : p.arquivo}` : "";
  const linhas = [`${n}. [${p.gravidade === "erro" ? "ERRO" : "AVISO"}] ${p.codigo}${onde}`, `   ${frase(p.mensagem)}`];
  if (p.impacto) linhas.push(`   Impacto: ${frase(p.impacto, false)}`);
  if (p.sugestao) linhas.push(`   Como resolver: ${frase(p.sugestao, false)}`);
  return linhas.join("\n");
}

/**
 * O texto para corrigir um rascunho com pendências (erro ou aviso). ``null`` quando não há relatório ou nenhuma
 * pendência: aí não há o que pedir.
 */
export function promptDeCorrecao(rascunho: Rascunho): string | null {
  const relatorio = rascunho.relatorio;
  if (!relatorio || relatorio.pendencias.length === 0) return null;
  const erros = relatorio.pendencias.filter((p) => p.gravidade === "erro");
  const avisos = relatorio.pendencias.filter((p) => p.gravidade !== "erro");
  const nome = relatorio.automacao.name || rascunho.chave || "a automação";
  const chave = relatorio.automacao.id || rascunho.chave;
  const versao = relatorio.automacao.version || rascunho.versao;
  const github = rascunho.origem === "github";
  const pasta = github ? (rascunho.caminho ? rascunho.caminho : null) : null;
  const ondeRodar = github ? (pasta ? `na pasta da automação (${pasta})` : "na raiz do repositório") : "na pasta da automação";

  const contexto = [`- Automação: ${nome}${chave ? ` (chave ${chave})` : ""}${versao ? `, versão ${versao}` : ""}`];
  if (github) {
    contexto.push(`- Repositório no GitHub: ${rascunho.repositorio ?? "—"}`);
    contexto.push(linhaDaReferencia(rascunho.tipo_de_referencia ?? "ramo", rascunho.referencia ?? "", rascunho.commit));
    contexto.push(`- Pasta da automação: ${pasta ?? "raiz do repositório"}`);
  } else {
    contexto.push(`- Pasta deste computador: ${rascunho.pasta ?? "—"}`);
  }

  const contagem = [erros.length ? plural(erros.length, "erro", "erros") : "", avisos.length ? plural(avisos.length, "aviso", "avisos") : ""]
    .filter(Boolean).join(" e ");
  const ordenadas = [...erros, ...avisos];

  const antesDeTerminar = [
    `- Rode \`portal-automacoes validar\` ${ondeRodar} até não sobrar nenhum erro.`,
    "- Se o automation.yaml declara testes de prontidão (testes.prontidao), rode `portal-automacoes prontidao`.",
  ];
  // Só quando a versão de mesmo número já não muda (assinada, enviada, executada): a que nada usou é substituída.
  if (relatorio.versao_existente && !relatorio.versao_existente.mesmo_conteudo && !relatorio.versao_existente.substituivel && versao) {
    const proxima = proximaVersao(versao);
    antesDeTerminar.push(`- A versão ${versao} já foi assinada, enviada ou executada e não muda mais: aumente o version do automation.yaml${proxima ? ` (por exemplo, para ${proxima})` : ""}.`);
  }

  const paraFechar = github
    ? [linhaDoPush(rascunho.tipo_de_referencia ?? "ramo", rascunho.referencia ?? ""), "- Responda com um resumo do que mudou."]
    : ["- Salve as mudanças na mesma pasta.", "- Responda com um resumo do que mudou."];

  return [
    `Corrija a automação "${nome}" para publicá-la no Portal de Automações da Biason.`,
    "",
    "Contexto",
    ...contexto,
    "",
    `O Portal conferiu ${github ? "esse commit" : "essa pasta"} e achou ${plural(ordenadas.length, "pendência", "pendências")}: ${contagem}. `
      + "Erro impede publicar; aviso não impede, mas deixa a automação fora do padrão.",
    "",
    erros.length ? "Pendências (os erros primeiro)" : "Pendências",
    ...ordenadas.map((p, i) => pendenciaNumerada(p, i + 1)),
    "",
    "Como corrigir",
    "- Siga o padrão de automação do Portal (use a skill portal-automacao, se você tiver).",
    ...(erros.length ? ["- Corrija todos os erros."] : []),
    "- Corrija os avisos que fizerem sentido e explique cada aviso que deixar como está.",
    ...REGRAS_DE_SEGURANCA,
    "",
    "Antes de terminar",
    ...antesDeTerminar,
    "",
    "Para fechar",
    ...paraFechar,
  ].join("\n");
}

/** O texto para quando o Portal não achou nenhum ``automation.yaml`` no commit: levar o repositório ao padrão. */
export function promptDeCriacao(r: RepositorioProcurado): string {
  return [
    `Leve o repositório ${r.repositorio} ao padrão de automação do Portal de Automações da Biason.`,
    "",
    "Contexto",
    `- Repositório no GitHub: ${r.repositorio}`,
    linhaDaReferencia(r.tipo, r.referencia, r.commit),
    "- O Portal procurou em todas as pastas desse commit e não achou nenhum automation.yaml. Sem ele, o Portal não sabe o que a automação é nem como rodá-la.",
    "",
    "O que fazer",
    "- Use a skill portal-automacao, se você tiver: ela cria o automation.yaml e a estrutura padrão (SDK portal_automacoes, etapas e testes sem o Portal).",
    "- Uma automação por repositório: ponha o automation.yaml na raiz.",
    ...REGRAS_DE_SEGURANCA,
    "",
    "Antes de terminar",
    "- Rode `portal-automacoes validar` na raiz do repositório até não sobrar nenhum erro.",
    "- Se o automation.yaml declarar testes de prontidão (testes.prontidao), rode `portal-automacoes prontidao`.",
    "",
    "Para fechar",
    linhaDoPush(r.tipo, r.referencia),
    "- Responda com um resumo do que mudou.",
  ].join("\n");
}
