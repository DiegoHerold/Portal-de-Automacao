import { mkdirSync } from "node:fs";

import { expect, test, type Page, type Request } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Pendências (13/11/2026): o botão "Continuar processo" do e-mail abre o aviso no Portal (com
 * login: sem estar logado, entra e volta para o aviso); continuar uma vez; de novo, diz quem já
 * continuou; a página Pendências lista o que aguarda.
 */

const TELAS = "test-results/telas/pendencias";
mkdirSync(TELAS, { recursive: true });

type Pedido = { metodo: string; caminho: string; corpo: unknown };

async function preparar(page: Page, { logado = true, jaContinuado = false } = {}) {
  const erros: string[] = [];
  const pedidos: Pedido[] = [];
  page.on("console", (m) => m.type() === "error" && !m.text().includes("401") && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  if (logado) {
    await page.addInitScript(() => {
      window.localStorage.setItem("portal_token", "token-de-teste");
      window.localStorage.setItem("portal_theme", "light");
    });
  }
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  const agora = Date.now();
  const em = (s: number) => new Date(agora + s * 1000).toISOString();
  let continuado = jaContinuado;
  const ignoradas = new Set<number>([1]);  // a 10 já está no cadastro
  const tabela = { colunas: [{ chave: "codigo", titulo: "Rubrica" }, { chave: "descricao", titulo: "Descrição" }],
    linhas: [{ codigo: 450, descricao: "Ajuda de custo" }, { codigo: 10, descricao: "Já ignorada" }, { codigo: 77, descricao: "Prêmio" }] };
  const item = (chave: string, rotulo: string) => ({
    id: `pnd_${chave}`, item: chave, rotulo, motivo: "2 rubricas a parametrizar", desde: em(-3600),
    situacao: continuado ? "continuada" : "aguardando", resolvida_em: continuado ? em(-300) : null,
    resolvida_via: continuado ? "email" : null, resolvida_por: continuado ? "Ana Lima" : null,
    continuacao_execucao_id: continuado ? "exe_nova" : null,
    ...(chave === "5081" ? { tabela, acoes: [{ id: "ignorar", rotulo: "Ignorar", lista: "rubricas_ignoradas", no_grupo: false,
      feitas: [...ignoradas].sort() }] } : {}) });
  const situacao = () => {
    const itens = [item("5081", "Strass Matriz"), item("5066", "Planet")];
    return { execucao_id: "exe_1", automacao: { id: 7, nome: "Integração Contábil · Folha" }, avisado_em: em(-3500), itens,
      aguardando: continuado ? 0 : 2, pode_continuar: !continuado,
      resolucao: continuado ? { situacao: "continuada", resolvida_em: em(-300), resolvida_via: "email", resolvida_por: "Ana Lima",
        continuacao_execucao_id: "exe_nova" } : null };
  };
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const r: Request = route.request();
    const caminho = new URL(r.url()).pathname.replace("/api/v1", "");
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (r.method() !== "GET") pedidos.push({ metodo: r.method(), caminho, corpo: r.postData() ? JSON.parse(r.postData()!) : null });
    if (caminho === "/auth/login") return json({ access_token: "token-novo", token_type: "bearer" });
    if (caminho === "/auth/me") {
      const autorizacao = r.headers()["authorization"];
      if (!autorizacao) return json({ detail: "Not authenticated" }, 401);
      return json({ id: 1, email: "ti@biason.net", name: "TI Biason", role: "admin", permissions: [], rbac_permissions: [] });
    }
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/pendencias/avisos/pav_1") return json(situacao());
    if (caminho === "/pendencias/execucoes/exe_1/itens/5081/acoes/ignorar") {
      const linhas: number[] = JSON.parse(r.postData() ?? "{}").linhas ?? [0, 1, 2];
      const antes = ignoradas.size;
      linhas.forEach((n) => ignoradas.add(n));
      return json({ item: "5081", lista: "rubricas_ignoradas", acrescentados: ignoradas.size - antes, ja_estavam: linhas.length - (ignoradas.size - antes) });
    }
    if (caminho === "/pendencias/avisos/pav_1/continuar" || caminho === "/pendencias/execucoes/exe_1/continuar") {
      if (continuado) return json({ erro: "Este processo já foi continuado.", resolucao: situacao().resolucao }, 409);
      continuado = true;
      return json({ execucao_id: "exe_nova", itens: ["5081", "5066"] });
    }
    if (caminho === "/pendencias") return json({ execucoes: continuado ? [] : [{ execucao_id: "exe_1", automacao: { id: 7, nome: "Integração Contábil · Folha" },
      pode_continuar: true, desde: em(-3600), itens: situacao().itens }] });
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    return json([]);
  });
  return { erros, pedidos };
}

