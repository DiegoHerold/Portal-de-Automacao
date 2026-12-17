import { mkdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Versões do Portal Biason e anéis (Fase 4 do Agent novo, 30/11/2026). Em Agents, o botão "Versões" abre o painel com a
 * versão de cada anel e as versões do projeto (no piloto, em todas, pausada com o motivo, recusada com o texto amigável),
 * com Promover, Pausar e Retomar para quem gerencia Máquinas. Em Máquinas, o anel de cada máquina (salvo em
 * PUT /maquinas/{id}/anel) e a versão do Portal Biason com o andamento da troca. O detalhe do Agent mostra a versão com o
 * anel e o passo da troca e abre o mesmo painel; não pede versão. A API é simulada só aqui, com estado que muda.
 */

const TELAS = "test-results/telas/versoes-do-agent";
mkdirSync(TELAS, { recursive: true });

type Usuario = { id: number; email: string; name: string; role: string; permissions: string[]; rbac_permissions: string[] };
type Pedido = { metodo: string; caminho: string; corpo: unknown };

const ADMIN: Usuario = { id: 1, email: "admin@teste.invalid", name: "Admin de Teste", role: "admin", permissions: [], rbac_permissions: [] };
const SO_VE_AGENTS: Usuario = { id: 2, email: "ana@teste.invalid", name: "Ana de Teste", role: "operator", permissions: [],
  rbac_permissions: ["agents.ver", "agent.read", "detalhes_tecnicos.ver"] };
const COMMIT = "a1b2c3d4e5f60718293a4b5c6d7e8f9012345678";

type Versao = {
  versao: string; situacao: string; recusa: string | null; detalhe: string | null; publicado_em: string | null; commit: string | null;
  tamanho: number | null; versao_minima: string | null; maquinas: number; piloto_desde: string | null; promovida_em: string | null;
  promovida_por: string | null; promocao_automatica_em: string | null; pausada_em: string | null; motivo_da_pausa: string | null;
};

async function preparar(page: Page, { usuario = ADMIN, semVersoes = false }: { usuario?: Usuario; semVersoes?: boolean } = {}) {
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

  const versao = (v: Partial<Versao> & { versao: string; situacao: string }): Versao => ({
    recusa: null, detalhe: null, publicado_em: em(-86400), commit: COMMIT, tamanho: 2_048_000, versao_minima: "0.2.0", maquinas: 0,
    piloto_desde: em(-86400), promovida_em: null, promovida_por: null, promocao_automatica_em: null, pausada_em: null,
    motivo_da_pausa: null, ...v,
  });
  let versoes: Versao[] = semVersoes ? [] : [
    versao({ versao: "0.4.0", situacao: "recusada", recusa: "ASSINATURA_INVALIDA", detalhe: "assinatura do manifesto", publicado_em: em(-1800),
      commit: "ffffffffffffffffffffffffffffffffffffffff", piloto_desde: null }),
    versao({ versao: "0.3.0", situacao: "piloto", maquinas: 1, publicado_em: em(-4 * 3600), piloto_desde: em(-4 * 3600),
      promocao_automatica_em: em(20 * 3600 + 600) }),
    versao({ versao: "0.2.5", situacao: "pausada", publicado_em: em(-2 * 86400), pausada_em: em(-7200),
      motivo_da_pausa: "voltou para a anterior em MAQ-02" }),
    versao({ versao: "0.2.0", situacao: "estavel", maquinas: 1, publicado_em: em(-5 * 86400), promovida_em: em(-3 * 86400) }),
    versao({ versao: "0.1.0", situacao: "estavel", publicado_em: em(-20 * 86400), promovida_em: em(-15 * 86400) }),
  ];
  // Como o Portal: o piloto recebe a maior válida sem pausa; "todas", a maior promovida sem pausa.
  const aneis = () => {
    const ativas = versoes.filter((v) => v.situacao === "piloto" || v.situacao === "estavel");
    return { piloto: ativas[0]?.versao ?? null, estavel: ativas.find((v) => v.situacao === "estavel")?.versao ?? null };
  };

  let maquinas = [
    { id: "mch_01", nome: "MAQ-01", status: "ativa", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2, anel: "piloto",
      capacidade: { interactive: 1, browser: 1, background: 2 },
      agent: { id: "agt_01", nome: "MAQ-01", hostname: "maq-01.teste.invalid", identidade: "aprovada", forca: "forte",
        conectividade: "online", situacao: "enabled", versao: "0.2.0", ultimo_sinal: em(-20) } },
    { id: "mch_02", nome: "MAQ-02", status: "ativa", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2, anel: "estavel",
      capacidade: { interactive: 1, browser: 1, background: 2 },
      agent: { id: "agt_02", nome: "MAQ-02", hostname: "maq-02.teste.invalid", identidade: "aprovada", forca: "forte",
        conectividade: "online", situacao: "enabled", versao: "0.2.0", ultimo_sinal: em(-40) } },
    { id: "mch_03", nome: "MAQ-03", status: "ativa", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2, anel: "estavel",
      capacidade: { interactive: 1, browser: 1, background: 2 }, agent: null },
  ];
  const andamentoDe = (id: string) => (id === "mch_01"
    ? { kind: "agent", key: "portal-biason", version: "0.3.0", state: "baixando", since: em(-60) }
    : id === "mch_02"
      ? { kind: "agent", key: "portal-biason", version: "0.2.5", state: "voltou_para_anterior", since: em(-7200), error_code: "NUCLEO_CAIU" }
      : null);
  const visao = () => ({
    versoes, aneis: aneis(), piso: "0.2.0", promover_depois_horas: 24,
    maquinas: maquinas.map((m) => ({
      maquina_id: m.id, nome: m.nome, anel: m.anel, tem_agent: m.agent !== null, atual: m.agent ? "0.2.0" : null,
      desejada: m.agent ? (m.anel === "piloto" ? aneis().piloto : aneis().estavel) : null, revisao: 3, revisao_aplicada: 2,
      andamento: andamentoDe(m.id), andamento_em: m.agent ? em(-60) : null,
    })),
  });

  const agentDto = (id: string, nome: string, machine: string) => ({
    id, name: nome, hostname: `${nome.toLowerCase()}.teste.invalid`, enabled: true, connectivity_status: "online",
    administrative_status: "enabled", health_status: "healthy", occupancy_status: "idle", current_version: "0.2.0", desired_version: null,
    protocol_version: "1.0", created_at: em(-86400), updated_at: em(-60), last_seen_at: em(-20), disabled_at: null, local_identity: null,
    machine_fingerprint: null, worker_id: null, machine_id: machine, identity_status: "aprovada", identity_strength: "forte",
    cpu_percentage: 12.5, memory_percentage: 40, disk_free_mb: 20480, interactive_session: null,
    pools: { interactive: { recommended_total: 1, administrator_total: 1, effective_total: 1, used: 0, reserved: 0, available: 1 } },
    alerts: [] });
  const agents = [agentDto("agt_01", "MAQ-01", "mch_01"), agentDto("agt_02", "MAQ-02", "mch_02")];

  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const req = route.request();
    const url = new URL(req.url());
    const caminho = url.pathname.replace("/api/v1", "");
    const corpo = req.postData() ? JSON.parse(req.postData()!) : null;
    pedidos.push({ metodo: req.method(), caminho, corpo });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (caminho === "/auth/me") return json(usuario);
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/painel/linha-do-tempo") return json({ inicio: em(-6 * 3600), fim: em(6 * 3600), agora: em(0), agora_posicao: 50,
      marcas: [], maquinas: maquinas.map((m) => ({ maquina_id: m.id, nome: m.nome, blocos: [] })) });
    if (caminho === "/instancias-diretas") return json({ instancias: [] });
    if (caminho === "/agents/cadastros") return json({ cadastros: [] });
    if (caminho === "/agents/instalador") return json({ disponivel: false, atual: null });

    // Versões (antes de /agents/{id}): o POST devolve a visão nova, como o Portal.
    if (caminho === "/agents/versoes") return json(visao());
    const mudar = caminho.match(/^\/agents\/versoes\/([\w.]+)\/(pausar|retomar|promover)$/);
    if (mudar && req.method() === "POST") {
      const [, numero, acao] = mudar;
      if (!versoes.some((v) => v.versao === numero && v.situacao !== "recusada")) return json({ detail: "Essa versão não está no projeto." }, 404);
      versoes = versoes.map((v) => {
        if (v.versao !== numero) return v;
        if (acao === "pausar") {
          return { ...v, situacao: "pausada", pausada_em: em(0), motivo_da_pausa: (corpo as { motivo?: string } | null)?.motivo || "pausada no Portal",
            promocao_automatica_em: null };
        }
        if (acao === "retomar") {
          return { ...v, situacao: "piloto", pausada_em: null, motivo_da_pausa: null, piloto_desde: em(0), promocao_automatica_em: em(24 * 3600 + 600) };
        }
        return { ...v, situacao: "estavel", pausada_em: null, motivo_da_pausa: null, promovida_em: em(0), promocao_automatica_em: null };
      });
      return json(visao());
    }

    if (caminho === "/maquinas" && req.method() === "GET") return json({ maquinas });
    const anel = caminho.match(/^\/maquinas\/(\w+)\/anel$/);
    if (anel && req.method() === "PUT") {
      const novo = (corpo as { anel: string }).anel;
      if (novo !== "piloto" && novo !== "estavel") return json({ detail: "anel: use 'piloto' ou 'estavel'." }, 422);
      maquinas = maquinas.map((m) => (m.id === anel[1] ? { ...m, anel: novo } : m));
      return json({ id: anel[1], anel: novo });
    }
    const alterar = caminho.match(/^\/maquinas\/(\w+)$/);
    if (alterar && req.method() === "PATCH") {
      maquinas = maquinas.map((m) => (m.id === alterar[1] ? { ...m, ...(corpo as Record<string, unknown>) } as typeof m : m));
      return json(maquinas.find((m) => m.id === alterar[1]));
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
  return { erros, pedidos };
}

