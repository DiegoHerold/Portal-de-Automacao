import { mkdirSync } from "node:fs";

import { expect, test, type Page } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * ENV da automação (22/12/2026, ADR-093): toda linha tem o campo. O GOB pede o segredo "gob" e declara GOB_USUARIO e
 * GOB_SENHA vindos dele. A pessoa troca a senha por um valor digitado (vale no lugar do gob.senha), vê de novo o valor
 * salvo pelo olho e, no usuário, digita "\" e escolhe um campo de outro segredo: o campo mostra só o nome.
 */

const TELAS = "test-results/telas/env-valor-ou-segredo";
mkdirSync(TELAS, { recursive: true });

const PROPRIO = "ambiente.gob-parcelamentos";
type Pedido = { metodo: string; caminho: string; corpo: unknown };
type Fonte = { tipo: "valor" } | { tipo: "segredo"; segredo: string; campo: string };

const variavel = (nome: string, campo: string, fonte: Fonte | undefined) => {
  const base = { nome, sensivel: true, obrigatorio: true, usar: true, descricao: `${nome} do GOB.`, origem: "analise", na_execucao: true,
    declarada: true, escopo: "geral" };
  if (fonte?.tipo === "valor") return { ...base, segredo: PROPRIO, campo: `gob_${campo}`, fonte: "valor", substitui: { segredo: "gob", campo } };
  if (fonte?.tipo === "segredo") return { ...base, segredo: fonte.segredo, campo: fonte.campo, fonte: "segredo",
    substitui: fonte.segredo === "gob" ? null : { segredo: "gob", campo } };
  return { ...base, segredo: "gob", campo, fonte: "segredo", substitui: null };
};

function montar(fontes: Record<string, Fonte>, digitados: string[]) {
  const variaveis = [variavel("GOB_USUARIO", "usuario", fontes.GOB_USUARIO), variavel("GOB_SENHA", "senha", fontes.GOB_SENHA)];
  const proprias = variaveis.filter((v) => v.segredo === PROPRIO);
  const outros = [...new Set(variaveis.filter((v) => v.segredo !== PROPRIO && v.segredo !== "gob").map((v) => v.segredo))];
  const segredos = [
    ...(proprias.length ? [{ chave: PROPRIO, nome: "Ambiente de gob-parcelamentos", proprio: true, usar: true, obrigatorio: true, declarado: false,
      campos: proprias.map((v) => ({ nome: v.campo, oculto: true })) }] : []),
    { chave: "gob", nome: "Gob", proprio: false, usar: true, obrigatorio: true, declarado: true,
      campos: [{ nome: "usuario", oculto: true }, { nome: "senha", oculto: true }] },
    ...outros.map((chave) => ({ chave, nome: chave, proprio: false, usar: true, obrigatorio: true, declarado: false,
      campos: variaveis.filter((v) => v.segredo === chave).map((v) => ({ nome: v.campo, oculto: true })) })),
  ];
  const situacao = (existe: boolean, comValor: string[]) => ({ existe, ligado: existe, ativo: existe, vencido: false, com_valor: comValor,
    versao: existe ? 1 : null, visiveis: {} });
  return {
    automacao: { id: 9, nome: "GOB Parcelamentos" }, versao: { id: 40, versao: "0.2.0" }, analisada: true, erro_da_analise: null,
    python: { exata: "3.12.10" }, execucao: { modo: "tela" }, programas: [], acessos: [],
    plano: { formato: "biason-variaveis/1", variaveis, segredos, divergencias: [] },
    segredos: { [PROPRIO]: situacao(digitados.length > 0, digitados), gob: situacao(false, []),
      ...Object.fromEntries(outros.map((c) => [c, situacao(true, ["usuario", "senha"])])) },
    faltando: [], pronto: true, maquinas: [], decisoes: { variaveis: Object.fromEntries(Object.entries(fontes).map(([n, f]) => [n, { usar: true, fonte: f }])) },
  };
}

