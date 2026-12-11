import { mkdirSync, readFileSync } from "node:fs";

import { expect, test, type Page, type Request } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Publicação assinada (27/11/2026). A API e a Microsoft são simuladas aqui: a "Microsoft"
 * (login.microsoftonline.invalid) só redireciona de volta, como o retorno do Portal faria, para
 * /automations/7#tecnico&assinatura=... ou /settings#publicacao&pedido=... (resultado no fragmento).
 * Sem Key Vault (30/11/2026), assina-se no PC: pedido-no-pc e assinatura são simulados aqui também.
 */

const TELAS = "test-results/telas/publicacao";
mkdirSync(TELAS, { recursive: true });
const MICROSOFT = "https://login.microsoftonline.invalid";
const SHA = "9f2c1e5b7a3d4c6e8f0a1b2c3d4e5f60718293a4b5c6d7e8f9a0b1c2d3e4f5a6";
const HASH = "4b1d9e0c2a7f6e5d4c3b2a19087f6e5d4c3b2a19087f6e5d4c3b2a19087f6e5d";

type Pedido = { metodo: string; caminho: string; corpo: unknown };

const VERSAO = (id: number, version: string, status: string, extra: Record<string, unknown> = {}) => ({
  id, automation_id: 7, version, status, runtime_id: "python-desktop", runtime_version: "3.12", entrypoint_type: "python-module",
  application_type: "source", artifact_bucket: "local", artifact_object_key: `pkg_${id}.zip`, artifact_size: 20480, artifact_sha256: SHA,
  source_commit_sha: "0123456789abcdef0123456789abcdef01234567", created_at: "2026-11-27T12:00:00Z", published_at: null,
  manifest_id: `m${id}`, package_id: `pkg_${id}`, runtime_version_id: "rtv_1", validation_errors: null, ...extra,
});

