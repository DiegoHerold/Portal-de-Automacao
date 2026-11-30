import { mkdirSync } from "node:fs";

import { expect, test, type Page, type Request } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Login com conta Microsoft (27/11/2026). A API e a Microsoft são simuladas aqui: a "Microsoft"
 * (login.microsoftonline.invalid) só redireciona de volta, como o retorno do Portal faria, para
 * /login/microsoft#c=... (código de troca no fragmento) ou /settings?microsoft=...#conta.
 */

const TELAS = "test-results/telas/login-microsoft";
mkdirSync(TELAS, { recursive: true });
const MICROSOFT = "https://login.microsoftonline.invalid";

type Pedido = { metodo: string; caminho: string; corpo: Record<string, unknown> | null; autorizacao?: string };

async function preparar(page: Page, { microsoft = true, logado = false, tema = "light", ligada = false, voltaDaMicrosoft = "" } = {}) {
  const erros: string[] = [];
  const pedidos: Pedido[] = [];
  page.on("console", (m) => m.type() === "error" && !/40[0-9]|41[0-9]|422/.test(m.text()) && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(({ t, comToken }) => {
    try {
      window.localStorage.setItem("portal_theme", t);
      if (comToken) window.localStorage.setItem("portal_token", "token-de-teste");
    } catch { /* sem armazenamento */ }
  }, { t: tema, comToken: logado });
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  // A "Microsoft": devolve o navegador para onde o retorno do Portal mandaria.
  await page.route(`${MICROSOFT}/**`, (route) => route.fulfill({ status: 302, headers: { location: voltaDaMicrosoft } }));
  const estado = { ligada, destino: null as string | null, usuarios: [
    { id: 2, name: "Ana de Teste", email: "ana@teste.invalid", is_active: true, microsoft_ligado_em: "2026-11-27T13:05:00Z",
      role: { id: 3, name: "Operador", slug: "operator", permissions: [] }, category_permissions: [] },
    { id: 3, name: "Bruno de Teste", email: "bruno@teste.invalid", is_active: true, microsoft_ligado_em: null,
      role: { id: 3, name: "Operador", slug: "operator", permissions: [] }, category_permissions: [] }] };
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const r: Request = route.request();
    const caminho = new URL(r.url()).pathname.replace("/api/v1", "");
    const corpo = r.postData() ? (JSON.parse(r.postData()!) as Record<string, unknown>) : null;
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    pedidos.push({ metodo: r.method(), caminho: caminho + new URL(r.url()).search, corpo, autorizacao: r.headers()["authorization"] });
    if (caminho === "/auth/opcoes") return json({ microsoft });
    if (caminho === "/auth/microsoft/inicio") {
      estado.destino = (corpo?.destino as string | undefined) ?? null;
      return json({ url: `${MICROSOFT}/tenant/oauth2/v2.0/authorize?state=st-1` });
    }
    if (caminho === "/auth/microsoft/troca") {
      if (corpo?.c !== "codigo-de-troca") return json({ erro: "O login com a Microsoft venceu ou já foi usado. Entre de novo.", motivo: "estado_invalido" }, 410);
      return json({ access_token: "token-da-microsoft", token_type: "bearer", destino: estado.destino });
    }
    if (caminho === "/auth/microsoft/ligar") {
      estado.ligada = true;
      return json({ url: `${MICROSOFT}/tenant/oauth2/v2.0/authorize?state=st-2&prompt=select_account` });
    }
    if (caminho === "/auth/microsoft/conta") return json(estado.ligada ? { ligada: true, desde: "2026-11-27T14:30:00Z" } : { ligada: false, desde: null });
    if (caminho === "/auth/navegadores") return json({ navegadores: [] });
    if (caminho === "/auth/me") {
      if (!r.headers()["authorization"]) return json({ detail: "Not authenticated" }, 401);
      return json({ id: 1, email: "ana.lima@biason.net", name: "Ana Lima", role: "admin", permissions: [], rbac_permissions: [] });
    }
    const desligar = caminho.match(/^\/users\/(\d+)\/microsoft$/);
    if (desligar && r.method() === "DELETE") {
      estado.usuarios = estado.usuarios.map((u) => (u.id === Number(desligar[1]) ? { ...u, microsoft_ligado_em: null } : u));
      return json({ desligada: true });
    }
    if (caminho === "/users") return json(estado.usuarios);
    if (caminho === "/roles") return json([{ id: 3, name: "Operador", slug: "operator", permissions: [] }]);
    if (caminho === "/acesso/pessoas") return json({ times: {} });
    if (caminho === "/notificacoes/preferencias") return json({ tipos: [], fila_minutos: 30, email: { situacao: "desligado" } });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    return json([]);
  });
  return { erros, pedidos, estado };
}

test("Entrar com Microsoft: vai à Microsoft, troca o código e volta para a tela de onde veio", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page, { voltaDaMicrosoft: `${baseURL}/login/microsoft#c=codigo-de-troca` });
  await page.goto("/settings#conta");  // sem login: vai ao login e guarda para onde voltar
  await expect(page).toHaveURL(/\/login$/);
  const bloco = page.getByTestId("entrar-com-microsoft");
  await expect(bloco).toBeVisible();
  await expect(page.getByTestId("passo-da-senha").getByRole("button", { name: /Entrar no portal/ })).toBeVisible();  // a senha continua
  await page.screenshot({ path: `${TELAS}/login-com-microsoft-1440.png`, animations: "disabled" });

  await bloco.getByRole("button", { name: "Entrar com Microsoft" }).click();
  await expect(page).toHaveURL(/\/settings#conta$/);
  expect(pedidos.find((p) => p.caminho === "/auth/microsoft/inicio")?.corpo).toEqual({ destino: "/settings#conta" });
  expect(pedidos.find((p) => p.caminho === "/auth/microsoft/troca")?.corpo).toEqual({ c: "codigo-de-troca" });
  expect(await page.evaluate(() => window.localStorage.getItem("portal_token"))).toBe("token-da-microsoft");
  expect(pedidos.some((p) => p.caminho === "/auth/me" && p.autorizacao === "Bearer token-da-microsoft")).toBe(true);
  // o código de troca nunca vai na URL de um pedido à API nem fica no histórico
  expect(pedidos.every((p) => !p.caminho.includes("codigo-de-troca"))).toBe(true);
  expect(page.url()).not.toContain("codigo-de-troca");
  expect(erros).toEqual([]);
});

