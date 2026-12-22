import { mkdirSync } from "node:fs";

import { expect, test, type Page, type Request } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Fase 3 — Distribuição (09/12/2026). A API é simulada aqui: a prévia com as seis classes e os motivos, filtros,
 * escolher todas (a incompatível fica de fora), o resumo da confirmação e o POST /distribuicoes; a distribuição
 * relendo de "em andamento" até "concluída", tentar de novo e cancelar a fila; o inventário da máquina (e o 404); o
 * grupo e o ambiente da máquina; e Runtimes › Componentes (422 com a mensagem do Portal, POST, PUT, desativar e apagar).
 * Fase 4 (10/12/2026): a visão consolidada, a etapa, Testando e Aguardando configuração, a linha do tempo da implantação
 * (relatório, 404 "Aguardando agente", testes de prontidão), a aba Configuração (geral, por máquina, 422 por campo, quem
 * só vê) e as Implantações no detalhe da máquina.
 */

// Agent 0.5.0: como o Portal devolve o erro explicado (contracts/errors/v1/catalogo.json).
const PRONTIDAO_REPROVADA = { codigo: "READINESS_FAILED", titulo: "Um teste de prontidão obrigatório não aprovou.",
  o_que_fazer: "Veja na implantação qual teste, o esperado e o obtido. Corrija na máquina (programa, acesso, pasta) ou na configuração e salve: a máquina testa de novo.",
  quem_resolve: "ti", tenta_de_novo: false };

const TELAS = "test-results/telas/distribuicao";
mkdirSync(TELAS, { recursive: true });

type Pedido = { metodo: string; caminho: string; busca: string; corpo: unknown };
type Resposta = { status: number; corpo: unknown };
type Rota = (r: Request, caminho: string, corpo: unknown, busca: URLSearchParams) => Resposta | undefined;

/** Segundos a partir de agora (negativo: no passado), em ISO. */
const em = (segundos: number) => new Date(Date.now() + segundos * 1000).toISOString();
const resposta = (corpo: unknown, status = 200): Resposta => ({ status, corpo });
const recusa = (mensagem: string, status = 422): Resposta => ({ status, corpo: { error: { message: mensagem, code: "TESTE" } } });

const ADMIN = { role: "admin", rbac_permissions: [] as string[] };

async function preparar(page: Page, rotas: Rota, eu: Record<string, unknown> = ADMIN) {
  const erros: string[] = [];
  const pedidos: Pedido[] = [];
  // O navegador loga cada 4xx simulado como erro de recurso: esses são esperados.
  page.on("console", (m) => m.type() === "error" && !/status of (4\d\d|503)/.test(m.text()) && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(() => {
    try {
      window.localStorage.setItem("portal_token", "token-de-teste");
      window.localStorage.setItem("portal_theme", "light");
    } catch { /* about:blank */ }
  });
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const r = route.request();
    const url = new URL(r.url());
    const caminho = url.pathname.replace("/api/v1", "");
    let corpo: unknown = null;
    try { corpo = r.postData() ? JSON.parse(r.postData()!) : null; } catch { corpo = r.postData(); }
    pedidos.push({ metodo: r.method(), caminho, busca: url.search, corpo });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    const daRota = rotas(r, caminho, corpo, url.searchParams);
    if (daRota !== undefined) {
      if (daRota.status === 204) return route.fulfill({ status: 204 });
      return json(daRota.corpo, daRota.status);
    }
    if (caminho === "/auth/me") return json({ id: 1, email: "ti@teste.invalid", name: "TI Biason", permissions: [], ...eu });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/painel") return json({ gerado_em: em(0), central: false, maquinas: [], aguardando: { fila: [], perdidos: [] },
      fila: { esperando: 0, perdidos: 0, termina_em: null, sem_previsao: 0 }, execucoes: [] });
    if (caminho === "/fila") return json({ gerado_em: em(0), jobs: [], perdidos: [], maquinas: [] });
    if (caminho === "/painel/recentes") return json({ maquinas: [], automacoes: [] });
    if (caminho === "/painel/executaveis") return json({ automacoes: [] });
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    if (caminho === "/auth/opcoes") return json({ microsoft: false });
    if (caminho === "/instancias-diretas") return json({ instancias: [] });
    return json([]);
  });
  return { erros, pedidos };
}

