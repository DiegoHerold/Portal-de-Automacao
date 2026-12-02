import { mkdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * A janela da máquina (ADR-033, Fase 5c): o aplicativo do Portal Biason na própria máquina. Menu (Início, Automações,
 * Execuções) e as vistas, tudo só desta máquina; a execução abre dentro da janela. API e janela (WebView2) simuladas.
 */

const TELAS = "test-results/telas/janela-da-maquina";
mkdirSync(TELAS, { recursive: true });

type Pedido = { metodo: string; caminho: string; busca: string; corpo: unknown };

const FORMULARIO = {
  origem: "portal", versao: 1, pode_editar: false, item: null, colunas: [], tipos: [],
  entrada: [{ chave: "competencia", rotulo: "Competência", tipo: "mes_ano", obrigatorio: true, padrao: null, opcoes: [], ajuda: null,
              afeta_trabalho: false, origem: "automacao", fora_de_uso: false }],
};

function acompanhamento(agora: number) {
  const em = (s: number) => new Date(agora + s * 1000).toISOString();
  return {
    gerado_em: new Date(agora).toISOString(),
    execucao: { id: "exe_a", status: "running", criada_em: em(-900), iniciada_em: em(-840), concluida_em: null, falha: null, solicitante: "1" },
    automacao: { id: 7, nome: "Integração Contábil · Folha", versao: "2.0.0" },
    pode: { ver_telas_e_logs: false, controlar: true },
    rodando: true, decorrido_s: 840, falta_s: 1260, termino_previsto: em(1260),
    jobs: [{ job_id: "job_a", status: "running", pool: "interactive", itens: ["5066"], maquina_id: "mch_65", maquina_nome: "MAQ65",
             modo: "agent", tentativa: 1, desde: em(-840), falta_s: 1260, motivo_sem_previsao: null, termino_previsto: em(1260), falha: null }],
    agora: {
      etapa_atual: { etapa: "rubricas", item: "5066", desde: em(-300), tarefas_previstas: 50 },
      item_atual: { item: "5066", rotulo: "Empresa 5066", desde: em(-600) },
      progresso: { atual: 18, total: 50, rotulo: "centro 18 de 50", item: "5066" },
      pausa: null, conclusao: null, tela: null, passos: [], atencoes: [],
    },
    estimativa: { jobs: [{ job_id: "job_a", etapas: [
      { etapa: "rubricas", nome: "Rubricas", item: "5066", estimativa_s: 1500, base: { tipo: "item", amostras: 5, texto: "últimas 5 execuções do item" },
        motivo: null, motivo_texto: null, situacao: "executando", real_s: null, tarefas_previstas: 50, tarefas_feitas: 18 },
    ] }] },
    situacao: null,
  };
}

async function preparar(page: Page, { logado = true, extra = {} }: { logado?: boolean; extra?: Record<string, unknown> } = {}) {
  const pedidos: Pedido[] = [];
  const erros: string[] = [];
  page.on("console", (m) => m.type() === "error" && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  page.on("dialog", (d) => void d.accept());
  await page.addInitScript((comToken) => {
    if (comToken) window.localStorage.setItem("portal_token", "token-de-teste");
    window.localStorage.setItem("portal_theme", "light");
  }, logado);
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  const agora = Date.now();
  const em = (s: number) => new Date(agora + s * 1000).toISOString();
  const historico = [
    { execucao_id: "exe_v1", automation_id: 7, automacao: "Integração Contábil · Folha", status: "succeeded", origem: "manual", pedida_por: "1",
      inicio: em(-7200), fim: em(-6600), duracao_s: 600, local: false, jobs: 1 },
    { execucao_id: "exe_v2", automation_id: 9, automacao: "Conferência de guias", status: "failed", origem: "schedule", pedida_por: null,
      inicio: em(-9000), fim: em(-8800), duracao_s: 200, local: false, jobs: 1 },
    { execucao_id: "exe_v3", automation_id: 30, automacao: "Conferência (local · MAQ65)", status: "cancelled", origem: "local", pedida_por: "1",
      inicio: em(-12000), fim: em(-11900), duracao_s: 100, local: true, jobs: 1 },
  ];
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const caminho = url.pathname.replace("/api/v1", "");
    let corpo: unknown = null;
    try {
      corpo = req.postData() ? JSON.parse(req.postData()!) : null;
    } catch {
      corpo = req.postData(); // multipart (o ZIP do Publicar)
    }
    pedidos.push({ metodo: req.method(), caminho, busca: url.search, corpo });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (caminho === "/auth/me") return json({ id: 1, email: "operador@teste.invalid", name: "Operador de Teste", role: "operator", permissions: [], rbac_permissions: [] });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/janela/agt_maq65") return json({
      gerado_em: em(0),
      maquina: { id: "mch_65", nome: "MAQ65", online: true, agent_id: "agt_maq65", executa: true },
      automacoes: [
        { id: 7, nome: "Integração Contábil · Folha", descricao: "Rubricas, conferência e TXT por empresa.", pode_executar: true, pode_controlar: true, pode_ver_telas_e_logs: true },
        { id: 9, nome: "Conferência de guias", descricao: null, pode_executar: false, pode_controlar: false, pode_ver_telas_e_logs: false },
      ],
      rodando: [{
        execucao_id: "exe_a", job_id: "job_a", automation_id: 7, automacao: "Integração Contábil · Folha", maquina_id: "mch_65",
        maquina: "MAQ65", modo: "agent", itens: [{ chave: "5066", rotulo: "Empresa 5066" }], tentativa: 1, desde: em(-600),
        decorrido_s: 600, falta_s: 300, motivo_sem_previsao: null, termino_previsto: em(300),
        etapa: { etapa: "rubricas", item: "5066" }, item: { item: "5066", rotulo: "Empresa 5066" },
        progresso: { atual: 18, total: 50, rotulo: null }, pausa: null, atencoes: 0, situacao: null,
        pode_controlar: true, pode_ver_tela: true, tela: null,
        log: [{ id: "l1", nivel: "info", texto: "Abrindo a empresa 5066", item: "5066", espera: false, quando: em(-30) }],
      }],
      ultimas: historico.map(({ execucao_id, automation_id, status, inicio, fim, duracao_s }) => ({ execucao_id, automation_id, status, inicio, fim, duracao_s })),
      fila: [{ job_id: "job_b", execucao_id: "exe_b", automation_id: 7, automacao: "Integração Contábil · Folha", itens: ["5081"],
               maquina_id: "mch_65", maquina: "MAQ65", inicio_previsto: em(300), enfileirado_em: em(-60), motivos: [] }],
      ...extra,
    });
    if (caminho === "/janela/agt_maq65/execucoes") {
      const situacao = url.searchParams.get("situacao");
      const automacao = url.searchParams.get("automacao");
      const grupos: Record<string, string[]> = { concluidas: ["succeeded"], com_falha: ["failed"], canceladas: ["cancelled"] };
      const lista = historico.filter((h) => (!situacao || grupos[situacao].includes(h.status)) && (!automacao || String(h.automation_id) === automacao));
      return json({ resumo: { total: 3, concluidas: 1, com_falha: 1, canceladas: 1, rodando: 1 }, execucoes: lista, cursor: null });
    }
    if (caminho === "/execucoes/exe_a/acompanhar") return json(acompanhamento(agora));
    if (caminho === "/execucoes/exe_a/logs") return json({ logs: [], cursor: null });
    if (caminho === "/janela/agt_maq65/pastas" && req.method() === "POST") return json({ automation_id: 31, nome: "Eco (local · MAQ65)", chave: "biason.eco-local-maq65", versao: "1.0.0", nova: true }, 201);
    if (caminho === "/janela/agt_maq65/pastas/30" && req.method() === "DELETE") return route.fulfill({ status: 204, body: "" });
    if (caminho === "/categories") return json([{ id: 3, name: "Fiscal", slug: "fiscal" }]);
    if (caminho === "/automations/import/upload") return json({
      staging_id: "stg_1", key: "conf", name: "Conferência", version: "1.2.0", runtime_id: "python", entrypoint_type: "python-module",
      source_type: "manual_upload", already_imported: false, validation_status: "valid", errors: [], package_sha256: "x", package_size: 10 });
    if (caminho === "/automations/import/stg_1/confirm") return json({ id: 99, version: "1.2.0" });
    if (caminho === "/automations/7/formulario") return json(FORMULARIO);
    if (caminho === "/automations/30/formulario") return json({ ...FORMULARIO, entrada: [] });
    if (caminho === "/automations/30/itens/pedir-execucao") return json({ execution_id: "exe_l", jobs: [{ job_id: "jl", existente: false }] }, 201);
    if (caminho === "/automations/7/itens/pedir-execucao") return json({ execution_id: "exe_x", jobs: [{ job_id: "j", existente: false }] }, 201);
    if (/^\/fila\/execucoes\/\w+\/parar$/.test(caminho)) return json({ execution_id: "exe_a", modo: (corpo as { modo?: string })?.modo, canceladas_na_fila: 1, avisadas: 0, no_agent: 0 });
    return json([]);
  });
  return { pedidos, erros };
}

