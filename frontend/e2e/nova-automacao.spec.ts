import { mkdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Nova automação (10/12/2026): um caminho só para o GitHub (o assistente de Publicar automação), a pasta deste PC, a
 * instalada numa máquina e o ZIP num link no pé.
 * Instalada numa máquina (18/11/2026): nome, categoria, como executa e a máquina; o Portal cria, gera o código já com
 * a máquina e mostra o comando e o que falta, conferido sozinho.
 */

const TELAS = "test-results/telas/nova-automacao";
mkdirSync(TELAS, { recursive: true });

type Estado = "criada" | "inscrita" | "conectada" | "testada";
type Verificacao = { ok: boolean; itens: Array<{ nome: string; ok: boolean; detalhe: string | null }>; versao_sdk: string };
type Pedido = { metodo: string; caminho: string; corpo: unknown };

async function preparar(page: Page, portal: string | null = null) {
  const erros: string[] = [];
  const pedidos: Pedido[] = [];
  const estado: { agora: Estado; inicio?: string; versao: string; declarada: boolean; verificacao: Verificacao | null } = {
    agora: "criada", versao: "0.9.0", declarada: true, verificacao: null };
  page.on("console", (m) => m.type() === "error" && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(() => {
    window.localStorage.setItem("portal_token", "token-de-teste");
    window.localStorage.setItem("portal_theme", "dark");  // o tema de quem usa a tela
  });
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  const em = (s: number) => new Date(Date.now() + s * 1000).toISOString();
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const caminho = url.pathname.replace("/api/v1", "");
    const corpo = req.postData() ? JSON.parse(req.postData()!) : null;
    if (req.method() !== "GET") pedidos.push({ metodo: req.method(), caminho, corpo });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    const conectada = estado.agora === "conectada" || estado.agora === "testada";
    if (caminho === "/auth/me") return json({ id: 1, email: "ti@teste.invalid", name: "TI Biason", permissions: [], role: "admin", rbac_permissions: [] });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/automations" && req.method() === "GET") return json([]);
    if (caminho === "/categories") return json([{ id: 1, name: "Folha", slug: "folha" }, { id: 2, name: "Fiscal", slug: "fiscal" }]);
    if (caminho === "/maquinas" && req.method() === "GET") return json({ maquinas: [{ id: "mch_10", nome: "MAQ10", status: "ativa" }] });
    if (caminho === "/maquinas") return json({ id: "mch_200", nome: corpo.nome }, 201);
    if (caminho === "/automations/instalada") return json({ id: 31, nome: corpo.nome, chave: "conferencia-fiscal", versao_id: 90, versao: "1.0.0" }, 201);
    if (caminho === "/automations/31/instancias-diretas/codigos") {
      return json({ codigo: "ABCD-EFGH-JKLM-NPQR", expira_em: em(1800), maquina_id: corpo?.maquina_id ?? null, portal }, 201);
    }
    // Inscrita: a instância existe, sem sinal ainda (o sinal vem quando o trabalhar abre a sessão).
    if (caminho === "/automations/31/instancias-diretas") return json({ instancias: estado.agora === "criada" ? [] : [
      { id: "dri_1", status: "aprovada", nome_informado: "MAQ200", maquina_nome: "MAQ200", versao: estado.versao,
        ultimo_sinal: conectada ? em(-5) : null, inicio: estado.inicio ?? null,
        declarada_em: conectada && estado.declarada ? em(-4) : null,
        declaracao: conectada && estado.declarada ? { parametros: ["competencia"], item: "Empresa", cadastro: 2, tabela: { novos: 2, alterados: 0, erros: 0, gravada: true } } : null,
        verificada_em: estado.verificacao ? em(-3) : null, verificacao: estado.verificacao }] });
    if (caminho === "/automations/31/formulario") return json(conectada && estado.declarada ? {
      origem: "portal", versao: 1, pode_editar: true, item: { nome: "Empresa", chave: "codigo", grupo: null }, colunas: [], tipos: [],
      entrada: [{ chave: "competencia", rotulo: "Competência", tipo: "mes_ano", obrigatorio: true, padrao: null, opcoes: [], ajuda: null,
                  afeta_trabalho: false, origem: "automacao", fora_de_uso: false }] }
      : { origem: "manifesto", versao: 0, pode_editar: true, item: null, colunas: [], tipos: [], entrada: [] });
    if (caminho === "/automations/31/itens") {
      const n = conectada && estado.declarada ? 2 : 0;
      return json({ contagem: { ativos: n, total: n }, itens: [], pode_editar: true, definicao: null, proximo: null });
    }
    if (caminho === "/automations/31/itens/proposta") return json(null);
    if (caminho === "/historico") return json({ cursor: null, execucoes: estado.agora === "testada" ? [
      { execucao_id: "exe_1", status: "succeeded", automation_id: 31, automacao: "Conferência fiscal", itens: ["10"], total_itens: 1,
        maquinas: "MAQ200", iniciada_em: em(-120), concluida_em: em(-60), duracao_s: 60, previsto_s: null, falha: null }] : [] });
    if (caminho === "/painel") return json({ gerado_em: em(0), execucoes: [], maquinas: [], aguardando: { fila: [], perdidos: [] },
      fila: { esperando: 0, perdidos: 0, termina_em: null, sem_previsao: 0 } });
    if (caminho === "/fila") return json({ gerado_em: em(0), jobs: [], perdidos: [], maquinas: [] });
    if (caminho === "/painel/recentes") return json({ maquinas: [], automacoes: [] });
    if (caminho === "/painel/executaveis") return json({ automacoes: [] });
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    return json([]);
  });
  return { erros, pedidos, estado };
}

