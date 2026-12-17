import { mkdirSync } from "node:fs";

import { expect, test, type Page, type Request } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Agent 0.5.0 (ADR-068) — Runtimes › Python das máquinas. A API é simulada aqui: o problema de uma automação pedir um
 * Python que não está pronto, preparar a versão do arquivo oficial, assinar com a senha (errada e certa), quem usa
 * (validado na máquina), descontinuar com o aviso de uso e reativar; e quem só vê.
 */

const TELAS = "test-results/telas/python-das-maquinas";
mkdirSync(TELAS, { recursive: true });

type Pedido = { metodo: string; caminho: string; corpo: unknown };
type Resposta = { status: number; corpo: unknown };
type Rota = (r: Request, caminho: string, corpo: unknown) => Resposta | undefined;

const SENHA_CERTA = "senha certa da chave de conteúdo";
const resposta = (corpo: unknown, status = 200): Resposta => ({ status, corpo });

async function preparar(page: Page, rotas: Rota, eu: Record<string, unknown> = { role: "admin", rbac_permissions: [] }) {
  const erros: string[] = [];
  const pedidos: Pedido[] = [];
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
    const caminho = new URL(r.url()).pathname.replace("/api/v1", "");
    let corpo: unknown = null;
    try { corpo = r.postData() ? JSON.parse(r.postData()!) : null; } catch { corpo = r.postData(); }
    pedidos.push({ metodo: r.method(), caminho, corpo });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    const daRota = rotas(r, caminho, corpo);
    if (daRota !== undefined) return json(daRota.corpo, daRota.status);
    if (caminho === "/auth/me") return json({ id: 1, email: "ti@teste.invalid", name: "TI Biason", permissions: [], ...eu });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    if (caminho === "/auth/opcoes") return json({ microsoft: false });
    return json([]);
  });
  return { erros, pedidos };
}

const EXPLICADO = { codigo: "RUNTIME_UNAVAILABLE", titulo: "O Python pedido não está disponível",
  o_que_fazer: "Prepare e assine a versão em Runtimes › Python das máquinas.", quem_resolve: "ti", tenta_de_novo: false };
const USO = {
  automacoes: [{ automation_id: 23, nome: "Integração Contábil · Folha", versao: "0.3.3" }],
  maquinas: [{ machine_id: "mch_1", nome: "MAQ65", automacao: "Integração Contábil · Folha", versao: "0.3.3", situacao: "disponivel",
    codigo: null, quando: "2026-12-11T11:26:27Z" }],
};
const versao = (v: string, situacao: string, extra: Record<string, unknown> = {}) => ({
  chave: "python", versao: v, situacao, recusa: null, detalhe: null, erro_explicado: null, tamanho: 19_800_000, sha256: "ab".repeat(32),
  arquivos: 1873, key_id: null, assinado_em: null, preparo: null, descontinuado: null, automacoes: [], maquinas: [], ...extra });