async function abrir(page: Page, rota: string) {
  await page.goto(rota);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

// -- Dados da prévia --------------------------------------------------------------------------------------------------

const VERSAO = { id: 11, automation_id: 7, automacao: "Integração Contábil · Folha", chave: "dominio.ic", versao: "2.0.0", assinada: true,
  modo: "tela", python: "3.12.7" };

const OK_PYTHON = { requisito: "Python 3.12.7", situacao: "ok", detalhe: "preparado pelo Portal Biason" };
const OK_EXCEL = { requisito: "Excel >=16", situacao: "ok", detalhe: "16.0.18129" };

function maquina(id: string, nome: string, campos: Record<string, unknown>) {
  return { id, nome, grupo: "Fiscal", ambiente: "producao", tipo: "dedicada", online: true, classe: "compativel", motivos: [OK_PYTHON, OK_EXCEL],
    inventario_em: em(-1800), versao_instalada: null, pronta_nesta_versao: false, automacoes_instaladas: [], componentes_achados: ["excel"],
    em_distribuicao: null, ...campos };
}

const PREVIA = {
  versao: VERSAO,
  limite_simultaneas: 10,
  maquinas: [
    maquina("mch_01", "MAQ-01", { componentes_achados: ["excel", "chrome"], versao_instalada: "1.9.0",
      automacoes_instaladas: [{ chave: "dominio.ic", versao: "1.9.0" }, { chave: "fiscal.sped", versao: "3.0.0" }] }),
    maquina("mch_02", "MAQ-02", { classe: "compativel_com_instalacao",
      motivos: [{ requisito: "Python 3.12.7", situacao: "instalar", detalhe: "publicado no Portal; o Portal Biason instala" }, OK_EXCEL] }),
    maquina("mch_03", "MAQ-03", { grupo: "Folha", ambiente: "homologacao", tipo: "pc_funcionario", classe: "requer_intervencao", componentes_achados: [],
      motivos: [OK_PYTHON,
        { requisito: "Excel >=16", situacao: "intervencao", detalhe: "não achado: instale o Microsoft 365" },
        { requisito: "Acesso https://dominio.invalid", situacao: "a_conferir", detalhe: "só a máquina confere" },
        { requisito: "Chrome", situacao: "opcional_ausente", detalhe: "opcional; não tem" }] }),
    maquina("mch_04", "MAQ-04", { grupo: "Folha", classe: "incompativel",
      motivos: [{ requisito: "Tela", situacao: "impeditivo", detalhe: "a máquina não tem sessão interativa" }] }),
    maquina("mch_05", "MAQ-05", { online: false, classe: "offline", inventario_em: em(-7200) }),
    maquina("mch_06", "MAQ-06", { grupo: null, classe: "nao_verificada", motivos: [], inventario_em: null, componentes_achados: [],
      em_distribuicao: { distribuicao_id: 40, estado: "baixando" } }),
    maquina("mch_07", "MAQ-07", { grupo: "Folha", ambiente: "homologacao", versao_instalada: "2.0.0", pronta_nesta_versao: true,
      automacoes_instaladas: [{ chave: "dominio.ic", versao: "2.0.0" }] }),
  ],
  resumo: { total: 7, por_classe: { compativel: 2, compativel_com_instalacao: 1, requer_intervencao: 1, incompativel: 1, offline: 1, nao_verificada: 1 } },
};

const SHA = "9f2c1e5b7a3d4c6e8f0a1b2c3d4e5f60718293a4b5c6d7e8f9a0b1c2d3e4f5a6";

/** Técnico da automação 7 com a versão 11 publicada e assinada (e a 12 esperando assinatura). */
function tecnico(caminho: string): Resposta | undefined {
  const versao = (id: number, version: string, status: string) => ({ id, automation_id: 7, version, status, runtime_id: "python-desktop",
    runtime_version: "3.12", entrypoint_type: "python-module", application_type: "source", artifact_bucket: "local",
    artifact_object_key: `pkg_${id}.zip`, artifact_size: 20480, artifact_sha256: SHA, source_commit_sha: "0123456789abcdef0123456789abcdef01234567",
    created_at: "2026-12-01T12:00:00Z", published_at: null, manifest_id: `m${id}`, package_id: `pkg_${id}`, runtime_version_id: "rtv_1",
    validation_errors: null });
  if (caminho === "/automations/7") return resposta({ id: 7, name: VERSAO.automacao, slug: "integracao", key: "dominio.ic", category_id: 1,
    executor_type: "agent", default_priority: "normal", timeout_seconds: 3600, max_retries: 0, is_active: true, status: "active",
    description: "Integração contábil da folha." });
  if (caminho === "/automations/7/versions") return resposta([versao(12, "2.1.0", "draft"), versao(11, "2.0.0", "published")]);
  if (caminho === "/publicacao/automacoes/7") return resposta({ configurada: false, assinar_no_pc: true, raiz_criada: true, declaracao_valida: true,
    declaracao_codigo: null, pode_publicar: true, versoes: {
      12: { estado: "aguardando", pode_assinar: true, assinada_em: null, key_id: null, hash_do_manifesto: null },
      11: { estado: "assinada", pode_assinar: false, assinada_em: "2026-12-02T13:00:00Z", key_id: "c0ffee00c0ffee00", hash_do_manifesto: SHA } } });
  return undefined;
}

// -- Distribuição (acompanhar) ----------------------------------------------------------------------------------------

function naDistribuicao(n: number, nome: string, estado: string, campos: Record<string, unknown> = {}) {
  return { id: n, maquina_id: `mch_0${n}`, nome, online: true, classe_na_previa: "compativel", estado, progresso: null, motivos: [],
    erro_codigo: null, erro: null, historico: [{ estado: "na_fila", em: em(-600), detalhe: null }], atualizado_em: em(-60), iniciado_em: em(-540),
    terminado_em: null, ...campos };
}

function distribuicao<T extends { estado: string }>(id: number, situacao: string, maquinas: T[]) {
  const contagem: Record<string, number> = {};
  for (const m of maquinas) contagem[m.estado] = (contagem[m.estado] ?? 0) + 1;
  return { id, versao: { id: 11, automation_id: 7, automacao: VERSAO.automacao, chave: "dominio.ic", versao: "2.0.0" }, criada_por: "Ana Lima",
    criada_em: em(-900), situacao, contagem, limite_simultaneas: 10, maquinas };
}

/** ADR-095: a distribuição aberta da automação 7 (rascunho guardado, depois distribuindo), como o Portal guarda. */
function abertaSimulada() {
  const estado: { rascunho: Record<string, unknown> | null; criada: Record<string, unknown> | null; puts: unknown[] } = { rascunho: null, criada: null, puts: [] };
  const rota = (r: Request, caminho: string, corpo: unknown): Resposta | undefined => {
    if (caminho === "/automations/7/distribuicao-aberta/rascunho" && r.method() === "PUT") {
      estado.puts.push(corpo);
      estado.rascunho = { automation_id: 7, filtros: {}, maquinas: [], etapa: "escolha", ...(corpo as object), atualizado_em: em(0), atualizado_por: "TI Biason" };
      return resposta(estado.rascunho);
    }
    if (caminho === "/automations/7/distribuicao-aberta/rascunho" && r.method() === "DELETE") { estado.rascunho = null; return resposta({ descartado: true }); }
    if (caminho === "/automations/7/distribuicao-aberta") {
      if (estado.criada) {
        return resposta({ aberta: { tipo: "distribuindo", distribuicao_id: (estado.criada as { id: unknown }).id, versao_id: 11, versao: "2.0.0", prontas: 0, falhas: 0,
          aguardando: 0, total: 1, desde: em(-5) }, distribuicao: estado.criada });
      }
      if (estado.rascunho) {
        const rascunho = estado.rascunho as { versao_id: number; maquinas: string[] };
        return resposta({ aberta: { tipo: "configuracao", distribuicao_id: null, versao_id: rascunho.versao_id, versao: rascunho.versao_id === 11 ? "2.0.0" : "2.1.0",
          prontas: 0, falhas: 0, aguardando: 0, total: rascunho.maquinas.length, desde: em(-60) }, rascunho: estado.rascunho });
      }
      return resposta({ aberta: null });
    }
    return undefined;
  };
  return { estado, rota };
}

// -----------------------------------------------------------------------------------------------------------------------

test("Distribuir: prévia com as seis classes e os motivos, filtros, marcar todas sem a incompatível, resumo e POST", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const aberta = abertaSimulada();
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo, busca) => {
    const t = tecnico(caminho);
    if (t) return t;
    const a = aberta.rota(r, caminho, corpo);
    if (a) return a;
    if (caminho === "/distribuicoes/previa") return busca.get("versao_id") === "11" ? resposta(PREVIA) : recusa("versão errada", 404);
    if (caminho === "/distribuicoes" && r.method() === "GET") {
      return resposta([{ ...distribuicao(40, "em_andamento", [{ estado: "pronta" }, { estado: "baixando" }, { estado: "na_fila" }, { estado: "na_fila" }]),
        maquinas: undefined, limite_simultaneas: undefined }]);
    }
    if (caminho === "/distribuicoes" && r.method() === "POST") {
      aberta.estado.criada = distribuicao(41, "em_andamento", [naDistribuicao(1, "MAQ-01", "enviada")]);
      aberta.estado.rascunho = null;
      return resposta(aberta.estado.criada, 201);
    }
    if (caminho === "/distribuicoes/41") return resposta(distribuicao(41, "em_andamento", [naDistribuicao(1, "MAQ-01", "enviada")]));
    return undefined;
  });

  // A entrada: Técnico › Versões, só na versão publicada e assinada. Sem "Enviar e acompanhar" nem "Depreciar" (ADR-095).
  await abrir(page, "/automations/7#tecnico");
  const versoes = page.getByTestId("tecnico-versoes");
  await expect(versoes.getByTestId("distribuir-versao")).toHaveCount(1);
  await expect(versoes.getByRole("button", { name: /Enviar e acompanhar|Depreciar/ })).toHaveCount(0);
  await expect(versoes.getByRole("button", { name: "Bloquear" }).first()).toBeVisible();
  await expect(page.getByTestId("indicador-distribuicao")).toHaveCount(0);
  await versoes.getByTestId("distribuir-versao").click();
  // Distribuir guarda o começo no Portal e abre a aba temporária "Distribuição" da automação.
  await expect(page).toHaveURL(/\/automations\/7#distribuicao$/, { timeout: 60_000 });
  expect(aberta.estado.puts[0]).toEqual({ versao_id: 11, maquinas: [], filtros: {}, etapa: "escolha" });
  await expect(page.getByTestId("aba-distribuicao")).toHaveAttribute("data-tipo", "configuracao");
  await expect(page.getByTestId("indicador-distribuicao")).toHaveText("Distribuição em configuração");
  await expect(page.getByRole("button", { name: "Distribuição", exact: true })).toBeVisible();

  // Cabeçalho: a versão, o modo e o Python.
  await expect(page.getByRole("heading", { name: "Escolha as máquinas" })).toBeVisible();
  const cabecalho = page.getByTestId("versao-da-previa");
  for (const texto of ["dominio.ic", "Usa a tela", "Python 3.12.7", "Assinada"]) await expect(cabecalho).toContainText(texto);
  await expect(page.getByTestId("distribuicoes-da-versao")).toHaveCount(0);  // sem histórico de distribuições

  // Resumo por classe, com os seis rótulos.
  const esperado: Array<[string, string, string]> = [["compativel", "Compatível", "2"], ["compativel_com_instalacao", "Compatível com instalação", "1"],
    ["requer_intervencao", "Requer intervenção", "1"], ["incompativel", "Incompatível", "1"], ["offline", "Offline", "1"],
    ["nao_verificada", "Não verificada", "1"]];
  for (const [classe, rotulo, n] of esperado) {
    const tile = page.getByTestId(`classe-${classe}`);
    await expect(tile).toContainText(rotulo);
    await expect(tile).toContainText(n);
  }

  const linha = (nome: string) => page.locator(`[data-maquina='${nome}']`);
  await expect(page.locator("[data-maquina]")).toHaveCount(7);
  for (const [nome, rotulo] of [["MAQ-01", "Compatível"], ["MAQ-02", "Compatível com instalação"], ["MAQ-03", "Requer intervenção"],
    ["MAQ-04", "Incompatível"], ["MAQ-05", "Offline"], ["MAQ-06", "Não verificada"]]) {
    await expect(linha(nome).getByTestId("classe")).toHaveText(rotulo);
  }
  // Incompatível não se escolhe, e diz por quê.
  await expect(linha("MAQ-04").getByRole("checkbox", { name: "Escolher MAQ-04" })).toBeDisabled();
  await expect(linha("MAQ-04").getByTestId("nao-escolhe")).toHaveText("Não dá para escolher: incompatível (Tela: a máquina não tem sessão interativa).");
  // O pior motivo à vista; os outros um clique abaixo, cada um com a situação.
  await expect(linha("MAQ-02")).toContainText("O Portal instala · Python 3.12.7: publicado no Portal; o Portal Biason instala");
  await expect(linha("MAQ-03")).toContainText("Precisa de alguém · Excel >=16: não achado: instale o Microsoft 365");
  await linha("MAQ-03").getByRole("button", { name: "Ver os 4 requisitos" }).click();
  const motivos = linha("MAQ-03").getByTestId("motivos");
  await expect(motivos.locator("li")).toHaveCount(4);
  await expect(motivos.locator("[data-situacao='intervencao']")).toContainText("Precisa de alguém");
  await expect(motivos.locator("[data-situacao='a_conferir']")).toContainText("A máquina confere · Acesso https://dominio.invalid");
  await expect(motivos.locator("[data-situacao='opcional_ausente']")).toContainText("Opcional, não tem · Chrome");
  await expect(motivos.locator("[data-situacao='ok']")).toContainText("Atende · Python 3.12.7");
  await expect(linha("MAQ-01")).toContainText("Atende a tudo o que a versão pede.");
  await expect(linha("MAQ-01")).toContainText("Instalada: v1.9.0");
  await expect(linha("MAQ-07")).toContainText("Pronta nesta versão");
  await expect(linha("MAQ-06").getByTestId("em-distribuicao")).toHaveText("Em distribuição: Baixando");
  await expect(linha("MAQ-06").getByTestId("em-distribuicao")).toHaveAttribute("href", "/automations/7/distribuicoes/40");
  await expect(linha("MAQ-03")).toContainText("Folha · Homologação · PC de funcionário");
  await page.screenshot({ path: `${TELAS}/previa-1440.png`, fullPage: true, animations: "disabled" });

  // Filtros: só a busca à mostra; o resto atrás de "Filtros".
  const visiveis = () => page.locator("[data-maquina]").evaluateAll((els) => els.map((e) => e.getAttribute("data-maquina")));
  await page.getByLabel("Buscar máquina").fill("maq-03");
  await expect.poll(visiveis).toEqual(["MAQ-03"]);
  await page.getByLabel("Buscar máquina").fill("");
  await expect(page.getByLabel("Grupo", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: /^Filtros/ }).click();
  await page.getByLabel("Grupo", { exact: true }).selectOption("Folha");
  await expect.poll(visiveis).toEqual(["MAQ-03", "MAQ-04", "MAQ-07"]);
  await expect(page.getByRole("button", { name: "Filtros (1)" })).toBeVisible();
  await page.getByLabel("Ambiente", { exact: true }).selectOption("homologacao");
  await expect.poll(visiveis).toEqual(["MAQ-03", "MAQ-07"]);
  await page.screenshot({ path: `${TELAS}/previa-filtros-1440.png`, animations: "disabled" });
  await page.getByLabel("Grupo", { exact: true }).selectOption("");
  await page.getByLabel("Ambiente", { exact: true }).selectOption("");
  await page.getByLabel("Conexão", { exact: true }).selectOption("offline");
  await expect.poll(visiveis).toEqual(["MAQ-05"]);
  await page.getByLabel("Conexão", { exact: true }).selectOption("online");
  await expect.poll(async () => (await visiveis()).length).toBe(6);
  await page.getByLabel("Conexão", { exact: true }).selectOption("");
  await page.getByLabel("Compatibilidade", { exact: true }).selectOption("compativel_com_instalacao");
  await expect.poll(visiveis).toEqual(["MAQ-02"]);
  await page.getByLabel("Compatibilidade", { exact: true }).selectOption("");
  await page.getByLabel("Aplicativo disponível", { exact: true }).selectOption("chrome");
  await expect.poll(visiveis).toEqual(["MAQ-01"]);
  await page.getByLabel("Aplicativo disponível", { exact: true }).selectOption("");
  await page.getByLabel("Automação instalada", { exact: true }).selectOption("dominio.ic");
  await expect.poll(visiveis).toEqual(["MAQ-01", "MAQ-07"]);
  await page.getByLabel("Automação instalada", { exact: true }).selectOption("");
  await page.getByLabel("Versão instalada", { exact: true }).selectOption("1.9.0");
  await expect.poll(visiveis).toEqual(["MAQ-01"]);
  await page.getByLabel("Versão instalada", { exact: true }).selectOption("__sem__");
  await expect.poll(visiveis).toEqual(["MAQ-02", "MAQ-03", "MAQ-04", "MAQ-05", "MAQ-06"]);
  await page.getByLabel("Versão instalada", { exact: true }).selectOption("");
  // O número da classe também filtra (e tira o filtro no segundo clique).
  await page.getByTestId("classe-requer_intervencao").click();
  await expect.poll(visiveis).toEqual(["MAQ-03"]);
  await page.getByTestId("classe-requer_intervencao").click();
  await expect.poll(async () => (await visiveis()).length).toBe(7);

  // Marcar todas: as seis que podem; a incompatível fica de fora.
  await expect(page.getByTestId("distribuir")).toBeDisabled();
  await page.getByTestId("marcar-todas").check();
  await expect(page.getByTestId("escolhidas")).toHaveText("6 escolhida(s)");
  await expect(linha("MAQ-04").getByRole("checkbox")).not.toBeChecked();
  await expect(page.getByTestId("distribuir")).toHaveText("Distribuir para 6 máquinas");
  expect(pedidos.some((p) => p.metodo === "POST" && p.caminho === "/distribuicoes")).toBe(false);
  // A escolha fica guardada no Portal: recarregar a página volta igual.
  await expect.poll(() => (aberta.estado.rascunho as { maquinas?: string[] } | null)?.maquinas?.length ?? 0).toBe(6);
  await page.reload();
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await expect(page.getByTestId("escolhidas")).toHaveText("6 escolhida(s)");
  await expect(page.getByTestId("rascunho-salvo")).toContainText("TI Biason");

  // A confirmação diz o que vai acontecer.
  await page.getByTestId("distribuir").click();
  const janela = page.getByTestId("confirmar-distribuicao");
  await expect(page.getByRole("heading", { name: "Distribuir v2.0.0 para 6 máquinas?" })).toBeVisible();
  await expect(janela.getByTestId("resumo-versao")).toContainText("Integração Contábil · Folha v2.0.0 (dominio.ic · Usa a tela · Python 3.12.7)");
  await expect(janela.getByTestId("resumo-maquinas")).toContainText("MAQ-01, MAQ-02, MAQ-03, MAQ-05, MAQ-06, MAQ-07");
  const porClasse = janela.getByTestId("resumo-por-classe-escolhida");
  for (const texto of ["2 Compatível", "1 Compatível com instalação", "1 Requer intervenção", "1 Offline", "1 Não verificada"]) {
    await expect(porClasse).toContainText(texto);
  }
  await expect(porClasse).not.toContainText("Incompatível");
  await expect(janela.getByTestId("resumo-instalar")).toContainText("Python 3.12.7: publicado no Portal; o Portal Biason instala — MAQ-02");
  await expect(janela.getByTestId("resumo-intervencao")).toContainText("Excel >=16: não achado: instale o Microsoft 365 — MAQ-03");
  await expect(janela.getByTestId("resumo-intervencao")).toContainText("Não atende");
  await expect(janela.getByTestId("resumo-offline")).toContainText("MAQ-05");
  await expect(janela.getByTestId("resumo-nao-verificadas")).toContainText("MAQ-06");
  await expect(janela.getByTestId("resumo-ja-prontas")).toContainText("MAQ-07");
  await expect(janela.getByTestId("resumo-em-outra")).toContainText("MAQ-06");
  await expect(janela.getByTestId("resumo-incompativeis")).toContainText("MAQ-04 · Tela: a máquina não tem sessão interativa");
  await expect(janela.getByTestId("resumo-o-que-acontece")).toContainText("Até 10 máquinas baixam ou preparam ao mesmo tempo");
  await page.screenshot({ path: `${TELAS}/confirmar-1440.png`, animations: "disabled" });
  expect(pedidos.some((p) => p.metodo === "POST" && p.caminho === "/distribuicoes")).toBe(false);

  await page.getByTestId("confirmar-distribuir").click();
  // Confirmada: a mesma aba passa a acompanhar (segue no Portal mesmo saindo da tela).
  await expect(page.getByTestId("aba-distribuicao")).toHaveAttribute("data-tipo", "distribuindo", { timeout: 30_000 });
  await expect(page).toHaveURL(/\/automations\/7#distribuicao$/);
  const post = pedidos.filter((p) => p.metodo === "POST" && p.caminho === "/distribuicoes");
  expect(post.map((p) => p.corpo)).toEqual([{ versao_id: 11, maquinas: ["mch_01", "mch_02", "mch_03", "mch_05", "mch_06", "mch_07"], confirmado: true }]);
  await expect(page.getByTestId("situacao")).toHaveText("Em andamento");
  await expect(page.getByTestId("indicador-distribuicao")).toHaveText("Distribuindo — 0/1 máquina");
  await page.screenshot({ path: `${TELAS}/aba-distribuindo-1440.png`, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("Distribuir: versão sem assinatura mostra o motivo do Portal (409)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const aberta = abertaSimulada();
  const { erros } = await preparar(page, (r, caminho, corpo) => {
    const t = tecnico(caminho);
    if (t) return t;
    const a = aberta.rota(r, caminho, corpo);
    if (a) return a;
    if (caminho === "/distribuicoes/previa") return recusa("Assine a versão na janela do Portal Biason antes de distribuir.", 409);
    return undefined;
  });
  await abrir(page, "/automations/7/versoes/12/distribuir");
  await expect(page.getByText("Assine a versão na janela do Portal Biason antes de distribuir.")).toBeVisible();
  await expect(page.getByTestId("distribuir")).toHaveCount(0);
  expect(erros).toEqual([]);
});

test("Distribuir: máquina que entrou noutra distribuição desta versão leva à distribuição aberta (409)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const aberta = abertaSimulada();
  const { erros } = await preparar(page, (r, caminho, corpo) => {
    const t = tecnico(caminho);
    if (t) return t;
    const a = aberta.rota(r, caminho, corpo);
    if (a) return a;
    if (caminho === "/distribuicoes/previa") return resposta(PREVIA);
    if (caminho === "/distribuicoes" && r.method() === "GET") return resposta([]);
    if (caminho === "/distribuicoes" && r.method() === "POST") {
      return { status: 409, corpo: { error: { code: "MAQUINA_EM_DISTRIBUICAO", message: "Já em distribuição desta versão: MAQ-01. "
        + "Acompanhe a distribuição aberta ou tire a máquina da escolha.", details: { maquinas: ["mch_01"],
        distribuicoes: { mch_01: "dst_aberta" } } } } };
    }
    return undefined;
  });
  await abrir(page, "/automations/7/versoes/11/distribuir");
  await page.getByTestId("marcar-todas").check();
  await page.getByTestId("distribuir").click();
  await page.getByTestId("confirmar-distribuir").click();
  const janela = page.getByTestId("confirmar-distribuicao");
  await expect(janela.getByRole("alert")).toContainText("Já em distribuição desta versão: MAQ-01.");
  await expect(janela.getByTestId("acompanhar-distribuicao-aberta")).toHaveAttribute("href", "/automations/7/distribuicoes/dst_aberta");
  expect(erros).toEqual([]);
});

test("Distribuição com pendências: selo na lista, tentar de novo só as que falharam, encerrar fecha a aba e o link antigo avisa", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const dist = distribuicao(43, "com_problemas", [
    naDistribuicao(1, "MAQ-01", "pronta", { terminado_em: em(-200) }),
    naDistribuicao(2, "MAQ-02", "falhou", { erro: "Não baixou o pacote.", erro_codigo: "DOWNLOAD_FAILED", terminado_em: em(-100) })]);
  let aberta = true;
  const automacao = (tecnico("/automations/7") as Resposta).corpo;
  const resumo = { tipo: "pendencias", distribuicao_id: 43, versao_id: 11, versao: "2.0.0", prontas: 1, falhas: 1, aguardando: 0, total: 2, desde: em(-900) };
  const { erros, pedidos } = await preparar(page, (r, caminho) => {
    const t = tecnico(caminho);
    if (t) return t;
    if (caminho === "/automations") return resposta([automacao]);
    if (caminho === "/distribuicoes/abertas") return resposta(aberta ? [{ automation_id: 7, ...resumo }] : []);
    if (caminho === "/automations/7/distribuicao-aberta") return resposta(aberta ? { aberta: resumo, distribuicao: dist } : { aberta: null });
    if (caminho === "/distribuicoes/43" && r.method() === "GET") return resposta(dist);
    if (caminho === "/distribuicoes/43/tentar-de-novo") return resposta({ ...dist, recusadas: {} });
    if (caminho === "/distribuicoes/43/encerrar") { aberta = false; return resposta(dist); }
    return undefined;
  });

  await abrir(page, "/automations");
  const selo = page.getByTestId("selo-distribuicao");
  await expect(selo).toHaveText("Distribuição com pendências");
  await selo.click();
  await expect(page).toHaveURL(/\/automations\/7#distribuicao$/, { timeout: 60_000 });
  const aba = page.getByTestId("aba-distribuicao");
  await expect(aba).toHaveAttribute("data-tipo", "pendencias");
  await expect(aba).toContainText("1 de 2 máquinas receberam a versão. 1 falhou.");
  await expect(page.getByTestId("indicador-distribuicao")).toHaveText("Distribuição com pendências");
  await page.screenshot({ path: `${TELAS}/aba-pendencias-1440.png`, animations: "disabled" });

  await page.getByTestId("tentar-de-novo-as-que-falharam").click();
  await expect.poll(() => pedidos.filter((p) => p.caminho === "/distribuicoes/43/tentar-de-novo").length).toBe(1);
  expect(pedidos.some((p) => /\/maquinas\/mch_01\/tentar-de-novo/.test(p.caminho))).toBe(false);

  await page.getByTestId("encerrar-distribuicao").click();
  await page.getByTestId("confirmar-encerrar").click();
  await expect(page).toHaveURL(/\/automations\/7#tecnico$/);
  await expect(page.getByRole("button", { name: "Distribuição", exact: true })).toHaveCount(0);
  await expect(page.getByTestId("indicador-distribuicao")).toHaveCount(0);

  // Um aviso antigo leva à aba que já fechou: diz que encerrou, sem recriar nada.
  await abrir(page, "/automations/7#distribuicao");
  await expect(page.getByTestId("distribuicao-encerrada")).toContainText("não tem distribuição aberta");
  expect(pedidos.some((p) => p.metodo === "PUT" && p.caminho.includes("rascunho"))).toBe(false);
  expect(erros).toEqual([]);
});

test("Distribuição: relê a cada 5 s de em andamento até concluída, com a barra de progresso", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  // Pelo tempo desde a primeira leitura (o modo de desenvolvimento do React lê duas vezes ao abrir): até 3 s baixando,
  // até 8 s preparando, depois concluída. A tela relê a cada 5 s: a 2ª leitura cai em "preparando" e a 3ª em "concluída".
  let leituras = 0;
  let primeira = 0;
  const { erros } = await preparar(page, (_r, caminho) => {
    if (caminho !== "/distribuicoes/41") return undefined;
    leituras += 1;
    primeira ||= Date.now();
    const passou = Date.now() - primeira;
    if (passou < 3000) {
      return resposta(distribuicao(41, "em_andamento", [
        naDistribuicao(1, "MAQ-01", "baixando", { progresso: 45 }),
        naDistribuicao(2, "MAQ-02", "pronta", { terminado_em: em(-120) }),
      ]));
    }
    if (passou < 8000) {
      return resposta(distribuicao(41, "em_andamento", [
        naDistribuicao(1, "MAQ-01", "preparando"),
        naDistribuicao(2, "MAQ-02", "pronta", { terminado_em: em(-120) }),
      ]));
    }
    return resposta(distribuicao(41, "concluida", [
      naDistribuicao(1, "MAQ-01", "pronta", { terminado_em: em(-5) }),
      naDistribuicao(2, "MAQ-02", "pronta", { terminado_em: em(-120) }),
    ]));
  });
  await abrir(page, "/automations/7/distribuicoes/41");
  await expect(page.getByRole("heading", { name: "Distribuição de v2.0.0" })).toBeVisible();
  await expect(page.getByTestId("situacao")).toHaveText("Em andamento");
  await expect(page.getByTestId("prontas-de")).toContainText("1 de 2");
  await expect(page.getByTestId("relendo")).toHaveText("Relendo a cada 5 s");
  const maq01 = page.locator("[data-maquina='MAQ-01']");
  await expect(maq01.getByTestId("estado")).toHaveText("Baixando");
  await expect(maq01.getByRole("progressbar", { name: "Baixando MAQ-01" })).toHaveAttribute("aria-valuenow", "45");
  await expect(maq01.getByTestId("progresso")).toContainText("45%");
  await expect(maq01.getByTestId("por-que")).toHaveText("Baixando o pacote do Portal.");
  await page.screenshot({ path: `${TELAS}/acompanhar-baixando-1440.png`, fullPage: true, animations: "disabled" });

  await expect(maq01.getByTestId("estado")).toHaveText("Preparando", { timeout: 12_000 });
  await expect(page.getByTestId("situacao")).toHaveText("Concluída", { timeout: 12_000 });
  await expect(page.getByTestId("prontas-de")).toContainText("2 de 2");
  await expect(page.getByTestId("relendo")).toHaveText("Terminou");
  await expect(maq01.getByTestId("progresso")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/acompanhar-concluida-1440.png`, fullPage: true, animations: "disabled" });
  // Concluída não muda sozinha: a tela para de reler.
  const depois = leituras;
  await page.waitForTimeout(6000);
  expect(leituras).toBe(depois);
  expect(erros).toEqual([]);
});

test("Distribuição: por que espera, erro, histórico, tentar de novo (e 409) e cancelar a fila", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  let atual = distribuicao(42, "em_andamento", [
    naDistribuicao(1, "MAQ-01", "baixando", { progresso: 70 }),
    naDistribuicao(2, "MAQ-02", "preparando"),
    naDistribuicao(3, "MAQ-03", "nao_atende", { motivos: [{ requisito: "Excel >=16", detalhe: "não achado: instale o Microsoft 365" }],
      terminado_em: em(-300) }),
    naDistribuicao(4, "MAQ-04", "bloqueada", { classe_na_previa: "incompativel", iniciado_em: null,
      motivos: [{ requisito: "Tela", detalhe: "a máquina não tem sessão interativa" }] }),
    naDistribuicao(5, "MAQ-05", "na_fila", { online: false, iniciado_em: null }),
    naDistribuicao(6, "MAQ-06", "na_fila", { iniciado_em: null }),
    naDistribuicao(7, "MAQ-07", "pronta", { terminado_em: em(-200) }),
    naDistribuicao(8, "MAQ-08", "falhou", { erro: "O pacote não confere com o manifesto assinado.", erro_codigo: "HASH_DIFERENTE",
      terminado_em: em(-100), historico: [{ estado: "na_fila", em: em(-700), detalhe: null }, { estado: "baixando", em: em(-600), detalhe: "20 MB" },
        { estado: "falhou", em: em(-100), detalhe: "HASH_DIFERENTE" }] }),
  ]);
  const { erros, pedidos } = await preparar(page, (r, caminho) => {
    if (caminho === "/distribuicoes/42" && r.method() === "GET") return resposta(atual);
    if (caminho === "/distribuicoes/42/maquinas/mch_08/tentar-de-novo") {
      atual = { ...atual, maquinas: atual.maquinas.map((m) => (m.nome === "MAQ-08" ? { ...m, estado: "na_fila", erro: null, erro_codigo: null } : m)) };
      atual = distribuicao(42, "em_andamento", atual.maquinas);
      return resposta(atual);
    }
    if (caminho === "/distribuicoes/42/maquinas/mch_04/tentar-de-novo") {
      return recusa("MAQ-04 continua incompatível: a máquina não tem sessão interativa.", 409);
    }
    if (caminho === "/distribuicoes/42/cancelar") {
      atual = distribuicao(42, "em_andamento", atual.maquinas.map((m) => (m.estado === "na_fila" ? { ...m, estado: "cancelada" } : m)));
      return resposta(atual);
    }
    return undefined;
  });
  await abrir(page, "/automations/7/distribuicoes/42");
  const linha = (nome: string) => page.locator(`[data-maquina='${nome}']`);
  // O que precisa de atenção vem primeiro.
  await expect.poll(() => page.locator("[data-maquina]").evaluateAll((els) => els.map((e) => e.getAttribute("data-maquina"))))
    .toEqual(["MAQ-08", "MAQ-03", "MAQ-04", "MAQ-01", "MAQ-02", "MAQ-05", "MAQ-06", "MAQ-07"]);
  await expect(page.getByTestId("prontas-de")).toContainText("1 de 8");
  const grupo = (g: string) => page.getByTestId("consolidado").locator(`[data-grupo='${g}']`);
  await expect(grupo("prontas").getByTestId("numero")).toHaveText("1");
  await expect(grupo("andando").getByTestId("numero")).toHaveText("2");
  await expect(grupo("andando").getByTestId("detalhe-do-grupo")).toHaveText("1 baixando · 1 preparando");
  await expect(grupo("intervencao").getByTestId("numero")).toHaveText("1");
  await expect(grupo("intervencao").getByTestId("detalhe-do-grupo")).toHaveText("1 não atende");
  await expect(grupo("falhas").getByTestId("numero")).toHaveText("2");
  await expect(grupo("falhas").getByTestId("detalhe-do-grupo")).toHaveText("1 falhou · 1 bloqueada");
  await expect(grupo("naFila").getByTestId("numero")).toHaveText("2");
  await expect(page.getByTestId("offline")).toHaveText("1 máquina offline");
  await expect(page.getByTestId("limite")).toContainText("Até 10 máquinas baixam ou preparam ao mesmo tempo");
  await expect(linha("MAQ-05").getByTestId("por-que")).toHaveText("Esperando a máquina voltar: ela está offline.");
  await expect(linha("MAQ-06").getByTestId("por-que")).toHaveText("Esperando vaga: até 10 máquinas baixam ou preparam ao mesmo tempo.");
  await expect(linha("MAQ-08").getByTestId("por-que")).toHaveText("O pacote não confere com o manifesto assinado. (HASH_DIFERENTE)");
  await expect(linha("MAQ-03").getByTestId("motivos")).toContainText("Excel >=16: não achado: instale o Microsoft 365");
  await expect(linha("MAQ-04").getByTestId("motivos")).toContainText("Tela: a máquina não tem sessão interativa");
  await expect(linha("MAQ-01").getByRole("progressbar")).toHaveAttribute("aria-valuenow", "70");
  for (const nome of ["MAQ-01", "MAQ-02", "MAQ-05", "MAQ-06", "MAQ-07"]) {
    await expect(linha(nome).getByRole("button", { name: /Tentar de novo/ })).toHaveCount(0);
  }
  // Histórico de uma máquina, um clique abaixo.
  await linha("MAQ-08").getByRole("button", { name: /Histórico \(3\)/ }).click();
  const historico = linha("MAQ-08").getByTestId("historico");
  await expect(historico.locator("li")).toHaveCount(3);
  await expect(historico).toContainText("Na fila");
  // Linha gravada antes de 21/12/2026: só o estado e o detalhe.
  await expect(historico.locator("li").nth(1)).toHaveText(/Baixando\s*20 MB$/);
  await expect(historico.locator("li").nth(2)).toHaveText(/Falhou\s*HASH_DIFERENTE$/);
  await page.screenshot({ path: `${TELAS}/acompanhar-problemas-1440.png`, fullPage: true, animations: "disabled" });

  // Tentar de novo: volta para a fila.
  await page.getByRole("button", { name: "Tentar de novo em MAQ-08" }).click();
  await expect(linha("MAQ-08").getByTestId("estado")).toHaveText("Na fila");
  // Bloqueada que continua incompatível: o motivo do Portal.
  await page.getByRole("button", { name: "Tentar de novo em MAQ-04" }).click();
  await expect(page.getByText("MAQ-04 continua incompatível: a máquina não tem sessão interativa.")).toBeVisible();
  await expect(linha("MAQ-04").getByTestId("estado")).toHaveText("Bloqueada");

  // Cancelar a fila: a janela diz quem sai e quem continua, antes de chamar.
  await page.getByTestId("cancelar-fila").click();
  const janela = page.getByTestId("cancelar-a-fila");
  await expect(janela).toContainText("As 3 máquina(s) que ainda estão na fila saem dela e ficam como Cancelada.");
  await expect(janela).toContainText("As 2 já enviadas continuam: baixam, conferem e preparam até o fim.");
  await page.screenshot({ path: `${TELAS}/cancelar-a-fila-1440.png`, animations: "disabled" });
  expect(pedidos.some((p) => p.caminho === "/distribuicoes/42/cancelar")).toBe(false);
  await page.getByTestId("confirmar-cancelar").click();
  for (const nome of ["MAQ-05", "MAQ-06", "MAQ-08"]) await expect(linha(nome).getByTestId("estado")).toHaveText("Cancelada");
  await expect(linha("MAQ-01").getByTestId("estado")).toHaveText("Baixando");
  await expect(page.getByTestId("cancelar-fila")).toHaveCount(0);

  const escritas = pedidos.filter((p) => p.metodo !== "GET").map((p) => [p.metodo, p.caminho, p.corpo]);
  expect(escritas).toEqual([
    ["POST", "/distribuicoes/42/maquinas/mch_08/tentar-de-novo", null],
    ["POST", "/distribuicoes/42/maquinas/mch_04/tentar-de-novo", null],
    ["POST", "/distribuicoes/42/cancelar", null],
  ]);
  expect(erros).toEqual([]);
});

// -- Máquinas: inventário, grupo e ambiente ----------------------------------------------------------------------------

const INVENTARIO = {
  maquina_id: "mch_01", observado_em: em(-26 * 3600), recebido_em: em(-26 * 3600), desatualizado: true, agent_versao: "0.4.0",
  sistema: { nome: "Windows 11 Pro", versao: "23H2", build: "22631", arquitetura: "x64", processador: "Intel Core i5-1235U", nucleos_logicos: 12,
    memoria_mb: 16384, discos: [{ nome: "C:", sistema_de_arquivos: "NTFS", total_mb: 487424, livre_mb: 122880 }], sessao_interativa: true },
  inventario: {
    programas: [
      { nome: "Microsoft Office Professional Plus 2021", versao: "16.0.14332.20255", fabricante: "Microsoft Corporation", arquitetura: "x64" },
      { nome: "Google Chrome", versao: "131.0.6778.86", fabricante: "Google LLC", arquitetura: "x64" },
      { nome: "7-Zip 23.01 (x64)", versao: "23.01", fabricante: "Igor Pavlov", arquitetura: "x64" },
    ],
    executaveis: [{ nome: "excel.exe", versao: "16.0.14332.20255" }, { nome: "chrome.exe", versao: "131.0.6778.86" }],
    runtimes: [{ chave: "python", versao: "3.12.7", origem: "portal" }, { chave: "python", versao: "3.11.4", origem: "maquina" }],
    navegadores: [{ chave: "chrome", versao: "131.0.6778.86" }, { chave: "edge", versao: "131.0.2903.70" }],
    drivers_odbc: ["SQL Server", "ODBC Driver 17 for SQL Server"],
    servicos: [{ nome: "Spooler", estado: "executando", inicio: "automatico" }, { nome: "wuauserv", estado: "parado", inicio: "manual" }],
    automacoes: [{ chave: "dominio.ic", versao: "1.9.0", pronta: true }, { chave: "fiscal.sped", versao: "3.0.0", pronta: false }],
    conta_do_servico: "LOCAL SERVICE", servico_e_administrador: false, pasta_de_dados: { livre_mb: 122880, gravavel: true },
  },
};

test("Máquinas: inventário da máquina (e o 404), grupo e ambiente na lista e no Editar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  let maquinas = [
    { id: "mch_01", nome: "MAQ-01", status: "ativa", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2, agent: null,
      grupo: "Fiscal", ambiente: "producao" },
    { id: "mch_02", nome: "MAQ-02", status: "ativa", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2, agent: null,
      grupo: null, ambiente: "homologacao" },
  ];
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    if (caminho === "/painel/linha-do-tempo") return resposta({ inicio: em(-6 * 3600), fim: em(6 * 3600), agora: em(0), agora_posicao: 50,
      marcas: [], maquinas: maquinas.map((m) => ({ maquina_id: m.id, nome: m.nome, blocos: [] })) });
    if (caminho === "/maquinas" && r.method() === "GET") return resposta({ maquinas });
    if (caminho === "/maquinas/mch_01/inventario") return resposta(INVENTARIO);
    if (caminho === "/maquinas/mch_02/inventario") return recusa("Esta máquina ainda não mandou o inventário.", 404);
    const alterar = caminho.match(/^\/maquinas\/(\w+)$/);
    if (alterar && r.method() === "PATCH") {
      maquinas = maquinas.map((m) => (m.id === alterar[1] ? { ...m, ...(corpo as object) } : m));
      return resposta(maquinas.find((m) => m.id === alterar[1]));
    }
    if (caminho === "/agents/cadastros") return resposta({ cadastros: [] });
    return undefined;
  });
  await abrir(page, "/maquinas");
  await page.getByRole("button", { name: "Gerenciar" }).click();
  const tabela = page.getByTestId("maquinas-cadastradas");
  await expect(tabela.locator("tr[data-maquina='MAQ-01']").getByTestId("grupo-e-ambiente")).toHaveText("Fiscal · Produção");
  await expect(tabela.locator("tr[data-maquina='MAQ-02']").getByTestId("grupo-e-ambiente")).toHaveText("Homologação");

  // O nome abre o detalhe com o inventário.
  await tabela.getByRole("button", { name: "MAQ-01", exact: true }).click();
  const inv = page.getByTestId("inventario");
  await expect(inv.getByTestId("desatualizado")).toContainText("Desatualizado");
  await expect(inv.getByTestId("visto-em")).toContainText("Portal Biason 0.4.0");
  const sistema = inv.getByTestId("sistema");
  for (const texto of ["Windows 11 Pro · 23H2 · build 22631", "x64", "Intel Core i5-1235U · 12 núcleos", "16 GB",
    "Tem sessão interativa", "LOCAL SERVICE (sem administrador)", "120 GB livres de 476 GB · NTFS"]) await expect(sistema).toContainText(texto);
  await expect(inv.getByTestId("runtimes")).toContainText("python 3.12.7 · do Portal");
  await expect(inv.getByTestId("runtimes")).toContainText("python 3.11.4 · da máquina");
  await expect(inv.getByTestId("navegadores")).toContainText("Chrome 131.0.6778.86");
  await expect(inv.getByTestId("navegadores")).toContainText("Edge 131.0.2903.70");
  const preparadas = inv.getByTestId("automacoes-preparadas").locator("li");
  await expect(preparadas.nth(0)).toContainText("dominio.ic v1.9.0");
  await expect(preparadas.nth(0)).toContainText("Pronta");
  await expect(preparadas.nth(1)).toContainText("fiscal.sped v3.0.0");
  await expect(preparadas.nth(1)).toContainText("Preparando");
  // Listas longas recolhidas, com a quantidade; programas com busca.
  const programas = inv.getByTestId("programas");
  await expect(programas).toContainText("Programas instalados (3)");
  await expect(programas.locator("li")).toHaveCount(0);
  await programas.getByRole("button", { name: /Programas instalados/ }).click();
  await expect(programas.locator("li")).toHaveCount(3);
  await programas.getByLabel("Buscar em programas instalados").fill("office");
  await expect(programas.locator("li")).toHaveCount(1);
  await expect(programas.locator("li")).toContainText("Microsoft Office Professional Plus 2021");
  await expect(inv.getByTestId("executaveis")).toContainText("Executáveis (2)");
  await expect(inv.getByTestId("drivers-odbc")).toContainText("Drivers ODBC (2)");
  await inv.getByTestId("servicos").getByRole("button", { name: /Serviços do Windows/ }).click();
  await expect(inv.getByTestId("servicos")).toContainText("Executando · início automático");
  await page.screenshot({ path: `${TELAS}/inventario-1440.png`, animations: "disabled" });
  await page.keyboard.press("Escape");

  // Máquina sem inventário: o 404 vira o aviso.
  await tabela.getByRole("button", { name: "MAQ-02", exact: true }).click();
  await expect(page.getByTestId("inventario")).toContainText(
    "Esta máquina ainda não mandou o inventário. Ela manda quando o Portal Biason dela for atualizado.");
  await page.screenshot({ path: `${TELAS}/inventario-sem-1440.png`, animations: "disabled" });
  await page.keyboard.press("Escape");

  // Editar: grupo e ambiente vão no PATCH só quando mudam.
  await tabela.getByRole("button", { name: "Editar MAQ-01" }).click();
  const edicao = page.getByTestId("editar-maquina");
  await expect(edicao.getByLabel("Grupo da máquina")).toHaveValue("Fiscal");
  await edicao.getByLabel("Grupo da máquina").fill("Folha");
  await edicao.getByRole("button", { name: "Homologação" }).click();
  await page.screenshot({ path: `${TELAS}/editar-grupo-1440.png`, animations: "disabled" });
  await page.getByRole("button", { name: "Salvar", exact: true }).click();
  await expect(tabela.locator("tr[data-maquina='MAQ-01']").getByTestId("grupo-e-ambiente")).toHaveText("Folha · Homologação");
  await tabela.getByRole("button", { name: "Editar MAQ-02" }).click();
  await page.getByRole("button", { name: "Salvar", exact: true }).click();
  await expect(page.getByTestId("editar-maquina")).toHaveCount(0);
  expect(pedidos.filter((p) => p.metodo === "PATCH").map((p) => [p.caminho, p.corpo])).toEqual([
    ["/maquinas/mch_01", { nome: "MAQ-01", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2, grupo: "Folha", ambiente: "homologacao" }],
    ["/maquinas/mch_02", { nome: "MAQ-02", tipo: "dedicada", horario_da_pessoa: null, simultaneas_segundo_plano: 2 }],
  ]);
  expect(erros).toEqual([]);
});

test("Máquinas: quem só vê abre o inventário pelo nome na linha do tempo", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros, pedidos } = await preparar(page, (_r, caminho) => {
    if (caminho === "/painel/linha-do-tempo") return resposta({ inicio: em(-6 * 3600), fim: em(6 * 3600), agora: em(0), agora_posicao: 50,
      marcas: [], maquinas: [{ maquina_id: "mch_01", nome: "MAQ-01", blocos: [] }] });
    if (caminho === "/maquinas/mch_01/inventario") return resposta({ ...INVENTARIO, desatualizado: false, observado_em: em(-600) });
    return undefined;
  }, { role: "viewer", rbac_permissions: ["maquinas.ver", "detalhes_tecnicos.ver"] });
  await abrir(page, "/maquinas");
  await page.getByTestId("linha-do-tempo").getByRole("button", { name: "MAQ-01" }).click();
  await expect(page.getByTestId("inventario").getByTestId("sistema")).toContainText("Windows 11 Pro");
  await expect(page.getByTestId("inventario").getByTestId("desatualizado")).toHaveCount(0);
  expect(pedidos.some((p) => p.caminho === "/maquinas")).toBe(false);
  expect(erros).toEqual([]);
});

// -- Fase 4: implantação, configuração e implantações da máquina ------------------------------------------------------

const RELATORIO_REPROVADO = {
  situacao: "reprovada", revisao: 42, iniciada_em: em(-600), atualizada_em: em(-30), recebido_em: em(-29), configuracao_faltando: [],
  etapas: [
    { etapa: "diagnostico", situacao: "concluida", inicio: em(-600), fim: em(-598), duracao_ms: 2100 },
    { etapa: "download", situacao: "concluida", inicio: em(-598), fim: em(-530), duracao_ms: 68000, progresso: 100, bytes: 18874368,
      total_bytes: 18874368, bytes_por_segundo: 277564, tentativas: 2 },
    { etapa: "integridade", situacao: "concluida", duracao_ms: 900 },
    { etapa: "ambiente", situacao: "concluida", duracao_ms: 1200 },
    { etapa: "pre_instalacao", situacao: "reaproveitada", detalhe: "Python 3.12.10 já estava preparado." },
    { etapa: "dependencias", situacao: "concluida", duracao_ms: 41000 },
    { etapa: "configuracao", situacao: "concluida", duracao_ms: 30 },
    { etapa: "testes", situacao: "falhou", inicio: em(-90), fim: em(-30), duracao_ms: 60000, error_code: "READINESS_FAILED",
      detalhe: "1 obrigatório reprovado de 3.", erro_explicado: PRONTIDAO_REPROVADA },
    { etapa: "registro", situacao: "pendente" },
    { etapa: "disponivel", situacao: "pendente" },
  ],
  testes: {
    aplicavel: true, pronto: false, resumo: "1 aprovado, 1 reprovado (obrigatório): app.excel_abre.", duracao_ms: 60000, sdk: "0.11.0", python: "3.12.10",
    itens: [
      { chave: "padrao.python", nome: "Python da versão", origem: "padrao", obrigatorio: true, situacao: "aprovado", duracao_ms: 120,
        esperado: "3.12.10", obtido: "3.12.10" },
      { chave: "app.pasta", nome: "Pasta de saída gravável", origem: "automacao", obrigatorio: false, situacao: "nao_verificavel",
        erro: "Sem permissão para conferir." },
      { chave: "app.excel_abre", nome: "Excel abre a planilha modelo", origem: "automacao", obrigatorio: true, situacao: "reprovado",
        duracao_ms: 30000, esperado: "planilha aberta", obtido: "tempo esgotado", erro: "O Excel não respondeu em 30 s.",
        mensagens: ["abrindo modelo.xlsx"], evidencias: [{ rotulo: "tela do Excel", arquivo: "excel.png" }] },
    ],
  },
};

const RELATORIO_SEM_CONFIGURACAO = {
  situacao: "aguardando_configuracao", revisao: 43, iniciada_em: em(-400), atualizada_em: em(-100), recebido_em: em(-99),
  configuracao_faltando: ["pasta_saida"], testes: null,
  etapas: [
    ...["diagnostico", "download", "integridade", "ambiente", "pre_instalacao", "dependencias"].map((etapa) => ({ etapa, situacao: "concluida" })),
    { etapa: "configuracao", situacao: "aguardando", detalhe: "Falta o valor de pasta_saida." },
  ],
};

const CAMPO_PASTA = { chave: "pasta_saida", rotulo: "Pasta de saída", tipo: "pasta", obrigatorio: true, padrao: null, opcoes: null,
  ajuda: "Onde a automação grava os arquivos." };

for (const largura of [1440, 390]) {
  test(`Distribuição: o histórico diz cada etapa, quanto levou, o que espera e o teste que reprovou, em ${largura}px`, async ({ page }) => {
    await page.setViewportSize({ width: largura, height: 1000 });
    const passo = (etapa: string, situacao: string, s: number, mais: Record<string, unknown> = {}) =>
      ({ estado: "preparando", etapa, situacao, em: em(s), detalhe: null, ...mais });
    const comeco = [
      { estado: "na_fila", em: em(-600), detalhe: null },
      { estado: "enviada", em: em(-598), detalhe: null },
      passo("download", "concluida", -590, { duracao_ms: 68000, detalhe: "18,0 MB recebidos e assinatura conferida (2 tentativas)" }),
      passo("pre_instalacao", "reaproveitada", -520, { detalhe: "Python 3.12.10 já estava na máquina" }),
      passo("dependencias", "concluida", -519, { duracao_ms: 41000, detalhe: "venv montado com as wheels do pacote" }),
    ];
    const { erros } = await preparar(page, (_r, caminho) => {
      if (caminho !== "/distribuicoes/44") return undefined;
      return resposta(distribuicao(44, "em_andamento", [
        naDistribuicao(1, "MAQ-01", "testando", { etapa: "testes", historico: [...comeco,
          { estado: "aguardando_configuracao", em: em(-470), detalhe: "Esperando os dados: o Portal restaura e valida nesta máquina." },
          passo("configuracao", "em_andamento", -300), passo("testes", "em_andamento", -120)] }),
        naDistribuicao(2, "MAQ-02", "preparando", { etapa: "testes", historico: [...comeco,
          passo("testes", "aguardando", -60, { detalhe: "esperando a máquina ficar livre: há automação rodando" })] }),
        naDistribuicao(3, "MAQ-03", "falhou", { etapa: "testes", erro: "Reprovada.", erro_codigo: "READINESS_FAILED", terminado_em: em(-30),
          historico: [...comeco, passo("testes", "falhou", -90, { duracao_ms: 60000, detalhe: "1 de 7 obrigatórios não aprovados",
            itens: ["Excel abre a planilha modelo: O Excel não respondeu em 30 s."] }), { estado: "falhou", em: em(-30), detalhe: "Reprovada." }] }),
        naDistribuicao(4, "MAQ-04", "preparando", { etapa: "dependencias" }),
      ]));
    });
    await abrir(page, "/automations/7/distribuicoes/44");
    const linha = (nome: string) => page.locator(`[data-maquina='${nome}']`);
    await expect(linha("MAQ-02").getByTestId("por-que")).toHaveText("Esperando a máquina ficar livre: há automação rodando");
    await expect(linha("MAQ-04").getByTestId("por-que")).toHaveText("Instalando as bibliotecas da automação. Pode levar alguns minutos.");

    for (const nome of ["MAQ-01", "MAQ-02", "MAQ-03"]) await linha(nome).getByRole("button", { name: /Histórico/ }).click();
    const passos = (nome: string) => linha(nome).getByTestId("historico").locator(":scope > li");
    await expect(passos("MAQ-01")).toHaveCount(8);
    await expect(passos("MAQ-01").nth(1)).toContainText("O Portal pediu a versão à máquina");
    await expect(passos("MAQ-01").nth(2)).toContainText("Pacote baixado");
    await expect(passos("MAQ-01").nth(2).getByTestId("duracao")).toHaveText("1 min 08 s");
    await expect(passos("MAQ-01").nth(3)).toContainText("Python 3.12.10 já estava na máquina");
    // Só o último passo está andando; o anterior que ficou sem fim já passou.
    await expect(passos("MAQ-01").nth(6)).toContainText("Configurações aplicadas");
    await expect(passos("MAQ-01").nth(7)).toContainText("Executando testes");
    await expect(passos("MAQ-01").nth(7)).toHaveAttribute("data-situacao", "em_andamento");
    await expect(passos("MAQ-01").nth(7).getByTestId("duracao")).toHaveText(/há 2 min/);
    await expect(passos("MAQ-02").last()).toContainText("Executando testes: esperando");
    await expect(passos("MAQ-03").nth(5)).toContainText("Testes reprovados");
    await expect(passos("MAQ-03").nth(5).getByTestId("testes-do-passo")).toHaveText("Excel abre a planilha modelo: O Excel não respondeu em 30 s.");
    expect(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth)).toBeLessThanOrEqual(0);
    await page.screenshot({ path: `${TELAS}/historico-por-etapa-${largura}.png`, fullPage: true, animations: "disabled" });
    expect(erros).toEqual([]);
  });
}

test("Distribuição (Fase 4): visão consolidada, etapa, Testando, Aguardando configuração e a linha do tempo da implantação", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const leiturasDaImplantacao: number[] = [];
  const { erros, pedidos } = await preparar(page, (_r, caminho) => {
    if (caminho === "/distribuicoes/43") {
      return resposta(distribuicao(43, "em_andamento", [
        naDistribuicao(1, "MAQ-01", "falhou", { etapa: "testes", erro: "1 obrigatório reprovado de 3.", erro_codigo: "READINESS_FAILED",
          erro_explicado: PRONTIDAO_REPROVADA, terminado_em: em(-30) }),
        naDistribuicao(2, "MAQ-02", "testando", { etapa: "testes" }),
        naDistribuicao(3, "MAQ-03", "aguardando_configuracao", { etapa: "configuracao",
          motivos: [{ requisito: "configuracao:pasta_saida", detalhe: "obrigatório sem valor" }] }),
        naDistribuicao(4, "MAQ-04", "baixando", { etapa: "download", progresso: 40 }),
        naDistribuicao(5, "MAQ-05", "na_fila", { iniciado_em: null }),
        naDistribuicao(6, "MAQ-06", "pronta", { etapa: "disponivel", terminado_em: em(-200) }),
      ]));
    }
    if (caminho === "/distribuicoes/43/maquinas/mch_01/implantacao") {
      leiturasDaImplantacao.push(Date.now());
      return resposta(RELATORIO_REPROVADO);
    }
    if (caminho === "/distribuicoes/43/maquinas/mch_03/implantacao") return resposta(RELATORIO_SEM_CONFIGURACAO);
    if (caminho === "/distribuicoes/43/maquinas/mch_05/implantacao") return recusa("A máquina ainda não mandou o relatório da implantação.", 404);
    if (caminho === "/automations/7/configuracao") {
      return resposta({ versao: { id: 11, versao: "2.0.0" }, campos: [CAMPO_PASTA], geral: { valores: {}, atualizado_em: null, atualizado_por: null },
        maquinas: [] });
    }
    return undefined;
  });
  await abrir(page, "/automations/7/distribuicoes/43");
  const linha = (nome: string) => page.locator(`[data-maquina='${nome}']`);
  const grupo = (g: string) => page.getByTestId("consolidado").locator(`[data-grupo='${g}']`);

  // Visão consolidada: só a contagem do Portal.
  await expect(grupo("prontas").getByTestId("numero")).toHaveText("1");
  await expect(grupo("andando").getByTestId("numero")).toHaveText("2");
  await expect(grupo("andando").getByTestId("detalhe-do-grupo")).toHaveText("1 baixando · 1 testando");
  await expect(grupo("intervencao").getByTestId("numero")).toHaveText("1");
  await expect(grupo("intervencao").getByTestId("detalhe-do-grupo")).toHaveText("1 aguardando configuração");
  await expect(grupo("falhas").getByTestId("numero")).toHaveText("1");
  await expect(grupo("naFila").getByTestId("numero")).toHaveText("1");

  // A etapa de cada máquina; testando sem barra (não há medição).
  await expect(linha("MAQ-02").getByTestId("estado")).toHaveText("Testando");
  await expect(linha("MAQ-02").getByTestId("etapa")).toHaveText("Etapa: Executando testes");
  await expect(linha("MAQ-02").getByTestId("por-que")).toHaveText("Rodando os testes de prontidão na máquina.");
  await expect(linha("MAQ-02").getByRole("progressbar")).toHaveCount(0);
  await expect(linha("MAQ-04").getByTestId("etapa")).toHaveText("Etapa: Baixando pacote");
  await expect(linha("MAQ-01").getByTestId("etapa")).toHaveText("Parou em: Executando testes");
  // Agent 0.5.0: o erro explicado pelo catálogo (o título, o detalhe da máquina, o código) e o que fazer.
  await expect(linha("MAQ-01").getByTestId("por-que")).toHaveText(
    "Um teste de prontidão obrigatório não aprovou. 1 obrigatório reprovado de 3. (READINESS_FAILED)");
  await expect(linha("MAQ-01").getByTestId("o-que-fazer")).toContainText("O que fazer: Veja na implantação qual teste");
  await expect(linha("MAQ-01").getByTestId("o-que-fazer")).toContainText("Resolve a TI.");
  await expect(linha("MAQ-06").getByTestId("etapa")).toHaveCount(0);

  // Aguardando configuração: o campo pelo nome e o link para a aba Configuração; sem "Tentar de novo".
  await expect(linha("MAQ-03").getByTestId("estado")).toHaveText("Aguardando configuração");
  await expect(linha("MAQ-03").getByTestId("configuracao-faltando")).toContainText("Falta configurar: Pasta de saída.");
  await expect(linha("MAQ-03").getByRole("link", { name: "Abrir a configuração" })).toHaveAttribute("href", "/automations/7#configuracao");
  await expect(linha("MAQ-03").getByRole("button", { name: /Tentar de novo/ })).toHaveCount(0);

  // A implantação reprovada: as etapas, o download medido, a reaproveitada, o erro e os testes.
  await page.getByRole("button", { name: "Implantação em MAQ-01" }).click();
  const implantacao = linha("MAQ-01").getByTestId("implantacao");
  await expect(implantacao.getByTestId("situacao-da-implantacao")).toHaveText("Reprovada nos testes");
  const etapa = (e: string) => implantacao.locator(`li[data-etapa='${e}']`);
  await expect(implantacao.getByTestId("linha-do-tempo").locator("li[data-etapa]")).toHaveCount(11);
  await expect(etapa("aguardando_agente")).toContainText("Aguardando agente");
  await expect(etapa("download").getByTestId("medidas")).toHaveText("18 MB de 18 MB · 271 KB/s · 2 tentativas");
  await expect(etapa("download").getByRole("progressbar")).toHaveAttribute("aria-valuenow", "100");
  await expect(etapa("download").getByTestId("tempos-da-etapa")).toContainText("1 min 08 s");
  await expect(etapa("integridade").getByRole("progressbar")).toHaveCount(0);
  await expect(etapa("pre_instalacao").getByTestId("situacao-da-etapa")).toHaveText("Reaproveitada");
  await expect(etapa("pre_instalacao").getByTestId("detalhe")).toHaveText("Python 3.12.10 já estava preparado.");
  await expect(etapa("testes").getByTestId("situacao-da-etapa")).toHaveText("Falhou");
  await expect(etapa("testes").getByTestId("codigo-do-erro")).toHaveText("READINESS_FAILED");
  await expect(etapa("testes").getByTestId("o-que-fazer")).toHaveAttribute("data-codigo", "READINESS_FAILED");
  await expect(etapa("registro").getByTestId("situacao-da-etapa")).toHaveCount(0);
  const testes = implantacao.getByTestId("testes");
  await expect(testes.getByTestId("pronto")).toHaveText("Não está pronta");
  await expect(testes.getByTestId("resumo-dos-testes")).toHaveText("1 aprovado, 1 reprovado (obrigatório): app.excel_abre.");
  // Os problemas primeiro (obrigatório reprovado, depois o não verificável); os aprovados um clique abaixo.
  await expect(testes.getByTestId("testes-com-problema").locator("li[data-teste]")).toHaveCount(2);
  const excel = testes.locator("li[data-teste='app.excel_abre']");
  await expect(testes.getByTestId("testes-com-problema").locator("li[data-teste]").first()).toHaveAttribute("data-teste", "app.excel_abre");
  await expect(excel.getByTestId("situacao-do-teste")).toHaveText("Reprovado");
  await expect(excel.getByTestId("obrigatorio")).toHaveText("Obrigatório");
  await expect(excel.getByTestId("esperado")).toHaveText("planilha aberta");
  await expect(excel.getByTestId("obtido")).toHaveText("tempo esgotado");
  await expect(excel.getByTestId("erro-do-teste")).toHaveText("O Excel não respondeu em 30 s.");
  await expect(excel.getByTestId("mensagens")).toContainText("abrindo modelo.xlsx");
  await expect(excel.getByTestId("evidencias")).toHaveText("Evidências: tela do Excel (excel.png)");
  await expect(testes.locator("li[data-teste='app.pasta'] [data-testid='situacao-do-teste']")).toHaveText("Não verificável");
  await expect(testes.getByTestId("testes-aprovados")).toHaveCount(0);
  await testes.getByRole("button", { name: "1 aprovado" }).click();
  await expect(testes.getByTestId("testes-aprovados").locator("li[data-teste='padrao.python']")).toContainText("Python da versão");
  await page.screenshot({ path: `${TELAS}/implantacao-reprovada-1440.png`, fullPage: true, animations: "disabled" });
  // Em andamento, relê o relatório aberto como a tela relê a distribuição.
  await expect.poll(() => leiturasDaImplantacao.length, { timeout: 12_000 }).toBeGreaterThanOrEqual(2);

  // Sem relatório (404): "Aguardando agente" é a etapa atual e as dez ficam apagadas.
  await page.getByRole("button", { name: "Implantação em MAQ-05" }).click();
  const semRelatorio = linha("MAQ-05").getByTestId("implantacao");
  await expect(semRelatorio.getByTestId("sem-relatorio")).toHaveText("A máquina ainda não mandou o relatório da implantação.");
  await expect(semRelatorio.locator("li[data-etapa='aguardando_agente'] [data-testid='situacao-da-etapa']")).toHaveText("Em andamento");
  await expect(semRelatorio.locator("li[data-etapa]")).toHaveCount(11);

  // Aguardando configuração no relatório: o aviso com o link.
  await page.getByRole("button", { name: "Implantação em MAQ-03" }).click();
  const aguardando = linha("MAQ-03").getByTestId("implantacao");
  await expect(aguardando.getByTestId("situacao-da-implantacao")).toHaveText("Aguardando configuração");
  await expect(aguardando.getByTestId("configuracao-faltando")).toContainText("Falta configurar: Pasta de saída.");
  await expect(aguardando.locator("li[data-etapa='configuracao'] [data-testid='situacao-da-etapa']")).toHaveText("Aguardando");
  await expect(aguardando.getByTestId("testes")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/implantacao-aguardando-1440.png`, fullPage: true, animations: "disabled" });

  expect(pedidos.filter((p) => p.metodo !== "GET")).toEqual([]);
  expect(erros).toEqual([]);
});

type ValoresDaConfiguracao = { valores: Record<string, unknown>; atualizado_em: string | null; atualizado_por: string | null };
type Configuracao = {
  versao: { id: number; versao: string } | null;
  campos: Array<Record<string, unknown>>;
  geral: ValoresDaConfiguracao;
  maquinas: Array<ValoresDaConfiguracao & { maquina_id: string; nome: string }>;
};

const CONFIGURACAO: Configuracao = {
  versao: { id: 11, versao: "2.0.0" },
  campos: [
    CAMPO_PASTA,
    { chave: "modo", rotulo: "Modo", tipo: "lista", obrigatorio: false, padrao: "completo", opcoes: ["completo", "rubricas"], ajuda: null },
    { chave: "limite", rotulo: "Limite de empresas", tipo: "inteiro", obrigatorio: false, padrao: 50, opcoes: null, ajuda: null },
    { chave: "avisar", rotulo: "Avisar por e-mail", tipo: "sim_nao", obrigatorio: false, padrao: true, opcoes: null, ajuda: null },
    { chave: "ajustes", rotulo: "Ajustes", tipo: "json", obrigatorio: false, padrao: null, opcoes: null, ajuda: null },
  ],
  geral: { valores: { modo: "rubricas" }, atualizado_em: em(-3600), atualizado_por: "Ana Lima" },
  maquinas: [
    { maquina_id: "mch_01", nome: "MAQ-01", valores: { pasta_saida: "D:\\saida" }, atualizado_em: em(-600), atualizado_por: "Ana Lima" },
    { maquina_id: "mch_02", nome: "MAQ-02", valores: {}, atualizado_em: null, atualizado_por: null },
  ],
};

const AUTOMACAO_7 = { id: 7, name: "Integração Contábil · Folha", slug: "integracao-contabil", status: "active", description: null };

test("Configuração da automação: geral, 422 ao lado do campo, por máquina (salvar e usar o geral)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1100 });
  let atual: Configuracao = structuredClone(CONFIGURACAO);
  let puts = 0;
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/historico") return resposta({ cursor: null, execucoes: [] });
    if (caminho === "/publicacao/automacoes/7") return resposta({ configurada: false, raiz_criada: true, declaracao_valida: true,
      declaracao_codigo: null, pode_publicar: true, versoes: {} });
    if (caminho === "/automations/7/configuracao" && r.method() === "GET") return resposta(atual);
    if (caminho === "/automations/7/configuracao" && r.method() === "PUT") {
      puts += 1;
      if (puts === 1) return { status: 422, corpo: { error: { code: "CONFIGURACAO_INVALIDA", message: "Configuração inválida.",
        details: { campos: { limite: "número inteiro" } } } } };
      atual = { ...atual, geral: { valores: (corpo as { valores: Record<string, unknown> }).valores, atualizado_em: em(0), atualizado_por: "TI Biason" } };
      return resposta(atual);
    }
    if (caminho === "/automations/7/configuracao/maquinas/mch_02" && r.method() === "PUT") {
      atual = { ...atual, maquinas: atual.maquinas.map((m) => (m.maquina_id === "mch_02"
        ? { ...m, valores: (corpo as { valores: Record<string, unknown> }).valores, atualizado_em: em(0), atualizado_por: "TI Biason" } : m)) };
      return resposta(atual);
    }
    if (caminho === "/automations/7/configuracao/maquinas/mch_01" && r.method() === "DELETE") {
      atual = { ...atual, maquinas: atual.maquinas.map((m) => (m.maquina_id === "mch_01" ? { ...m, valores: {} } : m)) };
      return resposta(atual);
    }
    return undefined;
  });
  await abrir(page, "/automations/7#configuracao");
  const tela = page.getByTestId("configuracao");
  await expect(tela).toHaveAttribute("data-pode-editar", "sim");
  await expect(tela.getByTestId("versao-da-configuracao")).toContainText("v2.0.0");
  const geral = tela.getByTestId("configuracao-geral");
  await expect(geral.getByTestId("atualizado")).toContainText("Ana Lima mudou");
  await expect(geral.getByTestId("faltando-no-geral")).toContainText("Falta preencher: Pasta de saída");
  await expect(geral.getByLabel("Modo")).toHaveValue("rubricas");
  await expect(geral.getByLabel("Limite de empresas")).toHaveAttribute("placeholder", "Padrão: 50");
  await expect(geral.locator("[data-campo='avisar'] [data-testid='valor-sim-nao']")).toHaveText("Sem valor");
  await expect(geral.getByTestId("salvar-geral")).toBeDisabled();

  // 422: o motivo aparece ao lado do campo e nada muda.
  await geral.getByLabel("Pasta de saída").fill("C:\\saida");
  await geral.getByLabel("Limite de empresas").fill("abc");
  await geral.getByTestId("salvar-geral").click();
  await expect(geral.locator("[data-campo='limite'] [data-testid='erro-do-campo']")).toHaveText("número inteiro");
  await expect(geral.getByTestId("erro-geral")).toHaveText("Confira os campos destacados.");
  await page.screenshot({ path: `${TELAS}/configuracao-422-1440.png`, fullPage: true, animations: "disabled" });

  // Corrige, liga o interruptor e volta o Modo ao padrão: o PUT leva cada campo no tipo dele (vazio = null).
  await geral.getByLabel("Limite de empresas").fill("30");
  await expect(geral.locator("[data-campo='limite'] [data-testid='erro-do-campo']")).toHaveCount(0);
  await geral.getByRole("switch", { name: "Avisar por e-mail" }).click();
  await expect(geral.locator("[data-campo='avisar'] [data-testid='valor-sim-nao']")).toHaveText("Sim");
  await geral.getByLabel("Modo").selectOption("");
  await geral.getByTestId("salvar-geral").click();
  await expect(geral.getByTestId("faltando-no-geral")).toHaveCount(0);
  await expect(geral.getByTestId("atualizado")).toContainText("TI Biason mudou");

  // Por máquina: só o que ela muda; vazio = usa o geral.
  const porMaquina = tela.getByTestId("configuracao-por-maquina");
  await expect(porMaquina.locator("[data-maquina='MAQ-01'] [data-testid='o-que-muda']")).toContainText("Pasta de saída");
  await expect(porMaquina.locator("[data-maquina='MAQ-02'] [data-testid='o-que-muda']")).toHaveText("Usa o geral em tudo");
  await porMaquina.getByRole("button", { name: "Mudar a configuração em MAQ-02" }).click();
  const daMaq02 = porMaquina.locator("[data-maquina='MAQ-02']").getByTestId("editar-da-maquina");
  await expect(daMaq02.getByLabel("Pasta de saída")).toHaveAttribute("placeholder", "Geral: C:\\saida");
  await daMaq02.getByLabel("Modo").selectOption("completo");
  await page.screenshot({ path: `${TELAS}/configuracao-maquina-1440.png`, fullPage: true, animations: "disabled" });
  await daMaq02.getByTestId("salvar-da-maquina").click();
  await expect(porMaquina.locator("[data-maquina='MAQ-02'] [data-testid='o-que-muda']")).toContainText("Modo");

  await porMaquina.getByRole("button", { name: "Mudar a configuração em MAQ-01" }).click();
  await porMaquina.locator("[data-maquina='MAQ-01']").getByTestId("usar-o-geral").click();
  await expect(porMaquina.locator("[data-maquina='MAQ-01'] [data-testid='o-que-muda']")).toHaveText("Usa o geral em tudo");

  const escritas = pedidos.filter((p) => p.metodo !== "GET").map((p) => [p.metodo, p.caminho, p.corpo]);
  expect(escritas).toEqual([
    ["PUT", "/automations/7/configuracao", { valores: { pasta_saida: "C:\\saida", modo: "rubricas", limite: "abc", avisar: null, ajustes: null } }],
    ["PUT", "/automations/7/configuracao", { valores: { pasta_saida: "C:\\saida", modo: null, limite: 30, avisar: true, ajustes: null } }],
    ["PUT", "/automations/7/configuracao/maquinas/mch_02", { valores: { pasta_saida: null, modo: "completo", limite: null, avisar: null, ajustes: null } }],
    ["DELETE", "/automations/7/configuracao/maquinas/mch_01", null],
  ]);
  expect(erros).toEqual([]);
});