async function preparar(page: Page, { eu = { role: "admin", rbac_permissions: [] as string[] }, voltaDaMicrosoft = "",
  configurada = true, raiz = true, noPc = false, noPortal = false } = {}) {
  const erros: string[] = [];
  const pedidos: Pedido[] = [];
  let envios = 0;
  page.on("console", (m) => m.type() === "error" && !/40[0-9]|41[0-9]|422/.test(m.text()) && erros.push(m.text()));
  page.on("pageerror", (e) => erros.push(String(e)));
  await page.addInitScript(() => {
    try {
      window.localStorage.setItem("portal_token", "token-de-teste");
      window.localStorage.setItem("portal_theme", "light");
    } catch { /* about:blank: sem armazenamento */ }
  });
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  await page.route(`${MICROSOFT}/**`, (route) => route.fulfill({ status: 302, headers: { location: voltaDaMicrosoft } }));
  await page.route(`${API_DE_TESTE}/**`, async (route) => {
    const r: Request = route.request();
    const url = new URL(r.url());
    const caminho = url.pathname.replace("/api/v1", "");
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    let corpo: unknown = null;
    try { corpo = r.postData() ? JSON.parse(r.postData()!) : null; } catch { corpo = r.postData(); }
    pedidos.push({ metodo: r.method(), caminho, corpo });
    if (caminho === "/auth/me") return json({ id: 1, email: "ti@teste.invalid", name: "TI Biason", permissions: [], ...eu });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/automations/7") return json({ id: 7, name: "Integração Contábil · Folha", slug: "integracao", key: "dominio.ic",
      category_id: 1, executor_type: "agent", default_priority: "normal", timeout_seconds: 3600, max_retries: 0, is_active: true,
      status: "active", description: "Integração contábil da folha." });
    if (caminho === "/painel") return json({ gerado_em: new Date().toISOString(), central: false, maquinas: [], aguardando: { fila: [], perdidos: [] },
      fila: { esperando: 0, perdidos: 0, termina_em: null, sem_previsao: 0 }, execucoes: [] });
    if (caminho === "/fila") return json({ gerado_em: new Date().toISOString(), jobs: [], perdidos: [], maquinas: [] });
    if (caminho === "/automations/7/versions") return json([VERSAO(12, "2.1.0", "draft"), VERSAO(11, "2.0.0", "published"),
      VERSAO(10, "1.9.0", "deprecated")]);
    if (caminho === "/publicacao/assinar-no-portal" && r.method() === "POST") {
      const { senha } = corpo as { senha: string };
      if (senha !== "senha certa da chave de conteúdo") return json({ erro: "Senha incorreta.", codigo: "SENHA_INCORRETA" }, 422);
      return json({ key_id: "c0ffee00c0ffee00", assinadas: 1, recusadas: 0, versoes: [{ versao_id: 12, situacao: "assinada" }] });
    }
    if (caminho === "/publicacao/automacoes/7") return json({ configurada, assinar_no_pc: noPc, assinar_no_portal: noPortal, raiz_criada: raiz, declaracao_valida: raiz,
      declaracao_codigo: null, pode_publicar: true, versoes: {
        12: { estado: "aguardando", pode_assinar: true, assinada_em: null, key_id: null, hash_do_manifesto: null },
        11: { estado: "assinada", pode_assinar: false, assinada_em: "2026-11-27T13:00:00Z", key_id: "a1b2c3d4e5f60718", hash_do_manifesto: HASH },
        10: { estado: "sem_assinatura", pode_assinar: false, assinada_em: null, key_id: null, hash_do_manifesto: null } } });
    if (caminho === "/publicacao/versoes/12/pedido") return json({
      pedido: "pas_1", expira_em: new Date(Date.now() + 600_000).toISOString(), versao_id: 12, automacao: "Integração Contábil · Folha",
      tipo: "automacao", chave: "dominio.ic", versao: "2.1.0", versao_minima: "0.0.0", publicado_em: "2026-11-27T14:00:00Z",
      commit: "0123456789abcdef0123456789abcdef01234567", pacote: { sha256: SHA, tamanho: 20480 }, arquivos: 14, hash_do_manifesto: HASH,
      chave_do_cofre: "chave-conteudo", chaves_declaradas: ["c0ffee00c0ffee00"], declaracao: 2,
      manifesto: { formato: "biason-release/1", tipo: "automacao", chave: "dominio.ic", versao: "2.1.0" } }, 201);
    if (caminho === "/publicacao/versoes/12/assinar") return json({ url: `${MICROSOFT}/tenant/oauth2/v2.0/authorize?state=st&prompt=login` });
    if (caminho === "/publicacao/versoes/12/pedido-no-pc") {
      const manifesto = { formato: "biason-release/1", tipo: "automacao", chave: "dominio.ic", versao: "2.1.0",
        entrada: { modo: "tela", tipo: "python-module", modulo: "dominio_folha.cli" } };
      return json({
        pedido: "pas_2", expira_em: new Date(Date.now() + 86_400_000).toISOString(), versao_id: 12, automacao: "Integração Contábil · Folha",
        tipo: "automacao", chave: "dominio.ic", versao: "2.1.0", versao_minima: "0.0.0", publicado_em: "2026-11-30T14:00:00Z",
        commit: "0123456789abcdef0123456789abcdef01234567", pacote: { sha256: SHA, tamanho: 20480 }, arquivos: 14,
        entrada: manifesto.entrada, hash_do_manifesto: HASH, chave_do_cofre: "", chaves_declaradas: ["c0ffee00c0ffee00"], declaracao: 2,
        manifesto, documento: { formato: "biason-pedido-de-assinatura/1", pedido: "pas_2", versao_id: 12, automacao: "Integração Contábil · Folha",
          hash_do_manifesto: HASH, manifesto } }, 201);
    }
    if (caminho === "/publicacao/versoes/12/assinatura" && r.method() === "POST") {
      envios += 1;
      if (envios === 1) {
        return json({ erro: "O manifesto assinado enviado não confere. Nada foi gravado. (a chave que assinou não é de conteúdo)",
          codigo: "PAPEL_ERRADO", motivo: "envelope_invalido" }, 422);
      }
      return json({ situacao: "assinada", automation_id: 7, versao_id: 12, key_id: "c0ffee00c0ffee00", hash_do_manifesto: HASH }, 201);
    }
    if (caminho === "/publicacao/situacao") return json({
      segredos: configurada
        ? { login: { ligado: true, vence_em: "2028-11-30", dias_restantes: 731, data_invalida: false },
            publicacao: { ligado: true, vence_em: "2026-12-20", dias_restantes: 20, data_invalida: false } }
        : { login: { ligado: false, vence_em: null, dias_restantes: null, data_invalida: true },
            publicacao: { ligado: false, vence_em: null, dias_restantes: null, data_invalida: false } },
      configurada, faltando: configurada ? [] : ["MICROSOFT_PUBLICACAO_CLIENT_ID", "PUBLICACAO_KEYVAULT_URL"],
      cofre: configurada ? "https://cofre-biason.vault.azure.net" : null, chaves_do_cofre: { agent: "agent-p256", conteudo: "conteudo-p256" },
      raiz: { criada: raiz, key_id: raiz ? "9d8c7b6a5f4e3d2c" : null },
      declaracao: raiz ? { sequencia: 2, emitida_em: "2026-11-20T12:00:00Z", valida_ate: "2027-11-20T12:00:00Z", dias_restantes: 358, valida: true,
        codigo: null, detalhe: null, chaves: [{ key_id: "aa11bb22cc33dd44", papel: "agent" }, { key_id: "c0ffee00c0ffee00", papel: "conteudo" }],
        enviada_em: "2026-11-20T12:05:00Z" } : null,
      declaracoes: raiz ? [{ sequencia: 2, emitida_em: "2026-11-20T12:00:00Z", valida_ate: "2027-11-20T12:00:00Z", enviada_em: "2026-11-20T12:05:00Z",
        enviada_por: "Ana Lima", chaves: [] }] : [],
      pedidos_de_declaracao: [{ id: "pdd_0", sequencia: 2, criado_em: "2026-11-20T11:50:00Z", criado_por: "Ana Lima", chaves: [] }],
      assinaturas: [
        { quando: "2026-11-27T13:00:00Z", automation_id: 7, automacao: "Integração Contábil · Folha", versao_id: 11, versao: "2.0.0",
          resultado: "assinada", motivo: null, codigo: null, key_id: "c0ffee00c0ffee00", hash_do_manifesto: HASH, quem: "Ana Lima" },
        { quando: "2026-11-27T12:40:00Z", automation_id: 7, automacao: "Integração Contábil · Folha", versao_id: 11, versao: "2.0.0",
          resultado: "recusada", motivo: "conta_errada", codigo: null, key_id: null, hash_do_manifesto: HASH, quem: "Ana Lima" }] });
    if (caminho === "/publicacao/declaracao/preparar") return json({ url: `${MICROSOFT}/tenant/oauth2/v2.0/authorize?state=st2&prompt=login` });
    if (caminho.startsWith("/publicacao/declaracao/pedidos/")) {
      return route.fulfill({ status: 200, contentType: "application/json", headers: { "content-disposition": 'attachment; filename="pedido-de-declaracao.json"' },
        body: JSON.stringify({ formato: "biason-pedido-de-chaves/1", sequencia: 3 }) });
    }
    if (caminho === "/publicacao/declaracao" && r.method() === "POST") return json({ situacao: "recebida", sequencia: 3, valida_ate: "2027-11-27T12:00:00Z" }, 201);
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    if (caminho === "/notificacoes/preferencias") return json({ tipos: [], fila_minutos: 30, email: { situacao: "desligado" } });
    if (caminho === "/auth/opcoes") return json({ microsoft: false });
    return json([]);
  });
  return { erros, pedidos };
}