async function abrir(page: Page, rota: string) {
  await page.goto(rota);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

/** As versões ficam num painel que abre pelo botão "Versões" (no topo de Agents) ou "Ver as versões" (no detalhe). */
async function abrirVersoes(page: Page) {
  await page.getByTestId("botao-versoes").click();
  const painel = page.getByTestId("versoes-do-agent");
  await expect(painel).toBeVisible();
  return painel;
}

/** A janela de confirmação (por cima do painel das versões, que também é um diálogo). */
function confirmacao(page: Page) {
  return page.getByRole("dialog").filter({ has: page.getByTestId("acao-na-versao") });
}

test("Agents: o painel Versões mostra a versão de cada anel e as versões com a situação e o porquê", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros } = await preparar(page);
  await abrir(page, "/workers");
  // As versões não ficam mais na página: só abrem pelo botão.
  await expect(page.getByTestId("versoes-do-agent")).toHaveCount(0);
  const cartao = await abrirVersoes(page);
  await expect(cartao.getByTestId("anel-piloto")).toHaveText("Piloto: 0.3.0");
  await expect(cartao.getByTestId("anel-estavel")).toHaveText("Todas as máquinas: 0.2.0");

  // As 3 mais novas e a do anel "Todas"; a mais antiga fica escondida.
  await expect(cartao.getByTestId("versao-do-agent")).toHaveCount(4);
  const recusada = cartao.locator("[data-versao='0.4.0']");
  await expect(recusada).toContainText("Recusada");
  await expect(recusada.getByTestId("motivo-da-recusa")).toHaveText("A assinatura não confere.");
  await expect(recusada).toContainText("não vai a nenhuma máquina");
  await expect(recusada.getByRole("button")).toHaveCount(0);

  const piloto = cartao.locator("[data-versao='0.3.0']");
  await expect(piloto).toContainText("No piloto");
  await expect(piloto).toContainText("commit a1b2c3d");
  await expect(piloto).not.toContainText(COMMIT);
  await expect(piloto).toContainText("1 máquina");
  await expect(piloto.getByTestId("promocao-automatica")).toHaveText("Vai para todas em 20 h se nada der errado.");
  await expect(piloto.getByRole("button", { name: "Promover para todas" })).toBeVisible();
  await expect(piloto.getByRole("button", { name: "Pausar" })).toBeVisible();

  const pausada = cartao.locator("[data-versao='0.2.5']");
  await expect(pausada).toContainText("Pausada");
  await expect(pausada.getByTestId("motivo-da-pausa")).toHaveText("Motivo da pausa: voltou para a anterior em MAQ-02");
  await expect(pausada.getByRole("button", { name: "Retomar" })).toBeVisible();
  await expect(pausada.getByRole("button", { name: "Promover para todas" })).toBeVisible();
  await expect(pausada.getByRole("button", { name: "Pausar" })).toHaveCount(0);

  const todas = cartao.locator("[data-versao='0.2.0']");
  await expect(todas).toContainText("Em todas");
  await expect(todas.getByRole("button", { name: "Pausar" })).toBeVisible();
  await expect(todas.getByRole("button", { name: /Promover|Retomar/ })).toHaveCount(0);
  await cartao.screenshot({ path: `${TELAS}/agents-versoes-1440.png`, animations: "disabled" });

  await expect(cartao.locator("[data-versao='0.1.0']")).toHaveCount(0);
  await cartao.getByRole("button", { name: "Ver versões anteriores (1)" }).click();
  await expect(cartao.locator("[data-versao='0.1.0']")).toContainText("Em todas");
  await expect(cartao.getByTestId("versao-do-agent")).toHaveCount(5);
  await page.screenshot({ path: `${TELAS}/agents-painel-das-versoes-1440.png`, animations: "disabled" });

  // Esc fecha o painel.
  await page.keyboard.press("Escape");
  await expect(page.getByTestId("versoes-do-agent")).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("Agents: Promover, Pausar com motivo e Retomar pedem confirmação, chamam o Portal e a tela usa a resposta", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/workers");
  const cartao = await abrirVersoes(page);
  const janela = confirmacao(page);
  const linha = (v: string) => cartao.locator(`[data-versao='${v}']`);
  await expect(cartao.getByTestId("anel-piloto")).toHaveText("Piloto: 0.3.0");
  const posts = () => pedidos.filter((p) => p.metodo === "POST" && p.caminho.startsWith("/agents/versoes/"));

  // Promover: a janela diz que vai para todas agora; cancelar não chama nada.
  await linha("0.3.0").getByRole("button", { name: "Promover para todas" }).click();
  await expect(janela).toContainText("Promover a versão 0.3.0 para todas?");
  await expect(janela).toContainText("Ela vai agora para todas as máquinas, sem esperar as 24 h do piloto.");
  await janela.getByRole("button", { name: "Cancelar" }).click();
  await expect(janela).toHaveCount(0);
  expect(posts()).toEqual([]);
  await linha("0.3.0").getByRole("button", { name: "Promover para todas" }).click();
  await janela.getByRole("button", { name: "Promover para todas" }).click();
  await expect(janela).toHaveCount(0);
  await expect(cartao.getByTestId("anel-estavel")).toHaveText("Todas as máquinas: 0.3.0");
  await expect(linha("0.3.0")).toContainText("Em todas");
  await expect(linha("0.3.0").getByTestId("promocao-automatica")).toHaveCount(0);

  // Pausar com motivo: a versão sai dos dois anéis e o motivo aparece na linha.
  await linha("0.3.0").getByRole("button", { name: "Pausar" }).click();
  await expect(janela).toContainText("Pausar a versão 0.3.0?");
  await expect(janela).toContainText("cada anel volta para a versão anterior");
  await janela.getByLabel("Motivo da pausa").fill("Tela travou na MAQ-01");
  await page.screenshot({ path: `${TELAS}/pausar-com-motivo.png`, animations: "disabled" });
  await janela.getByRole("button", { name: "Pausar", exact: true }).click();
  await expect(janela).toHaveCount(0);
  await expect(linha("0.3.0")).toContainText("Pausada");
  await expect(linha("0.3.0").getByTestId("motivo-da-pausa")).toHaveText("Motivo da pausa: Tela travou na MAQ-01");
  await expect(cartao.getByTestId("anel-piloto")).toHaveText("Piloto: 0.2.0");
  await expect(cartao.getByTestId("anel-estavel")).toHaveText("Todas as máquinas: 0.2.0");

  // Retomar: volta ao piloto e as 24 h recomeçam.
  await linha("0.2.5").getByRole("button", { name: "Retomar" }).click();
  await expect(janela).toContainText("As 24 h até ir para todas as máquinas recomeçam.");
  await janela.getByRole("button", { name: "Retomar" }).click();
  await expect(janela).toHaveCount(0);
  await expect(linha("0.2.5")).toContainText("No piloto");
  await expect(linha("0.2.5").getByTestId("promocao-automatica")).toHaveText("Vai para todas amanhã se nada der errado.");
  await expect(cartao.getByTestId("anel-piloto")).toHaveText("Piloto: 0.2.5");
  await cartao.screenshot({ path: `${TELAS}/agents-versoes-depois-das-acoes.png`, animations: "disabled" });

  expect(posts()).toEqual([
    { metodo: "POST", caminho: "/agents/versoes/0.3.0/promover", corpo: null },
    { metodo: "POST", caminho: "/agents/versoes/0.3.0/pausar", corpo: { motivo: "Tela travou na MAQ-01" } },
    { metodo: "POST", caminho: "/agents/versoes/0.2.5/retomar", corpo: null },
  ]);
  expect(erros).toEqual([]);
});

