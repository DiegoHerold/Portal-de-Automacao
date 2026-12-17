import { mkdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Catálogo (12/11/2026): cartões com o que importa para usar (categoria, rodando/fila, última
 * execução, Executar); a página da automação sem o Executar repetido; a aba Técnico em blocos.
 */

const TELAS = "test-results/telas/catalogo";
mkdirSync(TELAS, { recursive: true });

const FORMULARIO = {
  origem: "portal", versao: 1, pode_editar: true, item: null, colunas: [], tipos: [],
  entrada: [{ chave: "competencia", rotulo: "Competência", tipo: "mes_ano", obrigatorio: true, padrao: null, opcoes: [], ajuda: null,
              afeta_trabalho: false, origem: "automacao", fora_de_uso: false }],
};

async function preparar(page: Page, eu: Record<string, unknown> = { role: "admin", rbac_permissions: [] }, atrasarLista = false,
  maquinasDoDespacho: Record<string, unknown> | null = null) {
  const erros: string[] = [];
  const pedidos: string[] = [];
  const corpos: Array<{ metodo: string; caminho: string; corpo: unknown }> = [];
  page.on("console", (m) => m.type() === "error" && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(() => {
    window.localStorage.setItem("portal_token", "token-de-teste");
    window.localStorage.setItem("portal_theme", "light");
  });
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  const agora = Date.now();
  const em = (s: number) => new Date(agora + s * 1000).toISOString();
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const url = new URL(route.request().url());
    const caminho = url.pathname.replace("/api/v1", "");
    const json = (b: unknown) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (route.request().method() === "POST") pedidos.push(`POST ${caminho}`);
    if (caminho === "/automations/9/apagar") return json({ id: 9, nome: "Conferência de guias", canceladas_na_fila: 0,
      agendamentos_arquivados: 0, webhooks_desligados: 0, instancias_revogadas: 0 });
    if (caminho === "/automations/11/apagar") return route.fulfill({ status: 409, contentType: "application/json",
      body: JSON.stringify({ detail: "1 execução(ões) desta automação rodando agora: espere terminar ou pare antes de apagar." }) });
    if (caminho === "/auth/me") return json({ id: 1, email: "ti@teste.invalid", name: "TI Biason", permissions: [], ...eu });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    const base = { slug: "x", executor_type: "python_script", default_priority: "normal", timeout_seconds: 3600, max_retries: 1, is_active: true,
                   status: "active", package_url: null };
    const automacoes = [
      { ...base, id: 7, name: "Integração Contábil · Folha", category_id: 1, description: "Integração contábil da folha na Domínio.", key: "dominio.ic" },
      { ...base, id: 9, name: "Conferência de guias", category_id: 2, description: "Confere as guias do mês." },
      { ...base, id: 11, name: "Relatório de férias", category_id: 1, description: null },
    ];
    if (caminho === "/automations") {
      if (atrasarLista) await new Promise((pronto) => setTimeout(pronto, 1_500));
      return json(automacoes);
    }
    if (caminho === "/automations/catalogo") return json([
      { automation_id: 7, origem: "github", repositorio: "biason/integracao", referencia: "main", versao: "0.4.2", versao_publicada: true,
        publicada_em: em(-86400), atualizacao_disponivel: true, verificada_em: em(-3600) },
      { automation_id: 9, origem: "pasta", repositorio: null, referencia: null, versao: "1.0.0", versao_publicada: true,
        publicada_em: em(-3600), atualizacao_disponivel: false, verificada_em: null },
      { automation_id: 11, origem: null, repositorio: null, referencia: null, versao: null, versao_publicada: false,
        publicada_em: null, atualizacao_disponivel: false, verificada_em: null }]);
    if (caminho === "/automations/7") return json(automacoes[0]);
    if (caminho === "/categories") return json([{ id: 1, name: "Folha", slug: "folha" }, { id: 2, name: "Fiscal", slug: "fiscal" }]);
    if (caminho === "/painel") return json({ gerado_em: em(0), central: false, maquinas: [], aguardando: { fila: [], perdidos: [] },
      fila: { esperando: 0, perdidos: 0, termina_em: null, sem_previsao: 0 },
      execucoes: [{ execucao_id: "exe_r", automation_id: 9, automacao: "Conferência de guias" }].slice(0, 0) });
    if (caminho === "/painel/recentes") return json({ maquinas: [], automacoes: [
      { automation_id: 7, ultima: { execucao_id: "exe_1", status: "succeeded", quando: em(-7200) } },
      { automation_id: 9, ultima: { execucao_id: "exe_2", status: "failed", quando: em(-600) } }] });
    if (caminho === "/painel/executaveis") return json({ automacoes: [{ id: 7, nome: "Integração Contábil · Folha" }, { id: 11, nome: "Relatório de férias" }] });
    if (caminho === "/fila") return json({ gerado_em: em(0), jobs: [{ job_id: "j1", automation_id: 11 }, { job_id: "j2", automation_id: 11 }], perdidos: [], maquinas: [] });
    if (caminho === "/automations/7/formulario") return json(FORMULARIO);
    if (caminho === "/historico") return json({ execucoes: [], cursor: null });
    if (caminho === "/automations/7/sources") return json([{ id: 1, type: "github", owner: "biason", repository: "integracao", branch: "main",
      automation_path: ".", sync_status: "up_to_date" }]);
    if (caminho === "/automations/7/versions") return json([]);
    if (caminho === "/schedules") return json([{ id: 3, automation_id: 7, is_active: true, timezone: "America/Sao_Paulo", schedule_type: "monthly",
      day_of_month: 5, time_of_day: "08:00", cron_expression: null }]);
    if (caminho === "/triggers") return json([]);
    if (caminho === "/instancias-diretas") return json({ instancias: [
      { id: "dri_1", status: "aprovada", automation_id: 7, automacao: "Integração Contábil · Folha", nome_informado: "MAQ10", versao: "0.1.0",
        maquina_id: "mch_10", maquina_nome: "MAQ10", inscrita_em: em(-86400), ultimo_sinal: em(-30) }] });
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    if (maquinasDoDespacho && caminho.startsWith("/automations/7/maquinas-do-despacho")) {
      const metodo = route.request().method();
      if (metodo !== "GET") corpos.push({ metodo, caminho, corpo: route.request().postDataJSON?.() ?? null });
      return json(maquinasDoDespacho);
    }
    if (caminho === "/automations/7/prioridade-padrao") {
      corpos.push({ metodo: "PATCH", caminho, corpo: route.request().postDataJSON() });
      return json({ id: 7, prioridade_padrao: "high" });
    }
    return json([]);
  });
  return { erros, pedidos, corpos };
}