test("Configuração da automação: quem não distribui só vê; sem versão publicada, a mensagem", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  let versao: { id: number; versao: string } | null = { id: 11, versao: "2.0.0" };
  const { erros, pedidos } = await preparar(page, (_r, caminho) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/historico") return resposta({ cursor: null, execucoes: [] });
    if (caminho === "/automations/7/configuracao") return resposta(versao ? CONFIGURACAO : { ...CONFIGURACAO, versao: null, campos: [] });
    return undefined;
  }, { role: "viewer", rbac_permissions: ["automacoes.ver", "maquinas.ver", "detalhes_tecnicos.ver"] });
  await abrir(page, "/automations/7#configuracao");
  const tela = page.getByTestId("configuracao");
  await expect(tela).toHaveAttribute("data-pode-editar", "nao");
  await expect(tela.getByTestId("so-ver")).toBeVisible();
  const valores = tela.getByTestId("configuracao-geral").getByTestId("valores");
  await expect(valores.locator("[data-campo='modo'] dd")).toHaveText("rubricas");
  await expect(valores.locator("[data-campo='limite'] dd")).toHaveText("Usa o padrão: 50");
  await expect(valores.locator("[data-campo='pasta_saida'] dd")).toHaveText("Sem valor");
  await expect(tela.getByRole("button", { name: "Salvar" })).toHaveCount(0);
  await expect(tela.getByRole("button", { name: /Mudar a configuração/ })).toHaveCount(0);
  await tela.getByTestId("configuracao-por-maquina").getByRole("button", { name: /Ver os valores/ }).click();
  await expect(tela.locator("[data-maquina='MAQ-01'] [data-campo='pasta_saida'] dd")).toHaveText("D:\\saida");
  expect(pedidos.some((p) => p.caminho === "/publicacao/automacoes/7")).toBe(false);

  versao = null;
  await page.reload();
  await expect(page.getByTestId("configuracao")).toContainText("Nenhuma versão publicada");
  expect(pedidos.filter((p) => p.metodo !== "GET")).toEqual([]);
  expect(erros).toEqual([]);
});

