import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * ADR-082: a visão de quem não tem "Detalhes técnicos" (o Operator). A API é simulada só aqui dentro, no
 * formato que o servidor devolve para essa pessoa (fila com `simples: true`, sem máquinas).
 */

const OPERATOR = {
  id: 5, email: "operador@teste.invalid", name: "Operador de Teste", role: "operator", permissions: [],
  rbac_permissions: ["painel.ver", "fila.ver", "fila.gerenciar", "historico.ver", "automacoes.ver", "agendamentos.ver", "armazenamento.ver"],
};

function emMinutos(min: number): string {
  return new Date(Date.now() + min * 60_000).toISOString();
}

function filaSimples() {
  return {
    gerado_em: new Date().toISOString(),
    simples: true,
    maquinas: [],
    perdidos: [],
    em_execucao: [
      { execucao_id: "exe-minha", job_id: "job-rodando", automation_id: 7, automacao: "Integração Contábil", itens: ["5066"],
        situacao: "rodando", desde: emMinutos(-5), termino_previsto: emMinutos(10) },
      { anonima: true, situacao: "rodando", termino_previsto: emMinutos(20) },
    ],
    jobs: [
      { posicao: 1, anonima: true, situacao: "aguardando", inicio_previsto: emMinutos(10), termino_previsto: emMinutos(30) },
      { posicao: 2, job_id: "job-meu", execution_id: "exe-fila", automation_id: 7, automacao: "Integração Contábil", itens: ["5081"],
        prioridade: 0, posicao_manual: null, inicio_previsto: emMinutos(30), termino_previsto: emMinutos(45), estimativa_s: 900,
        estimativa_minima_s: null, etapas_sem_base: [], motivos: [{ texto: "aguardando a vez" }], enfileirado_em: emMinutos(-2) },
    ],
  };
}

async function preparar(page: Page, acoes = ["ver_execucoes", "ver_telas_e_logs", "executar"]) {
  const erros: string[] = [];
  page.on("pageerror", (err) => erros.push(String(err)));
  await page.addInitScript(() => window.localStorage.setItem("portal_token", "token-de-teste"));
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const caminho = new URL(route.request().url()).pathname.replace("/api/v1", "");
    const json = (body: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(body) });
    if (caminho === "/auth/me") return json(OPERATOR);
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/pendencias/contagem") return json({ total: 3 });
    if (caminho === "/fila") return json(filaSimples());
    if (caminho === "/painel") return json({ gerado_em: new Date().toISOString(), execucoes: [], aguardando: [], maquinas: [], tecnica: false });
    if (caminho === "/historico") return json({ cursor: null, execucoes: [] });
    if (caminho === "/automations/7") return json({ id: 7, name: "Integração Contábil", slug: "integracao-contabil", status: "active", is_active: true, description: null });
    if (caminho === "/automations/7/formulario") return json({ entrada: [], item: null });
    if (caminho === "/automations/7/acessos/minhas") return json({ acoes });
    return json([]);
  });
  return { erros };
}

test("menu do Operator: as sete abas de trabalho, nesta ordem, com o contador de pendências", async ({ page }) => {
  const { erros } = await preparar(page);
  await page.goto("/fila");
  const menu = page.getByTestId("menu-itens");
  await expect(menu.getByRole("link", { name: /Artefatos/ })).toBeVisible();
  const hrefs = await menu.locator("a[href]").evaluateAll((links) => links.map((a) => a.getAttribute("href")));
  expect(hrefs).toEqual(["/dashboard", "/automations", "/fila", "/historico", "/pendencias", "/schedules", "/storage"]);
  await expect(page.getByTestId("contador-pendencias")).toHaveText("3");
  await expect(menu).not.toContainText("Máquinas");
  expect(erros).toEqual([]);
});

test("fila do Operator: sem máquinas; a execução que ele não vê é só 'outra automação', sem link nem ação", async ({ page }) => {
  const { erros } = await preparar(page);
  await page.goto("/fila");
  const fila = page.getByTestId("fila-simples");
  await expect(fila).toBeVisible();
  await expect(page.getByTestId("rodando-anonimo")).toHaveText(/Outra automação em execução/);
  const anonimo = page.getByTestId("job-anonimo");
  await expect(anonimo).toHaveText(/Outra automação aguardando execução/);
  await expect(anonimo.locator("a, button")).toHaveCount(0);
  const meu = page.getByTestId("job-na-fila");
  await expect(meu.getByRole("link", { name: /Integração Contábil/ })).toHaveAttribute("href", "/execucoes/exe-fila");
  await expect(meu).toContainText("aguardando a vez");
  await expect(meu.getByRole("button", { name: "Cancelar" })).toBeVisible();
  await expect(fila).not.toContainText(/Máquina|máquina|FOLHA|Agent/);
  expect(erros).toEqual([]);
});

test("aba técnica não abre pelo endereço, e a automação mostra só as quatro abas", async ({ page }) => {
  const { erros } = await preparar(page);
  await page.goto("/maquinas");
  await expect(page.getByTestId("sem-acesso")).toBeVisible();

  await page.goto("/automations/7#tecnico");
  const abas = page.getByRole("navigation", { name: "Seções da automação" }).getByRole("button");
  await expect(abas).toHaveText(["Visão geral", "Itens", "Arquivos", "Histórico"]);
  await expect(page.getByRole("button", { name: "Visão geral" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByText("Ver as entradas")).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("sem 'ver telas e logs' na automação, a aba Arquivos não aparece e o link dela abre a visão geral", async ({ page }) => {
  const { erros } = await preparar(page, ["ver_execucoes", "executar"]);
  await page.goto("/automations/7#arquivos");
  const abas = page.getByRole("navigation", { name: "Seções da automação" }).getByRole("button");
  await expect(abas).toHaveText(["Visão geral", "Itens", "Histórico"]);
  await expect(page.getByRole("button", { name: "Visão geral" })).toHaveAttribute("aria-current", "page");
  await expect(page.getByText("Não foi possível carregar")).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("Configurações do Operator: só as abas de trabalho, sempre no menu, e sem a aba Sistema", async ({ page }) => {
  const { erros } = await preparar(page);
  await page.goto("/settings");
  const areas = page.getByTestId("areas-do-portal");
  await expect(areas.getByRole("link", { name: "Artefatos" })).toBeVisible();
  for (const tecnica of ["Execuções", "Fluxos", "Webhooks", "Agents", "Máquinas"]) {
    await expect(areas.getByRole("link", { name: tecnica, exact: true })).toHaveCount(0);
  }
  await expect(areas.getByRole("checkbox")).toHaveCount(0);
  await expect(areas.getByText("Sempre no menu", { exact: true })).toHaveCount(7);
  await expect(areas).not.toContainText(/máquina/i);
  await expect(page.getByRole("button", { name: "Sistema" })).toHaveCount(0);
  expect(erros).toEqual([]);
});
