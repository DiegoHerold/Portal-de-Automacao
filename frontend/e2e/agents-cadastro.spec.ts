import { mkdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Cadastro de Agents com aprovação (Fase 1 do Agent novo): pedidos em Máquinas com o código de
 * conferência, aprovar digitando o código, recusar, quarentena, revogar e aprovar de novo, e a
 * tela Agents sem o registro antigo. A API é simulada só aqui, com estado que muda.
 */

const TELAS = "test-results/telas/agents-cadastro";
mkdirSync(TELAS, { recursive: true });

type Pedido = { metodo: string; caminho: string; corpo: unknown };

const ADMIN = { id: 1, email: "admin@teste.invalid", name: "Admin de Teste", role: "admin", permissions: [], rbac_permissions: [] };
const SO_VE = { id: 2, email: "ana@teste.invalid", name: "Ana de Teste", role: "operator", permissions: [],
  rbac_permissions: ["maquinas.ver", "execution.read", "agents.ver", "agent.read", "detalhes_tecnicos.ver"] };

async function preparar(page: Page, usuario: Record<string, unknown> = ADMIN, comCadastroDeNovo = false) {
  const pedidos: Pedido[] = [];
  const erros: string[] = [];
  page.on("console", (m) => m.type() === "error" && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(() => {
    window.localStorage.setItem("portal_token", "token-de-teste");
    window.localStorage.setItem("portal_theme", "light");
  });
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  const agora = Date.now();
  const em = (s: number) => new Date(agora + s * 1000).toISOString();

  let cadastros = [
    { id: "aer_1", agent_id: "agt_201", status: "pendente", nome_maquina: "MAQ201", hostname: "maq201.teste.invalid", versao: "0.1.0",
      identidade: "forte", tpm_declarado: true, codigo_conferencia: "ABCDE-FGH23", ip: "192.0.2.10", user_agent: "BiasonAgent/0.1.0",
      pedido_em: em(-300), expira_em: em(7 * 86400 - 300), decidido_em: null, decidido_por: null, motivo: null, nome_repetido: false },
    { id: "aer_2", agent_id: "agt_ana", status: "pendente", nome_maquina: "NOTE-ANA", hostname: "note-ana.teste.invalid", versao: "0.1.0",
      identidade: "fraca", tpm_declarado: false, codigo_conferencia: "KLMNO-PQR45", ip: "192.0.2.11", user_agent: "BiasonAgent/0.1.0",
      pedido_em: em(-120), expira_em: em(7 * 86400 - 120), decidido_em: null, decidido_por: null, motivo: null, nome_repetido: true },
    // Pedido pela janela da máquina depois de revogado: o Portal sugere a máquina em que a instalação estava.
    ...(comCadastroDeNovo ? [{ id: "aer_3", agent_id: "agt_194b", status: "pendente", nome_maquina: "MAQ194", hostname: "maq194.teste.invalid",
      versao: "0.3.1", identidade: "forte", tpm_declarado: true, codigo_conferencia: "STUVW-XYZ23", ip: "192.0.2.12", user_agent: "PortalBiason/0.3.1",
      pedido_em: em(-60), expira_em: em(7 * 86400 - 60), decidido_em: null, decidido_por: null, motivo: null, nome_repetido: true,
      maquina_anterior: { id: "mch_194", nome: "MAQ194" } }] : []),
  ];
  const agentDe = (id: string, nome: string, identidade: string, forca: string | null, ultimo: number | null) => ({
    id, nome, hostname: `${nome.toLowerCase()}.teste.invalid`, identidade, forca, conectividade: identidade === "aprovada" ? "online" : "offline",
    situacao: "enabled", versao: "0.1.0", ultimo_sinal: ultimo === null ? null : em(ultimo) });
  let maquinas = [
    { id: "mch_10", nome: "MAQ10", status: "ativa", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2,
      capacidade: { interactive: 1, browser: 1, background: 2 }, agent: agentDe("agt_10", "MAQ10", "aprovada", "forte", -20) },
    { id: "mch_30", nome: "MAQ30", status: "ativa", tipo: "pc_funcionario", horario_da_pessoa: { dias: [1, 2, 3, 4, 5], inicio: "07:00", fim: "19:00" },
      simultaneas_segundo_plano: 1, capacidade: { interactive: 1, browser: 1, background: 1 }, agent: agentDe("agt_30", "MAQ30", "quarentena", "fraca", -4000) },
    { id: "mch_194", nome: "MAQ194", status: "ativa", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2,
      capacidade: { interactive: 1, browser: 1, background: 2 }, agent: null },
  ];
  const agentDto = (id: string, nome: string, identidade: string, forca: string | null, machine: string | null) => ({
    id, name: nome, hostname: `${nome.toLowerCase()}.teste.invalid`, enabled: true, connectivity_status: identidade === "aprovada" ? "online" : "offline",
    administrative_status: "enabled", health_status: "healthy", occupancy_status: "idle", current_version: "0.1.0", desired_version: null,
    protocol_version: "1.0", created_at: em(-86400), updated_at: em(-60), last_seen_at: em(-20), disabled_at: null, local_identity: null,
    machine_fingerprint: null, worker_id: null, machine_id: machine, identity_status: identidade, identity_strength: forca,
    cpu_percentage: 12.5, memory_percentage: 40, disk_free_mb: 20480, interactive_session: null,
    pools: identidade === "aprovada" ? { interactive: { recommended_total: 1, administrator_total: 1, effective_total: 1, used: 0, reserved: 0, available: 1 } } : {},
    alerts: [] });
  const agents = [
    agentDto("agt_10", "MAQ10", "aprovada", "forte", "mch_10"),
    agentDto("agt_30", "MAQ30", "quarentena", "fraca", "mch_30"),
    agentDto("agt_worker_1", "Agent antigo", "revogada", null, null),
  ];

  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const caminho = url.pathname.replace("/api/v1", "");
    const corpo = req.postData() ? JSON.parse(req.postData()!) : null;
    pedidos.push({ metodo: req.method(), caminho: caminho + url.search, corpo });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (caminho === "/auth/me") return json(usuario);
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/painel/linha-do-tempo") return json({ inicio: em(-6 * 3600), fim: em(6 * 3600), agora: em(0), agora_posicao: 50,
      marcas: [], maquinas: maquinas.map((m) => ({ maquina_id: m.id, nome: m.nome, blocos: [] })) });
    if (caminho === "/instancias-diretas") return json({ instancias: [] });
    if (caminho === "/maquinas" && req.method() === "GET") return json({ maquinas });
    const alterar = caminho.match(/^\/maquinas\/(\w+)$/);
    if (alterar && req.method() === "PATCH") {
      const c = corpo as Record<string, unknown>;
      maquinas = maquinas.map((m) => (m.id === alterar[1] ? { ...m, ...c } as typeof m : m));
      return json(maquinas.find((m) => m.id === alterar[1]));
    }
    if (caminho === "/agents/cadastros") return json({ cadastros });
    const aprovar = caminho.match(/^\/agents\/cadastros\/(\w+)\/aprovar$/);
    if (aprovar && req.method() === "POST") {
      const pedido = cadastros.find((p) => p.id === aprovar[1])!;
      const c = corpo as { codigo_conferencia: string; nova_maquina?: { nome: string }; maquina_id?: string; tipo: string; horario_da_pessoa: unknown;
        simultaneas_segundo_plano: number };
      if (c.codigo_conferencia !== pedido.codigo_conferencia) return json({ detail: "O código de conferência não é o que a máquina mostra." }, 422);
      if (c.maquina_id) {
        const existente = maquinas.find((m) => m.id === c.maquina_id)!;
        const ligada = { ...existente, agent: agentDe(pedido.agent_id, existente.nome, "aprovada", pedido.identidade, null) };
        maquinas = maquinas.map((m) => (m.id === ligada.id ? ligada : m));
        cadastros = cadastros.filter((p) => p.id !== pedido.id);
        return json({ pedido_id: pedido.id, agent_id: pedido.agent_id, identidade: "aprovada", forca: pedido.identidade, maquina: ligada, maquina_nova: false });
      }
      const maquina = { id: "mch_new", nome: c.nova_maquina!.nome, status: "ativa", tipo: c.tipo, horario_da_pessoa: c.horario_da_pessoa as null,
        simultaneas_segundo_plano: c.simultaneas_segundo_plano, capacidade: { interactive: 1, browser: 1, background: c.simultaneas_segundo_plano },
        agent: agentDe(pedido.agent_id, pedido.nome_maquina, "aprovada", pedido.identidade, null) };
      maquinas = [...maquinas, maquina];
      cadastros = cadastros.filter((p) => p.id !== pedido.id);
      return json({ pedido_id: pedido.id, agent_id: pedido.agent_id, identidade: "aprovada", forca: pedido.identidade, maquina, maquina_nova: true });
    }
    const recusar = caminho.match(/^\/agents\/cadastros\/(\w+)\/recusar$/);
    if (recusar && req.method() === "POST") {
      cadastros = cadastros.filter((p) => p.id !== recusar[1]);
      return json({ pedido_id: recusar[1], agent_id: "agt_201", status: "recusado" });
    }
    const identidade = caminho.match(/^\/agents\/(\w+)\/(quarentena|revogar|reaprovar)$/);
    if (identidade && req.method() === "POST") {
      const novo = { quarentena: "quarentena", revogar: "revogada", reaprovar: "aprovada" }[identidade[2]]!;
      maquinas = maquinas.map((m) => (m.agent?.id === identidade[1] ? { ...m, agent: { ...m.agent, identidade: novo } } : m));
      return json({ agent_id: identidade[1], identidade: novo, machine_id: "mch_x" });
    }
    if (caminho === "/agents") return json(agents);
    if (caminho === "/workers/installer-config") return json({ central_api_url: "https://portal.teste.invalid/api",
      central_websocket_url: "wss://portal.teste.invalid/api/v1/agent-gateway/connect" });
    const detalhe = caminho.match(/^\/agents\/(\w+)$/);
    if (detalhe) return json(agents.find((a) => a.id === detalhe[1]));
    if (/^\/agents\/\w+\/capacity$/.test(caminho)) return json({ pools: [], latest_resource_snapshot: null });
    if (caminho === "/automations") return json([]);
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    return json([]);
  });
  return { pedidos, erros };
}