async function abrir(page: Page, rota: string) {
  await page.goto(rota);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

test("catálogo: cartões com categoria, fila, última execução e Executar", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  const { erros } = await preparar(page);
  await abrir(page, "/automations");
  const folha = page.locator("[data-automacao='7']");
  await expect(folha).toContainText("Folha");
  await expect(folha.getByTestId("ultima-execucao")).toContainText("Última há 2 h");
  await expect(folha.getByTestId("ultima-execucao")).toContainText("Concluída");
  await expect(page.locator("[data-automacao='9']").getByTestId("ultima-execucao")).toContainText("Falhou");
  await expect(page.locator("[data-automacao='11']")).toContainText("2 na fila");
  await expect(page.locator("[data-automacao='11']").getByTestId("ultima-execucao")).toHaveText("Ainda não rodou");
  // De onde vem e a versão (16/12/2026): repositório e ramo do GitHub, pasta local; a atualização achada pela verificação.
  await expect(folha.getByTestId("origem-do-cartao")).toContainText("biason/integracao");
  await expect(folha.getByTestId("origem-do-cartao")).toContainText("main");
  await expect(folha.getByTestId("versao-do-cartao")).toHaveText("v0.4.2");
  await expect(folha.getByTestId("atualizacao-disponivel")).toBeVisible();
  await expect(page.locator("[data-automacao='9']").getByTestId("origem-do-cartao")).toContainText("Pasta local");
  await expect(page.locator("[data-automacao='11']").getByTestId("origem-do-cartao")).toHaveCount(0);
  // A busca acha pelo repositório; a ordem muda sem pedir nada ao Portal.
  await page.getByLabel("Buscar automação").fill("integracao");
  await expect(page.locator("[data-automacao]")).toHaveCount(1);
  await expect(page.getByTestId("resultado-da-busca")).toContainText("1 automação com este filtro");
  await page.getByRole("button", { name: "Limpar a busca" }).click();
  await expect(page.locator("[data-automacao]")).toHaveCount(3);
  await page.getByLabel("Ordenar por").selectOption("ultima");
  await expect(page.locator("[data-automacao]").first()).toHaveAttribute("data-automacao", "9");  // falhou há 10 min
  await page.getByLabel("Ordenar por").selectOption("nome");
  await expect(page.locator("[data-automacao]").first()).toHaveAttribute("data-automacao", "9");  // Conferência…
  // Só quem pode executar vê o botão; os detalhes técnicos saíram do cartão.
  await expect(page.locator("[data-automacao='9']").getByRole("button", { name: "Executar" })).toHaveCount(0);
  await expect(folha).not.toContainText("Timeout");
  await page.screenshot({ path: `${TELAS}/catalogo-1920.png`, fullPage: true, animations: "disabled" });
  await folha.getByRole("button", { name: "Executar" }).click();
  await expect(page.getByTestId("executar")).toBeVisible();  // a mesma janela do Painel
  await expect(page).toHaveURL(/\/automations$/);
  expect(erros).toEqual([]);
});

