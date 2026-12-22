import { mkdirSync } from "node:fs";

import { expect, test, type Page, type Request } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Agent 0.5.0 (10/12/2026) — aba Requisitos da automação. A API é simulada aqui: o que a análise achou (variáveis da
 * automação e o acesso à Domínio), o que falta, preencher só os valores (o PUT leva só o que mudou, a senha num campo
 * oculto), valor só numa máquina, o que ficou fora da execução (Usar) e quem só vê. E a distribuição: máquina
 * aguardando um segredo sem valor, com o link para os Requisitos.
 */

const TELAS = "test-results/telas/requisitos";
mkdirSync(TELAS, { recursive: true });

type Pedido = { metodo: string; caminho: string; corpo: unknown };
type Resposta = { status: number; corpo: unknown };
type Rota = (r: Request, caminho: string, corpo: unknown) => Resposta | undefined;

const em = (segundos: number) => new Date(Date.now() + segundos * 1000).toISOString();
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
    if (caminho === "/painel") return json({ gerado_em: em(0), central: false, maquinas: [], aguardando: { fila: [], perdidos: [] },
      fila: { esperando: 0, perdidos: 0, termina_em: null, sem_previsao: 0 }, execucoes: [] });
    if (caminho === "/fila") return json({ gerado_em: em(0), jobs: [], perdidos: [], maquinas: [] });
    if (caminho === "/historico") return json({ cursor: null, execucoes: [] });
    if (caminho === "/notificacoes") return json({ avisos: [], nao_lidas: 0 });
    if (caminho === "/auth/opcoes") return json({ microsoft: false });
    return json([]);
  });
  return { erros, pedidos };
}

async function abrir(page: Page, rota: string) {
  await page.goto(rota);
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
}

const AUTOMACAO_7 = { id: 7, name: "Integração Contábil", slug: "integracao-contabil", status: "active", description: null };
const PUBLICACAO = { configurada: false, raiz_criada: true, declaracao_valida: true, declaracao_codigo: null, pode_publicar: true, versoes: {} };
const PROPRIO = "ambiente.integracao-contabil";

const variavel = (nome: string, segredo: string, campo: string, extra: Record<string, unknown> = {}) => ({
  nome, segredo, campo, sensivel: false, obrigatorio: true, usar: true, descricao: null, origem: "analise", na_execucao: true, ...extra });

function requisitos(comValor: { proprio: string[]; dominio: string[] }, proprioDaMaq65: string[] = []) {
  const faltandoProprio = ["ambiente", "email_admin"].filter((c) => !comValor.proprio.includes(c));
  const faltandoDominio = ["usuario", "senha", "banco"].filter((c) => !comValor.dominio.includes(c));
  const faltando = [
    ...(faltandoProprio.length ? [{ segredo: PROPRIO, proprio: true, motivo: comValor.proprio.length ? "falta valor" : "não existe",
      campos: faltandoProprio, variaveis: faltandoProprio.map((c) => c.toUpperCase()) }] : []),
    ...(faltandoDominio.length ? [{ segredo: "dominio", proprio: false, motivo: comValor.dominio.length ? "falta valor" : "não existe",
      campos: faltandoDominio, variaveis: [] }] : []),
  ];
  const situacao = (campos: string[], visiveis: Record<string, string>) => ({ existe: campos.length > 0, ligado: true, ativo: true,
    vencido: false, com_valor: campos, versao: campos.length ? 1 : null, visiveis });
  return {
    automacao: { id: 7, nome: "Integração Contábil" },
    versao: { id: 31, versao: "0.4.0" },
    analisada: true, erro_da_analise: null,
    python: { exata: "3.12.10" }, execucao: { modo: "tela", sessao_interativa: true }, programas: [], acessos: [],
    plano: {
      formato: "biason-variaveis/1",
      variaveis: [
        variavel("AMBIENTE", PROPRIO, "ambiente", { descricao: "teste ou producao" }),
        variavel("EMAIL_ADMIN", PROPRIO, "email_admin", { descricao: "Recebe todo erro da automação." }),
        variavel("EMAIL_COPIA", PROPRIO, "email_copia", { obrigatorio: false, descricao: "Só em produção." }),
        variavel("OPENADAPT_FLOW_SCRUB", PROPRIO, "openadapt_flow_scrub", { usar: false, obrigatorio: false, na_execucao: null,
          descricao: "Remove identificadores de textos salvos." }),
        variavel("DOMINIO_DB_USER", "dominio", "usuario", { na_execucao: null }),
        variavel("DOMINIO_DB_PASSWORD", "dominio", "senha", { sensivel: true, na_execucao: null }),
        variavel("DOMINIO_DB_NAME", "dominio", "banco", { na_execucao: null }),
      ],
      segredos: [
        { chave: PROPRIO, nome: "Ambiente de integracao-contabil", proprio: true, usar: true, obrigatorio: true, declarado: false,
          campos: [{ nome: "ambiente", oculto: false }, { nome: "email_admin", oculto: false }, { nome: "email_copia", oculto: false }] },
        { chave: "dominio", nome: "Dominio", proprio: false, usar: true, obrigatorio: true, declarado: false,
          campos: [{ nome: "usuario", oculto: false }, { nome: "senha", oculto: true }, { nome: "banco", oculto: false }] },
      ],
      divergencias: [{ codigo: "SEGREDO_NAO_DECLARADO", gravidade: "aviso", nome: "dominio",
        mensagem: "a automação pede o segredo dominio, mas o automation.yaml não declara" }],
    },
    segredos: {
      [PROPRIO]: situacao(comValor.proprio, Object.fromEntries(comValor.proprio.map((c) => [c, c === "ambiente" ? "teste" : "ti@biason.invalid"]))),
      dominio: situacao(comValor.dominio, Object.fromEntries(comValor.dominio.filter((c) => c !== "senha").map((c) => [c, c === "usuario" ? "folha" : "Contabil"]))),
    },
    faltando,
    pronto: faltando.length === 0,
    maquinas: [{ id: "mch_65", nome: "MAQ65", faltando,
      proprios: proprioDaMaq65.length ? { "dominio.maquina.mch_65": situacao(proprioDaMaq65, {}) } : {} }],
    decisoes: {},
  };
}

