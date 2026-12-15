import { expect, test } from "@playwright/test";

import { promptDeCorrecao, promptDeCriacao, proximaVersao } from "../src/lib/prompt-de-correcao";
import type { Pendencia, Rascunho, Relatorio } from "../src/lib/publicar";

/* O texto para corrigir com a IA, de Publicar automação (regras puras, sem navegador). */

const COMMIT = "c0ffee1234567890abcdef1234567890abcdef12";

const AVISO: Pendencia = { codigo: "RUNTIME_NAO_PUBLICADO", gravidade: "aviso", mensagem: "o runtime python 3.12 não está publicado em Runtimes",
  arquivo: "automation.yaml", linha: null, sugestao: "publique python 3.12 em Runtimes",
  impacto: "não impede publicar; a automação fica fora do padrão", corrigivel: false };
const ERRO: Pendencia = { codigo: "ENTRADA_INEXISTENTE", gravidade: "erro", mensagem: "o módulo robo_folha.cli do entrypoint não existe no pacote",
  arquivo: "automation.yaml", linha: 7, sugestao: "aponte entrypoint.module para um módulo que existe (ex.: robo_folha.main)",
  impacto: "impede publicar esta versão", corrigivel: false };

function relatorio(campos: Partial<Relatorio>): Relatorio {
  return { automacao: { id: "biason.robo-folha", name: "Robô da folha", version: "1.2.0" }, ok: false, erros: 1, avisos: 1,
    incluidos: { arquivos: 0, tamanho: 0, lista: [] }, excluidos: { arquivos: 0, tamanho: 0, lista: [] }, maiores: [], motivos: [], sensiveis: [],
    pendencias: [AVISO, ERRO], pacote: null, versao_existente: null, automacao_existente: null, ...campos };
}

function rascunho(campos: Partial<Rascunho>): Rascunho {
  return { id: "rpb_1", origem: "github", situacao: "com_pendencias", conexao: { id: 3, nome: "Biason" }, repositorio: "biason/robo-folha",
    referencia: "main", tipo_de_referencia: "ramo", commit: COMMIT, caminho: "", pasta: null, chave: "biason.robo-folha", versao: "1.2.0",
    relatorio: relatorio({}), envio: { tamanho: null, sha256: null, recebido: 0 }, automation_version_id: null, erro: null,
    criado_em: "2026-12-10T12:00:00Z", expira_em: "2026-12-11T12:00:00Z", ...campos };
}

test("o texto inteiro: contexto, os erros primeiro, como corrigir, conferir, subir a versão e mandar ao mesmo ramo", () => {
  const texto = promptDeCorrecao(rascunho({ relatorio: relatorio({ versao_existente: { id: 40, mesmo_conteudo: false, substituivel: false, usada: "assinada" } }) }));
  expect(texto).toBe([
    'Corrija a automação "Robô da folha" para publicá-la no Portal de Automações da Biason.',
    "",
    "Contexto",
    "- Automação: Robô da folha (chave biason.robo-folha), versão 1.2.0",
    "- Repositório no GitHub: biason/robo-folha",
    "- Ramo: main (commit c0ffee1)",
    "- Pasta da automação: raiz do repositório",
    "",
    "O Portal conferiu esse commit e achou 2 pendências: 1 erro e 1 aviso. Erro impede publicar; aviso não impede, mas deixa a automação fora do padrão.",
    "",
    "Pendências (os erros primeiro)",
    "1. [ERRO] ENTRADA_INEXISTENTE — automation.yaml:7",
    "   O módulo robo_folha.cli do entrypoint não existe no pacote.",
    "   Impacto: impede publicar esta versão.",
    "   Como resolver: aponte entrypoint.module para um módulo que existe (ex.: robo_folha.main).",
    "2. [AVISO] RUNTIME_NAO_PUBLICADO — automation.yaml",
    "   O runtime python 3.12 não está publicado em Runtimes.",
    "   Impacto: não impede publicar; a automação fica fora do padrão.",
    "   Como resolver: publique python 3.12 em Runtimes.",
    "",
    "Como corrigir",
    "- Siga o padrão de automação do Portal (use a skill portal-automacao, se você tiver).",
    "- Corrija todos os erros.",
    "- Corrija os avisos que fizerem sentido e explique cada aviso que deixar como está.",
    "- Nunca ponha senha, token ou dado de cliente no repositório: os segredos vêm do Portal (a.segredo).",
    "- Mantenha os testes seguros: nenhum teste faz operação real e irreversível (enviar, transmitir, apagar, pagar).",
    "",
    "Antes de terminar",
    "- Rode `portal-automacoes validar` na raiz do repositório até não sobrar nenhum erro.",
    "- Se o automation.yaml declara testes de prontidão (testes.prontidao), rode `portal-automacoes prontidao`.",
    "- A versão 1.2.0 já foi assinada, enviada ou executada e não muda mais: aumente o version do automation.yaml (por exemplo, para 1.2.1).",
    "",
    "Para fechar",
    "- Faça o commit e o push no mesmo ramo (main).",
    "- Responda com um resumo do que mudou.",
  ].join("\n"));
});

