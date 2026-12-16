import { createHash } from "node:crypto";
import { mkdirSync, statSync, writeFileSync } from "node:fs";
import path from "node:path";
import { crc32 as crc32DoNode } from "node:zlib";

import { expect, test, type Page, type Request } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";
import { crc32, montarZip, Sha256, sha256DoBlob } from "../src/lib/zip-sem-compressao";

/*
 * Publicar automação (Fase 2, 09/12/2026; assistente do GitHub em 10/12/2026). A API é simulada aqui: conexões com o
 * GitHub por token, o assistente do GitHub (conexão, repositório, ramo, automações do commit, conferência de uma ou de
 * várias, troca entre os rascunhos do lote, texto para a IA, preparar de novo, publicar e esperar a assinatura) e a
 * pasta local (lista somada, textos de regra, ZIP sem compressão enviado em partes, 409 para continuar, falha e nova
 * tentativa, recarregar e retomar).
 */

const TELAS = "test-results/telas/publicar";
mkdirSync(TELAS, { recursive: true });
const MB = 1024 * 1024;
const COMMIT = "c0ffee1234567890abcdef1234567890abcdef12";
const SHA_DO_PACOTE = "5e1f0c2b7a3d4c6e8f0a1b2c3d4e5f60718293a4b5c6d7e8f9a0b1c2d3e4f5a6";
const TOKEN_GITHUB = "github_pat_11ABCDEFG0123456789_abcdefghijklmnopqrstuvwxyz0123456789ABCDEFGHIJKLMNOPQRSTUV";

type Pedido = { metodo: string; caminho: string; busca: string; corpo: unknown; cabecalhos: Record<string, string> };
type Rota = (r: Request, caminho: string, corpo: unknown) => unknown | undefined | Promise<unknown>;
type Resposta = { status: number; corpo: unknown };

const em = (dias: number) => new Date(Date.now() + dias * 86_400_000).toISOString();
const resposta = (corpo: unknown, status = 200): Resposta => ({ status, corpo });
const recusa = (mensagem: string, status = 422): Resposta => ({ status, corpo: { error: { message: mensagem, code: "TESTE" } } });

/** Login, socket fechado e a API simulada: ``rotas`` responde o que o teste quer; o resto cai no padrão. */
async function preparar(page: Page, rotas: Rota) {
  const erros: string[] = [];
  const pedidos: Pedido[] = [];
  // O navegador loga cada 4xx/503 simulado como erro de recurso: esses são esperados.
  page.on("console", (m) => m.type() === "error" && !/status of (4\d\d|503)/.test(m.text()) && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(() => {
    try {
      window.localStorage.setItem("portal_token", "token-de-teste");
      window.localStorage.setItem("portal_theme", "light");
    } catch { /* about:blank */ }
  });
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const r = route.request();
    const url = new URL(r.url());
    const caminho = url.pathname.replace("/api/v1", "");
    let corpo: unknown = null;
    if (r.method() !== "PUT" || !caminho.endsWith("/envio")) {
      try { corpo = r.postData() ? JSON.parse(r.postData()!) : null; } catch { corpo = r.postData(); }
    }
    pedidos.push({ metodo: r.method(), caminho, busca: url.search, corpo, cabecalhos: await r.allHeaders() });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    const daRota = await rotas(r, caminho, corpo);
    if (daRota !== undefined) {
      const { status, corpo: saida } = daRota as Resposta;
      if (status === 204) return route.fulfill({ status: 204 });
      return json(saida, status);
    }
    if (caminho === "/auth/me") return json({ id: 1, email: "ti@teste.invalid", name: "TI Biason", permissions: [], role: "admin", rbac_permissions: [] });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/painel") return json({ gerado_em: new Date().toISOString(), central: false, maquinas: [], aguardando: { fila: [], perdidos: [] },
      fila: { esperando: 0, perdidos: 0, termina_em: null, sem_previsao: 0 }, execucoes: [] });
    if (caminho === "/fila") return json({ gerado_em: new Date().toISOString(), jobs: [], perdidos: [], maquinas: [] });
    if (caminho === "/painel/recentes") return json({ maquinas: [], automacoes: [] });
    if (caminho === "/painel/executaveis") return json({ automacoes: [] });
    if (caminho === "/categories") return json([{ id: 1, name: "Folha", slug: "folha", is_active: true }, { id: 2, name: "Fiscal", slug: "fiscal", is_active: true }]);
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    if (caminho === "/auth/opcoes") return json({ microsoft: false });
    return json([]);
  });
  return { erros, pedidos };
}

async function abrir(page: Page, rota: string) {
  await page.goto(rota);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

function conexao(campos: Record<string, unknown>) {
  return { id: 3, auth_kind: "token", installation_id: null, nome: "Automações da Biason", account_login: "biason", account_type: "Organization",
    connected_at: em(-30), suspended_at: null, token_expira_em: em(200), validada_em: new Date(Date.now() - 5 * 60_000).toISOString(),
    validacao: "ok", validacao_mensagem: "3 repositório(s) com acesso.", situacao: "ativa", projetos_vinculados: 0, ...campos };
}

// -- Configurações › Integrações ----------------------------------------------------------------------------------------

test("Integrações: conectar com token (o clássico é recusado), validade, trocar o token e desativar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const conexoes: Array<Record<string, unknown>> = [
    conexao({ id: 3, nome: "Biason (organização)", token_expira_em: em(10), situacao: "vence_em_breve", projetos_vinculados: 2 }),
    conexao({ id: 5, auth_kind: "oauth", nome: null, account_login: "diego-biason", account_type: "User", token_expira_em: null, validada_em: null,
      validacao: null, validacao_mensagem: null }),
  ];
  let trocas = 0;
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    const c = corpo as Record<string, string> | null;
    if (caminho === "/integrations/github" && r.method() === "GET") return resposta(conexoes);
    if (caminho === "/integrations/github/oauth") return resposta({ configurado: true, origem: "servidor", client_id: "Ov23liTeste" });
    if (caminho === "/integrations/github/token") {
      if (c?.token.startsWith("ghp_")) return recusa("Este é um token clássico, que dá acesso a todos os seus repositórios. Crie um token fine-grained.");
      const nova = conexao({ id: 9, nome: c?.nome, account_login: "biason-ti", account_type: "User", token_expira_em: em(90) });
      conexoes.push(nova);
      return resposta(nova, 201);
    }
    if (caminho === "/integrations/github/3/token") {
      trocas += 1;
      if (trocas === 1) return recusa("O token novo é da conta outra-conta, e esta conexão é da conta biason: crie o token na mesma conta.");
      conexoes[0] = { ...conexoes[0], token_expira_em: em(180), situacao: "ativa" };
      return resposta(conexoes[0]);
    }
    if (caminho === "/integrations/github/3/desativar") {
      conexoes[0] = { ...conexoes[0], situacao: "desativada", suspended_at: new Date().toISOString() };
      return resposta(conexoes[0]);
    }
    return undefined;
  });
  await abrir(page, "/settings/integrations");

  const linha = page.getByTestId("conexao-3");
  await expect(linha.getByTestId("situacao-da-conexao")).toHaveText("Vence em breve");
  await expect(linha.getByTestId("validade")).toContainText("vence em 10 dias");
  await expect(linha.getByTestId("conferencia")).toContainText("Conferida há 5 min: 3 repositório(s) com acesso.");
  await expect(linha.getByTestId("usam")).toContainText("2 automações usam · para parar, desative em vez de apagar");
  await expect(linha.getByRole("button", { name: /Apagar/ })).toHaveCount(0);  // em uso: só desativar
  await expect(linha).toContainText("Organização biason · Token");
  await expect(page.getByTestId("conexao-5")).toContainText("Pelo código");
  await expect(page.getByTestId("conexao-5").getByRole("button", { name: "Trocar token" })).toHaveCount(0);
  await expect(page.getByTestId("conectar-pelo-codigo")).toHaveText(/Conectar pelo código \(conta pessoal\)/);
  await page.screenshot({ path: `${TELAS}/integracoes-1440.png`, fullPage: true, animations: "disabled" });

  // Conectar com token: o passo a passo do GitHub e o formulário.
  await page.getByTestId("conectar-com-token").click();
  const form = page.getByTestId("github-token-form");
  await expect(form.getByRole("link", { name: "github.com/settings/personal-access-tokens/new" })).toHaveAttribute("href",
    "https://github.com/settings/personal-access-tokens/new");
  await expect(form).toContainText("Only select repositories");
  await expect(form).toContainText("Contents: Read-only");
  await expect(form.getByLabel("Token")).toHaveAttribute("type", "password");
  await form.getByLabel("Nome").fill("Robôs do TI");
  await form.getByLabel("Token").fill("ghp_classico0123456789abcdefghijklmnopqrs");
  await form.getByRole("button", { name: "Conectar" }).click();
  await expect(form.getByRole("alert")).toContainText("Este é um token clássico");
  await form.getByLabel("Token").fill(TOKEN_GITHUB);
  await page.screenshot({ path: `${TELAS}/conectar-com-token-1440.png`, animations: "disabled" });
  await form.getByRole("button", { name: "Conectar" }).click();
  await expect(page.getByTestId("conexao-9")).toContainText("Robôs do TI");
  await expect(page.getByTestId("conexao-9").getByRole("button", { name: "Apagar Robôs do TI" })).toBeVisible();
  const criacoes = pedidos.filter((p) => p.caminho === "/integrations/github/token");
  expect(criacoes.map((p) => p.corpo)).toEqual([
    { nome: "Robôs do TI", token: "ghp_classico0123456789abcdefghijklmnopqrs" }, { nome: "Robôs do TI", token: TOKEN_GITHUB }]);

  // Trocar o token: de outra conta é recusado (a janela mostra o motivo); da mesma conta, troca.
  await linha.getByRole("button", { name: "Trocar token" }).click();
  const janela = page.getByTestId("trocar-token");
  await expect(janela).toContainText("mesma conta do GitHub (biason)");
  await janela.getByLabel("Token novo").fill(`${TOKEN_GITHUB}OUTRA`);
  await page.getByTestId("confirmar-troca").click();
  await expect(janela.getByRole("alert")).toContainText("O token novo é da conta outra-conta");
  await janela.getByLabel("Token novo").fill(TOKEN_GITHUB);
  await page.getByTestId("confirmar-troca").click();
  await expect(page.getByText("Token trocado")).toBeVisible();
  await expect(linha.getByTestId("situacao-da-conexao")).toHaveText("Ativa");
  expect(pedidos.filter((p) => p.caminho === "/integrations/github/3/token" && p.metodo === "PUT").at(-1)?.corpo).toEqual({ token: TOKEN_GITHUB });

  // Desativar: a janela diz o que acontece antes.
  await linha.getByRole("button", { name: "Desativar" }).click();
  await expect(page.getByRole("dialog")).toContainText("não dá para preparar versões novas por ela");
  await expect(page.getByRole("dialog")).toContainText("2 automações usam esta conexão");
  await page.getByTestId("confirmar-desativar").click();
  await expect(linha.getByTestId("situacao-da-conexao")).toHaveText("Desativada");
  await expect(linha.getByRole("button", { name: "Reativar" })).toBeVisible();
  await expect(linha.getByRole("button", { name: "Testar" })).toHaveCount(0);

  // O token nunca vai para o endereço nem fica no navegador.
  expect(pedidos.every((p) => !p.busca.includes("github_pat_") && !p.caminho.includes("github_pat_"))).toBe(true);
  const guardado = await page.evaluate(() => JSON.stringify({ ...window.localStorage }));
  expect(guardado).not.toContain("github_pat_");
  expect(erros).toEqual([]);
});