test("nova automação: um caminho só para o GitHub, a pasta, a instalada e o ZIP num link no pé", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros } = await preparar(page);
  await page.goto("/automations");
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await page.getByRole("button", { name: /Nova automação/ }).first().click();

  const janela = page.getByRole("dialog");
  const github = janela.getByTestId("nova-do-github");
  await expect(github).toHaveAttribute("href", "/automations/publicar");
  await expect(github).toContainText("Do GitHub");
  await expect(github).toContainText("Recomendado");
  await expect(github).toContainText("texto pronto para a IA");
  await expect(janela.getByTestId("nova-da-pasta")).toHaveAttribute("href", "/automations/publicar?origem=pasta");
  await expect(janela.getByRole("button", { name: /Instalada numa máquina/ })).toBeVisible();
  // O GitHub de antes e a "Importação antiga" saíram: um caminho só.
  await expect(janela).not.toContainText("Importação antiga");
  await expect(janela).not.toContainText("Importar do GitHub");
  await page.screenshot({ path: `${TELAS}/escolha.png`, animations: "disabled" });

  // O ZIP pronto: um link discreto no pé, que abre o envio de sempre.
  await expect(janela.getByTestId("enviar-zip")).toHaveText("Enviar pacote ZIP");
  await janela.getByTestId("enviar-zip").click();
  await expect(janela.getByRole("heading", { name: "Enviar pacote ZIP" })).toBeVisible();
  await janela.getByRole("button", { name: /Escolher outro caminho/ }).click();

  // De uma pasta deste PC: Publicar automação já na pasta, com os passos dela.
  await janela.getByTestId("nova-da-pasta").click();
  await expect(page).toHaveURL(/\/automations\/publicar\?origem=pasta$/);
  await expect(page.getByTestId("origem-pasta")).toBeVisible();
  await expect(page.getByTestId("passos").locator("li")).toHaveText([/Origem/, /Relatório/, /Envio/, /ENV e segredos/, /Dados/, /Revisão/, /Publicação e implantação/]);
  expect(erros).toEqual([]);
});

