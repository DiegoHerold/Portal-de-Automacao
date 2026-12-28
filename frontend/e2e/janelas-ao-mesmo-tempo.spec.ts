import { mkdirSync } from "node:fs";

import { chromium, expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Várias janelas numa execução só (ADR-083): uma tela ao vivo por janela, cada uma com a sua empresa, e os passos e o
 * log separados ao clicar. API simulada só aqui; as telas são desenhadas no teste, com empresas inventadas.
 */

const TELAS = "test-results/telas/janelas";
mkdirSync(TELAS, { recursive: true });

const EMPRESAS: Record<string, string> = { "1": "Padaria Sol Ltda", "2": "Oficina Norte ME", "3": "Mercado Lago SA", "4": "Clínica Vale Ltda" };
const PASSOS: Array<[string, string, string]> = [
  ["p1", "1", "CNPJ do empregador confirmado no DET"], ["p2", "2", "CNPJ do empregador confirmado no DET"],
  ["p3", "3", "CNPJ do empregador confirmado no DET"], ["p4", "1", "Listagem conferida no DET"],
  ["p5", "4", "CNPJ do empregador confirmado no DET"], ["p6", "3", "Listagem conferida no DET"],
];
const imagens = new Map<string, Buffer>();

test.beforeAll(async () => {
  const navegador = await chromium.launch();
  const pagina = await navegador.newPage({ viewport: { width: 960, height: 540 } });
  for (const [id, item, rotulo] of PASSOS) {
    await pagina.setContent(`<body style="margin:0;font:18px sans-serif;background:#f4f7fb">
      <div style="background:#14406b;color:#fff;padding:18px 28px;font-size:24px">Sistema de exemplo</div>
      <div style="padding:26px 28px"><b>Empregador: ${EMPRESAS[item]}</b><p>${rotulo}</p>
      ${[1, 2, 3, 4].map((n) => `<div style="background:#fff;border:1px solid #cfd9e6;padding:14px;margin:8px 0">Linha ${n} da listagem</div>`).join("")}</div>`);
    imagens.set(`img_${id}`, await pagina.screenshot({ type: "jpeg" }));
  }
  await navegador.close();
});

const pronta = { situacao: "pronta", motivo: null };
const em = (s: number) => new Date(Date.now() + s * 1000).toISOString();

function janela(numero: number, item: string | null, itens: string[], passo: string, extra: Record<string, unknown> = {}) {
  const [, dono, rotulo] = PASSOS.find(([id]) => id === passo)!;
  return { numero, item, rotulo: item ? EMPRESAS[item] : null, itens, desde: item ? em(-40) : null, etapa: item ? "notificacao" : null, pausa: null,
    espera: null, sem_sinal_desde: null, maquina: null,
    tela: { imagem_id: `img_${passo}`, rotulo, tipo: "acao", item: dono, quando: em(-12), desde: em(-12), segundos_nesta_tela: 12, espera_rotulo: null, imagem: pronta }, ...extra };
}

const captcha = { motivo: "espera_externa", detalhe: "CAPTCHA no gov.br", desde: em(-60) };
const JANELAS = [
  janela(1, "4", ["1", "4"], "p5"),
  janela(2, "2", ["2"], "p2", { pausa: captcha }),
  janela(3, "3", ["3"], "p6"),
];
const SITUACAO = { tipo: "janela_esperando", quantas: 1, de: 3, detalhe: "CAPTCHA no gov.br", desde: em(-60) };

function acompanhamento(rodando: boolean) {
  const janelas = rodando ? JANELAS : JANELAS.map((j) => ({ ...j, item: null, rotulo: null, etapa: null, pausa: null }));
  return {
    gerado_em: em(0), rodando, decorrido_s: 300, falta_s: rodando ? 620 : null, termino_previsto: rodando ? em(620) : null, tecnica: true,
    execucao: { id: "exe_1", status: rodando ? "running" : "succeeded", criada_em: em(-310), iniciada_em: em(-300), concluida_em: rodando ? null : em(0), falha: null, solicitante: "1" },
    situacao: rodando ? SITUACAO : null, automacao: { id: 7, nome: "Conferência do DET", versao: "0.2.0" }, pode: { ver_telas_e_logs: true, controlar: true },
    jobs: [{ job_id: "job_1", status: rodando ? "running" : "succeeded", pool: "interactive", itens: ["1", "2", "3", "4"], maquina_id: "m", maquina_nome: "FISCAL-01",
      modo: "agent", tentativa: 1, desde: em(-300), falta_s: 620, motivo_sem_previsao: null, termino_previsto: em(620), falha: null }],
    agora: {
      etapa_atual: { etapa: "notificacao", item: "3", desde: em(-10), tarefas_previstas: null }, item_atual: { item: "4", rotulo: EMPRESAS["4"], desde: em(-40) },
      progresso: { atual: 1, total: 4, rotulo: "em 3 janelas", item: null }, pausa: null, conclusao: null, tela: janelas[2].tela, janelas,
      passos: PASSOS.map(([id, item, rotulo], i) => ({ id, rotulo, tipo: "acao", imagem_id: `img_${id}`, item, quando: em(-200 + i * 20), imagem: pronta })),
      atencoes: [],
    },
    estimativa: { jobs: [{ job_id: "job_1", etapas: [{ etapa: "notificacao", nome: "Conferir as notificações", item: "4", estimativa_s: 20, base: null, motivo: null,
      motivo_texto: null, situacao: "executando", real_s: null, tarefas_previstas: null, tarefas_feitas: 0 }] }] },
  };
}

const LOGS = Object.entries(EMPRESAS).map(([item, nome]) => ({ id: `l${item}`, nivel: "info", texto: `Conferindo ${nome}`, item, espera: false, quando: em(-100) }));

async function preparar(page: Page, { rodando = true, tema = "light", central = false } = {}) {
  const erros: string[] = [];
  page.on("console", (m) => m.type() === "error" && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(([t]) => {
    window.localStorage.setItem("portal_token", "token-de-teste");
    window.localStorage.setItem("portal_theme", t);
  }, [tema]);
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const caminho = new URL(route.request().url()).pathname.replace("/api/v1", "");
    const json = (b: unknown) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(b) });
    if (caminho === "/auth/me") return json({ id: 1, email: "ti@teste.invalid", name: "TI", role: "admin", permissions: [], rbac_permissions: [] });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/execucoes/exe_1/acompanhar") return json(acompanhamento(rodando));
    if (caminho === "/execucoes/exe_1/logs") return json({ logs: LOGS, cursor: "l4" });
    const imagem = caminho.match(/\/imagens\/(\w+)$/);
    if (imagem) return route.fulfill({ status: 200, contentType: "image/jpeg", body: imagens.get(imagem[1])! });
    if (caminho === "/painel") return json({
      gerado_em: em(0), central, fila: { esperando: 0, perdidos: 0, termina_em: null, sem_previsao: 0 }, aguardando: { fila: [], perdidos: [] },
      maquinas: [{ id: "m", nome: "FISCAL-01", online: true, sessao_bloqueada: false, job_perdido: false, ocupada: true, rodando: "Conferência do DET", proximo: null }],
      execucoes: [{ execucao_id: "exe_1", job_id: "job_1", automation_id: 7, automacao: "Conferência do DET", maquina_id: "m", maquina: "FISCAL-01", modo: "agent",
        itens: Object.entries(EMPRESAS).map(([chave, rotulo]) => ({ chave, rotulo })), tentativa: 1, desde: em(-300), decorrido_s: 300, falta_s: 620, motivo_sem_previsao: null,
        termino_previsto: em(620), etapa: { etapa: "notificacao", item: "3" }, item: { item: "4", rotulo: EMPRESAS["4"] }, progresso: { atual: 1, total: 4, rotulo: null },
        pausa: null, atencoes: 0, situacao: SITUACAO, pode_controlar: true, pode_ver_tela: true, tela: JANELAS[2].tela, janelas: JANELAS, log: [...LOGS,
          { id: "m0", nivel: "marco", marco: "etapa.concluida", situacao: "ok", texto: "Conferir concluída", item: "3", espera: false, quando: em(-3) },
          { id: "m1", nivel: "marco", marco: "item.concluido", situacao: "ok", texto: "Item concluído: 3 mensagens", item: "3", espera: false, quando: em(-2) },
          { id: "m2", nivel: "marco", marco: "item.concluido", situacao: "erro", texto: "Item com erro: CNPJ não encontrado", item: "4", espera: false, quando: em(-1) }] }],
    });
    if (caminho === "/painel/recentes") return json({ maquinas: [], automacoes: [] });
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    return json([]);
  });
  return erros;
}