// -- Publicar do GitHub -------------------------------------------------------------------------------------------------

const RELATORIO_GITHUB = {
  automacao: { id: "biason.robo-folha", name: "Robô da folha", version: "1.2.0" }, ok: false, erros: 1, avisos: 1,
  incluidos: { arquivos: 3, tamanho: 5300, lista: [
    { caminho: "automation.yaml", tamanho: 800, trazido_por: null },
    { caminho: "dados/modelo.xlsx", tamanho: 500, trazido_por: "dados/modelo.xlsx" },
    { caminho: "robo_folha/main.py", tamanho: 4000, trazido_por: null }] },
  excluidos: { arquivos: 4, tamanho: 3000, lista: [
    { caminho: ".env", arquivos: 1, tamanho: 20, origem: "seguranca", motivo: "variáveis de ambiente costumam ter senhas", regra: ".env",
      onde: "regra de segurança", sensivel: true },
    { caminho: "tests/", arquivos: 3, tamanho: 2980, origem: "padrao", motivo: "testes do desenvolvimento (não rodam nas máquinas)", regra: "tests/",
      onde: "padrão do Portal", sensivel: false }] },
  maiores: [{ caminho: "robo_folha/main.py", tamanho: 4000 }, { caminho: "automation.yaml", tamanho: 800 }, { caminho: "dados/modelo.xlsx", tamanho: 500 }],
  motivos: [
    { origem: "padrao", motivo: "testes do desenvolvimento (não rodam nas máquinas)", arquivos: 3, tamanho: 2980, exemplos: ["tests/"] },
    { origem: "seguranca", motivo: "variáveis de ambiente costumam ter senhas", arquivos: 1, tamanho: 20, exemplos: [".env"] }],
  sensiveis: [{ caminho: ".env", arquivos: 1, tamanho: 20, origem: "seguranca", motivo: "variáveis de ambiente costumam ter senhas", regra: ".env",
    onde: "regra de segurança", sensivel: true }],
  pendencias: [
    { codigo: "RUNTIME_NAO_PUBLICADO", gravidade: "aviso", mensagem: "o runtime python 3.12 não está publicado em Runtimes", arquivo: "automation.yaml",
      linha: null, sugestao: "publique python 3.12 em Runtimes", impacto: "não impede publicar; a automação fica fora do padrão", corrigivel: false },
    { codigo: "ENTRADA_INEXISTENTE", gravidade: "erro", mensagem: "o módulo robo_folha.cli do entrypoint não existe no pacote", arquivo: "automation.yaml",
      linha: 7, sugestao: "aponte entrypoint.module para um módulo que existe (ex.: robo_folha.main)", impacto: "impede publicar esta versão", corrigivel: false }],
  pacote: null, versao_existente: null, automacao_existente: null,
  requisitos: {
    formato: "biason-requisitos/1",
    python: { usa: true, exata: "3.12.10", dependencias: 4 },
    segredos: [{ chave: "dominio", campos: ["usuario", "senha", "banco"], declarado: true, obrigatorio: true },
      { chave: "smtp", campos: ["senha"], declarado: false, obrigatorio: false }],
    variaveis: [
      { nome: "AMBIENTE", sensivel: false, obrigatorio: true, descricao: null, no_codigo: true, fornecida_por: null, na_execucao: true },
      { nome: "DOMINIO_DB_USER", sensivel: false, obrigatorio: true, descricao: null, no_codigo: true, fornecida_por: { dominio: "usuario" }, na_execucao: true },
      { nome: "GRAVAR_TELA", sensivel: false, obrigatorio: false, descricao: null, no_codigo: true, fornecida_por: null, na_execucao: false }],
    configuracao: [{ chave: "competencia", rotulo: "Competência", obrigatorio: true }],
    programas: [{ id: "dominio-contabil", versao: null }], acessos: [],
    divergencias: [
      { codigo: "SEGREDO_NAO_DECLARADO", gravidade: "aviso", nome: "smtp", mensagem: "o código lê o segredo 'smtp', que não está em segredos: do automation.yaml" },
      { codigo: "VARIAVEL_FORA_DA_EXECUCAO", gravidade: "info", nome: "GRAVAR_TELA", mensagem: "GRAVAR_TELA só é lida em ferramentas" }],
  },
};

function rascunho(campos: Record<string, unknown>) {
  return { id: "rpb_g1", origem: "github", situacao: "com_pendencias", conexao: { id: 3, nome: "Automações da Biason" }, repositorio: "biason/robo-folha",
    referencia: "main", tipo_de_referencia: "ramo", commit: COMMIT, pasta: null, chave: "biason.robo-folha", versao: "1.2.0", relatorio: RELATORIO_GITHUB,
    envio: { tamanho: null, sha256: null, recebido: 0 }, automation_version_id: null, erro: null, criado_em: new Date().toISOString(), expira_em: em(1),
    ...campos };
}

/** Nove repositórios: a lista ganha a busca. */
const REPOS = ["robo-folha", "robo-ponto", "robos", "conferencia-fiscal", "sped", "reinf", "dctf", "nfse", "esocial"].map((nome, i) => ({
  id: 70 + i, owner: "biason", name: nome, full_name: `biason/${nome}`, default_branch: "main", private: i % 2 === 0 }));

/** ``GET /publicacao/automacoes/{id}`` com a versão ``versaoId`` no estado pedido. */
function publicacaoDaAutomacao(versaoId: number, estado: "aguardando" | "assinada") {
  return { configurada: false, assinar_no_pc: true, raiz_criada: true, declaracao_valida: true, declaracao_codigo: null, pode_publicar: true,
    versoes: { [versaoId]: { estado, pode_assinar: true, assinada_em: estado === "assinada" ? "2026-12-10T14:32:00Z" : null, key_id: null,
      hash_do_manifesto: null } } };
}

/** Depois de publicar, o assistente lê os requisitos e os dados da automação (aqui, sem variáveis nem persistência). */
function configuracaoVazia(caminho: string, id: number, versaoId: number, versao: string): Resposta | undefined {
  if (caminho === `/automations/${id}/requisitos`) return resposta({ automacao: { id, nome: "Robô" }, versao: { id: versaoId, versao },
    analisada: true, erro_da_analise: null, python: null, execucao: null, programas: [], acessos: [],
    plano: { formato: "biason-variaveis/1", variaveis: [], segredos: [], divergencias: [] }, segredos: {}, faltando: [], pronto: true,
    maquinas: [], decisoes: {}, versao_anterior: null, novidades: [] });
  if (caminho === `/automations/${id}/dados`) return resposta({ automacao: { id, nome: "Robô" }, versao: { id: versaoId, versao },
    declaracao: null, conjunto: null, maquinas: [], operacoes: [], backups: [], pendencias: [] });
  return undefined;
}