test("catálogo: o esqueleto tem o desenho do cartão, e voltar à tela mostra o que já tinha sem esperar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros } = await preparar(page, undefined, true);
  await abrir(page, "/automations");
  await expect(page.getByTestId("cartao-carregando")).toHaveCount(6);
  await expect(page.getByRole("button", { name: /Nova automação/ })).toBeEnabled();  // não espera nada para abrir
  await page.screenshot({ path: `${TELAS}/catalogo-carregando-1440.png`, animations: "disabled" });
  await expect(page.locator("[data-automacao]")).toHaveCount(3);
  // Vai a outra tela e volta (sem recarregar): os cartões aparecem na hora, e a lista nova chega por trás.
  await page.locator("[data-automacao='7']").getByRole("link").click();
  await expect(page).toHaveURL(/\/automations\/7/);
  await page.goBack();
  await expect(page.locator("[data-automacao]")).toHaveCount(3, { timeout: 1_000 });
  await expect(page.getByTestId("cartao-carregando")).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("catálogo: quem não gerencia automações não vê criar, editar nem arquivar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros } = await preparar(page, { role: "operator", rbac_permissions: ["automacoes.ver", "painel.ver"] });
  await abrir(page, "/automations");
  await expect(page.locator("[data-automacao]")).toHaveCount(3);
  await expect(page.getByRole("button", { name: /Nova automação/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Editar / })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Arquivar / })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /^Apagar / })).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("catálogo: apagar de vez pede confirmação, chama o Portal e mostra a recusa", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/automations");
  await page.getByRole("button", { name: "Apagar Conferência de guias" }).click();
  const janela = page.getByTestId("apagar-automacao");
  await expect(page.getByRole("dialog")).toContainText("Definitivo");
  await expect(janela).toContainText("O histórico das execuções e a auditoria continuam guardados.");
  await page.screenshot({ path: `${TELAS}/apagar-1440.png`, animations: "disabled" });
  expect(pedidos).toEqual([]);  // nada sai antes de confirmar
  await page.getByRole("button", { name: "Apagar de vez" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  expect(pedidos).toEqual(["POST /automations/9/apagar"]);

  // Com execução rodando, o Portal recusa: a janela fica aberta com o motivo.
  await page.getByRole("button", { name: "Apagar Relatório de férias" }).click();
  await page.getByRole("button", { name: "Apagar de vez" }).click();
  await expect(page.getByTestId("apagar-automacao").getByRole("alert")).toContainText("rodando agora");
  expect(erros.filter((e) => !e.includes("409"))).toEqual([]);
});

test("automação: um Executar só, e a aba Técnico em blocos", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/automations/7");
  await expect(page.getByText("Nada rodando desta automação agora.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Executar" })).toHaveCount(1);  // só o do cabeçalho

  await page.getByRole("button", { name: "Técnico" }).click();
  const tecnico = page.getByTestId("tecnico");
  await expect(tecnico.getByTestId("tecnico-versoes")).toContainText("GitHub biason/integracao @ main");
  await expect(tecnico.getByTestId("tecnico-como-roda")).toContainText("MAQ10");
  await expect(tecnico.getByTestId("tecnico-como-roda")).toContainText("Aprovada");
  // As decisões da instância direta ficam aqui (saíram da tela Máquinas em 10/12/2026).
  await tecnico.getByTestId("tecnico-como-roda").getByRole("button", { name: "Quarentena" }).click();
  await expect.poll(() => pedidos).toContain("POST /instancias-diretas/dri_1/quarentena");
  await expect(tecnico.getByTestId("tecnico-como-roda").getByRole("button", { name: "Revogar" })).toBeVisible();
  await expect(tecnico.getByTestId("tecnico-disparos")).toContainText("Ligado");
  await expect(tecnico.getByTestId("tecnico-acessos").getByRole("link", { name: /Exceções de acesso/ })).toHaveAttribute("href", "/automations/7/acessos");
  await expect(tecnico).not.toContainText(/worker/i);  // saiu o que não se usa mais
  await expect(tecnico.getByTestId("tecnico-dev")).not.toHaveAttribute("open", "");
  await page.screenshot({ path: `${TELAS}/automacao-tecnico-1920.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});

const MAQUINAS_DO_DESPACHO = {
  automacao: { id: 7, nome: "Integração Contábil · Folha", prioridade_padrao: "normal" }, modo: "proxima", configurada: true,
  pool: "interactive", pode_editar: true, pode_remover: true,
  maquinas: [
    { id: "mch_10", nome: "MAQ10", posicao: 1, habilitada: true, salva: true, papel: "preferencial", tem_a_automacao: true,
      pode_executar: true, situacao: "ocupada", detalhe: "1 execução(ões) em andamento" },
    { id: "mch_65", nome: "MAQ65", posicao: 2, habilitada: true, salva: true, papel: "alternativa", tem_a_automacao: true,
      pode_executar: true, situacao: "disponivel", detalhe: "livre agora" },
    { id: "mch_64", nome: "MAQ64", posicao: 3, habilitada: true, salva: false, papel: "alternativa", tem_a_automacao: true,
      pode_executar: true, situacao: "offline", detalhe: "sem sinal do Agent" },
  ],
  candidatas: [{ id: "mch_99", nome: "MAQ99", tem_a_automacao: false }],
};

test("técnico › como roda: máquinas em ordem, situação, modo e prioridade padrão", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  const { erros, corpos } = await preparar(page, undefined, false, MAQUINAS_DO_DESPACHO);
  await abrir(page, "/automations/7#tecnico");
  const bloco = page.getByTestId("maquinas-da-automacao");
  const lista = bloco.getByTestId("lista-de-maquinas");
  await expect(lista.locator("li")).toHaveCount(3);
  await expect(lista.locator("li").nth(0)).toHaveAttribute("data-papel", "preferencial");
  await expect(lista.locator("[data-maquina='MAQ10']")).toContainText("Ocupada");
  await expect(lista.locator("[data-maquina='MAQ65']")).toContainText("Disponível");
  await expect(lista.locator("[data-maquina='MAQ64']")).toContainText("Offline");
  await expect(lista.locator("[data-maquina='MAQ64']")).toContainText("entra no fim");

  // Mudar a ordem, desabilitar, acrescentar e o modo ficam pendentes até Salvar.
  await lista.getByRole("button", { name: "Subir MAQ65" }).click();
  await expect(lista.locator("li").nth(0)).toHaveAttribute("data-maquina", "MAQ65");
  await lista.locator("[data-maquina='MAQ10']").getByRole("button", { name: "Desabilitar" }).click();
  await bloco.getByLabel("Acrescentar máquina").selectOption("mch_99");
  await bloco.getByRole("button", { name: "Acrescentar" }).click();
  await bloco.getByLabel(/Aguardar a disponibilidade/).check();
  await expect(bloco.getByTestId("salvar-maquinas")).toBeVisible();
  await page.screenshot({ path: `${TELAS}/tecnico-como-roda.png`, fullPage: true, animations: "disabled" });
  await bloco.getByRole("button", { name: "Salvar" }).click();
  await expect.poll(() => corpos.find((c) => c.metodo === "PUT")?.corpo).toEqual({ modo: "aguardar", maquinas: [
    { id: "mch_65", habilitada: true }, { id: "mch_10", habilitada: false }, { id: "mch_64", habilitada: true },
    { id: "mch_99", habilitada: true }] });

  // Remover pede confirmação e avisa que tira da máquina.
  await lista.locator("[data-maquina='MAQ64']").getByRole("button", { name: "Remover" }).click();
  await expect(bloco.getByTestId("aviso-remover")).toContainText("tira a máquina da lista e a automação da máquina");
  await lista.locator("[data-maquina='MAQ64']").getByRole("button", { name: "Confirmar" }).click();
  await expect.poll(() => corpos.some((c) => c.metodo === "DELETE" && c.caminho.endsWith("/mch_64"))).toBe(true);

  await bloco.getByLabel("Prioridade padrão").selectOption("high");
  await expect.poll(() => corpos.find((c) => c.metodo === "PATCH")?.corpo).toEqual({ prioridade: "high" });
  expect(erros).toEqual([]);
});