async function preparar(page: Page) {
  const pedidos: Pedido[] = [];
  const erros: string[] = [];
  let fontes: Record<string, Fonte> = {};
  let digitados: string[] = [];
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
    const corpo = r.postData() ? JSON.parse(r.postData()!) : null;
    pedidos.push({ metodo: r.method(), caminho, corpo });
    const json = (b: unknown, status = 200) => route.fulfill({ status, contentType: "application/json", body: JSON.stringify(b) });
    if (caminho === "/auth/me") return json({ id: 1, email: "ti@teste.invalid", name: "TI", role: "admin", permissions: [], rbac_permissions: [] });
    if (caminho.endsWith("/avisos")) return route.fulfill({ status: 200, contentType: "text/event-stream", body: "event: pronto\ndata: {}\n\n" });
    if (caminho === "/automations/9") return json({ id: 9, name: "GOB Parcelamentos", slug: "gob-parcelamentos", status: "active", description: null });
    if (caminho === "/publicacao/automacoes/9") return json({ configurada: false, raiz_criada: true, declaracao_valida: true, declaracao_codigo: null,
      pode_publicar: true, versoes: {} });
    if (caminho === "/segredos") return json({ segredos: [
      { id: "s1", chave: "gob2", nome: "GOB da filial", descricao: null, situacao: "active", versao: 1, versao_criada_em: null, expira_em: null,
        vencido: false, atualizado_em: null, automacoes: [], ultimo_uso: null,
        campos: [{ nome: "usuario", oculto: false, valor: "joao" }, { nome: "senha", oculto: true, valor: null }] },
      { id: "s2", chave: "ambiente.outra", nome: "Ambiente de outra", descricao: null, situacao: "active", versao: 1, versao_criada_em: null,
        expira_em: null, vencido: false, atualizado_em: null, automacoes: [], ultimo_uso: null, campos: [{ nome: "x", oculto: false, valor: "1" }] },
    ] });
    if (caminho === "/automations/9/requisitos/revelar") return json({ valor: "S3nh@-digitada" });
    if (caminho === "/automations/9/requisitos" && r.method() === "PUT") {
      if (corpo?.decisoes?.variaveis) {
        fontes = Object.fromEntries(Object.entries(corpo.decisoes.variaveis as Record<string, { fonte: Fonte }>).map(([n, d]) => [n, d.fonte]));
      }
      if (corpo?.valores?.[PROPRIO]) digitados = [...new Set([...digitados, ...Object.keys(corpo.valores[PROPRIO])])];
      return json(montar(fontes, digitados));
    }
    if (caminho === "/automations/9/requisitos") return json(montar(fontes, digitados));
    return json([]);
  });
  return { pedidos, erros };
}