async function abrir(page: Page, rota: string) {
  await page.goto(rota);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

test("Automações › Técnico: estado da assinatura e Assinar e publicar mostra antes o que será assinado", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  const { erros, pedidos } = await preparar(page, { voltaDaMicrosoft: `${baseURL}/automations/7#tecnico&assinatura=assinada&versao=12` });
  await abrir(page, "/automations/7#tecnico");
  const versoes = page.getByTestId("tecnico-versoes");
  await expect(versoes).toContainText("Aguardando assinatura");
  await expect(versoes).toContainText("Publicada (assinada)");
  await expect(versoes).toContainText("Sem assinatura");
  await expect(versoes.getByTestId("assinar-e-publicar")).toHaveCount(1);  // só a que aguarda
  await expect(versoes.getByRole("button", { name: "Publicar", exact: true })).toHaveCount(0);  // assinar substitui o Publicar
  await page.screenshot({ path: `${TELAS}/versoes-com-assinatura-1920.png`, fullPage: true, animations: "disabled" });

  await versoes.getByTestId("assinar-e-publicar").click();
  const previa = page.getByTestId("o-que-sera-assinado");
  for (const texto of ["Automação", "dominio.ic", "v2.1.0", "0123456789abcdef0123456789abcdef01234567", "14 arquivo(s)", "chave-conteudo",
    "declaração nº 2"]) {
    await expect(previa).toContainText(texto);
  }
  await expect(previa.getByTestId("sha-do-pacote")).toHaveText(SHA);
  await expect(previa.getByTestId("hash-do-manifesto")).toHaveText(HASH);
  await page.screenshot({ path: `${TELAS}/o-que-sera-assinado-1920.png`, animations: "disabled" });
  // Nada foi à Microsoft antes de a pessoa confirmar.
  expect(pedidos.some((p) => p.caminho === "/publicacao/versoes/12/assinar")).toBe(false);

  await page.getByTestId("ir-assinar").click();
  await expect(page).toHaveURL(/\/automations\/7#tecnico$/);  // o resultado sai do endereço
  await expect(page.getByText("Versão assinada e publicada")).toBeVisible();
  const assinar = pedidos.find((p) => p.caminho === "/publicacao/versoes/12/assinar");
  expect(assinar?.corpo).toEqual({ pedido: "pas_1", maquinas: [], revisado: false });
  expect(pedidos.findIndex((p) => p.caminho === "/publicacao/versoes/12/pedido"))
    .toBeLessThan(pedidos.findIndex((p) => p.caminho === "/publicacao/versoes/12/assinar"));
  expect(erros).toEqual([]);
});

test("Automações › Técnico: assinatura recusada mostra o motivo; sem a publicação configurada, fica o Publicar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros } = await preparar(page);
  await abrir(page, "/automations/7#tecnico&assinatura=recusada&motivo=conta_errada&versao=12");
  const recusa = page.getByTestId("assinatura-recusada");
  await expect(recusa).toContainText("Esta conta Microsoft não é a conta de publicação");
  await expect(page).toHaveURL(/\/automations\/7#tecnico$/);
  await page.screenshot({ path: `${TELAS}/assinatura-recusada-1440.png`, animations: "disabled" });
  await page.goto("about:blank");
  await abrir(page, "/automations/7#tecnico&assinatura=recusada&motivo=assinatura_invalida&codigo=ASSINATURA_INVALIDA&versao=12");
  await expect(page.getByTestId("assinatura-recusada")).toContainText("não confere com a chave declarada. Nada foi gravado. (ASSINATURA_INVALIDA)");
  expect(erros).toEqual([]);

  const outra = await page.context().newPage();
  const desligada = await preparar(outra, { configurada: false });
  await outra.setViewportSize({ width: 1440, height: 900 });
  await abrir(outra, "/automations/7#tecnico");
  const versoes = outra.getByTestId("tecnico-versoes");
  await expect(versoes).toContainText("Aguardando assinatura");
  await expect(versoes.getByTestId("assinar-e-publicar")).toHaveCount(0);
  await expect(versoes.getByRole("button", { name: "Publicar", exact: true })).toHaveCount(1);
  expect(desligada.erros).toEqual([]);
});

test("Automações › Técnico: sem Key Vault, assinar no PC em três passos (baixar pedido, comando, enviar assinatura)", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  const { erros, pedidos } = await preparar(page, { configurada: false, noPc: true });
  await abrir(page, "/automations/7#tecnico");
  const versoes = page.getByTestId("tecnico-versoes");
  await expect(versoes.getByTestId("assinar-e-publicar")).toHaveCount(1);
  await expect(versoes.getByRole("button", { name: "Publicar", exact: true })).toHaveCount(0);

  await versoes.getByTestId("assinar-e-publicar").click();
  const previa = page.getByTestId("o-que-sera-assinado");
  await expect(previa.getByTestId("hash-do-manifesto")).toHaveText(HASH);
  await expect(previa.getByTestId("entrada")).toHaveText("python-module dominio_folha.cli (tela)");
  await expect(previa).toContainText("Chave de conteúdo");
  await expect(previa).not.toContainText("Key Vault");
  await expect(page.getByTestId("ir-assinar")).toHaveCount(0);  // nada de login Microsoft
  const passos = page.getByTestId("assinar-no-pc");
  await expect(passos.getByTestId("comando-de-assinar")).toHaveText(
    "python tools\\publicacao\\publicacao.py assinar-automacao --pedido pedido-de-assinatura.json --saida manifesto-assinado.json");
  await page.screenshot({ path: `${TELAS}/assinar-no-pc-1920.png`, animations: "disabled" });

  // 1. Baixar pedido: o documento que o Portal preparou, como arquivo.
  const download = page.waitForEvent("download");
  await passos.getByTestId("baixar-pedido").click();
  const baixado = await download;
  expect(baixado.suggestedFilename()).toBe("pedido-de-assinatura.json");
  const conteudo = JSON.parse(readFileSync(await baixado.path(), "utf-8"));
  expect(conteudo).toMatchObject({ formato: "biason-pedido-de-assinatura/1", pedido: "pas_2", hash_do_manifesto: HASH });

  // 3. Enviar assinatura: recusada mostra o motivo; a segunda publica e fecha.
  const assinado = { name: "manifesto-assinado.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({ manifesto: conteudo.manifesto, assinaturas: [] })) };
  await passos.getByTestId("arquivo-da-assinatura").setInputFiles(assinado);
  await expect(previa.getByRole("alert")).toContainText("a chave que assinou não é de conteúdo");
  await page.screenshot({ path: `${TELAS}/assinar-no-pc-recusada-1920.png`, animations: "disabled" });
  await passos.getByTestId("arquivo-da-assinatura").setInputFiles(assinado);
  await expect(page.getByText("Versão assinada e publicada")).toBeVisible();
  await expect(page.getByTestId("o-que-sera-assinado")).toHaveCount(0);
  const envios = pedidos.filter((p) => p.caminho === "/publicacao/versoes/12/assinatura" && p.metodo === "POST");
  expect(envios).toHaveLength(2);
  expect(String(envios[1].corpo)).toContain('filename="manifesto-assinado.json"');
  expect(pedidos.some((p) => p.caminho === "/publicacao/versoes/12/pedido" || p.caminho === "/publicacao/versoes/12/assinar")).toBe(false);
  expect(erros).toEqual([]);
});

test("Automações › Técnico: com a chave no Portal, assinar pede só a senha e assina o pedido mostrado", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page, { configurada: false, noPc: true, noPortal: true });
  await abrir(page, "/automations/7#tecnico");
  const versoes = page.getByTestId("tecnico-versoes");
  await versoes.getByTestId("assinar-e-publicar").click();
  const previa = page.getByTestId("o-que-sera-assinado");
  await expect(previa.getByTestId("hash-do-manifesto")).toHaveText(HASH);
  await expect(previa).toContainText("Chave de conteúdo");
  await expect(page.getByTestId("assinar-no-pc")).toHaveCount(0);  // nada de baixar pedido nem de terminal
  await expect(page.getByTestId("ir-assinar")).toHaveCount(0);  // nada de Microsoft
  const senha = page.getByTestId("senha-da-chave").getByLabel("Senha da chave de conteúdo");
  await expect(senha).toHaveAttribute("type", "password");
  await expect(page.getByTestId("assinar-no-portal")).toBeDisabled();
  await page.screenshot({ path: `${TELAS}/assinar-no-portal-1440.png`, animations: "disabled" });

  // Senha errada: o motivo do Portal, e o campo volta vazio.
  await senha.fill("senha errada");
  await page.getByTestId("assinar-no-portal").click();
  await expect(previa.getByRole("alert")).toHaveText("Senha incorreta.");
  await expect(senha).toHaveValue("");

  // A certa (Enter também assina): o pedido mostrado vai junto, para o hash conferido ser o assinado.
  await senha.fill("senha certa da chave de conteúdo");
  await senha.press("Enter");
  await expect(page.getByText("Versão assinada e publicada")).toBeVisible();
  await expect(page.getByTestId("o-que-sera-assinado")).toHaveCount(0);
  const assinaturas = pedidos.filter((p) => p.caminho === "/publicacao/assinar-no-portal");
  expect(assinaturas.map((p) => p.corpo)).toEqual([
    { versoes: [12], senha: "senha errada", pedidos: { 12: "pas_2" } },
    { versoes: [12], senha: "senha certa da chave de conteúdo", pedidos: { 12: "pas_2" } }]);
  expect(pedidos.some((p) => p.caminho.startsWith("/publicacao/versoes/12/assina"))).toBe(false);
  expect(erros).toEqual([]);
});