test("Runtimes › Python das máquinas: o problema, preparar, assinar com a senha, quem usa, descontinuar e reativar", async ({ page }) => {
  let estado: "nada" | "preparado" | "pronto" | "descontinuado" = "nada";
  const lista = () => ({
    pasta: "C:/runtimes", assinar_no_portal: true,
    problemas: estado === "pronto" ? [] : [{ codigo: "RUNTIME_UNAVAILABLE", python: "3.12.10", erro_explicado: EXPLICADO,
      mensagem: `O Python 3.12.10 ${estado === "nada" ? "não existe na área Runtimes" : estado === "preparado"
        ? "está preparado mas ainda não foi assinado" : "foi descontinuado"}, mas 1 versão(ões) de automação distribuída(s) precisa(m) dele.`,
      automacoes: USO.automacoes, maquinas: ["MAQ65"] }],
    versoes: estado === "nada" ? [] : [estado === "preparado"
      ? versao("3.12.10", "aguardando_assinatura", { ...USO, preparo: { preparado_em: "2026-12-11T12:00:00Z", preparado_por: "ti@teste.invalid",
        origem: { arquivo: "cpython-3.12.10+20250409-x86_64-pc-windows-msvc-install_only.tar.gz", sha256: "cd".repeat(32), tamanho: 41_000_000 } } })
      : versao("3.12.10", estado, { ...USO, key_id: "k".repeat(16), assinado_em: "2026-12-11T12:05:00Z",
        descontinuado: estado === "descontinuado" ? { em: "2026-12-11T12:10:00Z", por: "ti@teste.invalid", motivo: "trocado pelo 3.12.11" } : null })],
  });
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    if (caminho === "/runtimes/python-das-maquinas" && r.method() === "GET") return resposta(lista());
    if (caminho === "/runtimes/python-das-maquinas/preparar") {
      estado = "preparado";
      return resposta(versao("3.12.10", "aguardando_assinatura"), 201);
    }
    if (caminho === "/runtimes/python-das-maquinas/3.12.10/assinar") {
      if ((corpo as { senha?: string }).senha !== SENHA_CERTA) return resposta({ erro: "Senha incorreta.", codigo: "SENHA_INCORRETA" }, 422);
      estado = "pronto";
      return resposta(versao("3.12.10", "pronto"));
    }
    if (caminho === "/runtimes/python-das-maquinas/3.12.10/descontinuar") {
      estado = "descontinuado";
      return resposta(versao("3.12.10", "descontinuado"));
    }
    if (caminho === "/runtimes/python-das-maquinas/3.12.10/reativar") {
      estado = "pronto";
      return resposta(versao("3.12.10", "pronto"));
    }
    return undefined;
  });

  await page.goto("/runtimes#python");
  const tela = page.getByTestId("python-das-maquinas");
  const problemas = tela.getByTestId("problemas-do-python");
  await expect(problemas).toContainText("O Python 3.12.10 não existe na área Runtimes");
  await expect(problemas).toContainText("Integração Contábil · Folha v0.3.3 · Máquinas: MAQ65");
  await expect(problemas.getByTestId("o-que-fazer")).toContainText("Prepare e assine a versão");

  // preparar: a versão é conferida antes de enviar
  await tela.getByTestId("preparar-python").click();
  const enviar = page.getByTestId("enviar-preparo");
  await page.getByTestId("versao-do-python").fill("3.12");
  await page.getByTestId("arquivo-do-python").setInputFiles({ name: "cpython-3.12.10+20250409-x86_64-pc-windows-msvc-install_only.tar.gz",
    mimeType: "application/gzip", buffer: Buffer.from("conteudo de teste") });
  await expect(enviar).toBeDisabled();
  await page.getByTestId("versao-do-python").fill("3.12.10");
  await enviar.click();
  const cartao = tela.locator('[data-python="3.12.10"]');
  await expect(cartao.getByTestId("situacao-do-python")).toHaveText("Aguardando assinatura");
  await expect(cartao.getByTestId("sha-do-arquivo")).toContainText("cd".repeat(32));
  await expect(problemas).toContainText("está preparado mas ainda não foi assinado");
  await page.screenshot({ path: `${TELAS}/aguardando-assinatura.png`, fullPage: true });

  // assinar: senha errada mostra o motivo e limpa o campo; a certa deixa pronto
  await cartao.getByTestId("assinar-python").click();
  await page.getByTestId("senha-do-python").fill("errada");
  await page.getByTestId("confirmar-assinatura-python").click();
  await expect(page.getByTestId("erro-da-assinatura-python")).toHaveText("Senha incorreta.");
  await expect(page.getByTestId("senha-do-python")).toHaveValue("");
  await page.getByTestId("senha-do-python").fill(SENHA_CERTA);
  await page.getByTestId("confirmar-assinatura-python").click();
  await expect(cartao.getByTestId("situacao-do-python")).toHaveText("Pronto para as máquinas");
  await expect(problemas).toHaveCount(0);
  await expect(cartao).toContainText("Validado em 1 máquina");
  await expect(cartao.getByTestId("maquinas-do-python")).toContainText("MAQ65Validado na máquinaIntegração Contábil · Folha v0.3.3");
  await page.screenshot({ path: `${TELAS}/pronto.png`, fullPage: true });

  // descontinuar avisa quem usa; reativar volta
  await cartao.getByTestId("descontinuar-python").click();
  await expect(page.getByTestId("aviso-em-uso")).toContainText("1 versão de automação usa este Python");
  await page.getByPlaceholder("Ex.: trocado pelo 3.12.11").fill("trocado pelo 3.12.11");
  await page.getByTestId("confirmar-descontinuar").click();
  await expect(cartao.getByTestId("situacao-do-python")).toHaveText("Descontinuado");
  await expect(cartao).toContainText("trocado pelo 3.12.11");
  await cartao.getByTestId("reativar-python").click();
  await expect(cartao.getByTestId("situacao-do-python")).toHaveText("Pronto para as máquinas");

  const corpos = pedidos.filter((p) => p.metodo === "POST").map((p) => [p.caminho, p.corpo]);
  expect(corpos.map(([c]) => c)).toEqual([
    "/runtimes/python-das-maquinas/preparar", "/runtimes/python-das-maquinas/3.12.10/assinar",
    "/runtimes/python-das-maquinas/3.12.10/assinar", "/runtimes/python-das-maquinas/3.12.10/descontinuar",
    "/runtimes/python-das-maquinas/3.12.10/reativar"]);
  expect(corpos[3][1]).toEqual({ motivo: "trocado pelo 3.12.11" });
  expect(erros).toEqual([]);
});

test("Runtimes › Python das máquinas: quem só vê não prepara nem assina; a versão recusada mostra o motivo e o que fazer", async ({ page }) => {
  await preparar(page, (r, caminho) => {
    if (caminho === "/runtimes/python-das-maquinas") return resposta({ pasta: "C:/runtimes", assinar_no_portal: false, problemas: [],
      versoes: [versao("3.12.11", "aguardando_assinatura"), versao("3.12.10", "recusado", { recusa: "ASSINATURA_INVALIDA",
        detalhe: "a assinatura não confere", erro_explicado: { codigo: "ASSINATURA_INVALIDA", titulo: "Assinatura inválida",
          o_que_fazer: "Prepare e assine de novo.", quem_resolve: "ti", tenta_de_novo: false } })] });
    return undefined;
  }, { role: "operador", rbac_permissions: ["runtimes.ver", "detalhes_tecnicos.ver"] });
  await page.goto("/runtimes#python");
  const tela = page.getByTestId("python-das-maquinas");
  await expect(tela.locator('[data-python="3.12.10"]').getByTestId("recusa-do-python")).toContainText("a assinatura não confere (ASSINATURA_INVALIDA)");
  await expect(tela.getByTestId("preparar-python")).toHaveCount(0);
  await expect(tela.getByTestId("assinar-python")).toHaveCount(0);
});