test("pasta no repositório, tag, só avisos e versão nova: o texto muda junto", () => {
  const texto = promptDeCorrecao(rascunho({ caminho: "robos/folha", tipo_de_referencia: "tag", referencia: "v1.2.0",
    relatorio: relatorio({ erros: 0, pendencias: [AVISO] }) })) ?? "";
  expect(texto).toContain("- Tag: v1.2.0 (commit c0ffee1)");
  expect(texto).toContain("- Pasta da automação: robos/folha");
  expect(texto).toContain("achou 1 pendência: 1 aviso.");
  expect(texto).toContain("Pendências\n1. [AVISO] RUNTIME_NAO_PUBLICADO");
  expect(texto).not.toContain("Corrija todos os erros.");
  expect(texto).toContain("- Rode `portal-automacoes validar` na pasta da automação (robos/folha) até não sobrar nenhum erro.");
  expect(texto).not.toContain("já está no catálogo");  // versão nova: nada a subir
  expect(texto).toContain("- Faça o commit e o push no ramo de onde saiu a tag v1.2.0.");

  const doCommit = promptDeCorrecao(rascunho({ tipo_de_referencia: "commit", referencia: COMMIT })) ?? "";
  expect(doCommit).toContain(`- Commit: ${COMMIT}`);
  expect(doCommit).toContain("- Faça o commit e o push no ramo de onde saiu o commit c0ffee1.");
});

test("pasta deste PC, sem pendência e sem relatório", () => {
  const daPasta = promptDeCorrecao(rascunho({ origem: "pasta", pasta: "robo-ponto", repositorio: null, referencia: null, tipo_de_referencia: null,
    commit: null, caminho: null })) ?? "";
  expect(daPasta).toContain("- Pasta deste computador: robo-ponto");
  expect(daPasta).toContain("O Portal conferiu essa pasta");
  expect(daPasta).not.toContain("GitHub");
  expect(daPasta).toContain("- Salve as mudanças na mesma pasta.");
  expect(promptDeCorrecao(rascunho({ relatorio: relatorio({ pendencias: [] }) }))).toBeNull();
  expect(promptDeCorrecao(rascunho({ relatorio: null }))).toBeNull();
});

test("próxima versão e o texto para criar o automation.yaml", () => {
  expect([proximaVersao("1.2.0"), proximaVersao("2.0.9"), proximaVersao("1.2"), proximaVersao("1.2.0-pasta.3"), proximaVersao(null)])
    .toEqual(["1.2.1", "2.0.10", null, null, null]);
  expect(promptDeCriacao({ repositorio: "biason/robo-novo", referencia: "main", tipo: "ramo", commit: COMMIT })).toBe([
    "Leve o repositório biason/robo-novo ao padrão de automação do Portal de Automações da Biason.",
    "",
    "Contexto",
    "- Repositório no GitHub: biason/robo-novo",
    "- Ramo: main (commit c0ffee1)",
    "- O Portal procurou em todas as pastas desse commit e não achou nenhum automation.yaml. Sem ele, o Portal não sabe o que a automação é nem como rodá-la.",
    "",
    "O que fazer",
    "- Use a skill portal-automacao, se você tiver: ela cria o automation.yaml e a estrutura padrão (SDK portal_automacoes, etapas e testes sem o Portal).",
    "- Uma automação por repositório: ponha o automation.yaml na raiz.",
    "- Nunca ponha senha, token ou dado de cliente no repositório: os segredos vêm do Portal (a.segredo).",
    "- Mantenha os testes seguros: nenhum teste faz operação real e irreversível (enviar, transmitir, apagar, pagar).",
    "",
    "Antes de terminar",
    "- Rode `portal-automacoes validar` na raiz do repositório até não sobrar nenhum erro.",
    "- Se o automation.yaml declarar testes de prontidão (testes.prontidao), rode `portal-automacoes prontidao`.",
    "",
    "Para fechar",
    "- Faça o commit e o push no mesmo ramo (main).",
    "- Responda com um resumo do que mudou.",
  ].join("\n"));
});