test("sem o login Microsoft ligado no Portal, o login fica só com e-mail e senha", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page, { microsoft: false });
  await page.goto("/login");
  await expect(page.getByTestId("passo-da-senha")).toBeVisible();
  await expect.poll(() => pedidos.some((p) => p.caminho === "/auth/opcoes")).toBe(true);
  await expect(page.getByRole("button", { name: "Entrar com Microsoft" })).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("volta recusada ou código vencido: mostra o motivo e leva de volta ao login", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page);
  await page.goto("/login/microsoft#erro=sem_vinculo");
  const recusa = page.getByTestId("login-microsoft-recusado");
  await expect(recusa).toContainText("Esta conta Microsoft não tem usuário no Portal com o mesmo e-mail");
  await expect(page).toHaveURL(/\/login\/microsoft$/);  // o motivo sai da barra
  await page.screenshot({ path: `${TELAS}/volta-recusada-1440.png`, animations: "disabled" });
  expect(pedidos.some((p) => p.caminho === "/auth/microsoft/troca")).toBe(false);

  // só o fragmento muda: sai da página antes, para ela abrir de novo
  await page.goto("about:blank");
  await page.goto("/login/microsoft#erro=tenant_errado");
  await expect(recusa).toContainText("é de outra organização");
  await page.goto("about:blank");
  await page.goto("/login/microsoft#c=codigo-velho");
  await expect(recusa).toContainText("O login com a Microsoft venceu ou foi aberto em outra janela");
  expect(await page.evaluate(() => window.localStorage.getItem("portal_token"))).toBeNull();
  await recusa.getByRole("link", { name: "Voltar ao login" }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect(erros).toEqual([]);
});

test("Configurações › Conta Microsoft: ligar e ver desde quando; recusa com o motivo", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page, { logado: true, voltaDaMicrosoft: `${baseURL}/settings?microsoft=ligada#conta` });
  await page.goto("/settings#conta");
  const secao = page.getByTestId("conta-microsoft");
  await expect(secao).toContainText("Ligue a sua conta Microsoft da Biason");
  await page.screenshot({ path: `${TELAS}/configuracoes-ligar-1440.png`, fullPage: true, animations: "disabled" });
  await secao.getByRole("button", { name: "Ligar conta Microsoft" }).click();

  await expect(page.getByText("Conta Microsoft ligada", { exact: true })).toBeVisible();
  await expect(secao.getByTestId("conta-microsoft-ligada")).toContainText("Ligada desde 27/11/2026");
  await expect(secao.getByRole("button", { name: "Ligar conta Microsoft" })).toHaveCount(0);
  await expect(page).toHaveURL(/\/settings#conta$/);  // o "?microsoft=" sai do endereço
  expect(pedidos.find((p) => p.caminho === "/auth/microsoft/ligar")?.autorizacao).toBe("Bearer token-de-teste");
  await page.screenshot({ path: `${TELAS}/configuracoes-ligada-1440.png`, fullPage: true, animations: "disabled" });

  await page.goto("/settings?microsoft=ja_ligada_a_outra_pessoa#conta");
  await expect(secao.getByRole("alert")).toContainText("já está ligada a outra pessoa no Portal");
  expect(erros).toEqual([]);
});

test("Usuários: a conta Microsoft aparece na pessoa e quem gerencia desliga", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page, { logado: true });
  await page.goto("/users");
  const selos = page.getByTestId("conta-microsoft-da-pessoa");
  await expect(selos).toHaveCount(1);
  await expect(selos.first()).toHaveAttribute("title", /Conta Microsoft ligada desde 27\/11\/2026/);
  await expect(page.getByRole("button", { name: "Desligar a conta Microsoft de Bruno de Teste" })).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/usuarios-com-microsoft-1440.png`, fullPage: true, animations: "disabled" });

  let pergunta = "";
  page.once("dialog", (d) => { pergunta = d.message(); void d.accept(); });
  await page.getByRole("button", { name: "Desligar a conta Microsoft de Ana de Teste" }).click();
  await expect(page.getByText("Conta Microsoft desligada")).toBeVisible();
  expect(pergunta).toContain('Desligar a conta Microsoft de "Ana de Teste"?');
  expect(pedidos.filter((p) => p.metodo === "DELETE").map((p) => p.caminho)).toEqual(["/users/2/microsoft"]);
  await expect(selos).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("celular e tema escuro: o botão cabe na tela", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { erros } = await preparar(page, { tema: "dark" });
  await page.goto("/login");
  await expect(page.getByRole("button", { name: "Entrar com Microsoft" })).toBeVisible();
  const largura = await page.evaluate(() => document.documentElement.scrollWidth);
  expect(largura).toBeLessThanOrEqual(390);
  await page.screenshot({ path: `${TELAS}/login-celular-escuro.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});