test("Configurações › Publicação: o que vence, preparar a declaração e enviar a assinada", async ({ page, baseURL }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  const { erros, pedidos } = await preparar(page, { voltaDaMicrosoft: `${baseURL}/settings#publicacao&pedido=pdd_1` });
  await abrir(page, "/settings#publicacao");
  const vencimentos = page.getByTestId("vencimentos");
  await expect(vencimentos.getByTestId("vence-login")).toContainText("vence em 30/11/2028");
  await expect(vencimentos.getByTestId("vence-login")).toContainText("Em dia: faltam 731 dias");
  await expect(vencimentos.getByTestId("vence-publicacao")).toContainText("vence em 20/12/2026");
  await expect(vencimentos.getByTestId("vence-publicacao")).toContainText("Renovar: faltam 20 dias");
  await expect(vencimentos.getByTestId("vence-declaracao")).toContainText("vence em 20/11/2027");
  await expect(vencimentos.getByTestId("vence-declaracao")).toContainText("Em dia: faltam 358 dias");
  await expect(page.getByTestId("publicacao-desligada")).toHaveCount(0);
  // declaração em dia: o passo a passo fica fechado até pedir
  await expect(page.getByTestId("preparar-declaracao")).toBeHidden();
  await page.screenshot({ path: `${TELAS}/configuracoes-publicacao-1920.png`, fullPage: true, animations: "disabled" });

  await page.getByText("Como renovar a declaração das chaves").click();
  await page.getByTestId("preparar-declaracao").click();
  await expect(page.getByTestId("pedido-pronto")).toBeVisible();
  await expect(page).toHaveURL(/\/settings#publicacao$/);
  const download = page.waitForEvent("download");
  await page.getByTestId("pedido-pronto").getByRole("button", { name: /Baixar/ }).click();
  expect((await download).suggestedFilename()).toBe("pedido-de-declaracao.json");
  expect(pedidos.some((p) => p.caminho === "/publicacao/declaracao/pedidos/pdd_1")).toBe(true);

  await page.getByTestId("arquivo-da-declaracao").setInputFiles({ name: "declaracao.json", mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify({ declaracao: { sequencia: 3 }, assinatura: {} })) });
  await expect(page.getByText("Declaração nº 3 valendo")).toBeVisible();
  const enviada = pedidos.find((p) => p.caminho === "/publicacao/declaracao" && p.metodo === "POST");
  expect(String(enviada?.corpo)).toContain('filename="declaracao.json"');
  expect(erros).toEqual([]);
});