test("início: números, o que roda com Parar e Abrir, a fila com Cancelar e as últimas", async ({ page }) => {
  await page.setViewportSize({ width: 1100, height: 760 });
  const { pedidos, erros } = await preparar(page);
  await page.goto("/janela/agt_maq65");
  const janela = page.getByTestId("janela");
  await expect(janela).toContainText("Olá, Operador");
  await expect(page.getByTestId("numero")).toHaveCount(4);
  await expect(page.getByTestId("rodando")).toContainText("18/50");
  await expect(page.getByTestId("log")).toContainText("Abrindo a empresa 5066");
  await expect(page.getByTestId("terminada")).toHaveCount(3);
  await page.screenshot({ path: `${TELAS}/janela-inicio.png`, animations: "disabled" });

  // Cancelar o que está na fila desta máquina (pergunta antes).
  await page.getByRole("button", { name: "Cancelar Integração Contábil · Folha na fila" }).click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/fila/execucoes/exe_b/parar")?.corpo).toEqual({ modo: "agora" });

  // Parar o que roda: o mesmo Parar do Portal.
  await page.getByRole("button", { name: "Parar a execução" }).first().click();
  await page.getByRole("dialog").getByRole("button", { name: "Parar depois do item" }).click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/fila/execucoes/exe_a/parar")?.corpo).toEqual({ modo: "apos_item" });

  // Abrir: a execução abre dentro da janela, sem as saídas para o Portal.
  await page.getByRole("button", { name: "Abrir a execução" }).click();
  await expect(page).toHaveURL(/#execucao\/exe_a$/);
  await expect(janela).toContainText("Rubricas");
  await expect(page.getByRole("link", { name: "Detalhes técnicos" })).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/janela-execucao.png`, animations: "disabled" });
  await page.getByRole("button", { name: "Voltar" }).click();
  await expect(janela).toContainText("Olá, Operador");
  expect(pedidos.filter((p) => !p.caminho.startsWith("/janela/agt_maq65") && !p.caminho.startsWith("/execucoes/exe_a")
    && !p.caminho.startsWith("/fila/execucoes/") && !["/auth/me", "/painel/avisos", "/auth/opcoes"].includes(p.caminho)).map((p) => p.caminho)).toEqual([]);
  expect(erros).toEqual([]);
});

test("automações: lista com filtros, Executar preso à máquina e o detalhe com as execuções dela", async ({ page }) => {
  await page.setViewportSize({ width: 1100, height: 760 });
  const { pedidos, erros } = await preparar(page);
  await page.goto("/janela/agt_maq65");
  await page.getByTestId("menu-automacoes").click();
  await expect(page).toHaveURL(/#automacoes$/);
  await expect(page.getByTestId("automacao-da-maquina")).toHaveCount(2);
  await expect(page.getByTestId("automacao-da-maquina").first()).toContainText("rodando · 18/50");
  await expect(page.getByTestId("automacao-da-maquina").nth(1)).toContainText("Falhou");
  // Sem permissão de executar, sem o botão.
  await expect(page.getByRole("button", { name: /Executar Conferência de guias/ })).toHaveCount(0);
  await page.getByLabel("Buscar automação").fill("guias");
  await expect(page.getByTestId("automacao-da-maquina")).toHaveCount(1);
  await page.getByLabel("Buscar automação").fill("");
  await page.screenshot({ path: `${TELAS}/janela-automacoes.png`, animations: "disabled" });

  await page.getByRole("button", { name: "Executar Integração Contábil · Folha nesta máquina" }).click();
  const dialogo = page.getByRole("dialog");
  await dialogo.getByLabel(/Competência/).fill("2026-11");
  await dialogo.getByRole("button", { name: "Executar" }).click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/automations/7/itens/pedir-execucao")?.corpo).toMatchObject({ maquina_id: "mch_65" });

  // O detalhe: o que roda dela, a fila dela e as execuções dela nesta máquina.
  await page.getByTestId("automacao-da-maquina").first().locator("button").first().click();
  await expect(page).toHaveURL(/#automacao\/7$/);
  await expect(page.getByRole("heading", { name: "Integração Contábil · Folha" })).toBeVisible();
  await expect.poll(() => pedidos.some((p) => p.caminho === "/janela/agt_maq65/execucoes" && p.busca.includes("automacao=7"))).toBe(true);
  await expect(page.getByTestId("historico").getByTestId("terminada")).toHaveCount(1);
  await page.screenshot({ path: `${TELAS}/janela-automacao.png`, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("execuções: o histórico desta máquina com filtros, e cada uma abre dentro da janela", async ({ page }) => {
  await page.setViewportSize({ width: 1100, height: 760 });
  const { pedidos, erros } = await preparar(page);
  await page.goto("/janela/agt_maq65#execucoes");
  await expect(page.getByRole("heading", { name: "Execuções nesta máquina" })).toBeVisible();
  await expect(page.getByTestId("historico").getByTestId("terminada")).toHaveCount(3);
  await expect(page.getByTestId("historico")).toContainText("Agendamento");
  await page.screenshot({ path: `${TELAS}/janela-execucoes.png`, animations: "disabled" });
  await page.getByRole("button", { name: /Com falha/ }).click();
  await expect(page.getByTestId("historico").getByTestId("terminada")).toHaveCount(1);
  expect(pedidos.some((p) => p.busca.includes("situacao=com_falha"))).toBe(true);
  await page.getByLabel("Período").selectOption("90");
  await expect.poll(() => pedidos.some((p) => p.busca.includes("dias=90"))).toBe(true);
  expect(erros).toEqual([]);
});

test("no estreito, o menu fica só com os ícones e a vista ocupa o resto", async ({ page }) => {
  await page.setViewportSize({ width: 480, height: 760 });
  const { erros } = await preparar(page);
  await page.goto("/janela/agt_maq65");
  await expect(page.getByTestId("menu-inicio")).toBeVisible();
  await expect(page.getByTestId("menu-inicio").getByText("Início")).toBeHidden();
  await page.getByTestId("menu-automacoes").click();
  await expect(page.getByTestId("automacao-da-maquina")).toHaveCount(2);
  await page.screenshot({ path: `${TELAS}/janela-480.png`, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("sem login vai para o login da janela (desta máquina) e volta para a janela", async ({ page }) => {
  await preparar(page, { logado: false });
  await page.goto("/janela/agt_maq65");
  await expect(page).toHaveURL(/\/login\?janela=agt_maq65$/);
  await expect(page.getByTestId("acesso-da-janela")).toContainText("Entrar nesta máquina");
  await expect(page.getByLabel(/e-mail/i)).toBeVisible();
  await page.screenshot({ path: `${TELAS}/janela-login.png`, animations: "disabled" });
  expect(await page.evaluate(() => window.sessionStorage.getItem("portal.voltar_para"))).toBe("/janela/agt_maq65");
});

test("o login da janela pede a sessão só desta máquina", async ({ page }) => {
  const { pedidos } = await preparar(page, { logado: false });
  await page.route(`${API_DE_TESTE}/auth/login`, (route) => {
    pedidos.push({ metodo: "POST", caminho: "/auth/login", busca: "", corpo: JSON.parse(route.request().postData() ?? "{}") });
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ access_token: "tok-da-janela", token_type: "bearer", janela: "agt_maq65" }) });
  });
  await page.goto("/login?janela=agt_maq65");
  await page.getByLabel(/e-mail/i).fill("operador@teste.invalid");
  await page.getByLabel(/senha/i).first().fill("uma-senha");
  await page.getByRole("button", { name: /Entrar/ }).first().click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/auth/login")?.corpo).toMatchObject({ janela: "agt_maq65" });
});

/** A janela (WebView2) simulada: responde aos pedidos como o Portal Biason responderia e guarda o que a página pediu. */
async function naCascaSimulada(page: Page) {
  await page.addInitScript(() => {
    const ouvintes: ((e: { data: unknown }) => void)[] = [];
    const pedidos: { pedido: string; dados: unknown }[] = [];
    (window as unknown as { __casca: unknown }).__casca = pedidos;
    const respostas: Record<string, unknown> = {
      pastas: [{ automation_id: 30, caminho: "C:\\dev\\conferencia", existe: true }],
      escolher_pasta: { selecao: "sel-1", nome: "eco-dev", manifesto: "id: biason.eco\nname: Eco\n" },
      lembrar_pasta: null, abrir_pasta: null, esquecer_pasta: null,
      empacotar_pasta: { arquivo: "conferencia.zip", zip_base64: "UEsFBgAAAAAAAAAAAAAAAAAAAAAAAA==", tamanho: 22, arquivos: 4 },
      rodar_pasta: { confirmado: true, comando: ".venv\\Scripts\\python -m conferencia" },
      ler_pasta: { nome: "conferencia", manifesto: "id: conf\nname: Conferência\n" },
      login_microsoft: { id_token: "id-token-da-microsoft" },
      arquivos_da_pasta: { arquivos: [{ caminho: "automation.yaml", sha256: "a".repeat(64), tamanho: 40 }], manifesto: "id: conf\n" },
      assinar_pasta: { manifesto: { tipo: "pasta" }, assinaturas: [{ key_id: "0123456789abcdef", alg: "ES256", assinatura: "x" }] },
      // Primeira vez (ADR-043): a janela criou a raiz e as chaves com a senha dela e devolve a raiz e a declaração.
      preparar_assinatura: { raiz_pem: "-----BEGIN PUBLIC KEY-----\nRAIZ\n-----END PUBLIC KEY-----\n",
                             declaracao: { declaracao: { sequencia: 1 }, assinatura: { key_id: "fedcba9876543210" } } },
    };
    (window as unknown as { chrome: unknown }).chrome = {
      webview: {
        addEventListener: (_t: string, f: (e: { data: unknown }) => void) => ouvintes.push(f),
        postMessage: (m: { id: string; pedido: string; dados: unknown }) => {
          pedidos.push({ pedido: m.pedido, dados: m.dados });
          // O lembrete da sessão (ADR-044): guardado, lido e esquecido como a janela faria.
          const guardado = window as unknown as { __lembrete?: string };
          if (m.pedido === "lembrar_sessao") guardado.__lembrete = (m.dados as { lembrete: string }).lembrete;
          if (m.pedido === "esquecer_sessao") guardado.__lembrete = undefined;
          if (["lembrar_sessao", "esquecer_sessao", "sessao_lembrada"].includes(m.pedido)) {
            const dados = m.pedido === "sessao_lembrada" && guardado.__lembrete ? { lembrete: guardado.__lembrete } : null;
            setTimeout(() => ouvintes.forEach((f) => f({ data: { id: m.id, ok: true, dados } })), 10);
            return;
          }
          if (m.pedido === "rodar_pasta" && (window as unknown as { __naoConfirma?: boolean }).__naoConfirma) {
            setTimeout(() => ouvintes.forEach((f) => f({ data: { id: m.id, ok: true, dados: null } })), 10);
            return;
          }
          const ok = m.pedido in respostas;
          setTimeout(() => ouvintes.forEach((f) => f({ data: { id: m.id, ok, dados: respostas[m.pedido], erro: ok ? undefined : "pedido desconhecido" } })), 10);
        },
      },
    };
  });
}

const LOCAL = { id: 30, nome: "Conferência (local · MAQ65)", descricao: null, pode_executar: true, pode_controlar: true,
                pode_ver_telas_e_logs: true, pasta: "conferencia", chave_da_pasta: "conf" };

test("pastas locais na janela: adicionar, rodar (com a confirmação da janela), no terminal, abrir, atualizar e tirar", async ({ page }) => {
  await page.setViewportSize({ width: 1100, height: 760 });
  await naCascaSimulada(page);
  const { pedidos, erros } = await preparar(page, { extra: { pode_gerenciar: true, locais: [LOCAL] } });
  const casca = () => page.evaluate(() => (window as unknown as { __casca: { pedido: string; dados: unknown }[] }).__casca);
  await page.goto("/janela/agt_maq65#automacoes");
  await page.getByRole("button", { name: /Pastas locais/ }).click();
  await expect(page.getByTestId("pasta-local")).toHaveCount(1);
  await expect(page.getByTestId("pasta-local")).toContainText("local · sem assinatura");

  // Rodar: a janela confirma (caixa do Windows) antes; sem o "Sim", nada vai ao Portal.
  await page.evaluate(() => { (window as unknown as { __naoConfirma: boolean }).__naoConfirma = true; });
  await page.getByRole("button", { name: "Rodar Conferência (local · MAQ65) nesta máquina" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Rodar" }).click();
  await expect.poll(async () => (await casca()).filter((p) => p.pedido === "rodar_pasta").length).toBe(1);
  expect(pedidos.some((p) => p.caminho === "/automations/30/itens/pedir-execucao")).toBe(false);
  await page.evaluate(() => { (window as unknown as { __naoConfirma: boolean }).__naoConfirma = false; });
  await page.getByRole("dialog").getByRole("button", { name: "Rodar" }).click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/automations/30/itens/pedir-execucao")?.corpo)
    .toMatchObject({ local: true, maquina_id: "mch_65" });

  // No terminal, pelo menu "…".
  await page.getByRole("button", { name: "Mais ações de Conferência (local · MAQ65)" }).click();
  await page.getByRole("menuitem", { name: "Rodar num terminal" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Rodar" }).click();
  await expect.poll(async () => (await casca()).filter((p) => p.pedido === "rodar_pasta").at(-1)?.dados)
    .toEqual({ automation_id: 30, nome: "Conferência (local · MAQ65)", terminal: true });

  // O detalhe da pasta: caminho, e as ações do menu.
  await page.getByTestId("pasta-local").locator("button").first().click();
  await expect(page.getByTestId("caminho-da-pasta")).toHaveText("C:\\dev\\conferencia");
  await page.screenshot({ path: `${TELAS}/janela-pasta-local.png`, animations: "disabled" });
  const menu = async (item: string) => {
    await page.getByRole("button", { name: "Mais ações de Conferência (local · MAQ65)" }).click();
    await page.getByRole("menuitem", { name: item }).click();
  };
  await menu("Abrir a pasta");
  await expect.poll(async () => (await casca()).find((p) => p.pedido === "abrir_pasta")?.dados).toEqual({ automation_id: 30 });
  await menu("Atualizar do automation.yaml");
  await expect.poll(() => pedidos.find((p) => p.metodo === "POST" && p.caminho === "/janela/agt_maq65/pastas")?.corpo)
    .toEqual({ pasta: "conferencia", manifesto: "id: conf\nname: Conferência\n" });
  // Publicar (Importar do Catálogo) não está na janela: a sessão dela é só desta máquina.
  await page.getByRole("button", { name: "Mais ações de Conferência (local · MAQ65)" }).click();
  await expect(page.getByRole("menuitem", { name: "Publicar esta pasta" })).toHaveCount(0);
  await page.keyboard.press("Escape");
  await menu("Tirar desta máquina");
  await expect.poll(() => pedidos.some((p) => p.metodo === "DELETE" && p.caminho === "/janela/agt_maq65/pastas/30")).toBe(true);
  await expect.poll(async () => (await casca()).find((p) => p.pedido === "esquecer_pasta")?.dados).toEqual({ automation_id: 30 });

  // Adicionar pasta: escolhe no Windows, registra no Portal e liga na janela.
  pedidos.length = 0;
  await page.getByTestId("adicionar-pasta").click();
  await expect.poll(() => pedidos.find((p) => p.metodo === "POST" && p.caminho === "/janela/agt_maq65/pastas")?.corpo)
    .toEqual({ pasta: "eco-dev", manifesto: "id: biason.eco\nname: Eco\n" });
  await expect.poll(async () => (await casca()).find((p) => p.pedido === "lembrar_pasta")?.dados).toEqual({ selecao: "sel-1", automation_id: 31 });
  expect(erros).toEqual([]);
});

test("no navegador comum não há Adicionar pasta nem Rodar de pasta local", async ({ page }) => {
  const { erros } = await preparar(page, { extra: { pode_gerenciar: true, locais: [LOCAL] } });
  await page.goto("/janela/agt_maq65#automacoes");
  await expect(page.getByTestId("automacao-da-maquina")).toHaveCount(2);
  await expect(page.getByTestId("adicionar-pasta")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Rodar Conferência/ })).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("login da janela: entrar com a conta do Windows (a janela traz o token da Microsoft e o Portal abre a sessão desta máquina)", async ({ page }) => {
  await page.setViewportSize({ width: 1000, height: 760 });
  await naCascaSimulada(page);
  const { pedidos, erros } = await preparar(page, { logado: false });
  await page.route(`${API_DE_TESTE}/auth/opcoes`, (route) => route.fulfill({ status: 200, contentType: "application/json",
    body: JSON.stringify({ microsoft: true, janela_microsoft: { tenant: "11111111-2222-3333-4444-555555555555", client_id: "12345678-aaaa-bbbb-cccc-1234567890ab" } }) }));
  await page.route(`${API_DE_TESTE}/auth/microsoft/janela`, (route) => {
    pedidos.push({ metodo: "POST", caminho: "/auth/microsoft/janela", busca: "", corpo: JSON.parse(route.request().postData() ?? "{}") });
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ access_token: "tok-da-janela", token_type: "bearer", janela: "agt_maq65" }) });
  });
  await page.goto("/janela/agt_maq65");
  await expect(page).toHaveURL(/\/login\?janela=agt_maq65$/);
  await expect(page.getByTestId("entrar-pela-janela")).toBeVisible();
  // O login web da Microsoft (que não fecha dentro da janela) não aparece aqui.
  await expect(page.getByTestId("entrar-com-microsoft")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/janela-login-windows.png`, animations: "disabled" });
  await page.getByRole("button", { name: "Entrar com a conta do Windows" }).click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/auth/microsoft/janela")?.corpo)
    .toEqual({ id_token: "id-token-da-microsoft", janela: "agt_maq65" });
  const casca = await page.evaluate(() => (window as unknown as { __casca: { pedido: string; dados: unknown }[] }).__casca);
  expect(casca.find((c) => c.pedido === "login_microsoft")?.dados).toMatchObject({ modo: "windows", client_id: "12345678-aaaa-bbbb-cccc-1234567890ab" });
  await expect(page).toHaveURL(/\/janela\/agt_maq65/);
  await expect(page.getByTestId("janela")).toContainText("Olá, Operador");
  expect(erros).toEqual([]);
});