const AUTOMACAO_7 = { id: 7, name: "Robô do ponto", slug: "robo-ponto", key: "biason.robo-ponto", category_id: 1, executor_type: "agent",
  default_priority: "normal", timeout_seconds: 3600, max_retries: 0, is_active: true, status: "active", description: null };

test("Publicar do GitHub: uma automação no repositório vai direto ao relatório; texto para a IA, preparar de novo, publicar e assinar", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  let preparos = 0;
  let leiturasDaAssinatura = 0;
  let chaveDeclarada = false;
  let assinou = false;
  const pronto = rascunho({ id: "rpb_g2", situacao: "pronto", caminho: "", relatorio: { ...RELATORIO_GITHUB, ok: true, erros: 0,
    pendencias: [RELATORIO_GITHUB.pendencias[0]], pacote: { sha256: SHA_DO_PACOTE, tamanho: 2400, arquivos: 3, conteudo_sha256: SHA_DO_PACOTE } } });
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    if (caminho === "/automations" && r.method() === "GET") return resposta([]);
    if (caminho === "/integrations/github") return resposta([conexao({}), conexao({ id: 4, nome: "Antiga", situacao: "desativada", suspended_at: em(-1) })]);
    if (caminho === "/integrations/github/3/repositories") return resposta(REPOS);
    if (caminho === "/integrations/github/3/repositories/biason/robo-folha/branches") return resposta(["dev", "main"]);
    if (caminho === "/integrations/github/3/repositories/biason/robo-folha/tags") return resposta([{ nome: "v1.2.0", commit: COMMIT }]);
    if (caminho === "/publicacao/rascunhos/github/automacoes") return resposta({ commit: COMMIT, truncado: false, automacoes: [
      { caminho: "", chave: "biason.robo-folha", nome: "Robô da folha", versao: "1.2.0", erro: null, automacao_existente: null }] });
    if (caminho === "/publicacao/rascunhos/github") {
      preparos += 1;
      return resposta(preparos === 1 ? rascunho({ caminho: "" }) : pronto, 201);
    }
    if (caminho === "/publicacao/rascunhos/rpb_g1" && r.method() === "DELETE") return resposta(null, 204);
    if (caminho === "/publicacao/rascunhos/rpb_g2/publicar") {
      if (!(corpo as { category_id?: number } | null)?.category_id) return recusa("Escolha a categoria da automação nova.");
      return resposta({ automation_version_id: 55, automation_id: 9, ja_existia: false });
    }
    const configuracao = configuracaoVazia(caminho, 9, 55, "1.2.0");
    if (configuracao) return configuracao;
    if (caminho === "/distribuicoes/previa") return recusa("sem máquinas neste teste", 404);
    if (caminho === "/publicacao/automacoes/9") {
      leiturasDaAssinatura += 1;
      return resposta({ ...publicacaoDaAutomacao(55, assinou ? "assinada" : "aguardando"), assinar_no_portal: chaveDeclarada,
        impedimento_no_portal: chaveDeclarada ? null : "chave_fora_da_declaracao" });
    }
    if (caminho === "/publicacao/versoes/55/pedido-no-pc") {
      return resposta({ pedido: "pas_do_assistente", expira_em: em(3600), versao_id: 55, automacao: "Robô da folha",
        tipo: "automacao", chave: "biason.robo-folha", versao: "1.2.0", versao_minima: "0.0.0", commit: COMMIT,
        pacote: { sha256: SHA_DO_PACOTE, tamanho: 2400 }, arquivos: 3, hash_do_manifesto: SHA_DO_PACOTE,
        chaves_declaradas: ["abc123"], declaracao: 1, manifesto: {} }, 201);
    }
    if (caminho === "/publicacao/assinar-no-portal") {
      expect(corpo).toMatchObject({ versoes: [55], pedidos: { "55": "pas_do_assistente" } });
      if ((corpo as { senha: string }).senha !== "senha-da-chave-do-teste") return recusa("Senha incorreta.", 422);
      assinou = true;
      return resposta({ key_id: "abc123", assinadas: 1, recusadas: 0, versoes: [{ versao_id: 55, situacao: "assinada" }] });
    }
    return undefined;
  });

  // Nova automação: um caminho só para o GitHub (o assistente), a pasta e a instalada; o ZIP no pé.
  await abrir(page, "/automations");
  await page.getByRole("button", { name: /Nova automação/ }).first().click();
  const escolha = page.getByTestId("nova-do-github");
  await expect(escolha).toContainText("Recomendado");
  await expect(page.getByRole("dialog")).not.toContainText("Importar do GitHub");
  await page.screenshot({ path: `${TELAS}/nova-automacao-escolha-1920.png`, animations: "disabled" });
  await escolha.click();
  await expect(page).toHaveURL(/\/automations\/publicar$/);

  // Conexão: uma só ativa (a desativada não conta), então segue sozinho. Nove repositórios: a lista ganha a busca.
  const passos = page.getByTestId("passos");
  await expect(passos.locator("li")).toHaveText([/Repositório · Projeto/, /Análise/, /ENV e segredos/, /Dados/, /Assinar e instalar/]);
  await expect(passos.locator("li").nth(1)).toHaveAttribute("data-estado", "falta");
  await expect(passos.locator("[aria-current=step]")).toContainText("Repositório");
  const assistente = page.getByTestId("origem-github");
  await expect(assistente.getByTestId("repositorio")).toHaveCount(9);
  await expect(assistente.getByTestId("repositorio").first()).toContainText("privado");
  await assistente.getByLabel("Buscar repositório").fill("folha");
  await expect(assistente.getByTestId("repositorio")).toHaveCount(1);
  await page.screenshot({ path: `${TELAS}/github-repositorio-1920.png`, animations: "disabled" });
  await assistente.getByTestId("repositorio").click();

  // Clicou no repositório: o ramo padrão já vem escolhido e o Portal procura as automações na hora, sem outro clique.
  await expect(passos.locator("[aria-current=step]")).toContainText("Repositório · Automações");
  await expect(assistente.getByLabel("Ramo")).toHaveValue("main");
  const achada = assistente.getByTestId("automacao-achada");
  await expect(achada).toHaveCount(1);
  await expect(achada.getByRole("checkbox")).toBeChecked();  // uma só: já vem marcada
  await expect(page.getByTestId("conferir-automacoes")).toHaveText(/Conferir Robô da folha$/);
  // Tag e commit: ao lado do ramo. A tag procura de novo; o commit só com o hash completo (e o resultado antigo sai).
  await assistente.getByTestId("usar-tag").click();
  await expect(assistente.getByLabel("Tag")).toHaveValue("v1.2.0");
  await expect.poll(() => pedidos.filter((p) => p.caminho === "/publicacao/rascunhos/github/automacoes").length).toBe(2);
  await assistente.getByTestId("usar-commit").click();
  await assistente.getByLabel("Commit").fill("c0ffee12");
  await expect(assistente).toContainText("Use o hash completo do commit");
  await expect(page.getByTestId("conferir-automacoes")).toHaveCount(0);
  // De volta ao ramo: o que a sessão já leu volta na hora, sem perguntar de novo ao Portal.
  await assistente.getByTestId("usar-ramo").click();
  await expect(assistente.getByLabel("Ramo")).toHaveValue("main");
  await expect(page.getByTestId("conferir-automacoes")).toBeEnabled();
  expect(pedidos.filter((p) => p.caminho === "/publicacao/rascunhos/github/automacoes")).toHaveLength(2);
  await page.screenshot({ path: `${TELAS}/github-ramo-1920.png`, animations: "disabled" });
  await page.getByTestId("conferir-automacoes").click();

  // Uma automação só no commit: sem escolha, vai direto ao relatório, presa ao commit lido.
  await expect(page).toHaveURL(/\?rascunho=rpb_g1$/);
  expect(pedidos.find((p) => p.caminho === "/publicacao/rascunhos/github/automacoes")?.corpo).toEqual(
    { conexao_id: 3, dono: "biason", repositorio: "robo-folha", referencia: "main", tipo: "ramo" });
  await expect(page.getByTestId("lote")).toHaveCount(0);
  await expect(passos.locator("[aria-current=step]")).toContainText("Análise");

  // Relatório com pendências: o erro primeiro, com onde, impacto e como resolver; sensíveis à parte.
  const relatorio = page.getByTestId("relatorio");
  await expect(relatorio.getByTestId("situacao-do-rascunho")).toHaveText("Com pendências");
  await expect(relatorio).toContainText(`GitHub · biason/robo-folha @ main (ramo) · commit ${COMMIT.slice(0, 7)}`);
  await expect(relatorio).not.toContainText("· pasta");
  await expect(relatorio.getByTestId("resumo-entram")).toContainText("3 arquivos");
  await expect(relatorio.getByTestId("resumo-fora")).toContainText("4 arquivos");
  await expect(relatorio.getByTestId("resumo-pacote")).toContainText("Não montado");
  const pendencias = relatorio.getByTestId("pendencia");
  await expect(pendencias).toHaveCount(2);
  // O veredito no alto e o índice com a contagem de cada seção; nos passos, a Análise marcada com erro.
  await expect(relatorio.getByTestId("veredito")).toContainText("1 pendência impede publicar");
  await expect(relatorio.getByTestId("veredito")).toHaveAttribute("data-tom", "destructive");
  await expect(relatorio.getByTestId("indice-da-analise")).toContainText("Impedem publicar1");
  await expect(relatorio.getByTestId("indice-da-analise")).toContainText("Alertas1");
  await expect(passos.locator("li").nth(1)).toHaveAttribute("data-estado", "erro");
  // O que a máquina vai precisar (Agent 0.5.0): da análise do SDK; o que só ferramentas leem e o "info" não aparecem.
  const requisitos = relatorio.getByTestId("requisitos-do-rascunho");
  await expect(requisitos.getByTestId("req-python")).toContainText("Python 3.12.10 · 4 dependências");
  await expect(requisitos.getByTestId("req-segredos")).toContainText("dominio (usuario, senha, banco)smtp (senha) · opcional");
  await expect(requisitos.getByTestId("req-variaveis")).toContainText("AMBIENTEDOMINIO_DB_USER vêm dos segredos acima.");
  await expect(requisitos.getByTestId("req-variaveis")).not.toContainText("GRAVAR_TELA");
  await expect(requisitos.getByTestId("req-configuracao")).toContainText("Competência");
  await expect(requisitos.getByTestId("req-programas")).toContainText("dominio-contabil");
  await expect(requisitos.getByTestId("req-divergencias").locator("li")).toHaveCount(1);
  await expect(requisitos.getByTestId("req-divergencias")).toContainText("Aviso O código lê o segredo 'smtp'");
  await expect(pendencias.first()).toContainText("Erro");
  await expect(pendencias.first()).toContainText("ENTRADA_INEXISTENTE");
  await expect(pendencias.first()).toContainText("automation.yaml:7");
  await expect(pendencias.first()).toContainText("O módulo robo_folha.cli do entrypoint não existe no pacote");
  await expect(pendencias.first()).toContainText("Impede publicar esta versão.");
  await expect(pendencias.first()).toContainText("Como resolver: aponte entrypoint.module");
  await expect(pendencias.nth(1)).toContainText("Aviso");
  await expect(relatorio.getByTestId("sensiveis")).toContainText(".env");
  await expect(relatorio.getByTestId("motivos")).toContainText("Padrão do Portal");
  await expect(relatorio.getByTestId("motivos")).toContainText("Segurança");
  await relatorio.getByTestId("lista-dos-incluidos").locator("summary").click();
  await expect(relatorio.getByTestId("lista-dos-incluidos")).toContainText("trazido por dados/modelo.xlsx");
  await expect(page.getByTestId("publicar-versao")).toHaveCount(0);

  // O texto para a IA, no fim do relatório: o contexto e todas as pendências, os erros primeiro.
  const ia = page.getByTestId("texto-para-a-ia");
  const texto = ia.getByTestId("texto-do-prompt");
  await expect(texto).toContainText('Corrija a automação "Robô da folha" para publicá-la no Portal de Automações da Biason.');
  await expect(texto).toContainText("- Repositório no GitHub: biason/robo-folha");
  await expect(texto).toContainText(`- Ramo: main (commit ${COMMIT.slice(0, 7)})`);
  await expect(texto).toContainText("- Pasta da automação: raiz do repositório");
  await expect(texto).toContainText("1. [ERRO] ENTRADA_INEXISTENTE — automation.yaml:7");
  await expect(texto).toContainText("2. [AVISO] RUNTIME_NAO_PUBLICADO — automation.yaml");
  await expect(texto).toContainText("Como resolver: aponte entrypoint.module para um módulo que existe (ex.: robo_folha.main).");
  await expect(texto).toContainText("portal-automacoes validar");
  await expect(texto).toContainText("- Faça o commit e o push no mesmo ramo (main).");
  await expect(ia).toContainText("Depois do push, clique em Preparar de novo.");
  await expect(page.getByTestId("ir-para-texto-da-ia")).toHaveAttribute("href", "#texto-para-a-ia");
  await ia.getByTestId("copiar-texto-para-a-ia").click();
  await expect(ia.getByTestId("copiar-texto-para-a-ia")).toHaveText("Copiado");
  // O Windows devolve a área de transferência com \r\n: o texto é o mesmo.
  const copiado = (await page.evaluate(() => navigator.clipboard.readText())).replace(/\r\n/g, "\n");
  expect(copiado).toBe(await texto.textContent());
  expect(copiado.indexOf("[ERRO]")).toBeLessThan(copiado.indexOf("[AVISO]"));
  await page.screenshot({ path: `${TELAS}/relatorio-com-pendencias-1920.png`, fullPage: true, animations: "disabled" });

  // Preparar de novo: a mesma pasta, sem fixar o commit (pega o do push); o rascunho antigo é descartado.
  await page.getByTestId("preparar-de-novo").click();
  await expect(page).toHaveURL(/\?rascunho=rpb_g2$/);
  await expect(relatorio.getByTestId("situacao-do-rascunho")).toHaveText("Pronto para publicar");
  await expect(relatorio.getByTestId("resumo-pacote")).toContainText(SHA_DO_PACOTE.slice(0, 12));
  const referencia = { conexao_id: 3, dono: "biason", repositorio: "robo-folha", referencia: "main", tipo: "ramo" };
  expect(pedidos.filter((p) => p.caminho === "/publicacao/rascunhos/github").map((p) => p.corpo)).toEqual([
    { ...referencia, caminho: "", commit: COMMIT }, { ...referencia, caminho: "" }]);
  await expect.poll(() => pedidos.some((p) => p.caminho === "/publicacao/rascunhos/rpb_g1" && p.metodo === "DELETE")).toBe(true);
  // Pronto, mas com um aviso: o texto continua, só com o aviso.
  await expect(page.getByTestId("texto-do-prompt")).toContainText("1. [AVISO] RUNTIME_NAO_PUBLICADO");
  await expect(page.getByTestId("texto-do-prompt")).not.toContainText("[ERRO]");

  // Automação nova: sem categoria, não publica.
  const publicar = page.getByTestId("publicar");
  await expect(publicar).toContainText("Automação nova no catálogo");
  await expect(page.getByTestId("publicar-versao")).toBeDisabled();
  await publicar.getByLabel("Categoria").selectOption("2");
  await page.screenshot({ path: `${TELAS}/pronto-para-publicar-1920.png`, fullPage: true, animations: "disabled" });
  await page.getByTestId("publicar-versao").click();

  // Depois de publicar, o assistente segue pelo endereço da versão (sem dados: ENV e segredos e Assinar e instalar).
  await expect(page).toHaveURL(/\?automacao=9&publicada=55$/);
  await expect(page.getByTestId("publicado")).toContainText("Versão 1.2.0 publicada no catálogo.");
  await expect(passos.locator("li")).toHaveText([/Repositório/, /Análise/, /ENV e segredos/, /Assinar e instalar/]);
  await expect(page.getByTestId("formulario-do-ambiente")).toBeVisible();
  await expect(page.getByTestId("abrir-automacao")).toHaveAttribute("href", "/automations/9#tecnico");
  expect(pedidos.find((p) => p.caminho === "/publicacao/rascunhos/rpb_g2/publicar")?.corpo).toEqual({ category_id: 2 });
  await page.getByTestId("proxima-etapa-topo").click();
  await expect(page).toHaveURL(/etapa=implantacao$/);
  // A etapa explica o bloqueio e libera a assinatura no Portal quando a chave é declarada.
  const implantacao = page.getByTestId("configurar");
  await expect(implantacao.getByTestId("sem-chave-no-portal")).toContainText("A chave de conteúdo do servidor precisa constar na declaração vigente");
  await expect(implantacao.getByTestId("abrir-assinatura-no-pc")).toBeVisible();
  await expect(implantacao.getByTestId("motivo-de-enviar")).toHaveText("Fica liberado depois da assinatura.");
  await page.screenshot({ path: `${TELAS}/publicado-esperando-assinatura-1920.png`, animations: "disabled" });
  chaveDeclarada = true;
  await implantacao.getByTestId("assinar-aqui").click();
  const assinatura = page.getByRole("dialog").filter({ hasText: "Assinar e publicar v1.2.0" });
  await expect(assinatura).toBeVisible();
  const senha = assinatura.getByLabel("Senha da chave de conteúdo");
  await expect(senha).toBeEditable();
  await senha.fill("senha-errada");
  await assinatura.getByTestId("assinar-no-portal").click();
  await expect(assinatura.getByRole("alert")).toContainText("Senha incorreta");
  await expect(senha).toHaveValue("");
  await senha.fill("senha-da-chave-do-teste");
  await assinatura.getByTestId("assinar-no-portal").click();
  await expect(assinatura).toHaveCount(0);
  await expect(implantacao.getByTestId("passo-assinar")).toHaveAttribute("data-feito", "sim", { timeout: 20_000 });
  await expect(implantacao.getByTestId("assinada")).toContainText("Assinada em 10/12/2026");
  await expect(implantacao.getByTestId("enviar-para-maquinas")).toBeVisible();
  await expect(implantacao.getByTestId("motivo-de-enviar")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/publicado-assinado-1920.png`, animations: "disabled" });
  // Assinada, a tela para de reler.
  const leituras = leiturasDaAssinatura;
  await page.waitForTimeout(6_000);
  expect(leiturasDaAssinatura).toBe(leituras);
  expect(erros).toEqual([]);
});

test("Publicar do GitHub: várias automações no repositório, escolher duas, trocar entre os relatórios e recarregar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const doPonto = rascunho({ id: "rpb_a", caminho: "", repositorio: "biason/robos", referencia: "dev", chave: "biason.robo-ponto", versao: "2.1.0",
    relatorio: { ...RELATORIO_GITHUB, automacao: { id: "biason.robo-ponto", name: "Robô do ponto", version: "2.1.0" },
      automacao_existente: { id: 7, nome: "Robô do ponto", arquivada: false } } });
  const daFolha = rascunho({ id: "rpb_b", situacao: "pronto", caminho: "folha", repositorio: "biason/robos", referencia: "dev", chave: "biason.robo-folha",
    versao: "1.3.0", relatorio: { ...RELATORIO_GITHUB, ok: true, erros: 0, avisos: 1,
      automacao: { id: "biason.robo-folha", name: "Robô da folha", version: "1.3.0" },
      pendencias: [{ codigo: "AUTOMACAO_APAGADA", gravidade: "aviso", mensagem: "a automação Robô da folha foi apagada do catálogo", arquivo: null,
        linha: null, sugestao: "publique para trazer de volta", impacto: "publicar traz a automação de volta ao catálogo", corrigivel: false }],
      pacote: { sha256: SHA_DO_PACOTE, tamanho: 2400, arquivos: 3, conteudo_sha256: SHA_DO_PACOTE },
      automacao_existente: { id: 12, nome: "Robô da folha", arquivada: true } } });
  const { erros, pedidos } = await preparar(page, async (r, caminho, corpo) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/automations/7/sources") return resposta([{ id: 1, automation_id: 7, type: "github", integration_id: 3, owner: "biason",
      repository: "robos", branch: "dev" }]);
    // Duas conexões ativas: vem escolhida a da automação.
    if (caminho === "/integrations/github") return resposta([conexao({ id: 2, nome: "Outra conta" }), conexao({})]);
    if (caminho === "/integrations/github/3/repositories") return resposta(REPOS);
    if (caminho === "/integrations/github/3/repositories/biason/robos/branches") return resposta(["dev", "main"]);
    if (caminho === "/publicacao/rascunhos/github/automacoes") return resposta({ commit: COMMIT, truncado: true, automacoes: [
      { caminho: "", chave: "biason.robo-ponto", nome: "Robô do ponto", versao: "2.1.0", erro: null,
        automacao_existente: { id: 7, nome: "Robô do ponto", arquivada: false } },
      { caminho: "folha", chave: "biason.robo-folha", nome: "Robô da folha", versao: "1.3.0", erro: null,
        automacao_existente: { id: 12, nome: "Robô da folha", arquivada: true } },
      { caminho: "quebrada", chave: null, nome: null, versao: null, erro: "automation.yaml inválido: falta automation.id", automacao_existente: null }] });
    if (caminho === "/publicacao/rascunhos/github") {
      await new Promise((pronto) => setTimeout(pronto, 1_000));  // dá para ver "Conferindo 1 de 2"
      return resposta((corpo as { caminho: string }).caminho === "folha" ? daFolha : doPonto, 201);
    }
    if (caminho === "/publicacao/rascunhos/rpb_a" && r.method() === "GET") return resposta(doPonto);
    if (caminho === "/publicacao/rascunhos/rpb_b" && r.method() === "GET") return resposta(daFolha);
    if (caminho === "/publicacao/rascunhos/rpb_b/publicar") return resposta({ automation_version_id: 80, automation_id: 12, ja_existia: false });
    const configuracao = configuracaoVazia(caminho, 12, 80, "1.3.0");
    if (configuracao) return configuracao;
    if (caminho === "/publicacao/automacoes/12") return resposta(publicacaoDaAutomacao(80, "aguardando"));
    return undefined;
  });

  // Vindo do Técnico: a conexão, o repositório e o ramo da automação já vêm escolhidos, e a busca roda sozinha.
  await abrir(page, "/automations/publicar?automacao=7");
  const assistente = page.getByTestId("origem-github");

  // Três automation.yaml: a desta automação vem marcada; a com erro não se escolhe.
  const achadas = assistente.getByTestId("automacao-achada");
  await expect(achadas).toHaveCount(3);
  await expect(page.getByTestId("passos").locator("[aria-current=step]")).toContainText("Automações");
  await expect(achadas.nth(0)).toContainText("biason.robo-ponto · pasta raiz do repositório");
  await expect(achadas.nth(0)).toContainText("v2.1.0");
  await expect(achadas.nth(0)).toContainText("Já no catálogo: Robô do ponto");
  await expect(achadas.nth(0).getByRole("checkbox")).toBeChecked();
  await expect(achadas.nth(1)).toContainText("biason.robo-folha · pasta folha");
  await expect(achadas.nth(1)).toContainText("Apagada do catálogo — publicar traz de volta");
  await expect(achadas.nth(1).getByRole("checkbox")).not.toBeChecked();
  await expect(achadas.nth(2)).toContainText("automation.yaml inválido: falta automation.id");
  await expect(achadas.nth(2).getByRole("checkbox")).toBeDisabled();
  await expect(assistente.getByTestId("repositorio-truncado")).toBeVisible();
  await expect(page.getByTestId("conferir-automacoes")).toHaveText(/Conferir Robô do ponto$/);
  await achadas.nth(1).getByRole("checkbox").check();
  await expect(page.getByTestId("conferir-automacoes")).toHaveText(/Conferir 2 automações$/);
  await page.screenshot({ path: `${TELAS}/github-automacoes-1440.png`, animations: "disabled" });
  await page.getByTestId("conferir-automacoes").click();

  // Conferência: uma de cada vez, todas presas ao mesmo commit.
  await expect(page.getByText("Conferindo 1 de 2: Robô do ponto…", { exact: false })).toBeVisible();
  await expect(page.getByText("Conferindo 2 de 2: Robô da folha…", { exact: false })).toBeVisible();
  await expect(page).toHaveURL(/\?automacao=7&rascunho=rpb_a&lote=rpb_a,rpb_b$/);
  expect(pedidos.find((p) => p.caminho === "/publicacao/rascunhos/github/automacoes")?.corpo).toEqual(
    { conexao_id: 3, dono: "biason", repositorio: "robos", referencia: "dev", tipo: "ramo" });
  const referencia = { conexao_id: 3, dono: "biason", repositorio: "robos", referencia: "dev", tipo: "ramo", commit: COMMIT };
  expect(pedidos.filter((p) => p.caminho === "/publicacao/rascunhos/github").map((p) => p.corpo)).toEqual([
    { ...referencia, caminho: "" }, { ...referencia, caminho: "folha" }]);

  // A troca no alto: cada automação com a situação dela; embaixo, o relatório da escolhida.
  const lote = page.getByTestId("lote-item");
  await expect(lote).toHaveCount(2);
  await expect(lote.nth(0)).toContainText("Robô do ponto");
  await expect(lote.nth(0)).toContainText("Com pendências");
  await expect(lote.nth(1)).toContainText("Robô da folha");
  await expect(lote.nth(1)).toContainText("Pronto para publicar");
  const relatorio = page.getByTestId("relatorio");
  await expect(relatorio).toContainText("Robô do ponto · versão 2.1.0");
  await expect(page.getByTestId("texto-do-prompt")).toContainText("- Pasta da automação: raiz do repositório");
  await lote.nth(1).click();
  await expect(page).toHaveURL(/\?automacao=7&rascunho=rpb_b&lote=rpb_a,rpb_b$/);
  await expect(relatorio).toContainText("Robô da folha · versão 1.3.0");
  await expect(relatorio).toContainText(`GitHub · biason/robos @ dev (ramo) · commit ${COMMIT.slice(0, 7)} · pasta folha`);
  await expect(relatorio.getByTestId("pendencia")).toContainText("AUTOMACAO_APAGADA");
  await expect(page.getByTestId("texto-do-prompt")).toContainText("- Pasta da automação: folha");
  await expect(page.getByTestId("texto-do-prompt")).toContainText("na pasta da automação (folha)");
  await expect(page.getByTestId("volta-ao-catalogo")).toContainText("Robô da folha foi apagada do catálogo");
  await expect(page.getByTestId("publicar").getByLabel("Categoria")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/github-lote-1440.png`, fullPage: true, animations: "disabled" });

  // Recarregou: os dois rascunhos voltam, com a mesma escolha.
  await page.reload();
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await expect(page.getByTestId("lote-item")).toHaveCount(2);
  await expect(relatorio).toContainText("Robô da folha · versão 1.3.0");
  expect(pedidos.some((p) => p.caminho === "/publicacao/rascunhos/rpb_a" && p.metodo === "GET")).toBe(true);
  expect(pedidos.some((p) => p.caminho === "/publicacao/rascunhos/rpb_b" && p.metodo === "GET")).toBe(true);

  // Publicar a da folha: as outras do lote continuam para publicar, cada uma do seu relatório.
  await page.getByTestId("publicar-versao").click();
  await expect(page.getByTestId("publicado")).toContainText("Versão 1.3.0 publicada no catálogo.");
  await expect(page.getByTestId("formulario-do-ambiente")).toBeVisible();
  await expect(lote.nth(1)).toContainText("Publicado");
  await expect(page).toHaveURL(/\?automacao=7&rascunho=rpb_b&lote=rpb_a,rpb_b$/);
  await lote.nth(0).click();
  await expect(relatorio).toContainText("Robô do ponto · versão 2.1.0");
  await expect(page.getByTestId("preparar-de-novo")).toBeVisible();
  expect(erros).toEqual([]);
});