test("Configurações › Publicação: raiz não criada e .env incompleto; só o administrador vê a aba", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const { erros } = await preparar(page, { configurada: false, raiz: false });
  await abrir(page, "/settings#publicacao");
  const aviso = page.getByTestId("publicacao-desligada");
  await expect(aviso).toContainText("Falta no .env: MICROSOFT_PUBLICACAO_CLIENT_ID, PUBLICACAO_KEYVAULT_URL");
  await expect(aviso).toContainText("Raiz de confiança não criada");
  await expect(page.getByTestId("vence-login")).toContainText("MICROSOFT_LOGIN_SEGREDO_VENCE_EM fora do formato AAAA-MM-DD");
  await expect(page.getByTestId("vence-publicacao")).toContainText("Desligado");
  await expect(page.getByTestId("vence-declaracao")).toContainText("Nenhuma enviada");
  await page.getByText("Como renovar a declaração das chaves").click();
  await expect(page.getByTestId("preparar-declaracao")).toBeDisabled();
  await page.screenshot({ path: `${TELAS}/publicacao-sem-raiz-1440.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);

  const operador = await page.context().newPage();
  const visto = await preparar(operador, { eu: { role: "operator", rbac_permissions: ["automacoes.ver"] } });
  await operador.setViewportSize({ width: 1440, height: 900 });
  await abrir(operador, "/settings#publicacao");
  await expect(operador.getByRole("button", { name: "Menu e atalhos" })).toBeVisible();
  await expect(operador.getByRole("button", { name: "Publicação" })).toHaveCount(0);
  await expect(operador.getByTestId("publicacao")).toHaveCount(0);
  expect(visto.pedidos.some((p) => p.caminho === "/publicacao/situacao")).toBe(false);
  expect(visto.erros).toEqual([]);
});