async function abrir(page: Page, rota: string) {
  await page.goto(rota);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

test("pedidos de cadastro: aparecem com o código; código errado avisa; aprovar criando PC de funcionário", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { pedidos, erros } = await preparar(page);
  await abrir(page, "/maquinas");
  const lista = page.getByTestId("pedidos-de-cadastro");
  await expect(lista.getByTestId("pedido-de-cadastro")).toHaveCount(2);
  const maq201 = lista.locator("[data-pedido='MAQ201']");
  await expect(maq201.getByTestId("codigo-de-conferencia")).toHaveText("ABCDE-FGH23");
  await expect(maq201.getByText("TPM (declarado)")).toBeVisible();
  const ana = lista.locator("[data-pedido='NOTE-ANA']");
  await expect(ana.getByText("Identidade fraca")).toBeVisible();
  await expect(ana.getByText("Nome repetido")).toBeVisible();
  await page.screenshot({ path: `${TELAS}/pedidos-de-cadastro.png`, fullPage: true, animations: "disabled" });

  await ana.getByRole("button", { name: "Aprovar NOTE-ANA" }).click();
  const janela = page.getByTestId("aprovar-agent");
  await expect(janela.getByTestId("aviso-identidade-fraca")).toBeVisible();
  const aprovar = page.getByRole("button", { name: "Aprovar", exact: true });
  await expect(aprovar).toBeDisabled();  // sem o código não aprova

  // Código errado: o Portal recusa (422) e a janela avisa, sem fechar.
  await janela.getByLabel("Código de conferência").fill("zzzzz22222");
  await expect(janela.getByLabel("Código de conferência")).toHaveValue("ZZZZZ-22222");
  await aprovar.click();
  await expect(janela.getByTestId("erro-ao-aprovar")).toContainText("O código de conferência não é o que a máquina mostra.");
  await page.screenshot({ path: `${TELAS}/aprovar-codigo-errado.png`, animations: "disabled" });

  // Código certo (minúsculas e sem hífen), máquina nova como PC de funcionário.
  await janela.getByLabel("Código de conferência").fill("klmnopqr45");
  await expect(janela.getByLabel("Nome da máquina nova")).toHaveValue("NOTE-ANA");
  await janela.getByRole("radio", { name: "PC de funcionário" }).check();
  const horario = janela.getByTestId("horario-da-pessoa");
  await expect(horario.getByLabel("Segunda")).toBeChecked();
  await expect(horario.getByLabel("Sexta")).toBeChecked();
  await expect(horario.getByLabel("Sábado")).not.toBeChecked();
  await expect(horario.getByLabel("Início do horário da pessoa")).toHaveValue("07:00");
  await horario.getByLabel("Fim do horário da pessoa").fill("18:00");
  await janela.getByLabel("Em segundo plano ao mesmo tempo").fill("3");
  await expect(janela.getByText("Automação de tela é sempre uma por vez.")).toBeVisible();
  await page.screenshot({ path: `${TELAS}/aprovar-pc-de-funcionario.png`, animations: "disabled" });
  await aprovar.click();

  await expect(page.getByTestId("aprovar-agent")).toHaveCount(0);
  await expect(lista.getByTestId("pedido-de-cadastro")).toHaveCount(1);  // o aprovado some
  await expect(lista.locator("[data-pedido='NOTE-ANA']")).toHaveCount(0);
  const envios = pedidos.filter((p) => p.metodo === "POST" && p.caminho === "/agents/cadastros/aer_2/aprovar").map((p) => p.corpo);
  expect(envios).toEqual([
    { codigo_conferencia: "ZZZZZ-22222", nova_maquina: { nome: "NOTE-ANA" }, tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2 },
    { codigo_conferencia: "KLMNO-PQR45", nova_maquina: { nome: "NOTE-ANA" }, tipo: "pc_funcionario",
      horario_da_pessoa: { dias: [1, 2, 3, 4, 5], inicio: "07:00", fim: "18:00" }, simultaneas_segundo_plano: 3 },
  ]);

  // A máquina nova aparece no cadastro com o tipo e o Agent.
  await page.getByRole("button", { name: "Gerenciar" }).click();
  const nova = page.getByTestId("maquinas-cadastradas").locator("tr[data-maquina='NOTE-ANA']");
  await expect(nova).toContainText("PC de funcionário");
  await expect(nova).toContainText("Seg a Sex, 07:00–18:00");
  await expect(nova).toContainText("Até 3 em segundo plano");
  await expect(nova).toContainText("Identidade fraca");
  await page.screenshot({ path: `${TELAS}/maquinas-depois-de-aprovar.png`, fullPage: true, animations: "disabled" });
  // O único erro do console é o 422 do código errado (o navegador registra toda resposta 4xx).
  expect(erros.filter((e) => !e.includes("status of 422"))).toEqual([]);
});

