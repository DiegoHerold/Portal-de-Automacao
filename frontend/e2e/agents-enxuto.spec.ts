import { mkdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Agents enxuto (30/11/2026): a lista sem o endereço do Portal e sem as barras de pool, com o botão "Versões" que abre o
 * painel; "Apagar" o Agent revogado (só quem gerencia Máquinas); em Máquinas, só o botão de baixar; e o detalhe numa
 * página só: estado com Desabilitar/Habilitar, Versão (anel e passo da troca), Automações nesta máquina, Identidade e
 * Últimas conexões, sem as abas e as ações antigas. A API é simulada só aqui, com estado que muda.
 */

const TELAS = "test-results/telas/agents-enxuto";
mkdirSync(TELAS, { recursive: true });

type Usuario = { id: number; email: string; name: string; role: string; permissions: string[]; rbac_permissions: string[] };
type Pedido = { metodo: string; caminho: string; corpo: unknown };

const ADMIN: Usuario = { id: 1, email: "admin@teste.invalid", name: "Admin de Teste", role: "admin", permissions: [], rbac_permissions: [] };
const SO_VE_AGENTS: Usuario = { id: 2, email: "ana@teste.invalid", name: "Ana de Teste", role: "operator", permissions: [],
  rbac_permissions: ["agents.ver", "agent.read", "detalhes_tecnicos.ver"] };
const SETUP = Buffer.concat([Buffer.from("MZ"), Buffer.alloc(200)]);

async function preparar(page: Page, { usuario = ADMIN, vinculosProibidos = false }: { usuario?: Usuario; vinculosProibidos?: boolean } = {}) {
  const erros: string[] = [];
  const pedidos: Pedido[] = [];
  page.on("console", (m) => m.type() === "error" && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(() => {
    window.localStorage.setItem("portal_token", "token-de-teste");
    window.localStorage.setItem("portal_theme", "light");
  });
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  const em = (s: number) => new Date(Date.now() + s * 1000).toISOString();

  const pools = {
    interactive: { recommended_total: 1, administrator_total: 1, effective_total: 1, used: 0, reserved: 0, available: 1 },
    background: { recommended_total: 2, administrator_total: 2, effective_total: 2, used: 0, reserved: 0, available: 2 },
    browser: { recommended_total: 0, administrator_total: 0, effective_total: 0, used: 0, reserved: 0, available: 0 },
  };
  const agentDto = (id: string, nome: string, extra: Record<string, unknown>) => ({
    id, name: nome, hostname: `${nome.toLowerCase()}.teste.invalid`, enabled: true, connectivity_status: "online",
    administrative_status: "enabled", health_status: "healthy", occupancy_status: "idle", current_version: "0.2.0", desired_version: null,
    protocol_version: "1.0", created_at: em(-30 * 86400), updated_at: em(-60), last_seen_at: em(-20), disabled_at: null, local_identity: null,
    machine_fingerprint: null, worker_id: null, machine_id: null, identity_status: "aprovada", identity_strength: "forte",
    cpu_percentage: 12.5, memory_percentage: 40, disk_free_mb: 20480, interactive_session: null, pools, alerts: [], ...extra });
  let agents = [
    agentDto("agt_01", "MAQ-01", { machine_id: "mch_01",
      identidade: { aprovado_em: em(-20 * 86400), em_quarentena_desde: null, revogado_em: null, motivo: null, maquina_nome: "MAQ-01", maquina_id: "mch_01" } }),
    agentDto("agt_02", "MAQ-02", { machine_id: "mch_02", identity_strength: "fraca", last_seen_at: em(-3 * 3600), connectivity_status: "offline",
      identidade: { aprovado_em: em(-10 * 86400), em_quarentena_desde: null, revogado_em: null, motivo: null, maquina_nome: "MAQ-02", maquina_id: "mch_02" } }),
    agentDto("agt_velho", "PC-ANTIGO", { machine_id: "mch_03", identity_status: "revogada", connectivity_status: "offline", current_version: "0.1.0",
      last_seen_at: em(-5 * 86400), pools: {},
      identidade: { aprovado_em: em(-40 * 86400), em_quarentena_desde: null, revogado_em: em(-5 * 86400), motivo: "Trocamos o PC",
        maquina_nome: "MAQ-03", maquina_id: "mch_03" } }),
  ];
  const versoes = {
    versoes: [
      { versao: "0.3.0", situacao: "piloto", recusa: null, detalhe: null, publicado_em: em(-4 * 3600), commit: "a1b2c3d4e5", tamanho: 2_048_000,
        versao_minima: "0.2.0", maquinas: 0, piloto_desde: em(-4 * 3600), promovida_em: null, promovida_por: null,
        promocao_automatica_em: em(20 * 3600 + 600), pausada_em: null, motivo_da_pausa: null },
      { versao: "0.2.0", situacao: "estavel", recusa: null, detalhe: null, publicado_em: em(-5 * 86400), commit: "f0e1d2c3b4", tamanho: 2_000_000,
        versao_minima: "0.2.0", maquinas: 2, piloto_desde: em(-6 * 86400), promovida_em: em(-3 * 86400), promovida_por: "admin",
        promocao_automatica_em: null, pausada_em: null, motivo_da_pausa: null },
    ],
    aneis: { piloto: "0.3.0", estavel: "0.2.0" }, piso: "0.2.0", promover_depois_horas: 24,
    maquinas: [
      { maquina_id: "mch_01", nome: "MAQ-01", anel: "piloto", tem_agent: true, atual: "0.2.0", desejada: "0.3.0", revisao: 3, revisao_aplicada: 2,
        andamento: { kind: "agent", key: "portal-biason", version: "0.3.0", state: "baixando", since: em(-60) }, andamento_em: em(-60) },
      { maquina_id: "mch_02", nome: "MAQ-02", anel: "estavel", tem_agent: true, atual: "0.2.0", desejada: "0.2.0", revisao: 3, revisao_aplicada: 3,
        andamento: { kind: "agent", key: "portal-biason", version: "0.2.0", state: "ok", since: em(-3600) }, andamento_em: em(-3600) },
    ],
  };
  // Conexões da MAQ-01, da mais nova para a mais antiga (como o Portal devolve): a primeira está aberta.
  const motivos = [null, "replaced_by_new_instance", "websocket_closed", "session_expired", "websocket_closed", "websocket_closed", "websocket_closed"];
  const instancias = motivos.map((motivo, n) => ({
    id: `ain_${n}`, agent_id: "agt_01", process_started_at: em(-(n + 1) * 7200 - 30), connected_at: em(-(n + 1) * 7200),
    last_seen_at: n === 0 ? em(-20) : em(-(n + 1) * 7200 + 3600), disconnected_at: n === 0 ? null : em(-(n + 1) * 7200 + 3600),
    shutdown_reason: motivo, agent_version: n < 3 ? "0.2.0" : "0.1.0", negotiated_protocol_version: "1.0", connection_id: `con_${n}`, created_at: em(-(n + 1) * 7200),
  }));
  const vinculos: Record<string, unknown> = {
    mch_01: { maquina: { id: "mch_01", nome: "MAQ-01" }, agents: [{ id: "agt_01", nome: "MAQ-01" }], fila: 0, rodando: 0, automacoes: [
      { instancia_id: "dri_1", automation_id: 7, automacao: "Integração Contábil · Folha", situacao: "aprovada" },
      { instancia_id: "dri_2", automation_id: 9, automacao: "Conferência de guias", situacao: "pendente" }] },
    mch_02: { maquina: { id: "mch_02", nome: "MAQ-02" }, agents: [{ id: "agt_02", nome: "MAQ-02" }], fila: 0, rodando: 0, automacoes: [] },
  };
  const maquinas = [
    { id: "mch_01", nome: "MAQ-01", status: "ativa", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2, anel: "piloto",
      capacidade: { interactive: 1, browser: 1, background: 2 }, agent: null },
  ];

  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const req = route.request();
    const caminho = new URL(req.url()).pathname.replace("/api/v1", "");
    const corpo = req.postData() ? JSON.parse(req.postData()!) : null;
    pedidos.push({ metodo: req.method(), caminho, corpo });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (caminho === "/auth/me") return json(usuario);
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    if (caminho === "/painel/linha-do-tempo") return json({ inicio: em(-6 * 3600), fim: em(6 * 3600), agora: em(0), agora_posicao: 50,
      marcas: [], maquinas: maquinas.map((m) => ({ maquina_id: m.id, nome: m.nome, blocos: [] })) });
    if (caminho === "/instancias-diretas") return json({ instancias: [] });
    if (caminho === "/agents/cadastros") return json({ cadastros: [] });
    if (caminho === "/maquinas" && req.method() === "GET") return json({ maquinas });
    if (caminho === "/automations") return json([]);
    if (caminho === "/agents/instalador") return json({ disponivel: true, atual: { versao: "0.2.0", arquivo: "PortalBiasonSetup-0.2.0.exe",
      tamanho_bytes: 52_428_800, sha256: "9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08",
      portal_url: "https://portal.teste.invalid", montado_em: em(-3600) } });
    if (caminho === "/agents/instalador/arquivo") {
      return route.fulfill({ status: 200, contentType: "application/vnd.microsoft.portable-executable", body: SETUP,
        headers: { "content-disposition": 'attachment; filename="PortalBiasonSetup-0.2.0.exe"' } });
    }
    if (caminho === "/agents/versoes") return json(versoes);

    const vinc = caminho.match(/^\/maquinas\/(\w+)\/vinculos$/);
    if (vinc) {
      if (vinculosProibidos) return json({ detail: "O seu papel não gerencia máquinas." }, 403);
      return json(vinculos[vinc[1]] ?? { maquina: { id: vinc[1], nome: vinc[1] }, automacoes: [], agents: [], fila: 0, rodando: 0 });
    }

    if (caminho === "/agents") return json(agents);
    const acao = caminho.match(/^\/agents\/(\w+)\/(disable|enable)$/);
    if (acao && req.method() === "POST") {
      agents = agents.map((a) => (a.id !== acao[1] ? a : acao[2] === "disable"
        ? { ...a, administrative_status: "disabled", connectivity_status: "offline", enabled: false }
        : { ...a, administrative_status: "enabled", enabled: true }));
      const { identidade: _sem, ...dto } = agents.find((a) => a.id === acao[1]) as Record<string, unknown>;
      return json(dto);
    }
    const insts = caminho.match(/^\/agents\/(\w+)\/instances$/);
    if (insts) return json(insts[1] === "agt_01" ? instancias : []);
    const detalhe = caminho.match(/^\/agents\/(\w+)$/);
    if (detalhe && req.method() === "DELETE") {
      const alvo = agents.find((a) => a.id === detalhe[1]);
      if (!alvo) return json({ detail: "Agent não encontrado." }, 404);
      if (alvo.identity_status !== "revogada") return json({ detail: "Só um Agent revogado pode ser apagado. Revogue em Máquinas antes." }, 409);
      agents = agents.filter((a) => a.id !== detalhe[1]);
      return json({ agent_id: detalhe[1], apagado: true });
    }
    if (detalhe) {
      const alvo = agents.find((a) => a.id === detalhe[1]);
      return alvo ? json(alvo) : json({ detail: "Agent not found." }, 404);
    }
    return json([]);
  });
  return { erros, pedidos };
}