test("Máquinas: o detalhe mostra as implantações da máquina, com a situação e a etapa", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros } = await preparar(page, (_r, caminho) => {
    if (caminho === "/painel/linha-do-tempo") return resposta({ inicio: em(-6 * 3600), fim: em(6 * 3600), agora: em(0), agora_posicao: 50,
      marcas: [], maquinas: [{ maquina_id: "mch_01", nome: "MAQ-01", blocos: [] }] });
    if (caminho === "/maquinas/mch_01/implantacoes") return resposta([
      { chave: "fiscal.sped", versao: "3.0.0", situacao: "disponivel", etapa_atual: "disponivel", atualizada_em: em(-7200) },
      { chave: "dominio.ic", versao: "2.0.0", situacao: "aguardando_configuracao", etapa_atual: "configuracao", atualizada_em: em(-60) },
    ]);
    if (caminho === "/maquinas/mch_01/inventario") return recusa("Esta máquina ainda não mandou o inventário.", 404);
    return undefined;
  }, { role: "viewer", rbac_permissions: ["maquinas.ver", "detalhes_tecnicos.ver"] });
  await abrir(page, "/maquinas");
  await page.getByTestId("linha-do-tempo").getByRole("button", { name: "MAQ-01" }).click();
  const lista = page.getByTestId("implantacoes");
  await expect(lista.locator("li[data-implantacao]")).toHaveCount(2);
  const ic = lista.locator("li[data-implantacao='dominio.ic']");
  await expect(ic).toContainText("v2.0.0");
  await expect(ic.getByTestId("situacao")).toHaveText("Aguardando configuração");
  await expect(ic.getByTestId("etapa")).toHaveText("Parou em: Aplicando configurações");
  const sped = lista.locator("li[data-implantacao='fiscal.sped']");
  await expect(sped.getByTestId("situacao")).toHaveText("Disponível");
  await expect(sped.getByTestId("etapa")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/implantacoes-da-maquina-1440.png`, animations: "disabled" });
  expect(erros).toEqual([]);
});

// -- Runtimes › Componentes -------------------------------------------------------------------------------------------

function componente(chave: string, campos: Record<string, unknown>) {
  return { chave, nome: chave, tipo: "programa", descricao: null, regras: [], instalacao: "manual", runtime_chave: null, instrucoes: null,
    origem_oficial: null, licenca: null, precisa_admin: false, precisa_reiniciar: false, politica_de_atualizacao: null, sistemas: ["windows"],
    arquiteturas: ["x64"], ativo: true, criado_em: em(-86400), atualizado_em: em(-86400), usado_por: 0, ...campos };
}

test("Runtimes › Componentes: lista, novo com 422 do Portal, editar, desativar o que está em uso e apagar o que não está", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  let componentes = [
    componente("python", { nome: "Python", tipo: "runtime", instalacao: "portal", runtime_chave: "python", regras: [{ tipo: "runtime", padrao: "python" }],
      usado_por: 2 }),
    componente("excel", { nome: "Microsoft Excel", regras: [{ tipo: "executavel", padrao: "excel.exe" }], usado_por: 1,
      instrucoes: "Instale o Microsoft 365.", precisa_admin: true }),
    componente("chrome", { nome: "Google Chrome", tipo: "navegador", regras: [{ tipo: "executavel", padrao: "chrome.exe" }] }),
  ];
  let posts = 0;
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    if (caminho === "/runtimes") return resposta([]);
    if (caminho === "/componentes" && r.method() === "GET") return resposta(componentes);
    if (caminho === "/componentes" && r.method() === "POST") {
      posts += 1;
      if (posts === 1) return recusa("Regra 1: a expressão regular não pode ter \"(?\" (o Agent não entende).");
      const novo = componente((corpo as { chave: string }).chave, corpo as Record<string, unknown>);
      componentes = [...componentes, novo];
      return resposta(novo, 201);
    }
    const um = caminho.match(/^\/componentes\/([\w.-]+)$/);
    if (um && r.method() === "PUT") {
      componentes = componentes.map((c) => (c.chave === um[1] ? { ...c, ...(corpo as object) } : c));
      return resposta(componentes.find((c) => c.chave === um[1]));
    }
    if (um && r.method() === "DELETE") {
      componentes = componentes.filter((c) => c.chave !== um[1]);
      return resposta(null, 204);
    }
    return undefined;
  });
  await abrir(page, "/runtimes");
  await page.getByRole("button", { name: "Componentes" }).click();
  await expect(page).toHaveURL(/#componentes$/);
  const linha = (chave: string) => page.locator(`tr[data-componente='${chave}']`);
  await expect(linha("python")).toContainText("Portal · python");
  await expect(linha("python").getByTestId("usado-por")).toHaveText("2 versões");
  await expect(linha("excel")).toContainText("Executável excel.exe");
  await expect(linha("excel")).toContainText("Manual");
  await expect(linha("excel")).toContainText("Precisa de administrador");
  // Em uso não se apaga: desativa. Fora de uso: apaga.
  await expect(linha("excel").getByRole("button", { name: "Apagar Microsoft Excel" })).toHaveCount(0);
  await expect(linha("excel").getByRole("button", { name: "Desativar Microsoft Excel" })).toBeVisible();
  await expect(linha("chrome").getByRole("button", { name: "Apagar Google Chrome" })).toBeVisible();
  await page.screenshot({ path: `${TELAS}/componentes-1440.png`, fullPage: true, animations: "disabled" });

  // Novo: a chave sai do nome; o 422 do Portal aparece na janela, sem fechar.
  await page.getByTestId("novo-componente").click();
  const form = page.getByTestId("formulario-do-componente");
  await form.getByLabel("Nome").fill("Domínio Folha");
  await expect(form.getByLabel("Chave")).toHaveValue("dominio-folha");
  await form.getByLabel("Tipo da regra 1").selectOption("programa");
  await form.getByLabel("Padrão da regra 1").fill("(?i)dominio");
  await form.getByRole("button", { name: "Acrescentar regra" }).click();
  await form.getByLabel("Tipo da regra 2").selectOption("executavel");
  await form.getByLabel("Padrão da regra 2").fill("dominio.exe");
  await form.getByLabel("Instruções").fill("Peça ao suporte da Thomson Reuters.");
  await form.getByLabel("Precisa de administrador para instalar").check();
  await page.getByTestId("salvar-componente").click();
  await expect(form.getByTestId("erro-do-componente")).toHaveText("Regra 1: a expressão regular não pode ter \"(?\" (o Agent não entende).");
  await page.screenshot({ path: `${TELAS}/componente-422-1440.png`, animations: "disabled" });
  await form.getByLabel("Padrão da regra 1").fill("^Dom[ií]nio Folha");
  await page.getByTestId("salvar-componente").click();
  await expect(page.getByTestId("formulario-do-componente")).toHaveCount(0);
  await expect(linha("dominio-folha")).toContainText("Programa instalado ^Dom[ií]nio Folha");

  // Portal instala pede o runtime; sem ele, não deixa salvar.
  await linha("excel").getByRole("button", { name: "Editar Microsoft Excel" }).click();
  await expect(form.getByLabel("Chave")).toBeDisabled();
  await form.getByLabel("Instruções").fill("Instale o Microsoft 365 (versão 2021 ou mais nova).");
  await form.getByRole("radio", { name: "Portal Biason instala" }).check();
  await expect(form.getByTestId("problema-do-componente")).toHaveText("Diga qual runtime o Portal Biason instala (ex.: python).");
  await expect(page.getByTestId("salvar-componente")).toBeDisabled();
  await form.getByRole("radio", { name: "Manual" }).check();
  await page.getByTestId("salvar-componente").click();
  await expect(page.getByTestId("formulario-do-componente")).toHaveCount(0);

  // Desativar (em uso) e apagar (fora de uso).
  await linha("excel").getByRole("button", { name: "Desativar Microsoft Excel" }).click();
  await expect(page.getByTestId("mudar-ativo")).toContainText("1 versão publicada pede este componente");
  await page.getByRole("button", { name: "Desativar", exact: true }).click();
  await expect(linha("excel")).toContainText("Desativado");
  await linha("chrome").getByRole("button", { name: "Apagar Google Chrome" }).click();
  await expect(page.getByTestId("apagar-componente")).toContainText("sai do catálogo");
  await page.getByRole("button", { name: "Apagar", exact: true }).click();
  await expect(linha("chrome")).toHaveCount(0);

  const corpoBase = { tipo: "programa", descricao: null, instalacao: "manual", runtime_chave: null, origem_oficial: null, licenca: null,
    precisa_reiniciar: false, politica_de_atualizacao: null, sistemas: ["windows"], arquiteturas: ["x64"], ativo: true };
  const novo = { ...corpoBase, chave: "dominio-folha", nome: "Domínio Folha", instrucoes: "Peça ao suporte da Thomson Reuters.", precisa_admin: true,
    regras: [{ tipo: "programa", padrao: "^Dom[ií]nio Folha" }, { tipo: "executavel", padrao: "dominio.exe" }] };
  const excel = { ...corpoBase, chave: "excel", nome: "Microsoft Excel", precisa_admin: true, regras: [{ tipo: "executavel", padrao: "excel.exe" }],
    instrucoes: "Instale o Microsoft 365 (versão 2021 ou mais nova)." };
  const escritas = pedidos.filter((p) => p.metodo !== "GET").map((p) => [p.metodo, p.caminho, p.corpo]);
  expect(escritas).toEqual([
    ["POST", "/componentes", { ...novo, regras: [{ tipo: "programa", padrao: "(?i)dominio" }, { tipo: "executavel", padrao: "dominio.exe" }] }],
    ["POST", "/componentes", novo],
    ["PUT", "/componentes/excel", excel],
    ["PUT", "/componentes/excel", { ...excel, ativo: false }],
    ["DELETE", "/componentes/chrome", null],
  ]);
  expect(erros).toEqual([]);
});

test("Runtimes › Componentes: quem só vê não cadastra nem muda", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros } = await preparar(page, (_r, caminho) => {
    if (caminho === "/componentes") return resposta([componente("excel", { nome: "Microsoft Excel", regras: [{ tipo: "executavel", padrao: "excel.exe" }] })]);
    return undefined;
  }, { role: "viewer", rbac_permissions: ["runtimes.ver", "detalhes_tecnicos.ver"] });
  await abrir(page, "/runtimes#componentes");
  await expect(page.locator("tr[data-componente='excel']")).toContainText("Executável excel.exe");
  await expect(page.getByTestId("novo-componente")).toHaveCount(0);
  await expect(page.getByRole("button", { name: /Editar Microsoft Excel|Apagar Microsoft Excel/ })).toHaveCount(0);
  expect(erros).toEqual([]);
});