test("botão do e-mail: sem login entra e volta; continua uma vez", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page, { logado: false });
  await page.goto("/pendencias/pav_1");
  await expect(page).toHaveURL(/\/login/);
  await page.getByLabel("E-mail").fill("ti@teste.invalid");
  await page.getByLabel("Senha", { exact: true }).fill("senha-de-teste");
  await page.getByRole("button", { name: /Entrar no portal/ }).click();
  await expect(page).toHaveURL(/\/pendencias\/pav_1$/);  // voltou para a pendência
  await expect(page.getByRole("heading", { name: "Integração Contábil · Folha precisa de você" })).toBeVisible();
  const itens = page.getByTestId("itens-da-pendencia");
  await expect(itens.locator("[data-item='5081']")).toContainText("Strass Matriz");
  await expect(itens.locator("[data-item='5081']")).toContainText("2 rubricas a parametrizar");
  await page.screenshot({ path: `${TELAS}/aviso-1440.png`, fullPage: true, animations: "disabled" });
  await page.getByRole("button", { name: "Continuar processo" }).click();
  await expect(page.getByTestId("continuado")).toContainText("Processo continuado: 2 itens entraram na fila.");
  await expect(page.getByRole("link", { name: "Acompanhar" })).toHaveAttribute("href", "/execucoes/exe_nova");
  expect(pedidos.filter((p) => p.caminho.endsWith("/continuar"))).toHaveLength(1);
  expect(erros).toEqual([]);
});