async function foto(page: Page, nome: string) {
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await page.evaluate(() => document.fonts.ready);
  await page.screenshot({ path: `${TELAS}/${nome}.png`, fullPage: true, animations: "disabled" });
}

for (const tema of ["light", "dark"]) {
  test(`três telas ao mesmo tempo, cada uma com a sua empresa (${tema})`, async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 1000 });
    const erros = await preparar(page, { tema });
    await page.goto("/execucoes/exe_1");
    const janelas = page.getByTestId("janela");
    await expect(janelas).toHaveCount(3);
    await expect(janelas.nth(0)).toContainText("Clínica Vale Ltda");
    await expect(janelas.nth(1)).toContainText("Esperando algo fora da automação: CAPTCHA no gov.br");
    await expect(janelas.nth(2)).toContainText("Conferir as notificações");
    for (let i = 0; i < 3; i++) await expect(janelas.nth(i).locator("img")).toBeVisible();
    await expect(page.getByTestId("situacao")).toContainText("1 de 3 janelas esperando uma pessoa");
    await expect(page.getByTestId("log-ao-vivo").locator("p")).toHaveCount(4);
    await foto(page, `acompanhar-todas-${tema}`);

    await janelas.nth(0).click();
    await expect(janelas.nth(0)).toHaveAttribute("aria-pressed", "true");
    await expect(page.getByTestId("log-ao-vivo")).toContainText("Padaria Sol");  // também passou por esta janela
    await expect(page.getByTestId("log-ao-vivo")).not.toContainText("Mercado Lago");
    await expect(page.getByLabel("Passos com imagem").getByRole("button")).toHaveCount(3);
    await foto(page, `acompanhar-uma-${tema}`);
    await page.getByRole("button", { name: "Ver todas juntas" }).click();
    await expect(page.getByTestId("log-ao-vivo").locator("p")).toHaveCount(4);
    expect(erros).toEqual([]);
  });
}