test("Agents: quem só vê Agents vê as versões sem nenhum botão", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page, { usuario: SO_VE_AGENTS });
  await abrir(page, "/workers");
  const cartao = await abrirVersoes(page);
  await expect(cartao.getByTestId("anel-piloto")).toHaveText("Piloto: 0.3.0");
  await expect(cartao.getByTestId("versao-do-agent")).toHaveCount(4);
  await expect(cartao.locator("[data-versao='0.2.5']")).toContainText("Motivo da pausa: voltou para a anterior em MAQ-02");
  await expect(cartao.getByRole("button", { name: /Pausar|Retomar|Promover/ })).toHaveCount(0);
  await cartao.screenshot({ path: `${TELAS}/agents-versoes-so-ver.png`, animations: "disabled" });
  expect(pedidos.filter((p) => p.metodo !== "GET")).toEqual([]);
  expect(erros).toEqual([]);
});

test("Agents: sem versão no projeto, o painel diz de onde elas saem", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { erros } = await preparar(page, { semVersoes: true });
  await abrir(page, "/workers");
  // O vazio só aparece dentro do painel.
  await expect(page.getByText("Nenhuma versão publicada no projeto.")).toHaveCount(0);
  const cartao = await abrirVersoes(page);
  await expect(cartao).toContainText("Nenhuma versão publicada no projeto.");
  await expect(cartao).toContainText("agent\\build\\montar.ps1 -Publicar");
  await expect(cartao.getByTestId("anel-piloto")).toHaveText("Piloto: nenhuma");
  await expect(cartao.getByTestId("anel-estavel")).toHaveText("Todas as máquinas: nenhuma");
  await cartao.screenshot({ path: `${TELAS}/agents-sem-versoes-390.png`, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("Máquinas: a versão do Portal Biason com o andamento e o anel salvo à parte em PUT /maquinas/{id}/anel", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/maquinas");
  await page.getByRole("button", { name: "Gerenciar" }).click();
  const tabela = page.getByTestId("maquinas-cadastradas");
  const maq01 = tabela.locator("tr[data-maquina='MAQ-01']");
  const maq02 = tabela.locator("tr[data-maquina='MAQ-02']");
  await expect(maq01.getByTestId("versao-na-maquina")).toHaveText("Portal Biason 0.2.0 → 0.3.0 · Baixando");
  await expect(maq01).toContainText("Anel: Piloto");
  await expect(maq01).not.toContainText("Agent 0.2.0");
  await expect(maq02.getByTestId("versao-na-maquina")).toHaveText("Portal Biason 0.2.0 · Voltou para a anterior: a versão nova caiu ao subir");
  await expect(maq02).toContainText("Anel: Todas");
  await expect(tabela.locator("tr[data-maquina='MAQ-03']").getByTestId("versao-na-maquina")).toHaveCount(0);
  await tabela.screenshot({ path: `${TELAS}/maquinas-versao-e-anel.png`, animations: "disabled" });

  // Mudar o anel da MAQ-02 para o piloto: a máquina é salva como antes e o anel vai à parte.
  await maq02.getByRole("button", { name: "Editar MAQ-02" }).click();
  const janela = page.getByTestId("editar-maquina");
  const anel = janela.getByTestId("anel-da-maquina");
  await expect(anel.getByRole("radio", { name: "Todas (estável)" })).toBeChecked();
  await anel.getByRole("radio", { name: "Piloto (recebe primeiro)" }).check();
  await page.screenshot({ path: `${TELAS}/editar-anel.png`, animations: "disabled" });
  await page.getByRole("button", { name: "Salvar", exact: true }).click();
  await expect(page.getByTestId("editar-maquina")).toHaveCount(0);
  await expect(maq02).toContainText("Anel: Piloto");
  await expect(maq02.getByTestId("versao-na-maquina")).toContainText("0.2.0 → 0.3.0");

  // Editar sem mudar o anel não chama a rota do anel.
  await maq01.getByRole("button", { name: "Editar MAQ-01" }).click();
  await expect(page.getByTestId("anel-da-maquina").getByRole("radio", { name: "Piloto (recebe primeiro)" })).toBeChecked();
  await page.getByRole("button", { name: "Salvar", exact: true }).click();
  await expect(page.getByTestId("editar-maquina")).toHaveCount(0);

  const escritas = pedidos.filter((p) => p.metodo !== "GET").map((p) => `${p.metodo} ${p.caminho}`);
  expect(escritas).toEqual(["PATCH /maquinas/mch_02", "PUT /maquinas/mch_02/anel", "PATCH /maquinas/mch_01"]);
  expect(pedidos.find((p) => p.metodo === "PUT")?.corpo).toEqual({ anel: "piloto" });
  // Cadastrar uma máquina nova não oferece o anel (ele é salvo à parte, numa máquina que já existe).
  await page.getByRole("button", { name: "Cadastrar máquina" }).click();
  await expect(page.getByTestId("editar-maquina")).toBeVisible();
  await expect(page.getByTestId("anel-da-maquina")).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("Detalhe do Agent: a versão com o anel e o passo da troca; Ver as versões abre o mesmo painel; sem pedido de versão", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page);
  await abrir(page, "/workers/agt_01");
  const bloco = page.getByTestId("bloco-versao");
  await expect(bloco.getByTestId("numero-da-versao")).toHaveText("0.2.0 → 0.3.0");
  await expect(bloco.getByTestId("passo-da-troca")).toHaveText("Baixando");
  await expect(bloco.getByTestId("anel-do-agent")).toContainText("Anel: Piloto");
  await expect(page.getByText("Solicitar atualização de versão")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Solicitar atualização" })).toHaveCount(0);
  await expect(page.getByPlaceholder("ex.: 1.4.2")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/detalhe-do-agent.png`, fullPage: true, animations: "disabled" });

  await bloco.getByRole("button", { name: "Ver as versões" }).click();
  await expect(page.getByTestId("versoes-do-agent").getByTestId("anel-piloto")).toHaveText("Piloto: 0.3.0");
  await page.keyboard.press("Escape");

  // A MAQ-02 voltou para a anterior: o passo vem com o porquê.
  await abrir(page, "/workers/agt_02");
  await expect(page.getByTestId("bloco-versao").getByTestId("numero-da-versao")).toHaveText("0.2.0");
  await expect(page.getByTestId("passo-da-troca")).toHaveText("Voltou para a anterior: a versão nova caiu ao subir");
  await expect(page.getByTestId("anel-do-agent")).toContainText("Anel: Todas");
  expect(pedidos.filter((p) => p.caminho.endsWith("/update"))).toEqual([]);
  expect(erros).toEqual([]);
});
