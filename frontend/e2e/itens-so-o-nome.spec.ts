import { expect, test } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/* Aba Itens e janela Executar: CNPJ e CPF não aparecem na lista (só o nome); código curto continua. A API é simulada só aqui. */
const ITENS: Array<[string, string]> = [["11111111000191", "EMPRESA DE TESTE LTDA"], ["AAAA1111BBBB22", "EMPRESA COM LETRAS LTDA"],
  ["33333333333", "PESSOA DE TESTE"], ["5081", "Matriz de teste"]];

test("itens: CNPJ e CPF ficam fora da lista e o código curto continua", async ({ page }) => {
  await page.addInitScript(() => window.localStorage.setItem("portal_token", "token-de-teste"));
  await page.routeWebSocket(/api\.teste\.invalid/, (ws) => ws.close());
  await page.route(`${API_DE_TESTE}/**`, (rota) => {
    const caminho = new URL(rota.request().url()).pathname.replace("/api/v1", "");
    const corpo = caminho === "/auth/me"
      ? { id: 1, email: "operador@teste.invalid", name: "Operador de Teste", role: "admin", permissions: [], rbac_permissions: [] }
      : caminho === "/automations/7/itens"
        ? { definicao: { nome: "Empresa", chave: "cnpj", grupo: null, afetam_trabalho: [], atributos: { properties: {} } }, pode_editar: true,
            contagem: { ativos: 4, total: 4 }, proximo: null,
            itens: ITENS.map(([chave, rotulo]) => ({ chave, rotulo, grupo: null, atributos: {}, ativo: true })) }
        : caminho === "/automations/7/formulario"
          ? { origem: "manifesto", versao: 0, pode_editar: true, item: { nome: "Empresa", chave: "cnpj", grupo: null }, entrada: [], tipos: [], colunas: [] }
          : [];
    return rota.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(corpo) });
  });
  await page.goto("/automations/7/itens");
  const linhas = page.getByTestId("itens").getByRole("listitem");
  await expect(linhas).toHaveText(["EMPRESA DE TESTE LTDA", "EMPRESA COM LETRAS LTDA", "PESSOA DE TESTE", "5081Matriz de teste"]);
  await expect(linhas.first().locator("p").first()).toHaveAttribute("title", "11111111000191 EMPRESA DE TESTE LTDA");
  await page.screenshot({ path: "test-results/telas/itens-so-o-nome.png", animations: "disabled" });

  await linhas.first().getByRole("checkbox").check();
  await page.getByRole("button", { name: "Executar", exact: true }).click();
  const janela = page.getByTestId("executar");
  await expect(janela.getByRole("listitem")).toHaveText(["EMPRESA DE TESTE LTDA", "EMPRESA COM LETRAS LTDA", "PESSOA DE TESTE", "5081Matriz de teste"]);
  await janela.getByLabel("Buscar empresa").fill("33333333333");  // a busca pelo código continua
  await expect(janela.getByRole("listitem")).toHaveText(["PESSOA DE TESTE"]);
  await janela.getByLabel("Buscar empresa").fill("");
  await page.screenshot({ path: "test-results/telas/executar-so-o-nome.png", animations: "disabled" });
});