test("depois do fim, a última tela de cada janela continua lá; no celular, uma embaixo da outra", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const erros = await preparar(page, { rodando: false });
  await page.goto("/execucoes/exe_1");
  await expect(page.getByText("Última tela de cada uma das 3 janelas")).toBeVisible();
  await expect(page.getByTestId("janela").first()).toContainText("Terminou");
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  await foto(page, "acompanhar-fim-celular");
  expect(erros).toEqual([]);
});

test("painel: o cartão mostra as três telas e continua em 'rodando'", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const erros = await preparar(page);
  await page.goto("/dashboard");
  const cartao = page.getByTestId("secao-rodando").getByTestId("monitor");
  await expect(cartao.getByTestId("telas-juntas").locator("img")).toHaveCount(3);
  await expect(cartao).toContainText("3 itens ao mesmo tempo");
  await expect(cartao).toContainText("Esperando: Oficina Norte ME");  // a que espera fica grande
  const log = cartao.getByTestId("log-do-painel");
  // Item concluído: o nome da empresa, numa linha; a etapa concluída do mesmo item não se repete (28/12/2026).
  await expect(log.locator('[data-tom="sucesso"]')).toHaveCount(1);
  await expect(log.locator('[data-tom="sucesso"]')).toHaveText(`3${EMPRESAS["3"]}`);  // o número da janela e o nome
  await expect(log.locator('[data-tom="erro"]')).toContainText(EMPRESAS["4"]);
  await expect(log.locator('[data-tom="erro"]')).toContainText("com erro: CNPJ não encontrado");
  await foto(page, "painel");
  await cartao.getByRole("button", { name: "Ver a janela 1 grande" }).click();  // a pequena vira a grande
  await expect(page).toHaveURL(/dashboard/);
  await expect(cartao.getByRole("button", { name: "Ver a janela 2 grande" })).toBeVisible();
  expect(erros).toEqual([]);
});

test("central de telas: uma janela grande, as outras pequenas por cima e o log com os marcos em cor", async ({ page }) => {
  await page.setViewportSize({ width: 1840, height: 900 });
  const erros = await preparar(page, { tema: "dark", central: true });
  await page.goto("/dashboard");
  await page.getByRole("tab", { name: "Central de telas" }).click();
  const quadro = page.getByTestId("central").getByTestId("quadro");
  await expect(quadro.getByTestId("telas-juntas").locator("img")).toHaveCount(3);
  await expect(quadro.getByTestId("log-do-painel").locator('[data-tom="erro"]')).toContainText("CNPJ não encontrado");
  await foto(page, "central-de-telas");
  expect(erros).toEqual([]);
});