async function abrir(page: Page, rota: string) {
  await page.goto(rota);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

async function semRolagemDeLado(page: Page) {
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth + 1)).toBe(true);
}

test("lista: sem endereço do Portal e sem barras de pool; cartão com conexão, identidade, versão e visto; Versões abre o painel", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/workers");
  const cartoes = page.getByTestId("cartao-do-agent");
  await expect(cartoes).toHaveCount(3);
  await expect(page.getByTestId("endereco-do-portal")).toHaveCount(0);
  await expect(page.getByText("Endereço do Portal para instalar o Agent")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Copiar endereço" })).toHaveCount(0);
  // O instalador continua; as versões só no painel.
  await expect(page.getByTestId("instalador-no-portal")).toContainText("Versão 0.2.0");
  await expect(page.getByTestId("versoes-do-agent")).toHaveCount(0);
  for (const pool of ["Segundo plano", "Navegador", "Interativo"]) await expect(page.getByText(pool)).toHaveCount(0);
  await expect(page.getByText(/^\d+\/\d+$/)).toHaveCount(0);

  const maq01 = page.locator("[data-agent='agt_01']");
  await expect(maq01).toContainText("maq-01.teste.invalid");
  await expect(maq01).toContainText("Online");
  await expect(maq01).toContainText("TPM (declarado)");
  await expect(maq01.getByTestId("versao-no-cartao")).toHaveText("Portal Biason 0.2.0 → 0.3.0 · Baixando");
  await expect(maq01).toContainText("Visto há segundos");
  const maq02 = page.locator("[data-agent='agt_02']");
  await expect(maq02).toContainText("Offline");
  await expect(maq02).toContainText("Identidade fraca");
  await expect(maq02.getByTestId("versao-no-cartao")).toHaveText("Portal Biason 0.2.0");
  await expect(maq02).toContainText("Visto há 3 h");
  // O revogado fica por último, apagado, com Apagar para quem gerencia Máquinas.
  const velho = cartoes.last();
  await expect(velho).toHaveAttribute("data-agent", "agt_velho");
  await expect(velho).toHaveClass(/opacity-70/);
  await expect(velho).toContainText("Revogado");
  await expect(velho.getByRole("button", { name: "Apagar o Agent PC-ANTIGO" })).toBeVisible();
  await expect(maq01.getByRole("button", { name: /Apagar/ })).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/lista-1440.png`, fullPage: true, animations: "disabled" });

  await page.getByRole("button", { name: "Versões" }).click();
  const painel = page.getByTestId("versoes-do-agent");
  await expect(painel.getByTestId("anel-piloto")).toHaveText("Piloto: 0.3.0");
  await expect(painel.getByTestId("versao-do-agent")).toHaveCount(2);
  await expect(painel.getByRole("button", { name: "Promover para todas" })).toBeVisible();
  await page.screenshot({ path: `${TELAS}/lista-versoes-1440.png`, animations: "disabled" });
  expect(pedidos.filter((p) => p.caminho === "/workers/installer-config")).toEqual([]);
  expect(erros).toEqual([]);
});

test("lista no celular (390)", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { erros } = await preparar(page);
  await abrir(page, "/workers");
  await expect(page.getByTestId("cartao-do-agent")).toHaveCount(3);
  await expect(page.getByRole("button", { name: "Versões" })).toBeVisible();
  await semRolagemDeLado(page);
  await page.screenshot({ path: `${TELAS}/lista-390.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("Apagar o revogado: a confirmação explica, só então manda DELETE /agents/{id}, e o cartão some", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/workers");
  const velho = page.locator("[data-agent='agt_velho']");
  await velho.getByRole("button", { name: "Apagar o Agent PC-ANTIGO" }).click();
  const janela = page.getByTestId("apagar-agent");
  await expect(janela).toContainText("Ele some das telas de Agents e Máquinas.");
  await expect(janela).toContainText("O histórico das execuções e a auditoria ficam guardados.");
  await expect(janela).toContainText("A chave desta máquina não pode pedir cadastro de novo.");
  await expect(janela).toContainText("clique em Pedir cadastro de novo: sai uma chave nova");
  await page.screenshot({ path: `${TELAS}/apagar-confirmacao.png`, animations: "disabled" });
  await page.getByRole("button", { name: "Cancelar" }).click();
  await expect(janela).toHaveCount(0);
  expect(pedidos.filter((p) => p.metodo === "DELETE")).toEqual([]);

  await velho.getByRole("button", { name: "Apagar o Agent PC-ANTIGO" }).click();
  await page.getByRole("dialog").getByRole("button", { name: "Apagar", exact: true }).click();
  await expect(page.getByTestId("apagar-agent")).toHaveCount(0);
  await expect(velho).toHaveCount(0);
  await expect(page.getByTestId("cartao-do-agent")).toHaveCount(2);
  expect(pedidos.filter((p) => p.metodo === "DELETE")).toEqual([{ metodo: "DELETE", caminho: "/agents/agt_velho", corpo: null }]);
  expect(erros).toEqual([]);
});

test("quem só vê Agents: sem Apagar na lista, sem Desabilitar nem Apagar no detalhe, e sem ler as automações da máquina", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page, { usuario: SO_VE_AGENTS });
  await abrir(page, "/workers");
  await expect(page.getByTestId("cartao-do-agent")).toHaveCount(3);
  await expect(page.getByRole("button", { name: /Apagar/ })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Versões" })).toBeVisible();

  await abrir(page, "/workers/agt_01");
  await expect(page.getByTestId("bloco-versao").getByTestId("numero-da-versao")).toHaveText("0.2.0 → 0.3.0");
  await expect(page.getByTestId("ultimas-conexoes").getByTestId("conexao")).toHaveCount(5);
  await expect(page.getByTestId("automacoes-da-maquina")).toHaveCount(0);
  for (const nome of ["Desabilitar", "Habilitar", "Apagar"]) await expect(page.getByRole("button", { name: nome })).toHaveCount(0);
  await expect(page.getByTestId("nota-de-maquinas")).toHaveText("Quarentena e Revogar ficam em Máquinas.");
  await expect(page.getByTestId("nota-de-maquinas").getByRole("link")).toHaveCount(0);

  await abrir(page, "/workers/agt_velho");
  await expect(page.getByTestId("bloco-identidade")).toContainText("Revogado");
  await expect(page.getByRole("button", { name: "Apagar" })).toHaveCount(0);
  expect(pedidos.filter((p) => p.caminho.includes("/vinculos") || p.metodo !== "GET")).toEqual([]);
  expect(erros).toEqual([]);
});