test("botão do e-mail de novo: diz quem já continuou e não continua", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page, { jaContinuado: true });
  await page.goto("/pendencias/pav_1");
  const ja = page.getByTestId("ja-continuado");
  await expect(ja).toContainText("Este processo já foi continuado há 5 min por Ana Lima pelo botão do e-mail.");
  await expect(ja).toContainText("vale uma vez");
  await expect(page.getByRole("button", { name: "Continuar processo" })).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/ja-continuado-1440.png`, fullPage: true, animations: "disabled" });
  expect(pedidos).toEqual([]);
  expect(erros).toEqual([]);
});

test("página Pendências: lista o que aguarda e continua", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page);
  await page.goto("/pendencias");
  const grupo = page.getByTestId("lista-de-pendencias").locator("[data-execucao='exe_1']");
  await expect(grupo).toContainText("Integração Contábil · Folha");
  await expect(grupo).toContainText("2 itens aguardando");
  await page.screenshot({ path: `${TELAS}/pendencias-1440.png`, fullPage: true, animations: "disabled" });
  await grupo.getByRole("button", { name: "Continuar processo" }).click();
  await expect(page.getByTestId("continuado")).toBeVisible();
  await expect.poll(() => pedidos.some((p) => p.caminho === "/pendencias/execucoes/exe_1/continuar")).toBe(true);
  expect(erros).toEqual([]);
});

test("aviso: as rubricas aparecem e Ignorar grava no cadastro antes de continuar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page);
  await page.goto("/pendencias/pav_1");
  const tabela = page.locator("[data-item='5081']").getByTestId("tabela-da-atencao");
  await expect(tabela.getByRole("row")).toHaveCount(4);
  const linha = (codigo: string) => tabela.getByRole("row").filter({ has: page.getByRole("cell", { name: codigo, exact: true }) });
  await expect(linha("10")).toContainText("no cadastro");  // já estava: sem botão
  await expect(page.locator("[data-item='5066']").getByTestId("tabela-da-atencao")).toHaveCount(0);  // sem tabela, nada
  await page.screenshot({ path: `${TELAS}/aviso-rubricas-1440.png`, fullPage: true, animations: "disabled" });
  await linha("450").getByRole("button", { name: "Ignorar" }).click();
  await expect(linha("450")).toContainText("no cadastro");
  expect(pedidos.find((p) => p.caminho.endsWith("/acoes/ignorar"))?.corpo).toEqual({ linhas: [0] });
  await expect(tabela.getByRole("button", { name: /Ignorar todas/ })).toHaveCount(0);  // falta uma só
  await linha("77").getByRole("button", { name: "Ignorar" }).click();
  await expect(linha("77")).toContainText("no cadastro");
  await page.getByRole("button", { name: "Continuar processo" }).click();
  await expect(page.getByTestId("continuado")).toBeVisible();
  expect(erros).toEqual([]);
});

test("página Pendências: Ignorar todas de uma vez", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page);
  await page.goto("/pendencias");
  const tabela = page.locator("[data-item='5081']").getByTestId("tabela-da-atencao");
  await tabela.getByRole("button", { name: "Ignorar todas (2)" }).click();
  await expect(tabela.getByText("no cadastro")).toHaveCount(3);
  expect(pedidos.find((p) => p.caminho.endsWith("/acoes/ignorar"))?.corpo).toEqual({});
  expect(erros).toEqual([]);
});

// -- formulários declarados pela automação (ADR-080) ------------------------------------------------------------------

const CONTAS = [["1101", "Caixa"], ["1102", "Bancos conta movimento"], ["2201", "Salários a pagar"], ["2202", "Férias a pagar"],
  ["2203", "INSS a recolher"], ["2204", "FGTS a recolher"], ["3101", "Despesas com salários"], ["3102", "Despesas com férias"],
  ["3103", "Encargos sociais"], ["3104", "Prêmios e gratificações"]].map(([valor, rotulo]) => ({ valor, rotulo }));

test("formulário da automação: duas automações diferentes na mesma tela, rascunho, erro marcado, continuar e cancelar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page);
  const em = (s: number) => new Date(Date.now() + s * 1000).toISOString();
  const base = { desde: em(-900), situacao: "aguardando", resolvida_em: null, resolvida_via: null, resolvida_por: null,
    continuacao_execucao_id: null, motivo_do_cancelamento: null };
  let rascunho: Record<string, Record<string, unknown>> = {};
  let cancelada = false;
  let continuada = false;
  const grupos = () => [
    ...(continuada ? [] : [{ execucao_id: "exe_f", automacao: { id: 7, nome: "Integração Contábil · Folha" }, pode_continuar: true, pode_cancelar: true, desde: em(-900),
      itens: [{ ...base, id: "pnd_f", item: "5081", rotulo: "Strass Matriz", motivo: "2 rubricas sem conta contábil",
        tabela: { colunas: [{ chave: "codigo", titulo: "Rubrica" }, { chave: "descricao", titulo: "Descrição" }],
          linhas: [{ codigo: 450, descricao: "Ajuda de custo" }, { codigo: 77, descricao: "Prêmio", sugerida: "3104" }] },
        formulario: { titulo: "Rubricas sem conta contábil", orientacao: "Escolha a conta de débito de cada rubrica.",
          contexto: { Empresa: "5081", "Competência": "11/2026" }, cancelavel: true,
          campos: [{ chave: "debito", titulo: "Conta de débito", tipo: "escolha", obrigatorio: true, opcoes: CONTAS, sugestao_de: "sugerida" }],
          destino: { tipo: "lista_do_item", lista: "rubricas_parametrizadas", chave: "codigo" } },
        respostas: rascunho, respostas_por: Object.keys(rascunho).length ? "TI Biason" : null, respostas_em: Object.keys(rascunho).length ? em(-5) : null }] }]),
    ...(cancelada ? [] : [{ execucao_id: "exe_c", automacao: { id: 9, nome: "Conferência de guias" }, pode_continuar: true, pode_cancelar: true, desde: em(-300),
      itens: [{ ...base, id: "pnd_c", item: "123", rotulo: "Padaria Central", motivo: "Guia com vencimento no fim de semana",
        tabela: { colunas: [{ chave: "guia", titulo: "Guia" }], linhas: [{ guia: "DARF 0561" }] },
        formulario: { titulo: "Confirme o pagamento", orientacao: null, contexto: {}, cancelavel: true,
          campos: [{ chave: "pagar", titulo: "Pagar mesmo assim?", tipo: "sim_nao", obrigatorio: true },
            { chave: "data", titulo: "Data do pagamento", tipo: "data" }],
          destino: { tipo: "resposta" } }, respostas: {} }] }]),
  ];
  await page.route(/\/api\/v1\/pendencias(\/execucoes\/exe_[fc]\/.*)?$/, async (route) => {
    const r = route.request();
    const caminho = new URL(r.url()).pathname.replace("/api/v1", "");
    const corpo = r.postData() ? JSON.parse(r.postData()!) : null;
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (r.method() !== "GET") pedidos.push({ metodo: r.method(), caminho, corpo });
    if (caminho === "/pendencias") return json({ execucoes: grupos() });
    if (caminho.endsWith("/respostas")) { rascunho = corpo.respostas; return json({ item: "5081", respostas: rascunho, salvo_em: em(0) }); }
    if (caminho === "/pendencias/execucoes/exe_f/continuar") {
      if (!corpo.respostas["5081"]["1"]) {
        return json({ error: { code: "RESPOSTAS_INVALIDAS", message: "Há respostas para corrigir nesta pendência.",
          details: { erros: { "5081": { "1": { debito: "Conta de débito: preencha." } } } } } }, 422);
      }
      continuada = true;
      return json({ execucao_id: "exe_nova", itens: ["5081"] });
    }
    if (caminho === "/pendencias/execucoes/exe_c/cancelar") { cancelada = true; return json({ execucao_id: "exe_c", itens: ["123"], situacao: "cancelada" }); }
    return route.fallback();
  });
  await page.goto("/pendencias");

  // Integração: o que fazer, o contexto, onde as respostas ficam e o progresso.
  const folha = page.locator("[data-execucao=exe_f]");
  await expect(folha.getByTestId("cabecalho-do-formulario")).toContainText("Escolha a conta de débito de cada rubrica.");
  await expect(folha.getByTestId("cabecalho-do-formulario")).toContainText("Competência: 11/2026");
  await expect(folha.getByTestId("onde-ficam")).toContainText("valem também para as próximas execuções");
  await expect(folha.getByTestId("progresso-do-item")).toContainText("0 de 2 linhas resolvidas");
  await expect(folha.getByTestId("salvar-rascunho")).toBeDisabled();
  // Conta escolhida com busca pela descrição; a sugestão só entra com um clique.
  await folha.getByRole("combobox", { name: "Conta de débito: 450" }).click();
  await page.getByLabel("Buscar em Conta de débito: 450").fill("salários a");
  await page.getByRole("option", { name: /2201/ }).getByRole("button").click();
  await expect(folha.getByRole("combobox", { name: "Conta de débito: 450" })).toContainText("2201 · Salários a pagar");
  await expect(folha.getByTestId("progresso-do-item")).toContainText("1 de 2 linhas resolvidas");
  await page.screenshot({ path: `${TELAS}/formulario-rubricas-1440.png`, fullPage: true, animations: "disabled" });

  // Continuar sem a segunda: o Portal recusa e o campo fica marcado; o que foi digitado continua na tela.
  await folha.getByTestId("continuar-processo").click();
  await expect(folha.getByTestId("erro-do-campo")).toHaveText("Conta de débito: preencha.");
  await expect(folha.getByRole("combobox", { name: "Conta de débito: 450" })).toContainText("2201");
  await folha.getByTestId("usar-sugestao").click();
  await expect(folha.getByTestId("erro-do-campo")).toHaveCount(0);
  await folha.getByTestId("salvar-rascunho").click();
  await expect(folha.getByTestId("rascunho-salvo")).toContainText("por TI Biason");
  expect(pedidos.find((p) => p.metodo === "PUT")?.corpo).toEqual({ respostas: { "0": { debito: "2201" }, "1": { debito: "3104" } } });
  await folha.getByTestId("continuar-processo").click();
  await expect(page.getByTestId("continuado")).toContainText("1 item entrou na fila");
  await expect(folha).toHaveCount(0);

  // Outra automação, outros campos (sim/não e data), na mesma tela, sem nada dela no Portal; cancelar pede o motivo.
  const guias = page.locator("[data-execucao=exe_c]");
  await expect(guias.getByTestId("onde-ficam")).toContainText("valem só para continuar este processo");
  await guias.getByLabel("Pagar mesmo assim?: DARF 0561").selectOption("sim");
  await guias.getByLabel("Data do pagamento: DARF 0561").fill("2026-12-18");
  await expect(guias.getByTestId("progresso-do-item")).toContainText("1 de 1 linha resolvida");
  await page.screenshot({ path: `${TELAS}/formulario-outra-automacao-1440.png`, fullPage: true, animations: "disabled" });
  await guias.getByTestId("cancelar-pendencia").click();
  await expect(page.getByTestId("confirmar-cancelamento")).toBeDisabled();
  await page.getByTestId("motivo-do-cancelamento").fill("guia refeita pela contabilidade");
  await page.getByTestId("confirmar-cancelamento").click();
  await expect(guias).toHaveCount(0);
  expect(pedidos.find((p) => p.caminho.endsWith("/cancelar"))?.corpo).toEqual({ motivo: "guia refeita pela contabilidade" });
  expect(erros.filter((e) => !/422/.test(e))).toEqual([]);
});

test("Painel: quem pode resolver vê no alto quantos processos esperam, com o atalho", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros } = await preparar(page);
  await page.route(/\/api\/v1\/painel$/, (route) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
    gerado_em: new Date().toISOString(), central: false, execucoes: [], maquinas: [], aguardando: { fila: [], perdidos: [] },
    fila: { esperando: 0, perdidos: 0, termina_em: null, sem_previsao: 0 } }) }));
  await page.goto("/dashboard");
  const aviso = page.getByTestId("aviso-de-pendencias");
  await expect(aviso).toContainText("1 processo espera você");
  await expect(aviso).toContainText("Integração Contábil · Folha");
  await aviso.getByRole("link", { name: "Resolver" }).click();
  await expect(page).toHaveURL(/\/pendencias$/);
  expect(erros).toEqual([]);
});

test("captcha agora: aparece no topo com o print, o que fazer, a máquina e o tempo que falta; parar pede o Portal", async ({ page }) => {
  // ADR-094: a automação espera uma pessoa na máquina; a página relê /pendencias/agora sozinha.
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page);
  const desde = new Date(Date.now() - 60_000).toISOString();
  const vence = new Date(Date.now() + 9 * 60_000 + 30_000).toISOString();
  let esperando = true;
  await page.route(`${API_DE_TESTE}/pendencias/agora`, (route) => route.fulfill({ status: 200, contentType: "application/json",
    body: JSON.stringify({ agora: esperando ? [{ id: "att_1:7", execucao_id: "exe_9", automacao: { id: 3, nome: "DET" }, maquina: "MAQ10",
      item: "123", item_rotulo: "Empresa 123", motivo: "CAPTCHA no gov.br", orientacao: "Resolva o desafio na janela do Chrome.",
      prazo_s: 600, desde, vence_em: vence, imagem_id: null, pode_parar: true }] : [] }) }));
  await page.route(`${API_DE_TESTE}/fila/execucoes/exe_9/parar`, (route) => {
    pedidos.push({ metodo: "POST", caminho: "/fila/execucoes/exe_9/parar", corpo: JSON.parse(route.request().postData() ?? "{}") });
    esperando = false;
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ execution_id: "exe_9", modo: "agora" }) });
  });
  await page.goto("/pendencias");
  const bloco = page.getByTestId("esperando-agora");
  await expect(bloco).toContainText("Esperando você agora, na máquina");
  await expect(bloco).toContainText("DET");
  await expect(bloco).toContainText("CAPTCHA no gov.br");
  await expect(bloco).toContainText("Resolva o desafio na janela do Chrome.");
  await expect(bloco).toContainText("MAQ10");
  await expect(bloco).toContainText("Empresa 123");
  await expect(bloco.getByTestId("tempo-restante")).toHaveText(/^9:[0-5]\d$/);
  await page.screenshot({ path: `${TELAS}/esperando-agora-1440.png`, fullPage: true, animations: "disabled" });
  await bloco.getByRole("button", { name: "Parar a execução agora" }).click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/fila/execucoes/exe_9/parar")?.corpo).toMatchObject({ modo: "agora" });
  await expect(page.getByTestId("esperando-agora")).toHaveCount(0);
  expect(erros).toEqual([]);
});