test("ENV: digitar no lugar do segredo pedido, ver o valor salvo e usar outro segredo com \\", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { pedidos, erros } = await preparar(page);
  await page.goto("/automations/9#requisitos");
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  const linha = (nome: string) => page.locator(`[data-testid='linha-do-ambiente'][data-nome='${nome}']`);
  const puts = () => pedidos.filter((p) => p.metodo === "PUT" && p.caminho === "/automations/9/requisitos").map((p) => p.corpo);

  // O gob ainda não existe: cada linha mostra o segredo pedido, nunca o valor; uma linha por variável.
  await expect(page.getByTestId("linha-do-ambiente")).toHaveCount(2);
  await expect(linha("GOB_SENHA").getByTestId("valor-do-segredo")).toContainText("gob · senha");
  await expect(linha("GOB_SENHA")).toContainText("não existe: crie na tela Segredos");

  // Trocar a senha por um valor digitado: o X abre o campo, já com o cursor.
  await linha("GOB_SENHA").getByTestId("tirar-segredo").click();
  await expect(page.getByLabel("Valor de GOB_SENHA")).toBeFocused();
  await page.getByLabel("Valor de GOB_SENHA").fill("S3nh@-digitada");
  await expect(linha("GOB_SENHA")).toContainText("a salvar");
  await page.getByTestId("salvar-ambiente").click();
  await expect.poll(puts).toEqual([
    { decisoes: { variaveis: { GOB_SENHA: { usar: true, fonte: { tipo: "valor" } } } } },
    { valores: { [PROPRIO]: { gob_senha: "S3nh@-digitada" } } },
  ]);
  // Salvo: o campo continua, o valor fica guardado e o olho mostra; a linha diz que vale no lugar do gob.senha.
  await expect(linha("GOB_SENHA")).toContainText("com valor");
  await expect(linha("GOB_SENHA").getByTestId("no-lugar-do-segredo")).toContainText("A automação pede o segredo gob · senha");
  await expect(page.getByTestId("linha-do-ambiente")).toHaveCount(2);
  // O que acabou de salvar continua no campo (oculto); o olho mostra.
  await expect(page.getByLabel("Valor de GOB_SENHA")).toHaveValue("S3nh@-digitada");
  await expect(page.getByLabel("Valor de GOB_SENHA")).toHaveAttribute("type", "password");
  await linha("GOB_SENHA").getByTestId("ver-valor").click();
  await expect(page.getByLabel("Valor de GOB_SENHA")).toHaveAttribute("type", "text");
  // Depois de recarregar, o valor guardado vem do Portal pelo olho (auditado).
  await page.reload();
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await expect(page.getByLabel("Valor de GOB_SENHA")).toHaveValue("");
  await expect(page.getByLabel("Valor de GOB_SENHA")).toHaveAttribute("placeholder", "guardado: o olho mostra");
  await linha("GOB_SENHA").getByTestId("ver-valor").click();
  await expect(page.getByLabel("Valor de GOB_SENHA")).toHaveValue("S3nh@-digitada");
  await expect(page.getByLabel("Valor de GOB_SENHA")).toHaveAttribute("type", "text");
  expect(pedidos.filter((p) => p.caminho.endsWith("/requisitos/revelar")).map((p) => p.corpo)).toEqual([{ variavel: "GOB_SENHA" }]);
  await expect(page.getByTestId("salvar-ambiente")).toBeDisabled();  // ver não é mudar

  // No usuário: "\" abre os segredos (sem o cofre de outra automação), o texto filtra, Enter escolhe.
  await linha("GOB_USUARIO").getByTestId("tirar-segredo").click();
  await page.getByLabel("Valor de GOB_USUARIO").pressSequentially("\\");
  await expect(page.getByTestId("opcao-de-segredo")).toHaveText([/gob2 · usuario/, /gob2 · senha/]);
  await page.screenshot({ path: `${TELAS}/lista-de-segredos.png`, animations: "disabled" });
  await page.getByLabel("Valor de GOB_USUARIO").pressSequentially("gob2.us");
  await expect(page.getByTestId("opcao-de-segredo")).toHaveCount(1);
  await page.getByLabel("Valor de GOB_USUARIO").press("Enter");
  await expect(linha("GOB_USUARIO").getByTestId("valor-do-segredo")).toContainText("gob2 · usuario");
  await expect(linha("GOB_USUARIO")).not.toContainText("joao");
  await page.getByTestId("salvar-ambiente").click();
  await expect.poll(() => puts().at(-1)).toEqual({ decisoes: { variaveis: {
    GOB_SENHA: { usar: true, fonte: { tipo: "valor" } },
    GOB_USUARIO: { usar: true, fonte: { tipo: "segredo", segredo: "gob2", campo: "usuario" } } } } });
  await expect(linha("GOB_USUARIO").getByTestId("valor-do-segredo")).toContainText("gob2 · usuario");
  await page.screenshot({ path: `${TELAS}/env-1440.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});