test("assinar a pasta na janela: na 1ª vez configura (raiz e declaração), depois lê e assina com a senha dela; o Portal confere", async ({ page }) => {
  await page.setViewportSize({ width: 1100, height: 760 });
  await naCascaSimulada(page);
  let assinada = false;
  // O getter roda a cada pedido da janela: depois de assinada, a lista já vem com o selo.
  const { pedidos, erros } = await preparar(page, { extra: {
    pode_gerenciar: true,
    get locais() { return [{ ...LOCAL, pode_assinar: true, assinada: assinada ? "1.0.0-pasta.1" : null }]; },
  } });
  await page.route(`${API_DE_TESTE}/janela/agt_maq65/pastas/30/assinatura/pedido`, (route) => {
    pedidos.push({ metodo: "POST", caminho: "/janela/agt_maq65/pastas/30/assinatura/pedido", busca: "", corpo: JSON.parse(route.request().postData() ?? "{}") });
    return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({
      pedido: "pas_1", versao_id: 77, versao: "1.0.0-pasta.1", manifesto: { tipo: "pasta", versao: "1.0.0-pasta.1" },
      hash_do_manifesto: "f".repeat(64), chaves_declaradas: ["0123456789abcdef"] }) });
  });
  await page.route(`${API_DE_TESTE}/janela/agt_maq65/pastas/30/assinatura`, (route) => {
    pedidos.push({ metodo: "POST", caminho: "/janela/agt_maq65/pastas/30/assinatura", busca: "", corpo: JSON.parse(route.request().postData() ?? "{}") });
    assinada = true;
    return route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ situacao: "assinada", versao: "1.0.0-pasta.1" }) });
  });
  const SEM_RAIZ = { raiz: null, declaracao: null, proxima_sequencia: 1, pode_configurar: true };
  await page.route(`${API_DE_TESTE}/janela/agt_maq65/assinatura`, (route) => {
    const metodo = route.request().method();
    pedidos.push({ metodo, caminho: "/janela/agt_maq65/assinatura", busca: "",
                   corpo: metodo === "POST" ? JSON.parse(route.request().postData() ?? "{}") : undefined });
    return metodo === "POST"
      ? route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ situacao: "recebida", sequencia: 1 }) })
      : route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(SEM_RAIZ) });
  });
  await page.goto("/janela/agt_maq65#automacoes");
  await expect(page.getByTestId("pasta-local")).toContainText("sem assinatura");
  await page.getByRole("button", { name: "Mais ações de Conferência (local · MAQ65)" }).click();
  await page.getByRole("menuitem", { name: "Assinar esta pasta" }).click();
  // Antes de tudo, a janela vê a situação do Portal e (1ª vez) devolve a raiz e a declaração, que vão ao Portal.
  await expect.poll(() => pedidos.find((p) => p.metodo === "POST" && p.caminho === "/janela/agt_maq65/assinatura")?.corpo).toMatchObject({
    raiz_pem: expect.stringContaining("BEGIN PUBLIC KEY"), declaracao: { assinatura: { key_id: "fedcba9876543210" } } });
  // O Portal recebe só a lista de arquivos e o automation.yaml; a janela recebe o pedido e devolve o envelope.
  await expect.poll(() => pedidos.find((p) => p.caminho.endsWith("/assinatura/pedido"))?.corpo)
    .toEqual({ arquivos: [{ caminho: "automation.yaml", sha256: "a".repeat(64), tamanho: 40 }], manifesto: "id: conf\n" });
  const casca = () => page.evaluate(() => (window as unknown as { __casca: { pedido: string; dados: unknown }[] }).__casca);
  await expect.poll(async () => (await casca()).find((c) => c.pedido === "assinar_pasta")?.dados).toMatchObject({
    automation_id: 30, hash_do_manifesto: "f".repeat(64), chaves_declaradas: ["0123456789abcdef"] });
  await expect.poll(() => pedidos.find((p) => p.caminho.endsWith("/pastas/30/assinatura"))?.corpo).toMatchObject({ versao_id: 77 });
  await expect(page.getByTestId("pasta-assinada")).toContainText("1.0.0-pasta.1");
  expect((await casca()).find((c) => c.pedido === "preparar_assinatura")?.dados).toEqual({ situacao: SEM_RAIZ });
  const ordem = pedidos.map((p) => `${p.metodo} ${p.caminho}`);
  expect(ordem.indexOf("POST /janela/agt_maq65/assinatura")).toBeLessThan(ordem.indexOf("POST /janela/agt_maq65/pastas/30/assinatura/pedido"));
  // A senha não passa pela página: nenhum pedido leva "senha".
  expect(JSON.stringify(await casca()) + JSON.stringify(pedidos)).not.toMatch(/senha/i);
  await page.screenshot({ path: `${TELAS}/janela-pasta-assinada.png`, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("a janela fica conectada: entra sozinha com o lembrete guardado (cifrado pela janela) e Sair esquece", async ({ page }) => {
  await naCascaSimulada(page);
  await page.addInitScript(() => { (window as unknown as { __lembrete?: string }).__lembrete = "lembrete-guardado"; });
  const { pedidos, erros } = await preparar(page, { logado: false });
  await page.route(`${API_DE_TESTE}/auth/janela/renovar`, (route) => {
    pedidos.push({ metodo: "POST", caminho: "/auth/janela/renovar", busca: "", corpo: JSON.parse(route.request().postData() ?? "{}") });
    return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({
      access_token: "tok-da-janela", token_type: "bearer", janela: "agt_maq65", lembrete: "lembrete-novo" }) });
  });
  await page.goto("/janela/agt_maq65");
  // Sem digitar nada: a janela devolve o lembrete, o Portal troca por uma sessão desta máquina e outro lembrete.
  await expect(page.getByTestId("janela")).toContainText("Olá, Operador");
  expect(pedidos.find((p) => p.caminho === "/auth/janela/renovar")?.corpo).toEqual({ lembrete: "lembrete-guardado", janela: "agt_maq65" });
  const casca = () => page.evaluate(() => (window as unknown as { __casca: { pedido: string; dados: unknown }[] }).__casca);
  await expect.poll(async () => (await casca()).find((c) => c.pedido === "lembrar_sessao")?.dados).toEqual({ lembrete: "lembrete-novo" });
  // O lembrete não fica na página (que roda em modo privado na janela).
  expect(await page.evaluate(() => JSON.stringify(window.localStorage))).not.toContain("lembrete");

  await page.getByRole("button", { name: "Sair" }).click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/auth/janela/esquecer")?.corpo).toEqual({ lembrete: "lembrete-novo" });
  await expect(page).toHaveURL(/\/login\?janela=agt_maq65/);
  await expect(page.getByLabel(/e-mail/i)).toBeVisible();
  expect((await casca()).some((c) => c.pedido === "esquecer_sessao")).toBe(true);
  expect(erros).toEqual([]);
});