test("Máquinas: só o botão Baixar o Portal Biason no topo, sem passo a passo, e baixar funciona", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros } = await preparar(page);
  await abrir(page, "/maquinas");
  const botao = page.getByRole("button", { name: "Baixar o Portal Biason" });
  await expect(botao).toBeVisible();
  await expect(page.getByTestId("instalar-agent")).toHaveCount(0);
  for (const texto of ["Instalar o Portal Biason numa máquina", "Baixe", "Instale", "Aprove", "aparece o código de conferência"]) {
    await expect(page.getByText(texto, { exact: true })).toHaveCount(0);
  }
  await expect(page.locator("ol")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/maquinas-1440.png`, animations: "disabled" });
  const download = page.waitForEvent("download");
  await botao.click();
  expect((await download).suggestedFilename()).toBe("PortalBiasonSetup-0.2.0.exe");
  expect(erros).toEqual([]);
});

test("detalhe: Versão com anel e passo, Automações nesta máquina, Identidade e Últimas conexões, sem abas nem ações antigas", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/workers/agt_01");
  await expect(page.getByRole("heading", { level: 1, name: "MAQ-01" })).toBeVisible();
  const estado = page.getByTestId("estado-do-agent");
  await expect(estado).toContainText("Online");
  await expect(estado).toContainText("TPM (declarado)");
  await expect(estado).toContainText("último sinal agora");
  await expect(estado).toContainText(/conectado desde (\d\d\/\d\d )?\d\d:\d\d/);
  await expect(page.getByTestId("nota-de-maquinas")).toHaveText("Quarentena e Revogar ficam em Máquinas.");
  await expect(page.getByTestId("nota-de-maquinas").getByRole("link", { name: "Máquinas" })).toHaveAttribute("href", "/maquinas");

  const versao = page.getByTestId("bloco-versao");
  await expect(versao.getByTestId("numero-da-versao")).toHaveText("0.2.0 → 0.3.0");
  await expect(versao.getByTestId("passo-da-troca")).toHaveText("Baixando");
  await expect(versao.getByTestId("anel-do-agent")).toContainText("Anel: Piloto");

  const automacoes = page.getByTestId("automacoes-da-maquina");
  await expect(automacoes.getByTestId("automacao-na-maquina")).toHaveCount(2);
  const folha = automacoes.getByTestId("automacao-na-maquina").filter({ hasText: "Integração Contábil · Folha" });
  await expect(folha).toContainText("Aprovada");
  await expect(folha.getByRole("link")).toHaveAttribute("href", "/automations/7");
  await expect(automacoes.getByTestId("automacao-na-maquina").filter({ hasText: "Conferência de guias" })).toContainText("Aguardando aprovação");

  const identidade = page.getByTestId("bloco-identidade");
  await expect(identidade).toContainText("Aprovado");
  await expect(identidade).toContainText("aprovado em");
  await expect(identidade).toContainText("TPM (declarado)");
  await expect(identidade).toContainText("A máquina declarou que guarda a chave no TPM");
  await expect(identidade).toContainText("MAQ-01");

  const conexoes = page.getByTestId("ultimas-conexoes");
  await expect(conexoes.getByTestId("conexao")).toHaveCount(5);
  await expect(conexoes.getByTestId("conexao").first()).toContainText("conectado agora");
  await expect(conexoes.getByTestId("conexao").first()).toContainText("Portal Biason 0.2.0");
  await expect(conexoes.getByTestId("conexao").nth(1)).toContainText("trocada por uma conexão nova");
  await expect(conexoes.getByTestId("conexao").nth(2)).not.toContainText("websocket_closed");
  await expect(conexoes.getByTestId("conexao").nth(3)).toContainText("a sessão venceu");
  await page.screenshot({ path: `${TELAS}/detalhe-1440.png`, fullPage: true, animations: "disabled" });
  await conexoes.getByRole("button", { name: "Ver todas (7)" }).click();
  await expect(conexoes.getByTestId("conexao")).toHaveCount(7);
  await expect(conexoes.getByTestId("conexao").last()).toContainText("Portal Biason 0.1.0");

  // Nada das abas e das ações antigas.
  for (const nome of ["Visão geral", "Capacidade", "Capacidades", "Histórico", "Configuração", "Drenar", "Manutenção", "Retomar",
    "Diagnóstico", "Recarregar capacidades", "Solicitar atualização", "Apagar", "Habilitar"]) {
    await expect(page.getByRole("button", { name: nome, exact: true })).toHaveCount(0);
  }
  for (const texto of ["Dados brutos", "Recursos", "Sessão interativa", "Instâncias do processo", "Diagnósticos"]) {
    await expect(page.getByText(texto, { exact: true })).toHaveCount(0);
  }
  await expect(page.getByRole("button", { name: "Desabilitar" })).toBeVisible();
  expect(pedidos.filter((p) => /\/(capacity|capabilities|history)$/.test(p.caminho))).toEqual([]);

  // "Ver as versões" abre o mesmo painel da lista.
  await versao.getByRole("button", { name: "Ver as versões" }).click();
  await expect(page.getByTestId("versoes-do-agent").getByTestId("anel-estavel")).toHaveText("Todas as máquinas: 0.2.0");
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("versoes-do-agent")).toHaveCount(0);

  // Máquina sem automação: a frase do vazio.
  await abrir(page, "/workers/agt_02");
  await expect(page.getByTestId("automacoes-da-maquina")).toHaveText("Nenhuma automação nesta máquina ainda.");
  await expect(page.getByTestId("estado-do-agent")).toContainText("último sinal há 3 h");
  await expect(page.getByTestId("estado-do-agent")).not.toContainText("conectado desde");
  await expect(page.getByTestId("bloco-versao").getByTestId("passo-da-troca")).toHaveText("Em dia");
  await expect(page.getByTestId("ultimas-conexoes")).toHaveText("Nenhuma conexão ainda.");
  expect(erros).toEqual([]);
});

test("detalhe no celular (390)", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { erros } = await preparar(page);
  await abrir(page, "/workers/agt_01");
  await expect(page.getByTestId("automacoes-da-maquina").getByTestId("automacao-na-maquina")).toHaveCount(2);
  await expect(page.getByTestId("ultimas-conexoes").getByTestId("conexao")).toHaveCount(5);
  await semRolagemDeLado(page);
  await page.screenshot({ path: `${TELAS}/detalhe-390.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("detalhe: Desabilitar pede confirmação, manda /disable com o motivo; Habilitar volta", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/workers/agt_01");
  const posts = () => pedidos.filter((p) => p.metodo === "POST").map((p) => [p.caminho, p.corpo]);

  await page.getByRole("button", { name: "Desabilitar" }).click();
  const janela = page.getByTestId("mudar-situacao");
  await expect(janela).toContainText("A conexão dele cai na hora e ele para de receber trabalho.");
  await page.getByRole("dialog").getByRole("button", { name: "Cancelar" }).click();
  await expect(janela).toHaveCount(0);
  expect(posts()).toEqual([]);

  await page.getByRole("button", { name: "Desabilitar" }).click();
  await janela.getByLabel("Motivo").fill("Troca de disco");
  await page.screenshot({ path: `${TELAS}/desabilitar-confirmacao.png`, animations: "disabled" });
  await page.getByRole("dialog").getByRole("button", { name: "Desabilitar", exact: true }).click();
  await expect(janela).toHaveCount(0);
  await expect(page.getByTestId("estado-do-agent")).toContainText("Desabilitado");
  await expect(page.getByTestId("acoes-do-agent").getByRole("button", { name: "Desabilitar" })).toHaveCount(0);

  await page.getByTestId("acoes-do-agent").getByRole("button", { name: "Habilitar" }).click();
  await expect(page.getByTestId("mudar-situacao")).toContainText("Ele volta a conectar e a receber trabalho nesta máquina.");
  await page.getByRole("dialog").getByRole("button", { name: "Habilitar", exact: true }).click();
  await expect(page.getByTestId("acoes-do-agent").getByRole("button", { name: "Desabilitar" })).toBeVisible();
  expect(posts()).toEqual([["/agents/agt_01/disable", { reason: "Troca de disco" }], ["/agents/agt_01/enable", null]]);
  expect(erros).toEqual([]);
});