test("Requisitos: a pessoa só preenche os valores, a senha fica oculta e a automação fica pronta", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1200 });
  let atual = requisitos({ proprio: [], dominio: [] });
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/publicacao/automacoes/7") return resposta(PUBLICACAO);
    if (caminho === "/automations/7/requisitos" && r.method() === "GET") return resposta(atual);
    if (caminho === "/automations/7/requisitos" && r.method() === "PUT") {
      const c = corpo as { valores?: Record<string, Record<string, string>>; maquina_id?: string; decisoes?: unknown };
      if (c.maquina_id) {
        atual = requisitos({ proprio: atual.segredos[PROPRIO].com_valor, dominio: atual.segredos.dominio.com_valor }, Object.keys(c.valores?.dominio ?? {}));
      } else if (c.valores) {
        atual = requisitos({
          proprio: [...new Set([...atual.segredos[PROPRIO].com_valor, ...Object.keys(c.valores[PROPRIO] ?? {})])],
          dominio: [...new Set([...atual.segredos.dominio.com_valor, ...Object.keys(c.valores.dominio ?? {})])],
        });
      } else if (c.decisoes) {
        atual = { ...atual, decisoes: c.decisoes as typeof atual.decisoes,
          plano: { ...atual.plano, variaveis: atual.plano.variaveis.map((v) => (v.nome === "OPENADAPT_FLOW_SCRUB" ? { ...v, usar: true } : v)) } };
      }
      return resposta(atual);
    }
    return undefined;
  });
  await abrir(page, "/automations/7#requisitos");
  const tela = page.getByTestId("requisitos");
  await expect(tela).toHaveAttribute("data-pode-editar", "sim");
  await expect(tela.getByTestId("faltando")).toContainText("AMBIENTE, EMAIL_ADMIN");
  await expect(tela.getByTestId("faltando")).toContainText("dominio (não existe: usuario, senha, banco)");

  // Uma linha por valor: o nome da variável, obrigatória/opcional, sensível oculta e onde fica guardado.
  const linha = (nome: string) => tela.locator(`[data-testid='linha-do-ambiente'][data-nome='${nome}']`);
  await expect(linha("EMAIL_COPIA")).toContainText("opcional");
  await expect(linha("AMBIENTE")).toContainText("falta");
  await expect(page.getByLabel("Valor de AMBIENTE")).toHaveAttribute("placeholder", /\\ para usar um segredo/);
  // A linha de um segredo mostra o nome do segredo e o campo, nunca o valor; o X troca por um valor digitado.
  await expect(linha("DOMINIO_DB_PASSWORD").getByTestId("valor-do-segredo")).toContainText("dominio · senha");
  await expect(linha("DOMINIO_DB_PASSWORD")).toContainText("não existe: crie na tela Segredos");
  await expect(linha("DOMINIO_DB_PASSWORD").getByTestId("tirar-segredo")).toBeVisible();
  await expect(page.getByLabel("Valor de DOMINIO_DB_PASSWORD")).toHaveCount(0);
  await page.screenshot({ path: `${TELAS}/faltando-1440.png`, fullPage: true, animations: "disabled" });

  // Só os valores, num Salvar só: o PUT leva só o que mudou, sem nomes de variável digitados.
  await expect(tela.getByTestId("salvar-ambiente")).toBeDisabled();
  await page.getByLabel("Valor de AMBIENTE").fill("teste");
  await page.getByLabel("Valor de EMAIL_ADMIN").fill("ti@biason.invalid");
  await tela.getByTestId("salvar-ambiente").click();
  await expect(tela.getByTestId("faltando")).not.toContainText("AMBIENTE");
  const puts = pedidos.filter((p) => p.metodo === "PUT").map((p) => p.corpo);
  expect(puts).toEqual([{ valores: { [PROPRIO]: { ambiente: "teste", email_admin: "ti@biason.invalid" } } }]);
  // O segredo dominio criado na tela Segredos, mas ainda não ligado: a linha oferece Ligar (salvar liga todo segredo em uso).
  atual = requisitos({ proprio: ["ambiente", "email_admin"], dominio: ["usuario", "senha", "banco"] });
  atual.segredos.dominio = { ...atual.segredos.dominio, ligado: false };
  await page.reload();
  await page.addStyleTag({ content: "nextjs-portal { display: none !important; }" });
  await expect(linha("DOMINIO_DB_PASSWORD")).toContainText("ainda não ligado a esta automação");
  await linha("DOMINIO_DB_PASSWORD").getByTestId("ligar-segredo").click();
  await expect(tela.getByTestId("pronto")).toHaveText("Tudo preenchido: a automação pode executar.");
  await expect(linha("DOMINIO_DB_USER")).not.toContainText("folha");
  expect(pedidos.filter((p) => p.metodo === "PUT").at(-1)?.corpo).toEqual({ valores: {} });
  await page.screenshot({ path: `${TELAS}/pronto-1440.png`, fullPage: true, animations: "disabled" });

  // Valor só numa máquina.
  const maq = tela.locator("[data-testid='requisitos-por-maquina'] [data-maquina='MAQ65']");
  await expect(maq).toContainText("Pronta");
  await maq.getByRole("button", { name: "Valores só em MAQ65" }).click();
  const dominioDaMaq = maq.locator("[data-testid='segredo'][data-chave='dominio']");
  await expect(dominioDaMaq.locator("[data-campo='usuario']")).toContainText("usa o geral");
  await dominioDaMaq.locator("[data-campo='senha'] input").fill("senha-so-da-65");
  await dominioDaMaq.getByTestId("salvar").click();
  await expect(maq).toContainText("Valores próprios: 1");
  expect(pedidos.filter((p) => p.metodo === "PUT").at(-1)?.corpo).toEqual({ valores: { dominio: { senha: "senha-so-da-65" } }, maquina_id: "mch_65" });

  // O que ficou fora da execução (em Mais opções): Usar.
  await tela.getByTestId("mais-opcoes").locator("summary").click();
  const fora = tela.getByTestId("nao-usados");
  await fora.getByRole("button", { name: /Fora da execução/ }).click();
  await fora.locator("li", { hasText: "OPENADAPT_FLOW_SCRUB" }).getByRole("button", { name: "Usar" }).click();
  expect(pedidos.filter((p) => p.metodo === "PUT").at(-1)?.corpo).toEqual({ decisoes: { variaveis: { OPENADAPT_FLOW_SCRUB: { usar: true } } } });
  await expect(tela.getByTestId("nao-usados")).toHaveCount(0);

  await tela.getByTestId("avisos-da-analise").locator("summary").click();
  await expect(tela.getByTestId("avisos-da-analise")).toContainText("SEGREDO_NAO_DECLARADO");
  expect(erros).toEqual([]);
});

test("Requisitos: quem só vê não tem campos; a senha nunca aparece", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const { erros, pedidos } = await preparar(page, (_r, caminho) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/automations/7/requisitos") return resposta(requisitos({ proprio: ["ambiente", "email_admin"], dominio: ["usuario", "senha", "banco"] }));
    return undefined;
  }, { role: "viewer", rbac_permissions: ["automacoes.ver", "detalhes_tecnicos.ver"] });
  await abrir(page, "/automations/7#requisitos");
  const tela = page.getByTestId("requisitos");
  await expect(tela).toHaveAttribute("data-pode-editar", "nao");
  await expect(tela.getByTestId("so-ver")).toBeVisible();
  await expect(tela.locator("input")).toHaveCount(0);
  // Segredo: só o nome e o campo, nem os campos visíveis aparecem.
  await expect(tela.locator("[data-testid='linha-do-ambiente'][data-nome='DOMINIO_DB_USER']")).toContainText("dominio · usuario");
  await expect(tela.locator("[data-testid='linha-do-ambiente'][data-nome='DOMINIO_DB_USER']")).not.toContainText("folha");
  expect(pedidos.some((p) => p.caminho === "/publicacao/automacoes/7")).toBe(false);
  expect(erros).toEqual([]);
});
