import { mkdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * A janela da máquina (ADR-033): a página compacta que o Portal Biason abre na própria máquina. Só esta máquina: o que
 * roda nela, a fila dela e as automações que ela roda; Executar prende o pedido a ela. API simulada só aqui.
 */

const TELAS = "test-results/telas/janela-da-maquina";
mkdirSync(TELAS, { recursive: true });

type Pedido = { metodo: string; caminho: string; corpo: unknown };

const FORMULARIO = {
  origem: "portal", versao: 1, pode_editar: false, item: null, colunas: [], tipos: [],
  entrada: [{ chave: "competencia", rotulo: "Competência", tipo: "mes_ano", obrigatorio: true, padrao: null, opcoes: [], ajuda: null,
              afeta_trabalho: false, origem: "automacao", fora_de_uso: false }],
};

async function preparar(page: Page, logado = true) {
  const pedidos: Pedido[] = [];
  const erros: string[] = [];
  page.on("console", (m) => m.type() === "error" && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript((comToken) => {
    if (comToken) window.localStorage.setItem("portal_token", "token-de-teste");
    window.localStorage.setItem("portal_theme", "light");
  }, logado);
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  const agora = Date.now();
  const em = (s: number) => new Date(agora + s * 1000).toISOString();
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const req = route.request();
    const caminho = new URL(req.url()).pathname.replace("/api/v1", "");
    const corpo = req.postData() ? JSON.parse(req.postData()!) : null;
    pedidos.push({ metodo: req.method(), caminho, corpo });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (caminho === "/auth/me") return json({ id: 1, email: "operador@teste.invalid", name: "Operador de Teste", role: "operator", permissions: [], rbac_permissions: [] });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/janela/agt_maq65") return json({
      gerado_em: em(0),
      maquina: { id: "mch_65", nome: "MAQ65", online: true, agent_id: "agt_maq65", executa: true },
      automacoes: [
        { id: 7, nome: "Integração Contábil · Folha", descricao: null, pode_executar: true, pode_controlar: true, pode_ver_telas_e_logs: true },
        { id: 9, nome: "Conferência de guias", descricao: null, pode_executar: false, pode_controlar: false, pode_ver_telas_e_logs: false },
      ],
      rodando: [{
        execucao_id: "exe_a", job_id: "job_a", automation_id: 7, automacao: "Integração Contábil · Folha", maquina_id: "mch_65",
        maquina: "MAQ65", modo: "agent", itens: [{ chave: "5066", rotulo: "Empresa 5066" }], tentativa: 1, desde: em(-600),
        decorrido_s: 600, falta_s: 300, motivo_sem_previsao: null, termino_previsto: em(300),
        etapa: { etapa: "rubricas", item: "5066" }, item: { item: "5066", rotulo: "Empresa 5066" },
        progresso: { atual: 18, total: 50, rotulo: null }, pausa: null, atencoes: 0, situacao: null,
        pode_controlar: true, pode_ver_tela: false, tela: null, log: null,
      }],
      fila: [{ job_id: "job_b", execucao_id: "exe_b", automation_id: 7, automacao: "Integração Contábil · Folha", itens: ["5081"],
               maquina_id: "mch_65", maquina: "MAQ65", inicio_previsto: em(300), enfileirado_em: em(-60), motivos: [] }],
    });
    if (caminho === "/automations/7/formulario") return json(FORMULARIO);
    if (caminho === "/automations/7/itens/pedir-execucao") return json({ execution_id: "exe_x", jobs: [{ job_id: "j", existente: false }] }, 201);
    if (/^\/fila\/execucoes\/\w+\/parar$/.test(caminho)) return json({ execution_id: "exe_a", modo: (corpo as { modo?: string })?.modo, canceladas_na_fila: 0, avisadas: 1, no_agent: 1 });
    return json([]);
  });
  return { pedidos, erros };
}

test("janela da máquina: só esta máquina, Executar preso a ela e Parar", async ({ page }) => {
  await page.setViewportSize({ width: 420, height: 760 });
  const { pedidos, erros } = await preparar(page);
  await page.goto("/janela/agt_maq65");
  const janela = page.getByTestId("janela");
  await expect(janela).toContainText("MAQ65");
  await expect(page.getByTestId("rodando")).toContainText("Integração Contábil · Folha");
  await expect(page.getByTestId("rodando")).toContainText("18/50");
  await expect(janela).toContainText("Na fila desta máquina");
  await expect(page.getByTestId("automacao-da-maquina")).toHaveCount(2);
  // Sem permissão de executar, a linha não tem o botão.
  await expect(page.getByRole("button", { name: "Executar Conferência de guias nesta máquina" })).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/janela-420.png`, fullPage: true, animations: "disabled" });

  // Ctrl+K vai para a busca.
  await page.keyboard.press("Control+k");
  await expect(page.getByLabel("Buscar automação")).toBeFocused();
  await page.keyboard.type("integra");
  await expect(page.getByTestId("automacao-da-maquina")).toHaveCount(1);

  await page.getByRole("button", { name: "Executar Integração Contábil · Folha nesta máquina" }).click();
  const dialogo = page.getByRole("dialog");
  await expect(dialogo).toContainText("Competência");
  await dialogo.getByLabel(/Competência/).fill("2026-11");
  await dialogo.getByRole("button", { name: "Executar" }).click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/automations/7/itens/pedir-execucao")?.corpo)
    .toMatchObject({ maquina_id: "mch_65" });

  await page.getByRole("button", { name: "Parar a execução" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Parar depois do item" }).click();
  await expect.poll(() => pedidos.find((p) => p.caminho === "/fila/execucoes/exe_a/parar")?.corpo).toEqual({ modo: "apos_item" });
  expect(erros).toEqual([]);
});

test("janela da máquina: sem login vai para o login e volta para a janela", async ({ page }) => {
  await preparar(page, false);
  await page.goto("/janela/agt_maq65");
  await expect(page).toHaveURL(/\/login$/);
  expect(await page.evaluate(() => window.sessionStorage.getItem("portal.voltar_para"))).toBe("/janela/agt_maq65");
});