test("detalhe do revogado: Apagar confirma, manda DELETE e volta para a lista sem ele", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/workers/agt_velho");
  await expect(page.getByTestId("bloco-identidade")).toContainText("Revogado");
  await expect(page.getByTestId("bloco-identidade")).toContainText("Motivo: Trocamos o PC");
  await expect(page.getByTestId("nota-de-maquinas")).toContainText("Revogado: não conecta mais.");
  // Revogado: sem as automações da máquina e sem Desabilitar.
  await expect(page.getByTestId("automacoes-da-maquina")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Desabilitar" })).toHaveCount(0);
  await expect(page.getByTestId("bloco-versao").getByTestId("numero-da-versao")).toHaveText("0.1.0");

  await page.getByTestId("acoes-do-agent").getByRole("button", { name: "Apagar" }).click();
  await expect(page.getByTestId("apagar-agent")).toContainText("clique em Pedir cadastro de novo: sai uma chave nova");
  await page.getByRole("dialog").getByRole("button", { name: "Apagar", exact: true }).click();
  await expect(page).toHaveURL(/\/workers$/);
  await expect(page.getByTestId("cartao-do-agent")).toHaveCount(2);
  await expect(page.locator("[data-agent='agt_velho']")).toHaveCount(0);
  expect(pedidos.filter((p) => p.metodo === "DELETE").map((p) => p.caminho)).toEqual(["/agents/agt_velho"]);
  expect(pedidos.filter((p) => p.caminho.includes("/vinculos"))).toEqual([]);
  expect(erros).toEqual([]);
});

test("detalhe: se o Portal recusa as automações da máquina (403), a seção some", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page, { vinculosProibidos: true });
  await abrir(page, "/workers/agt_01");
  await expect(page.getByTestId("bloco-versao").getByTestId("numero-da-versao")).toHaveText("0.2.0 → 0.3.0");
  await expect.poll(() => pedidos.filter((p) => p.caminho === "/maquinas/mch_01/vinculos").length).toBe(1);
  await expect(page.getByTestId("automacoes-da-maquina")).toHaveCount(0);
  await expect(page.getByText("Não deu para ler as automações", { exact: false })).toHaveCount(0);
  // O navegador registra a resposta 403 no console; nada além dela.
  expect(erros.filter((e) => !e.includes("status of 403"))).toEqual([]);
});