test("Publicar do GitHub: escolher a conexão; repositório sem automation.yaml mostra o texto para criar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  const { erros } = await preparar(page, (_r, caminho) => {
    if (caminho === "/integrations/github") return resposta([conexao({}), conexao({ id: 5, auth_kind: "oauth", nome: "Diego", account_login: "diego-biason",
      account_type: "User" })]);
    if (caminho === "/integrations/github/5/repositories") return resposta([{ id: 90, owner: "diego-biason", name: "rascunho",
      full_name: "diego-biason/rascunho", default_branch: "main", private: false }]);
    if (caminho === "/integrations/github/5/repositories/diego-biason/rascunho/branches") return resposta(["main"]);
    if (caminho === "/publicacao/rascunhos/github/automacoes") return resposta({ commit: COMMIT, truncado: false, automacoes: [] });
    return undefined;
  });
  await abrir(page, "/automations/publicar");

  // Duas conexões ativas: a pessoa escolhe.
  const assistente = page.getByTestId("origem-github");
  await expect(page.getByTestId("passos").locator("[aria-current=step]")).toContainText("Conexão");
  await expect(assistente.getByTestId("lista-de-conexoes").getByRole("button")).toHaveCount(2);
  await page.screenshot({ path: `${TELAS}/github-conexao-1440.png`, animations: "disabled" });
  await assistente.getByRole("button", { name: /diego-biason/ }).click();

  // Um repositório só: escolhido sozinho, com a lista ao lado, e a procura no ramo padrão já roda.
  await expect(assistente.getByLabel("Ramo")).toHaveValue("main");
  await expect(assistente.getByTestId("repositorio")).toHaveCount(1);
  await expect(assistente.getByTestId("repositorio")).toHaveAttribute("aria-current", "true");

  // Nenhum automation.yaml: o texto para a IA levar o repositório ao padrão.
  const nenhuma = assistente.getByTestId("nenhuma-automacao");
  await expect(nenhuma).toContainText("Nenhum automation.yaml neste commit");
  const texto = nenhuma.getByTestId("texto-do-prompt");
  await expect(texto).toContainText("Leve o repositório diego-biason/rascunho ao padrão de automação do Portal de Automações da Biason.");
  await expect(texto).toContainText(`- Ramo: main (commit ${COMMIT.slice(0, 7)})`);
  await expect(texto).toContainText("skill portal-automacao");
  await expect(texto).toContainText("- Faça o commit e o push no mesmo ramo (main).");
  await expect(nenhuma).toContainText("Depois do push, clique em Procurar de novo.");
  await nenhuma.getByTestId("copiar-texto-para-a-ia").click();
  await expect(nenhuma.getByTestId("copiar-texto-para-a-ia")).toHaveText("Copiado");
  expect((await page.evaluate(() => navigator.clipboard.readText())).replace(/\r\n/g, "\n")).toBe(await texto.textContent());
  await page.screenshot({ path: `${TELAS}/github-sem-automacao-1440.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});

// -- Publicar de uma pasta local ----------------------------------------------------------------------------------------

/** Lê um ZIP: o diretório central e, para cada entrada, o cabeçalho local e os bytes. */
function lerZip(bytes: Buffer) {
  const fim = bytes.length - 22;
  expect(bytes.readUInt32LE(fim)).toBe(0x06054b50);
  const quantos = bytes.readUInt16LE(fim + 10);
  const tamanhoCentral = bytes.readUInt32LE(fim + 12);
  let p = bytes.readUInt32LE(fim + 16);
  expect(p + tamanhoCentral).toBe(fim);
  const entradas: Array<{ nome: string; tamanho: number; crc: number; flags: number; metodo: number; hora: number; data: number; dados: Buffer }> = [];
  for (let i = 0; i < quantos; i += 1) {
    expect(bytes.readUInt32LE(p)).toBe(0x02014b50);
    const nomeLen = bytes.readUInt16LE(p + 28);
    const extra = bytes.readUInt16LE(p + 30);
    const comentario = bytes.readUInt16LE(p + 32);
    const local = bytes.readUInt32LE(p + 42);
    const nome = bytes.subarray(p + 46, p + 46 + nomeLen).toString("utf8");
    expect(bytes.readUInt32LE(local)).toBe(0x04034b50);
    const nomeLocal = bytes.subarray(local + 30, local + 30 + bytes.readUInt16LE(local + 26)).toString("utf8");
    expect(nomeLocal).toBe(nome);
    const inicio = local + 30 + bytes.readUInt16LE(local + 26) + bytes.readUInt16LE(local + 28);
    const tamanho = bytes.readUInt32LE(p + 24);
    expect(bytes.readUInt32LE(p + 20)).toBe(tamanho);  // sem compressão: igual
    expect(bytes.readUInt32LE(local + 18)).toBe(tamanho);
    entradas.push({ nome, tamanho, crc: bytes.readUInt32LE(p + 16), flags: bytes.readUInt16LE(p + 8), metodo: bytes.readUInt16LE(p + 10),
      hora: bytes.readUInt16LE(p + 12), data: bytes.readUInt16LE(p + 14), dados: bytes.subarray(inicio, inicio + tamanho) });
    p += 46 + nomeLen + extra + comentario;
  }
  return entradas;
}

test("ZIP sem compressão: assinaturas, CRC-32, tamanhos, nomes em UTF-8, data fixa, SHA-256 e sempre o mesmo ZIP", async () => {
  const texto = new TextEncoder();
  expect(crc32(texto.encode("hello world"))).toBe(0x0d4a1185);
  expect(crc32(texto.encode("world"), crc32(texto.encode("hello ")))).toBe(0x0d4a1185);
  const grande = new Uint8Array(5 * MB + 13).map((_, i) => (i * 31) & 0xff);
  const entradas = [
    { caminho: "robo/ação.py", arquivo: new Blob(["print('olá')\n"]) },
    { caminho: "automation.yaml", arquivo: new Blob(["schema_version: '1.2'\n"]) },
    { caminho: "vazio.txt", arquivo: new Blob([]) },
    { caminho: "wheels/grande.whl", arquivo: new Blob([grande]) },
  ];
  const zip = await montarZip(entradas);
  const bytes = Buffer.from(await zip.blob.arrayBuffer());
  expect(bytes.length).toBe(zip.tamanho);
  expect(bytes.readUInt32LE(0)).toBe(0x04034b50);
  const lidas = lerZip(bytes);
  expect(lidas.map((e) => e.nome)).toEqual(["automation.yaml", "robo/ação.py", "vazio.txt", "wheels/grande.whl"]);
  for (const e of lidas) {
    expect(e.metodo).toBe(0);
    expect(e.flags).toBe(0x0800);
    expect([e.hora, e.data]).toEqual([0, 0x21]);  // 01/01/1980 00:00
    expect(e.crc).toBe(crc32DoNode(e.dados));
  }
  expect(lidas[1].dados.toString("utf8")).toBe("print('olá')\n");
  expect(lidas[3].tamanho).toBe(grande.length);
  const sha = await sha256DoBlob(zip.blob);
  expect(sha).toBe(createHash("sha256").update(bytes).digest("hex"));
  // Outra ordem de entrada, o mesmo ZIP (é o que deixa retomar o envio depois de recarregar).
  expect(await sha256DoBlob((await montarZip([...entradas].reverse())).blob)).toBe(sha);
  // O SHA-256 feito aqui (sem crypto.subtle, Portal por http e IP) bate com o do Node, inclusive nas bordas do bloco.
  for (const n of [0, 1, 55, 56, 63, 64, 65, 119, 120, 1000, 70_000]) {
    const dados = new Uint8Array(n).map((_, i) => (i * 7 + 3) & 0xff);
    const conta = new Sha256().update(dados.subarray(0, n >> 1)).update(dados.subarray(n >> 1));
    expect(conta.hex()).toBe(createHash("sha256").update(dados).digest("hex"));
  }
});

/** A pasta de uma automação de verdade, com lixo em volta (ambientes, .env, caches). */
function criarPasta(base: string): string {
  const raiz = path.join(base, "robo-ponto");
  const arquivos: Record<string, string | Buffer> = {
    "automation.yaml": "schema_version: '1.2'\nautomation:\n  id: biason.robo-ponto\n  name: Robô do ponto\n  version: 2.0.0\n",
    "requirements.txt": "requests==2.32.3\n",
    ".gitignore": "*.log\n",
    ".env": "SENHA=nao-vai\n",
    "robo_ponto/__init__.py": "",
    "robo_ponto/main.py": "def rodar(a):\n    return 'olá'\n",
    "robo_ponto/.deployignore": "rascunho.txt\n",
    "robo_ponto/rascunho.txt": "anotações\n",
    "wheels/grande.whl": Buffer.alloc(9 * MB, 7),
    ".venv/pyvenv.cfg": "home = C:\\Python312\n",
    ".venv/Lib/site-packages/x.py": "x = 1\n",
    "ambiente/pyvenv.cfg": "home = x\n",
    "ambiente/Scripts/ativar.txt": "y\n",
    "node_modules/pacote/index.js": "module.exports = 1;\n",
    "robo_ponto/__pycache__/main.cpython-312.pyc": Buffer.from([1, 2, 3]),
    "logs/hoje.log": "linha\n",
  };
  for (const [caminho, conteudo] of Object.entries(arquivos)) {
    mkdirSync(path.dirname(path.join(raiz, caminho)), { recursive: true });
    writeFileSync(path.join(raiz, caminho), conteudo);
  }
  return raiz;
}

test("Publicar de uma pasta: lista somada, envio em partes (409, falha, recarregar e retomar) e nova versão da automação", async ({ page }, info) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const pasta = criarPasta(info.outputPath());
  const tam = (c: string) => statSync(path.join(pasta, c)).size;
  const incluidos = ["automation.yaml", "requirements.txt", "robo_ponto/__init__.py", "robo_ponto/main.py", "wheels/grande.whl"];
  const relatorioDaLista = {
    automacao: { id: "biason.robo-ponto", name: "Robô do ponto", version: "2.0.0" }, ok: true, erros: 0, avisos: 0,
    // O relatório corta a lista (no Portal, acima de 2.000): o envio busca a inteira em /arquivos.
    incluidos: { arquivos: incluidos.length, tamanho: incluidos.reduce((s, c) => s + tam(c), 0),
      lista: incluidos.slice(0, 3).map((caminho) => ({ caminho, tamanho: tam(caminho), trazido_por: null })), cortados: 2 },
    excluidos: { arquivos: 9, tamanho: 120, lista: [] },
    maiores: [{ caminho: "wheels/grande.whl", tamanho: tam("wheels/grande.whl") }],
    motivos: [{ origem: "sempre_fora", motivo: "ambiente Python (o Agent refaz na máquina com as dependências declaradas)", arquivos: 4, tamanho: 60,
      exemplos: [".venv/", "ambiente/"] }],
    sensiveis: [{ caminho: ".env", arquivos: 1, tamanho: 14, origem: "seguranca", motivo: "variáveis de ambiente costumam ter senhas", regra: ".env",
      onde: "regra de segurança", sensivel: true }],
    pendencias: [], pacote: null, versao_existente: null, automacao_existente: { id: 7, nome: "Robô do ponto" },
  };
  const servidor = { situacao: "aguardando_envio", tamanho: 0, sha: "", recebido: 0, bytes: Buffer.alloc(0), perdeu: false, recusou: false,
    falhas: 1, shas: [] as string[], inicios: [] as number[], conferido: null as null | string[] };
  const doRascunho = () => rascunho({ id: "rpb_p1", origem: "pasta", situacao: servidor.situacao, conexao: null, repositorio: null, referencia: null,
    tipo_de_referencia: null, commit: null, pasta: "robo-ponto", chave: "biason.robo-ponto", versao: "2.0.0",
    relatorio: servidor.situacao === "pronto"
      ? { ...relatorioDaLista, pacote: { sha256: SHA_DO_PACOTE, tamanho: 9 * MB, arquivos: incluidos.length, conteudo_sha256: SHA_DO_PACOTE } }
      : relatorioDaLista,
    envio: { tamanho: servidor.tamanho || null, sha256: servidor.sha || null, recebido: servidor.recebido } });

  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    const c = corpo as Record<string, unknown> | null;
    if (caminho === "/automations/7") return resposta({ id: 7, name: "Robô do ponto", slug: "robo-ponto", key: "biason.robo-ponto", category_id: 1,
      executor_type: "agent", default_priority: "normal", timeout_seconds: 3600, max_retries: 0, is_active: true, status: "active", description: null });
    if (caminho === "/automations/7/sources") return resposta([{ id: 1, automation_id: 7, type: "manual_upload", original_filename: "robo-ponto" }]);
    if (caminho === "/publicacao/rascunhos/pasta") return resposta(doRascunho(), 201);
    if (caminho === "/publicacao/rascunhos/rpb_p1" && r.method() === "GET") return resposta(doRascunho());
    if (caminho === "/publicacao/rascunhos/rpb_p1/arquivos") return resposta({ arquivos: incluidos.map((c) => ({ caminho: c, tamanho: tam(c) })) });
    if (caminho === "/publicacao/rascunhos/rpb_p1/envio" && r.method() === "POST") {
      const sha = String(c?.sha256);
      servidor.shas.push(sha);
      if (sha !== servidor.sha || c?.tamanho !== servidor.tamanho) {
        servidor.recebido = 0;
        servidor.bytes = Buffer.alloc(0);
      }
      Object.assign(servidor, { sha, tamanho: c?.tamanho, situacao: "enviando" });
      return resposta(doRascunho());
    }
    if (caminho === "/publicacao/rascunhos/rpb_p1/envio" && r.method() === "PUT") {
      const inicio = Number(new URL(r.url()).searchParams.get("inicio"));
      servidor.inicios.push(inicio);
      if (inicio !== servidor.recebido) return resposta({ detail: `O Portal já tem ${servidor.recebido} bytes: continue dali.`, recebido: servidor.recebido }, 409);
      if (inicio === 4 * MB && !servidor.recusou) {
        servidor.recusou = true;
        return recusa("Parte recusada pelo teste.", 400);
      }
      if (inicio === 4 * MB && servidor.falhas > 0) {
        servidor.falhas -= 1;
        return recusa("Portal fora do ar.", 503);
      }
      const parte = r.postDataBuffer() ?? Buffer.alloc(0);
      servidor.bytes = Buffer.concat([servidor.bytes.subarray(0, inicio), parte]);
      servidor.recebido = inicio + parte.length;
      const devolvido = servidor.recebido;
      if (!servidor.perdeu) {  // o Portal "perdeu" a segunda metade da primeira parte: a próxima volta com 409
        servidor.perdeu = true;
        servidor.recebido = 4 * MB;
        servidor.bytes = servidor.bytes.subarray(0, 4 * MB);
      }
      return resposta({ recebido: devolvido, tamanho: servidor.tamanho });
    }
    if (caminho === "/publicacao/rascunhos/rpb_p1/envio/concluir") {
      if (servidor.recebido !== servidor.tamanho) return recusa("Faltam bytes.", 409);
      if (createHash("sha256").update(servidor.bytes).digest("hex") !== servidor.sha) return recusa("O pacote chegou diferente.", 409);
      const lidas = lerZip(servidor.bytes);
      servidor.conferido = lidas.map((e) => e.nome);
      for (const e of lidas) {
        if (e.tamanho !== tam(e.nome) || e.crc !== crc32DoNode(e.dados)) return recusa(`${e.nome} não confere.`, 409);
      }
      servidor.situacao = "pronto";
      return resposta(doRascunho());
    }
    if (caminho === "/publicacao/rascunhos/rpb_p1/publicar") return resposta({ automation_version_id: 71, automation_id: 7, ja_existia: false });
    const configuracao = configuracaoVazia(caminho, 7, 71, "2.0.0");
    if (configuracao) return configuracao;
    return undefined;
  });

  // Vindo da aba Técnico de uma automação que veio de pasta: abre na Pasta local.
  await abrir(page, "/automations/publicar?automacao=7");
  await expect(page.getByText("Nova versão de Robô do ponto.", { exact: false })).toBeVisible();
  await expect(page.getByTestId("origem-pasta")).toBeVisible();
  await page.getByTestId("escolher-pasta").setInputFiles(pasta);

  // O que foi ao Portal: a lista (ambientes, caches e node_modules somados numa linha) e o texto das regras.
  await expect(page.getByTestId("relatorio")).toBeVisible();
  const lista = pedidos.find((p) => p.caminho === "/publicacao/rascunhos/pasta")?.corpo as {
    pasta: string; arquivos: Array<{ caminho: string; tamanho: number; quantos?: number }>; textos: Record<string, string> };
  expect(lista.pasta).toBe("robo-ponto");
  const porCaminho = new Map(lista.arquivos.map((a) => [a.caminho, a]));
  expect(porCaminho.get(".venv/pyvenv.cfg")).toEqual({ caminho: ".venv/pyvenv.cfg", quantos: 2,
    tamanho: tam(".venv/pyvenv.cfg") + tam(".venv/Lib/site-packages/x.py") });
  expect(porCaminho.get("ambiente/pyvenv.cfg")).toMatchObject({ quantos: 2 });
  expect(porCaminho.get("node_modules/…")).toMatchObject({ quantos: 1, tamanho: tam("node_modules/pacote/index.js") });
  expect(porCaminho.get("robo_ponto/__pycache__/…")).toMatchObject({ quantos: 1, tamanho: 3 });
  expect(porCaminho.get("robo_ponto/main.py")).toEqual({ caminho: "robo_ponto/main.py", tamanho: tam("robo_ponto/main.py") });
  expect(porCaminho.get(".env")).toEqual({ caminho: ".env", tamanho: tam(".env") });  // o Portal decide que fica fora
  expect(lista.arquivos.some((a) => a.caminho.startsWith(".venv/Lib") || a.caminho.startsWith("node_modules/pacote"))).toBe(false);
  expect(lista.arquivos).toHaveLength(14);
  expect(Object.keys(lista.textos).sort()).toEqual([".gitignore", "automation.yaml", "requirements.txt", "robo_ponto/.deployignore"]);
  expect(lista.textos["robo_ponto/.deployignore"]).toBe("rascunho.txt\n");

  // Relatório antes do envio: o pacote é montado depois.
  const relatorio = page.getByTestId("relatorio");
  await expect(relatorio.getByTestId("situacao-do-rascunho")).toHaveText("Aguardando envio");
  await expect(relatorio.getByTestId("resumo-pacote")).toContainText("Depois do envio");
  await expect(relatorio.getByTestId("sensiveis")).toContainText(".env");
  await expect(page).toHaveURL(/\?automacao=7&rascunho=rpb_p1$/);
  await page.screenshot({ path: `${TELAS}/pasta-antes-do-envio-1440.png`, fullPage: true, animations: "disabled" });

  // Envio: parte 1 aceita; o Portal "perde" metade e manda continuar dali (409); a parte seguinte é recusada.
  await page.getByTestId("enviar-pacote").click();
  await expect(page.getByTestId("erro-do-envio")).toHaveText("Parte recusada pelo teste.");
  expect(servidor.inicios).toEqual([0, 8 * MB, 4 * MB]);
  const enviados = pedidos.filter((p) => p.metodo === "PUT");
  expect(enviados.every((p) => p.cabecalhos["authorization"] === "Bearer token-de-teste"
    && p.cabecalhos["content-type"] === "application/octet-stream")).toBe(true);
  const combinado = pedidos.find((p) => p.caminho === "/publicacao/rascunhos/rpb_p1/envio" && p.metodo === "POST")?.corpo as { tamanho: number; sha256: string };
  expect(combinado.sha256).toMatch(/^[0-9a-f]{64}$/);
  expect(combinado.tamanho).toBeGreaterThan(9 * MB);

  // Recarregou: escolhe a mesma pasta, o ZIP sai igual (mesmo SHA-256) e o envio continua dos 4 MB (com uma falha 503 no meio).
  await page.reload();
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await expect(page.getByTestId("ja-no-portal")).toContainText("Já no Portal: 4 MB de");
  await page.screenshot({ path: `${TELAS}/pasta-retomar-1440.png`, fullPage: true, animations: "disabled" });
  await page.getByTestId("escolher-pasta-de-novo").setInputFiles(pasta);
  await expect(relatorio.getByTestId("situacao-do-rascunho")).toHaveText("Pronto para publicar", { timeout: 30_000 });
  expect(servidor.shas).toEqual([combinado.sha256, combinado.sha256]);
  expect(servidor.inicios).toEqual([0, 8 * MB, 4 * MB, 4 * MB, 4 * MB]);
  expect(servidor.conferido).toEqual(incluidos);  // exatamente os aprovados, em ordem (a lista inteira, não a cortada)
  expect(pedidos.some((p) => p.caminho === "/publicacao/rascunhos/rpb_p1/arquivos" && p.metodo === "GET")).toBe(true);

  // Nova versão da automação que já existe: sem categoria.
  const publicar = page.getByTestId("publicar");
  await expect(publicar).toContainText("Nova versão de Robô do ponto");
  await expect(publicar.getByLabel("Categoria")).toHaveCount(0);
  await expect(page.getByTestId("outra-automacao")).toHaveCount(0);
  await page.getByTestId("publicar-versao").click();
  await expect(page.getByTestId("publicado")).toContainText("Versão 2.0.0 publicada no catálogo.");
  await expect(page.getByTestId("abrir-automacao")).toHaveAttribute("href", "/automations/7#tecnico");
  expect(pedidos.find((p) => p.caminho === "/publicacao/rascunhos/rpb_p1/publicar")?.corpo).toEqual({});
  expect(erros).toEqual([]);
});

test("Descartar pede confirmação e diz o que acontece; Técnico leva a Publicar nova versão", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page, (r, caminho) => {
    if (caminho === "/publicacao/rascunhos/rpb_g1" && r.method() === "GET") return resposta(rascunho({}));
    if (caminho === "/publicacao/rascunhos/rpb_g1" && r.method() === "DELETE") return resposta(null, 204);
    if (caminho === "/integrations/github") return resposta([conexao({})]);
    if (caminho === "/integrations/github/3/repositories") return resposta([]);
    if (caminho === "/automations/7") return resposta({ id: 7, name: "Robô do ponto", slug: "robo-ponto", key: "biason.robo-ponto", category_id: 1,
      executor_type: "agent", default_priority: "normal", timeout_seconds: 3600, max_retries: 0, is_active: true, status: "active", description: null });
    if (caminho === "/publicacao/automacoes/7") return resposta({ configurada: false, assinar_no_pc: false, raiz_criada: true, declaracao_valida: true,
      declaracao_codigo: null, pode_publicar: true, versoes: {} });
    return undefined;
  });
  await abrir(page, "/automations/publicar?rascunho=rpb_g1");
  await expect(page.getByTestId("relatorio").getByTestId("situacao-do-rascunho")).toHaveText("Com pendências");
  await page.getByTestId("descartar").click();
  const janela = page.getByRole("dialog");
  await expect(janela).toContainText("O relatório e o que já foi enviado saem do Portal.");
  await expect(janela).toContainText("Nada é publicado; o catálogo não muda.");
  expect(pedidos.some((p) => p.metodo === "DELETE")).toBe(false);
  await page.getByTestId("confirmar-descartar").click();
  await expect(page.getByTestId("origem")).toBeVisible();
  await expect(page).toHaveURL(/\/automations\/publicar$/);
  expect(pedidos.filter((p) => p.metodo === "DELETE").map((p) => p.caminho)).toEqual(["/publicacao/rascunhos/rpb_g1"]);

  await abrir(page, "/automations/7#tecnico");
  await expect(page.getByTestId("publicar-nova-versao")).toHaveAttribute("href", "/automations/publicar?automacao=7");
  expect(erros).toEqual([]);
});

test("Publicar do GitHub: versão de mesmo número que nada usou é substituída; versão que ficou para trás não trava o assistente", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const trocar = rascunho({ id: "rpb_t", situacao: "pronto", caminho: "", repositorio: "biason/robos", referencia: "dev", chave: "biason.robo-ponto",
    versao: "2.1.0", relatorio: { ...RELATORIO_GITHUB, ok: true, erros: 0, avisos: 1,
      automacao: { id: "biason.robo-ponto", name: "Robô do ponto", version: "2.1.0" },
      pendencias: [{ codigo: "VERSAO_SERA_SUBSTITUIDA", gravidade: "aviso", arquivo: null, linha: null, corrigivel: false,
        mensagem: "a versão 2.1.0 já está no catálogo com outro conteúdo, mas ainda não foi assinada, enviada nem executada",
        sugestao: "publique para pôr este conteúdo no lugar dela",
        impacto: "a 2.1.0 anterior fica no histórico como bloqueada; ENV, segredos, dados e configuração continuam" }],
      pacote: { sha256: SHA_DO_PACOTE, tamanho: 2400, arquivos: 3, conteudo_sha256: SHA_DO_PACOTE },
      versao_existente: { id: 70, mesmo_conteudo: false, substituivel: true, usada: null, situacao: "ready" },
      automacao_existente: { id: 7, nome: "Robô do ponto", arquivada: false } } });
  let publicou = false;
  const { erros } = await preparar(page, (r, caminho) => {
    if (caminho === "/publicacao/rascunhos/rpb_t" && r.method() === "GET") return resposta(trocar);
    if (caminho === "/publicacao/rascunhos/rpb_t/publicar") {
      publicou = true;
      return resposta({ automation_version_id: 81, automation_id: 7, ja_existia: false });
    }
    // Depois de publicar, a versão em configuração é a 81 (a que entrou esperando assinatura).
    const configuracao = configuracaoVazia(caminho, 7, publicou ? 81 : 82, publicou ? "2.1.0" : "2.2.0");
    if (configuracao) return configuracao;
    if (caminho === "/publicacao/automacoes/7") return resposta(publicacaoDaAutomacao(81, "aguardando"));
    return undefined;
  });

  // Análise: diz que o conteúdo novo toma o lugar da versão que ninguém usou, sem pedir número novo.
  await abrir(page, "/automations/publicar?rascunho=rpb_t");
  await expect(page.getByTestId("substitui-versao")).toContainText("ainda não foi assinada nem enviada");
  await expect(page.getByTestId("publicar-versao")).toHaveText(/Publicar no lugar da versão 2\.1\.0/);
  await expect(page.getByTestId("texto-do-prompt")).not.toContainText("aumente o version");
  await page.getByTestId("publicar-versao").click();
  await expect(page).toHaveURL(/\?automacao=7&publicada=81$/);
  await expect(page.getByTestId("publicado")).toContainText("Versão 2.1.0 publicada no catálogo");

  // Um endereço antigo (a versão 80 ficou para trás): em vez de parar, oferece seguir com a versão em configuração.
  publicou = false;
  await abrir(page, "/automations/publicar?automacao=7&publicada=80&etapa=env");
  const outra = page.getByTestId("configurar-outra-versao");
  await expect(outra).toContainText("a versão em configuração agora é a 2.2.0");
  await page.getByTestId("seguir-com-a-versao").click();
  await expect(page).toHaveURL(/\?automacao=7&publicada=82&etapa=env$/);
  await expect(page.getByTestId("configurar")).toHaveAttribute("data-etapa", "env");
  expect(erros).toEqual([]);
});
