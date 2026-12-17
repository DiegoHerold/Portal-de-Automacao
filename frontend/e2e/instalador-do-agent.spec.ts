import { mkdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * O instalador do Agent (30/11/2026): vem no projeto e o Portal só oferece para baixar. Em Máquinas, só o botão
 * "Baixar o Portal Biason" no topo (sem passo a passo); em Agents, a versão, o Portal para onde ele aponta e o
 * SHA-256, com o botão de baixar. Sem envio de arquivo. A API é simulada só aqui.
 */

const TELAS = "test-results/telas/instalador-do-agent";
mkdirSync(TELAS, { recursive: true });

type Usuario = { id: number; email: string; name: string; role: string; permissions: string[]; rbac_permissions: string[] };

const ADMIN: Usuario = { id: 1, email: "admin@teste.invalid", name: "Admin de Teste", role: "admin", permissions: [], rbac_permissions: [] };
const SO_VE_AGENTS: Usuario = { id: 2, email: "ana@teste.invalid", name: "Ana de Teste", role: "operator", permissions: [],
  rbac_permissions: ["agents.ver", "agent.read", "detalhes_tecnicos.ver"] };
const SETUP = Buffer.concat([Buffer.from("MZ"), Buffer.alloc(200)]);

async function preparar(page: Page, { usuario = ADMIN, comInstalador = true }: { usuario?: Usuario; comInstalador?: boolean } = {}) {
  const erros: string[] = [];
  const pedidos: string[] = [];
  page.on("console", (m) => m.type() === "error" && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(() => {
    window.localStorage.setItem("portal_token", "token-de-teste");
    window.localStorage.setItem("portal_theme", "light");
  });
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  const em = (s: number) => new Date(Date.now() + s * 1000).toISOString();
  const atual = comInstalador ? { versao: "0.1.1", arquivo: "PortalBiasonSetup-0.1.1.exe", tamanho_bytes: Math.round(93.2 * 1048576),
    sha256: "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
    portal_url: "https://portaldeautomacoes.intranet.biason.net", montado_em: em(-3600) } : null;

  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const req = route.request();
    const caminho = new URL(req.url()).pathname.replace("/api/v1", "");
    pedidos.push(`${req.method()} ${caminho}`);
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (caminho === "/auth/me") return json(usuario);
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/painel/linha-do-tempo") return json({ inicio: em(-6 * 3600), fim: em(6 * 3600), agora: em(0), agora_posicao: 50, marcas: [], maquinas: [] });
    if (caminho === "/instancias-diretas") return json({ instancias: [] });
    if (caminho === "/maquinas") return json({ maquinas: [] });
    if (caminho === "/agents/cadastros") return json({ cadastros: [] });
    if (caminho === "/agents/instalador") return json({ disponivel: atual !== null, atual });
    if (caminho === "/agents/instalador/arquivo") {
      return route.fulfill({ status: 200, contentType: "application/vnd.microsoft.portable-executable", body: SETUP,
        headers: { "content-disposition": `attachment; filename="${atual!.arquivo}"` } });
    }
    if (caminho === "/agents") return json([]);
    if (caminho === "/workers/installer-config") return json({ central_api_url: "https://portal.teste.invalid/api",
      central_websocket_url: "wss://portal.teste.invalid/api/v1/agent-gateway/connect" });
    if (caminho === "/automations") return json([]);
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    return json([]);
  });
  return { erros, pedidos };
}

async function abrir(page: Page, rota: string) {
  await page.goto(rota);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

test("Máquinas: só o botão Baixar o Portal Biason, sem passo a passo, e ele baixa o instalador do projeto", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros } = await preparar(page);
  await abrir(page, "/maquinas");
  const botao = page.getByRole("button", { name: "Baixar o Portal Biason" });
  await expect(botao).toBeEnabled();
  await expect(botao).toHaveAttribute("title", "Versão 0.1.1 · 93,2 MB");
  await expect(page.getByTestId("instalar-agent")).toHaveCount(0);
  await expect(page.getByText("aparece o código de conferência")).toHaveCount(0);
  await expect(page.getByText("Instalar o Portal Biason numa máquina")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/maquinas-baixar-1440.png`, animations: "disabled" });

  const download = page.waitForEvent("download");
  await botao.click();
  expect((await download).suggestedFilename()).toBe("PortalBiasonSetup-0.1.1.exe");
  expect(erros).toEqual([]);
});

test("Máquinas: sem instalador no projeto, o botão fica desligado e a dica diz como gerar", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { erros } = await preparar(page, { comInstalador: false });
  await abrir(page, "/maquinas");
  const semInstalador = page.getByTestId("sem-instalador");
  await expect(semInstalador.getByRole("button", { name: "Baixar o Portal Biason" })).toBeDisabled();
  await expect(semInstalador).toHaveAttribute("title", /O projeto ainda não tem o instalador do Portal Biason \(o Agent\)\..*montar\.ps1 -ParaOProjeto/);
  await expect(page.getByTestId("baixar-instalador")).toHaveCount(0);
  await expect(page.getByTestId("instalar-agent")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/maquinas-sem-instalador-390.png`, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("Agents: o instalador do projeto, para onde ele aponta, e baixar; sem envio de arquivo", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page, { usuario: SO_VE_AGENTS });
  await abrir(page, "/workers");
  const cartao = page.getByTestId("instalador-no-portal");
  await expect(cartao).toContainText("Versão 0.1.1");
  await expect(cartao).toContainText("Conecta em https://portaldeautomacoes.intranet.biason.net");
  await expect(cartao).toContainText("SHA-256 9f86d081");
  await expect(cartao.locator("input[type=file]")).toHaveCount(0);
  await cartao.screenshot({ path: `${TELAS}/agents-instalador-1440.png` });
  const download = page.waitForEvent("download");
  await cartao.getByTestId("baixar-instalador").click();
  expect((await download).suggestedFilename()).toBe("PortalBiasonSetup-0.1.1.exe");
  expect(pedidos.filter((p) => p.startsWith("POST"))).toEqual([]);
  expect(erros).toEqual([]);
});