test("nova automação instalada: cria sem manifesto, mostra o comando e acompanha a ligação", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos, estado } = await preparar(page);
  await page.goto("/automations");
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await page.getByRole("button", { name: /Nova automação/ }).first().click();
  await page.getByRole("button", { name: /Instalada numa máquina/ }).click();

  const form = page.getByTestId("nova-instalada");
  const criar = form.getByRole("button", { name: /Criar e gerar o código/ });
  await expect(criar).toBeDisabled();
  await expect(form).toContainText("Falta: nome, categoria, máquina");
  await page.screenshot({ path: `${TELAS}/formulario-vazio.png`, animations: "disabled" });
  await form.getByLabel("Nome", { exact: true }).fill("Conferência fiscal");
  await form.getByLabel("Categoria").selectOption("2");
  await form.getByText("Usa o navegador").click();
  await expect(form.getByRole("radio", { name: /Usa o navegador/ })).toBeChecked();
  await form.getByLabel("Máquina", { exact: true }).selectOption("nova");
  await expect(form).toContainText("Falta: nome da máquina");
  await form.getByLabel("Nome da nova máquina").fill("MAQ200");
  await expect(form).not.toContainText("Falta:");
  await page.screenshot({ path: `${TELAS}/formulario.png`, animations: "disabled" });
  await criar.click();

  const pronta = page.getByTestId("nova-instalada-pronta");
  await expect(pronta).toContainText("Conferência fiscal criada");
  const comandos = pronta.getByTestId("comandos-da-maquina");
  await expect(comandos.getByTestId("comando-inscrever")).toHaveText(
    "portal-automacoes inscrever --portal http://api.teste.invalid --permitir-http --codigo ABCD-EFGH-JKLM-NPQR --nome conferencia-fiscal");
  await expect(comandos.getByTestId("comando-trabalhar")).toHaveText(
    "portal-automacoes trabalhar --nome conferencia-fiscal -- ‹como a automação é iniciada›");
  await expect(comandos.getByTestId("comando-sdk")).toContainText("portal-automacoes-sdk[direto,imagens]");
  // Instala e atualiza: sem cache (a URL é sempre a mesma), sem subir as dependências da automação.
  await expect(comandos.getByTestId("comando-sdk")).toContainText("pip install --upgrade --no-cache-dir \"portal-automacoes-sdk");
  await expect(comandos.getByTestId("comando-sdk")).not.toContainText("--force-reinstall");
  await expect(comandos.getByRole("button", { name: "Copiar comando" })).toHaveCount(3);  // um por passo
  await expect(pronta.locator("li[data-feito='sim']")).toHaveCount(0);
  await expect(pronta).toContainText("Esperando a máquina usar o código.");
  await page.screenshot({ path: `${TELAS}/comando.png`, animations: "disabled" });
  // O rodapé fica preso ao pé da janela: o botão aparece sem rolar.
  await expect(pronta.getByRole("link", { name: /Ir para a automação/ })).toBeInViewport();

  // Copiar: o comando inteiro vai para a área de transferência e o botão confirma.
  await page.context().grantPermissions(["clipboard-read", "clipboard-write"]);
  const passo2 = comandos.locator("[data-passo='2']");
  await passo2.getByRole("button", { name: "Copiar comando" }).click();
  await expect(passo2.getByRole("button", { name: "Copiado!" })).toBeVisible();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toBe(
    "portal-automacoes inscrever --portal http://api.teste.invalid --permitir-http --codigo ABCD-EFGH-JKLM-NPQR --nome conferencia-fiscal");
  await comandos.getByPlaceholder("Ex.: python -m minha_automacao").fill("python -m conferencia_fiscal");
  await expect(comandos.getByTestId("comando-trabalhar")).toHaveText(
    "portal-automacoes trabalhar --nome conferencia-fiscal -- python -m conferencia_fiscal");

  // Inscreveu (ainda sem trabalhar): o passo 2 se marca e o 3 continua à vista.
  estado.agora = "inscrita";
  await expect(comandos.locator("[data-passo='2']")).toHaveAttribute("data-feito", "sim", { timeout: 20_000 });
  await expect(comandos).toContainText("Feito: MAQ200 inscrita e aprovada.");
  await expect(comandos.getByTestId("comando-inscrever")).toHaveCount(0);
  await expect(comandos.getByTestId("comando-trabalhar")).toBeVisible();
  await page.screenshot({ path: `${TELAS}/inscrita.png`, animations: "disabled" });

  expect(pedidos.map((p) => `${p.metodo} ${p.caminho}`)).toEqual([
    "POST /maquinas", "POST /automations/instalada", "POST /automations/31/instancias-diretas/codigos"]);
  expect(pedidos[1].corpo).toEqual({ nome: "Conferência fiscal", categoria_id: 2, descricao: null, modo: "navegador", tempo_maximo_horas: 12 });
  expect(pedidos[2].corpo).toEqual({ maquina_id: "mch_200" });

  // A máquina usou o código e conectou: a lista anda sozinha.
  estado.agora = "conectada";
  await expect(pronta).toContainText("MAQ200, aprovada", { timeout: 20_000 });
  await expect(pronta.getByTestId("comandos-da-maquina")).toHaveCount(0);
  await expect(pronta).toContainText("Pede: Competência · 2 empresa(s) no cadastro", { timeout: 20_000 });
  await expect(pronta.locator("li[data-feito='sim']")).toHaveCount(3);
  await expect(pronta).toContainText("O trabalhar testa sozinho ao ligar");

  // O teste de conexão do trabalhar achou problema: o passo fica em erro, com o que falhou e o que fazer.
  estado.verificacao = { ok: false, versao_sdk: "0.9.0", itens: [
    { nome: "Portal responde", ok: true, detalhe: "sessão aberta, instância aprovada" },
    { nome: "Módulo conferencia_fiscal", ok: false, detalhe: "o Python da automação não acha conferencia_fiscal" }] };
  const verificacao = pronta.getByTestId("verificacao");
  await expect(verificacao.locator("[data-ok='nao']")).toContainText("Módulo conferencia_fiscal", { timeout: 20_000 });
  await expect(pronta).toContainText("Achou problema");
  await expect(pronta.locator("li[data-feito='sim']")).toHaveCount(3);
  await expect(pronta.getByTestId("pronta-para-executar")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/teste-com-problema.png`, animations: "disabled" });

  // Corrigido e religado: tudo certo e a automação fica pronta para executar.
  estado.verificacao = { ...estado.verificacao, ok: true, itens: estado.verificacao.itens.map((v) => ({ ...v, ok: true, detalhe: null })) };
  await expect(pronta.locator("li[data-feito='sim']")).toHaveCount(4, { timeout: 20_000 });
  await expect(pronta).toContainText("Tudo certo");
  await expect(pronta.getByTestId("pronta-para-executar")).toContainText("Pronta para executar");
  estado.agora = "testada";
  await expect(pronta.getByTestId("pronta-para-executar")).toContainText("concluída", { timeout: 20_000 });
  await page.screenshot({ path: `${TELAS}/ligada.png`, animations: "disabled" });
  await expect(pronta.getByRole("link", { name: /Ir para a automação/ })).toHaveAttribute("href", "/automations/31#tecnico");
  expect(erros).toEqual([]);
});

test("nova automação instalada: com o Portal aberto por localhost, o comando leva o endereço da rede", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, estado } = await preparar(page, "http://192.168.1.109:8000");
  await page.goto("/automations");
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await page.getByRole("button", { name: /Nova automação/ }).first().click();
  await page.getByRole("button", { name: /Instalada numa máquina/ }).click();
  const form = page.getByTestId("nova-instalada");
  await form.getByLabel("Nome", { exact: true }).fill("Conferência fiscal");
  await form.getByLabel("Categoria").selectOption("2");
  await form.getByText("Usa o navegador").click();
  await form.getByLabel("Máquina", { exact: true }).selectOption("mch_10");
  await form.getByRole("button", { name: /Criar e gerar o código/ }).click();

  const comandos = page.getByTestId("nova-instalada-pronta").getByTestId("comandos-da-maquina");
  // O que o Portal mandou com o código vale no lugar do endereço do navegador: é o que a outra máquina alcança.
  await expect(comandos.getByTestId("comando-inscrever")).toHaveText(
    "portal-automacoes inscrever --portal http://192.168.1.109:8000 --permitir-http --codigo ABCD-EFGH-JKLM-NPQR --nome conferencia-fiscal");
  await expect(comandos).not.toContainText("troque localhost");

  // A inscrição leu o automation.yaml da pasta: o passo 3 já vem com o comando completo, sem campo para digitar.
  estado.inicio = "python -m conferencia_fiscal";
  estado.agora = "inscrita";
  await expect(comandos.getByTestId("comando-trabalhar")).toHaveText(
    "portal-automacoes trabalhar --nome conferencia-fiscal -- python -m conferencia_fiscal", { timeout: 20_000 });
  await expect(comandos.getByTestId("inicio-do-yaml")).toContainText("do automation.yaml da pasta");
  await expect(comandos.getByPlaceholder("Ex.: python -m minha_automacao")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/inicio-do-yaml.png`, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("nova automação instalada: máquina com SDK antigo mostra como atualizar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, estado } = await preparar(page);
  estado.versao = "0.1.0";
  estado.declarada = false;
  await page.goto("/automations");
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await page.getByRole("button", { name: /Nova automação/ }).first().click();
  await page.getByRole("button", { name: /Instalada numa máquina/ }).click();
  const form = page.getByTestId("nova-instalada");
  await form.getByLabel("Nome", { exact: true }).fill("Conferência fiscal");
  await form.getByLabel("Categoria").selectOption("2");
  await form.getByLabel("Máquina", { exact: true }).selectOption("mch_10");
  await form.getByRole("button", { name: /Criar e gerar o código/ }).click();

  const pronta = page.getByTestId("nova-instalada-pronta");
  estado.agora = "conectada";
  // Conectou com o SDK 0.1.0: as entradas não vêm sozinhas e a tela diz o que fazer, com o comando de atualizar.
  await expect(pronta).toContainText("A máquina usa o SDK 0.1.0", { timeout: 20_000 });
  await expect(pronta.getByTestId("comando-atualizar-sdk")).toContainText("pip install --upgrade --no-cache-dir");
  await expect(pronta).toContainText("Vem com o SDK atualizado.");
  await expect(pronta.locator("li[data-feito='sim']")).toHaveCount(2);
  await page.screenshot({ path: `${TELAS}/sdk-antigo.png`, animations: "disabled" });
  expect(erros).toEqual([]);
});