test("recusar, quarentena, revogar e aprovar de novo pedem confirmação antes de chamar o Portal", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { pedidos, erros } = await preparar(page);
  await abrir(page, "/maquinas");
  const lista = page.getByTestId("pedidos-de-cadastro");
  await expect(lista.getByTestId("pedido-de-cadastro")).toHaveCount(2);

  // Recusar: a janela explica e só então chama.
  await lista.getByRole("button", { name: "Recusar MAQ201" }).click();
  const recusa = page.getByTestId("recusar-pedido");
  await expect(page.getByText("A máquina não entra no Portal.", { exact: false })).toBeVisible();
  expect(pedidos.some((p) => p.caminho.endsWith("/recusar"))).toBe(false);
  await recusa.getByLabel("Motivo da recusa").fill("Não reconheço esta máquina");
  await page.getByRole("button", { name: "Recusar pedido" }).click();
  await expect(lista.getByTestId("pedido-de-cadastro")).toHaveCount(1);
  expect(pedidos.filter((p) => p.caminho === "/agents/cadastros/aer_1/recusar").map((p) => p.corpo)).toEqual([{ motivo: "Não reconheço esta máquina" }]);

  await page.getByRole("button", { name: "Gerenciar" }).click();
  const tabela = page.getByTestId("maquinas-cadastradas");
  await expect(tabela.locator("tbody tr")).toHaveCount(3);
  const maq10 = tabela.locator("tr[data-maquina='MAQ10']");
  await expect(maq10).toContainText("Online");
  await expect(maq10).toContainText("TPM (declarado)");
  await expect(tabela.locator("tr[data-maquina='MAQ194']")).toContainText("Sem Agent");
  await page.screenshot({ path: `${TELAS}/maquinas-cadastradas.png`, fullPage: true, animations: "disabled" });

  // Revogar: diz que é definitivo; cancelar não chama nada.
  await maq10.getByRole("button", { name: "Revogar o Agent de MAQ10" }).click();
  const confirmacao = page.getByTestId("mudar-identidade");
  await expect(confirmacao).toContainText("revogar é definitivo");
  await expect(confirmacao).toContainText("pede um cadastro novo");
  await page.screenshot({ path: `${TELAS}/revogar-confirmacao.png`, animations: "disabled" });
  await page.getByRole("button", { name: "Cancelar" }).click();
  expect(pedidos.some((p) => p.caminho.endsWith("/revogar"))).toBe(false);

  // Quarentena com motivo.
  await maq10.getByRole("button", { name: "Quarentena do Agent de MAQ10" }).click();
  await expect(page.getByTestId("mudar-identidade")).toContainText("Aprovar de novo");
  await page.getByTestId("mudar-identidade").getByLabel("Motivo").fill("Trocando o disco");
  await page.getByRole("button", { name: "Pôr em quarentena" }).click();
  await expect(maq10).toContainText("Em quarentena");
  expect(pedidos.filter((p) => p.caminho === "/agents/agt_10/quarentena").map((p) => p.corpo)).toEqual([{ motivo: "Trocando o disco" }]);

  // Aprovar de novo (MAQ30 estava em quarentena).
  const maq30 = tabela.locator("tr[data-maquina='MAQ30']");
  await maq30.getByRole("button", { name: "Aprovar de novo o Agent de MAQ30" }).click();
  await page.getByRole("button", { name: "Aprovar de novo", exact: true }).click();
  await expect(maq30.getByRole("button", { name: "Quarentena do Agent de MAQ30" })).toBeVisible();
  expect(pedidos.filter((p) => p.caminho === "/agents/agt_30/reaprovar")).toHaveLength(1);

  // Revogar de verdade.
  await maq10.getByRole("button", { name: "Revogar o Agent de MAQ10" }).click();
  await page.getByRole("button", { name: "Revogar", exact: true }).click();
  await expect(maq10).toContainText("Revogado");
  await expect(maq10.getByRole("button", { name: /Revogar/ })).toHaveCount(0);
  expect(pedidos.filter((p) => p.caminho === "/agents/agt_10/revogar").map((p) => p.corpo)).toEqual([{}]);

  // Editar: os mesmos campos da aprovação.
  await tabela.getByRole("button", { name: "Editar MAQ194" }).click();
  const edicao = page.getByTestId("editar-maquina");
  await edicao.getByRole("radio", { name: "PC de funcionário" }).check();
  await edicao.getByTestId("horario-da-pessoa").getByLabel("Sábado").check();
  await page.getByRole("button", { name: "Salvar", exact: true }).click();
  await expect(tabela.locator("tr[data-maquina='MAQ194']")).toContainText("PC de funcionário");
  expect(pedidos.filter((p) => p.metodo === "PATCH").map((p) => [p.caminho, p.corpo])).toEqual([["/maquinas/mch_194", {
    nome: "MAQ194", tipo: "pc_funcionario", horario_da_pessoa: { dias: [1, 2, 3, 4, 5, 6], inicio: "07:00", fim: "19:00" }, simultaneas_segundo_plano: 2 }]]);
  await page.screenshot({ path: `${TELAS}/maquinas-depois-das-acoes.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("cadastro de novo: o pedido mostra o selo e a aprovação já vem na máquina em que ele estava", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { pedidos, erros } = await preparar(page, ADMIN, true);
  await abrir(page, "/maquinas");
  const pedido = page.getByTestId("pedidos-de-cadastro").locator("[data-pedido='MAQ194']");
  await expect(pedido.getByText("Cadastro de novo")).toBeVisible();
  await expect(pedido.getByText("Nome repetido")).toHaveCount(0);
  await pedido.getByRole("button", { name: "Aprovar MAQ194" }).click();
  const janela = page.getByTestId("aprovar-agent");
  await expect(janela.getByTestId("cadastro-de-novo")).toContainText("já esteve no Portal como MAQ194");
  await expect(janela.getByRole("radio", { name: "Usar uma máquina já cadastrada" })).toBeChecked();
  await expect(janela.getByLabel("Máquina já cadastrada", { exact: true })).toHaveValue("mch_194");
  await page.screenshot({ path: `${TELAS}/aprovar-cadastro-de-novo.png`, fullPage: true, animations: "disabled" });
  await janela.getByLabel("Código de conferência").fill("STUVW-XYZ23");
  await page.getByRole("dialog").getByRole("button", { name: "Aprovar", exact: true }).click();
  await expect(page.getByText("Agent aprovado na máquina MAQ194")).toBeVisible();
  expect(pedidos.find((p) => p.caminho === "/agents/cadastros/aer_3/aprovar")?.corpo).toMatchObject({
    codigo_conferencia: "STUVW-XYZ23", maquina_id: "mch_194" });
  expect(erros).toEqual([]);
});

test("papel que só vê: sem pedidos, sem botões e sem chamar /agents/cadastros", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { pedidos, erros } = await preparar(page, SO_VE);
  await abrir(page, "/maquinas");
  await expect(page.getByTestId("linha-do-tempo")).toBeVisible();
  await page.waitForTimeout(1500);  // tempo para qualquer leitura escondida acontecer
  await expect(page.getByTestId("pedidos-de-cadastro")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Gerenciar" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Aprovar|Recusar|Revogar/ })).toHaveCount(0);
  expect(pedidos.filter((p) => p.caminho.startsWith("/agents/cadastros") || p.caminho === "/maquinas")).toEqual([]);
  await page.screenshot({ path: `${TELAS}/maquinas-so-ver.png`, fullPage: true, animations: "disabled" });

  // No detalhe do Agent, quem só vê não tem os botões de ligar, desligar, apagar, diagnosticar e atualizar.
  await abrir(page, "/workers/agt_10");
  await expect(page.getByTestId("bloco-identidade")).toContainText("TPM (declarado)");
  await expect(page.getByTestId("acoes-do-agent").getByRole("button")).toHaveCount(0);
  for (const nome of ["Desabilitar", "Habilitar", "Apagar", "Drenar", "Manutenção", "Diagnóstico", "Recarregar capacidades", "Solicitar atualização"]) {
    await expect(page.getByRole("button", { name: nome })).toHaveCount(0);
  }
  await expect(page.getByRole("button", { name: "Configuração", exact: true })).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("tela Agents: sem o endereço do Portal, sem tokens de registro e sem Credenciais", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { pedidos, erros } = await preparar(page);
  await abrir(page, "/workers");
  await expect(page.getByTestId("cartao-do-agent")).toHaveCount(3);
  await expect(page.getByTestId("endereco-do-portal")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Copiar endereço" })).toHaveCount(0);
  for (const texto of ["Tokens de registro", "Gerar token de registro", "Copiar JSON", "central_websocket_url"]) {
    await expect(page.getByText(texto)).toHaveCount(0);
  }
  await expect(page.getByTestId("cartao-do-agent")).toHaveCount(3);
  await expect(page.getByTestId("cartao-do-agent").filter({ hasText: "Agent antigo" })).toContainText("Revogado");
  await expect(page.getByTestId("cartao-do-agent").filter({ hasText: "MAQ30" })).toContainText("Em quarentena");
  await page.getByRole("button", { name: /Filtros/ }).click();
  await expect(page.getByLabel("Situação").locator("option")).toHaveText(["Toda situação", "Habilitado", "Drenando", "Manutenção", "Atualizando", "Desabilitado"]);
  await page.screenshot({ path: `${TELAS}/agents-lista.png`, fullPage: true, animations: "disabled" });

  await page.getByTestId("cartao-do-agent").filter({ hasText: "MAQ10" }).getByRole("link").click();
  await expect(page.getByTestId("bloco-identidade")).toContainText("TPM (declarado)");
  await expect(page.getByTestId("bloco-identidade")).toContainText("mch_10");
  await expect(page.getByRole("button", { name: "Credenciais", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Configuração", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Desabilitar" })).toBeVisible();
  await page.screenshot({ path: `${TELAS}/agent-detalhe.png`, fullPage: true, animations: "disabled" });
  expect(pedidos.filter((p) => /registration-tokens|credentials|installer-config/.test(p.caminho))).toEqual([]);
  expect(erros).toEqual([]);
});
