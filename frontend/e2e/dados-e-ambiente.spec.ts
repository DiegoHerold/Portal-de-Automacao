import { mkdirSync } from "node:fs";

import { expect, test, type Page, type Request } from "@playwright/test";

import { API_DE_TESTE } from "../playwright.config";

/*
 * Contrato 1.3 (ADR-071), 11/12/2026: em Requisitos, a fonte de cada variável declarada (digitada, campo de um segredo
 * que existe, o padrão, valor por máquina); e a aba Dados (principal, cópia, transferir a principal, operações com os
 * passos, backups e backup automático). A API é simulada aqui.
 */

const TELAS = "test-results/telas/dados-e-ambiente";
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

const declarada = (nome: string, campo: string, extra: Record<string, unknown> = {}) => ({
  nome, segredo: PROPRIO, campo, sensivel: false, obrigatorio: true, usar: true, descricao: null, origem: "analise",
  na_execucao: true, tipo: "texto", padrao: null, validacao: null, escopo: "geral", declarada: true, fonte: "valor", ...extra });

function requisitos13(fontes: Record<string, { tipo: string; segredo?: string; campo?: string }>) {
  const v = (nome: string, campo: string, extra: Record<string, unknown> = {}) => {
    const f = fontes[nome];
    if (f?.tipo === "segredo") return declarada(nome, f.campo!, { ...extra, segredo: f.segredo, fonte: "segredo" });
    return declarada(nome, campo, { ...extra, fonte: f?.tipo ?? "valor" });
  };
  const variaveis = [
    v("AMBIENTE", "ambiente", { padrao: "teste", validacao: { opcoes: ["teste", "producao"] }, descricao: "teste ou producao" }),
    v("LIMITE_DE_EMPRESAS", "limite_de_empresas", { tipo: "inteiro", validacao: { minimo: 1, maximo: 500 } }),
    v("PASTA_DOMINIO", "pasta_dominio", { tipo: "caminho", escopo: "maquina" }),
    v("SMTP_HOST", "smtp_host"),
  ];
  const proprias = variaveis.filter((x) => x.segredo === PROPRIO && x.fonte !== "padrao");
  const segredos = [{ chave: PROPRIO, nome: "Ambiente de integracao-contabil", proprio: true, usar: true, obrigatorio: true, declarado: false,
    campos: proprias.map((x) => ({ nome: x.campo, oculto: false })) }];
  if (fontes.SMTP_HOST?.tipo === "segredo") {
    segredos.push({ chave: "smtp", nome: "Smtp", proprio: false, usar: true, obrigatorio: true, declarado: false, campos: [{ nome: "host", oculto: false }] });
  }
  return {
    automacao: { id: 7, nome: "Integração Contábil" }, versao: { id: 32, versao: "0.4.0" }, analisada: true, erro_da_analise: null,
    python: null, execucao: null, programas: [], acessos: [],
    plano: { formato: "biason-variaveis/1", variaveis, segredos, divergencias: [] },
    segredos: { [PROPRIO]: { existe: true, ligado: true, ativo: true, vencido: false, com_valor: ["limite_de_empresas"], visiveis: { limite_de_empresas: "40" } },
      smtp: { existe: true, ligado: true, ativo: true, vencido: false, com_valor: ["host"], visiveis: { host: "smtp.biason.invalid" } } },
    faltando: [],
    pronto: false,
    maquinas: [{ id: "mch_65", nome: "MAQ65", faltando: [{ segredo: PROPRIO, proprio: true, motivo: "falta o valor desta máquina",
      campos: ["pasta_dominio"], variaveis: ["PASTA_DOMINIO"], por_maquina: true }], proprios: {} }],
    decisoes: { variaveis: Object.fromEntries(Object.entries(fontes).map(([k, f]) => [k, { usar: true, fonte: f }])) },
  };
}

test("Requisitos 1.3: a pessoa escolhe a fonte de cada variável (padrão, segredo que existe, por máquina)", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1300 });
  let fontes: Record<string, { tipo: string; segredo?: string; campo?: string }> = {};
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/publicacao/automacoes/7") return resposta(PUBLICACAO);
    if (caminho === "/segredos") return resposta({ segredos: [{ id: "s1", chave: "smtp", nome: "SMTP da Biason", descricao: null, situacao: "active",
      campos: [{ nome: "host", oculto: false, valor: "smtp.biason.invalid" }, { nome: "senha", oculto: true, valor: null }], versao: 1,
      versao_criada_em: null, expira_em: null, vencido: false, atualizado_em: null, automacoes: [], ultimo_uso: null }] });
    if (caminho === "/automations/7/requisitos" && r.method() === "PUT") {
      const c = corpo as { decisoes?: { variaveis?: Record<string, { fonte?: { tipo: string; segredo?: string; campo?: string } }> } };
      fontes = Object.fromEntries(Object.entries(c.decisoes?.variaveis ?? {}).map(([k, d]) => [k, d.fonte ?? { tipo: "valor" }]));
      return resposta(requisitos13(fontes));
    }
    if (caminho === "/automations/7/requisitos") return resposta(requisitos13(fontes));
    return undefined;
  });
  await abrir(page, "/automations/7#requisitos");
  await page.getByTestId("mais-opcoes").locator("summary").click();
  const fontesDaTela = page.getByTestId("fontes");
  await expect(fontesDaTela).toContainText("De onde vem cada valor");
  await expect(fontesDaTela.locator("[data-variavel='LIMITE_DE_EMPRESAS']")).toContainText("inteiro");
  await expect(fontesDaTela.locator("[data-variavel='PASTA_DOMINIO'] [data-testid='fonte-atual']")).toHaveText("um valor por máquina");

  // AMBIENTE pelo padrão declarado.
  await fontesDaTela.getByLabel("Fonte de AMBIENTE").selectOption("padrao");
  await fontesDaTela.locator("[data-variavel='AMBIENTE']").getByRole("button", { name: "Aplicar" }).click();
  await expect(fontesDaTela.locator("[data-variavel='AMBIENTE'] [data-testid='fonte-atual']")).toHaveText("o padrão (teste)");
  expect(pedidos.filter((p) => p.metodo === "PUT").at(-1)?.corpo).toEqual({ decisoes: { variaveis: { AMBIENTE: { usar: true, fonte: { tipo: "padrao" } } } } });

  // SMTP_HOST de um campo do segredo que já existe (escolhido na lista do cofre).
  await fontesDaTela.getByLabel("Fonte de SMTP_HOST").selectOption("segredo");
  await fontesDaTela.getByLabel("Segredo de SMTP_HOST").fill("smtp");
  await fontesDaTela.getByLabel("Campo de SMTP_HOST").fill("host");
  await fontesDaTela.locator("[data-variavel='SMTP_HOST']").getByRole("button", { name: "Aplicar" }).click();
  await expect(fontesDaTela.locator("[data-variavel='SMTP_HOST'] [data-testid='fonte-atual']")).toHaveText("smtp · host");
  expect(pedidos.filter((p) => p.metodo === "PUT").at(-1)?.corpo).toEqual({ decisoes: { variaveis: {
    AMBIENTE: { usar: true, fonte: { tipo: "padrao" } }, SMTP_HOST: { usar: true, fonte: { tipo: "segredo", segredo: "smtp", campo: "host" } } } } });

  // No formulário, a variável de máquina não tem campo; a máquina diz o que falta.
  const linha = (nome: string) => page.locator(`[data-testid='linha-do-ambiente'][data-nome='${nome}']`);
  await expect(linha("PASTA_DOMINIO")).toContainText("Um valor por máquina");
  await expect(linha("PASTA_DOMINIO").locator("input")).toHaveCount(0);
  await expect(page.getByLabel("Valor de LIMITE_DE_EMPRESAS")).toHaveValue("40");
  await expect(page.locator("[data-testid='requisitos-por-maquina'] [data-maquina='MAQ65']")).toContainText("PASTA_DOMINIO");
  await expect(page.getByTestId("faltando")).toContainText("em MAQ65, PASTA_DOMINIO");
  await page.screenshot({ path: `${TELAS}/requisitos-fontes-1440.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});

function dados(etapa: "copia" | "transferindo") {
  const maquinas = [
    { id: "mch_65", nome: "MAQ65", papel: "principal", conectada: true, bloqueio: etapa === "transferindo" ? "transferencia" : null,
      identidade: "942bc495-0000-4000-8000-000000000001", identidade_lida: "942bc495-0000-4000-8000-000000000001", estrutura: 1,
      dados_presentes: true, validacao: "ok", validacao_codigo: null, validacao_detalhe: null, validado_em: em(-600), versao_instalada: "0.4.0", opcoes: [] },
    { id: "mch_10", nome: "MAQ10", papel: "copia", conectada: true, bloqueio: null, identidade: "c21b85a5-0000-4000-8000-000000000002",
      identidade_lida: null, estrutura: null, dados_presentes: false, validacao: null, validacao_codigo: null, validacao_detalhe: null,
      validado_em: null, versao_instalada: "0.4.0", opcoes: ["copia"] },
  ];
  const operacoes = etapa === "transferindo" ? [{ id: "op1", tipo: "transferir_principal", estado: "em_andamento", automatica: false,
    origem: "mch_65", destino: "mch_10", versao: "0.4.0", codigo: null, erro: null, criada_em: em(-30), atualizada_em: em(-5), terminada_em: null,
    passos: [
      { chave: "bloquear", acao: "bloquear", titulo: "Bloquear a principal", onde: "origem", recuperacao: false, estado: "concluido", detalhe: null, codigo: null },
      { chave: "exportar", acao: "exportar", titulo: "Backup e abrir a transferência", onde: "origem", recuperacao: false, estado: "concluido", detalhe: "48 KB", codigo: null },
      { chave: "receber", acao: "receber", titulo: "Receber na MAQ10", onde: "destino", recuperacao: false, estado: "em_andamento", detalhe: "recebendo", codigo: null },
      { chave: "trocar_principal", acao: "trocar_principal", titulo: "Trocar a principal", onde: "portal", recuperacao: false, estado: "pendente", detalhe: null, codigo: null },
    ] }] : [{ id: "op0", tipo: "importar", estado: "concluida", automatica: false, origem: "mch_65", destino: null, versao: "0.4.0",
      codigo: null, erro: null, criada_em: em(-900), atualizada_em: em(-800), terminada_em: em(-800), envio: true,
      cadastro: { criados: 3, alterados: 1, iguais: 0 }, passos: [
        { chave: "restaurar", acao: "restaurar", titulo: "Restaurar", onde: "origem", recuperacao: false, estado: "concluido", detalhe: null, codigo: null }] }];
  return {
    automacao: { id: 7, nome: "Integração Contábil" }, versao: { id: 32, versao: "0.4.0" },
    declaracao: { tipo: "banco_local", conjunto: "folha", tecnologia: "sqlite", estrutura: 1, arquivos: ["dados/empresas.db", "dados/progresso.db"],
      capacidades: { backup: true, restauracao: true, migracao: true }, rotinas: ["backup", "inicializar", "migrar", "restaurar", "validar"], conexao: {} },
    conjunto: { id: "cj1", chave: "folha", identidade: "942bc495-0000-4000-8000-000000000001", tipo: "banco_local", tecnologia: "sqlite",
      estrutura: 1, estrutura_da_versao: 1, compatibilidade: "ok", principal: "mch_65", principal_disponivel: true, conexao: null,
      politica_de_backup: null, proximo_backup_em: null, replicacao: false,
      operacoes_possiveis: ["validar", "inicializar", "backup", "testar_backup", "restaurar", "importar", "copiar", "transferir_principal", "migrar"] },
    maquinas, operacoes,
    backups: [{ id: "b1", tipo: "manual", maquina: "mch_65", maquina_nome: "MAQ65", local: null, tamanho: 49152, sha256: "ab".repeat(32),
      estrutura: 1, identidade: "942bc495-0000-4000-8000-000000000001", validacao: "ok", validado_em: em(-500), criado_em: em(-600),
      retencao_dias: 30, tecnologia: "sqlite" }],
    pendencias: etapa === "transferindo" ? ["Transferência da principal em andamento: as execuções esperam."] : [],
    pode_mudar: true,
  };
}

test("Dados: a principal e a cópia, transferir a principal com os passos, backups e backup automático", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1300 });
  let etapa: "copia" | "transferindo" = "copia";
  const { erros, pedidos } = await preparar(page, (r, caminho) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/automations/7/dados/operacoes" && r.method() === "POST") {
      etapa = "transferindo";
      return resposta(dados(etapa).operacoes[0], 201);
    }
    if (caminho === "/automations/7/dados/backup-automatico") return resposta(dados(etapa));
    if (caminho === "/automations/7/dados") return resposta(dados(etapa));
    return undefined;
  });
  await abrir(page, "/automations/7#dados");
  const tela = page.getByTestId("dados");
  await expect(tela).toHaveAttribute("data-pode-mudar", "sim");
  await expect(tela.getByTestId("dados-prontos")).toBeVisible();
  await expect(tela.getByTestId("dados-resumo")).toContainText("folha");
  await expect(tela.getByTestId("dados-resumo")).toContainText("compatível");
  await expect(tela.locator("[data-maquina='MAQ65'] [data-testid='papel']")).toHaveText("Principal");
  await expect(tela.locator("[data-maquina='MAQ10'] [data-testid='papel']")).toHaveText("Cópia independente");
  await expect(tela.getByTestId("backups")).toContainText("restauração testada");
  // O dump restaurado pôs as empresas no cadastro do Portal (ADR-076).
  await expect(tela.locator("[data-operacao='importar']").getByTestId("cadastro-do-banco"))
    .toContainText("Empresas no cadastro do Portal: 3 nova(s), 1 alterada(s)");
  await page.screenshot({ path: `${TELAS}/dados-1440.png`, fullPage: true, animations: "disabled" });

  // Importar de novo na principal: os bancos se escolhem aqui, substituindo por padrão (proteção antes).
  await tela.locator("[data-maquina='MAQ65']").getByTestId("importar-dados").click();
  await expect(page.getByRole("dialog").getByTestId("importar-bancos")).toBeVisible();
  await expect(page.getByRole("dialog").getByLabel("Substituir se a máquina já tiver dados", { exact: false })).toBeChecked();
  await page.getByRole("dialog").getByRole("button", { name: "Voltar" }).click();

  await tela.locator("[data-maquina='MAQ10']").getByRole("button", { name: "Transferir a principal para cá" }).click();
  await expect(page.getByRole("dialog")).toContainText("A origem fica intacta");
  await page.getByTestId("confirmar-operacao").click();
  expect(pedidos.filter((p) => p.metodo === "POST").at(-1)).toMatchObject({ caminho: "/automations/7/dados/operacoes",
    corpo: { tipo: "transferir_principal", destino_id: "mch_10" } });
  const operacao = tela.locator("[data-operacao='transferir_principal']");
  await expect(operacao).toHaveAttribute("data-estado", "em_andamento");
  await expect(operacao).toContainText("Receber na MAQ10");
  await expect(tela.getByTestId("dados-pendencias")).toContainText("Transferência da principal em andamento");
  await expect(tela.locator("[data-maquina='MAQ65']")).toContainText("em transferência");
  await expect(tela.locator("[data-maquina='MAQ10']").getByRole("button", { name: "Transferir a principal para cá" })).toHaveCount(0);

  const auto = tela.getByTestId("backup-automatico");
  await auto.getByLabel("Backup automático").check();
  await auto.getByRole("button", { name: "Salvar" }).click();
  expect(pedidos.filter((p) => p.metodo === "PUT").at(-1)).toMatchObject({ caminho: "/automations/7/dados/backup-automatico",
    corpo: { ativo: true, intervalo_horas: 24, retencao_dias: 30, testar: true } });
  await page.screenshot({ path: `${TELAS}/dados-transferindo-1440.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("Dados: automação sem persistência não tem nada a cuidar", async ({ page }) => {
  const { erros } = await preparar(page, (_r, caminho) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/automations/7/dados") return resposta({ automacao: { id: 7, nome: "Integração Contábil" }, versao: { id: 30, versao: "0.3.4" },
      declaracao: null, conjunto: null, maquinas: [], operacoes: [], backups: [], pendencias: [], pode_mudar: false });
    return undefined;
  }, { role: "viewer", rbac_permissions: ["automacoes.ver", "detalhes_tecnicos.ver"] });
  await abrir(page, "/automations/7#dados");
  await expect(page.getByTestId("dados")).toContainText("Esta automação não guarda dados entre execuções");
  expect(erros).toEqual([]);
});

test("Assistente de publicação: importar o .env com prévia, acrescentar variável, escolher os dados e voltar sem perder", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  let req: Record<string, unknown> = { ...requisitos13({}), versao_anterior: { id: 31, versao: "0.3.4" },
    novidades: [{ nome: "LIMITE_DE_EMPRESAS", motivo: "nova" }] };
  const semDados = dados("copia");
  let dd: Record<string, unknown> = { ...semDados, conjunto: { ...semDados.conjunto, principal: null }, maquinas: [], backups: [],
    pendencias: [], candidatas: [{ id: "mch_65", nome: "MAQ65", conectada: true, versao: "0.4.0", pronta_para_dados: false },
      { id: "mch_10", nome: "MAQ10", conectada: false, versao: null, pronta_para_dados: false }],
    preparacao: null };
  let leiturasDepoisDaEscolha = 0;
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/publicacao/automacoes/7") return resposta({ ...PUBLICACAO, versoes: { 32: { estado: "aguardando", pode_assinar: true,
      assinada_em: null, key_id: null, hash_do_manifesto: null } } });
    if (caminho === "/segredos") return resposta({ segredos: [
      { id: "s9", chave: "smtp_biason", nome: "SMTP da Biason", descricao: null, situacao: "active", campos: [{ nome: "host", oculto: false }],
        versao: 1, versao_criada_em: null, expira_em: null, vencido: false, atualizado_em: null, automacoes: [], ultimo_uso: null },
      { id: "s0", chave: "ambiente.outra", nome: "Ambiente de outra", descricao: null, situacao: "active", campos: [], versao: 1,
        versao_criada_em: null, expira_em: null, vencido: false, atualizado_em: null, automacoes: [], ultimo_uso: null }] });
    if (caminho === "/automations/7/requisitos" && r.method() === "GET") return resposta(req);
    if (caminho === "/automations/7/requisitos" && r.method() === "PUT") {
      req = { ...req, decisoes: { ...(req.decisoes as object), ...(corpo as { decisoes: object }).decisoes } };
      return resposta(req);
    }
    if (caminho === "/automations/7/requisitos/env") {
      const itens = [
        { nome: "AMBIENTE", com_valor: true, situacao: "preenche", sensivel: false, destino: "cofre da automação" },
        { nome: "API_SENHA", com_valor: true, situacao: "nova", sensivel: true, destino: "cofre da automação" },
        { nome: "PASTA_DOMINIO", com_valor: true, situacao: "por_maquina", sensivel: false, motivo: "tem um valor para cada máquina: preencha em Por máquina" },
      ];
      const base = { itens, problemas: ["linha 4: não está no formato NOME=valor"], resumo: {}, aplicaveis: 2 };
      if (!(corpo as { aplicar?: boolean }).aplicar) return resposta(base);
      req = { ...req, decisoes: { ...(req.decisoes as object), extras: [{ nome: "API_SENHA", sensivel: true, obrigatorio: true }] } };
      return resposta({ ...base, aplicadas: 2, requisitos: req });
    }
    if (caminho === "/automations/7/dados" && r.method() === "GET") {
      if (dd.preparacao && ++leiturasDepoisDaEscolha >= 2) {
        // A versão chegou à MAQ65: o Portal começou a importação escolhida e a escolha sumiu.
        dd = { ...dd, preparacao: null, conjunto: { ...(dd.conjunto as object), principal: "mch_65" },
          maquinas: [{ ...semDados.maquinas[0], dados_presentes: false, validacao: null, identidade_lida: null }],
          operacoes: [{ id: "op9", tipo: "importar", estado: "em_andamento", automatica: true, origem: "mch_65", destino: null, versao: "0.4.0",
            codigo: null, erro: null, criada_em: em(-5), atualizada_em: em(-1), terminada_em: null, passos: [
              { chave: "restaurar", acao: "restaurar", titulo: "Restaurar", onde: "origem", recuperacao: false, estado: "em_andamento", detalhe: "conferindo", codigo: null },
              { chave: "validar", acao: "validar", titulo: "Validar", onde: "origem", recuperacao: false, estado: "pendente", detalhe: null, codigo: null }] }] };
      }
      return resposta(dd);
    }
    if (caminho === "/automations/7/dados/preparacao" && r.method() === "PUT") {
      const c = corpo as { maquina_id: string; tipo: string; caminho?: string };
      dd = { ...dd, preparacao: { ...c, maquina_nome: "MAQ65", escolhida_em: em(0), espera_codigo: "instalando",
        espera: "A versão 1.2.0 ainda está em dependencias em MAQ65: começa quando chegar à configuração." } };
      return resposta(dd);
    }
    return undefined;
  });

  await abrir(page, "/automations/publicar?automacao=7&publicada=32&etapa=env");
  const passos = page.getByTestId("passos");
  for (const nome of ["Repositório", "Análise", "ENV e segredos", "Dados", "Assinar e instalar"]) await expect(passos).toContainText(nome);
  await expect(passos).not.toContainText("Revisão");
  await expect(page.getByTestId("proxima-etapa-topo")).toContainText("Dados");  // o botão também no alto
  await expect(page.getByTestId("novidades")).toContainText("só isto é novo: LIMITE_DE_EMPRESAS (nova)");

  // .env arrastado/escolhido: os campos se preenchem aqui no navegador (o arquivo não sobe); as novas aparecem para incluir.
  await page.getByTestId("arquivo-env").setInputFiles({ name: ".env", mimeType: "text/plain",
    buffer: Buffer.from("AMBIENTE=producao\nLIMITE_DE_EMPRESAS=40\nPASTA_DOMINIO=C:\\Dominio\nAPI_SENHA=s3gr3d0\nlinha quebrada\n") });
  await expect(page.getByTestId("env-lido")).toContainText(".env: 4 variável(is) lida(s)");
  await expect(page.getByTestId("env-lido")).toContainText("1 nova(s) para incluir");
  await expect(page.getByTestId("env-lido")).toContainText("1 com valor por máquina");
  await expect(page.getByLabel("Valor de AMBIENTE")).toHaveValue("producao");
  await expect(page.getByTestId("nova-do-env")).toHaveAttribute("data-nome", "API_SENHA");
  await expect(page.getByLabel("Valor de API_SENHA")).toHaveAttribute("type", "password");
  expect(pedidos.some((p) => p.caminho.endsWith("/requisitos/env"))).toBe(false);
  await page.screenshot({ path: `${TELAS}/assistente-env-previa-1440.png`, fullPage: true, animations: "disabled" });
  // Conferido enquanto se digita, pelas regras do automation.yaml (as mesmas do Portal): fora da faixa não deixa salvar.
  const limite = page.locator("[data-testid=linha-do-ambiente][data-nome=LIMITE_DE_EMPRESAS]");
  await page.getByLabel("Valor de LIMITE_DE_EMPRESAS").fill("900");
  await expect(limite.getByTestId("problema-do-valor")).toHaveText("No máximo 500.");
  await expect(page.getByLabel("Valor de LIMITE_DE_EMPRESAS")).toHaveAttribute("aria-invalid", "true");
  await expect(page.getByTestId("salvar-ambiente")).toBeDisabled();
  await expect(page.getByTestId("pendentes-do-ambiente")).toContainText("1 com erro");
  await page.getByLabel("Valor de AMBIENTE").fill("homologacao");
  await expect(page.locator("[data-testid=linha-do-ambiente][data-nome=AMBIENTE]").getByTestId("problema-do-valor"))
    .toHaveText("Use uma destas opções: teste, producao.");
  await page.getByLabel("Valor de AMBIENTE").fill("producao");
  await page.getByLabel("Valor de LIMITE_DE_EMPRESAS").fill("40");
  await expect(page.getByTestId("problema-do-valor")).toHaveCount(0);
  // Trocar de passo com valores sem salvar pergunta antes; "Ficar aqui" mantém o que foi digitado.
  await page.getByTestId("proxima-etapa-topo").click();
  await expect(page.getByRole("dialog")).toContainText("Há valores que ainda não foram salvos");
  await expect(page.getByTestId("valores-sem-salvar")).toContainText("valores sem salvar");
  await page.getByTestId("ficar-no-passo").click();
  await expect(page.getByLabel("Valor de AMBIENTE")).toHaveValue("producao");
  await expect(page).toHaveURL(/etapa=env/);
  await page.getByTestId("salvar-ambiente").click();
  await expect(page.getByTestId("env-lido")).toHaveCount(0);
  const puts = pedidos.filter((p) => p.caminho === "/automations/7/requisitos" && p.metodo === "PUT");
  expect((puts[0].corpo as { decisoes: { extras: unknown[] } }).decisoes.extras).toEqual([{ nome: "API_SENHA", sensivel: true, obrigatorio: true }]);
  expect((puts[1].corpo as { valores: Record<string, Record<string, string>> }).valores[PROPRIO]).toMatchObject({ ambiente: "producao" });

  // Usar um segredo de reuso (da tela Segredos) em SMTP_HOST: só os que existem, sem o cofre de outra automação.
  await expect(page.locator("[data-testid=linha-do-ambiente][data-nome=SMTP_HOST]")).toContainText("valor digitado");
  await page.locator("[data-testid=linha-do-ambiente][data-nome=SMTP_HOST]").getByTestId("usar-segredo").click();
  await expect(page.getByTestId("novo-segredo")).toHaveCount(0);
  await expect(page.getByTestId("segredo-escolhido").locator("option")).toHaveText(["Escolha", "SMTP da Biason (smtp_biason)"]);
  await page.getByTestId("segredo-escolhido").selectOption("smtp_biason");
  await page.getByTestId("campo-escolhido").selectOption("host");
  await page.getByTestId("aplicar-segredo").click();
  await expect(page.getByTestId("escolher-segredo")).toHaveCount(0);
  const fonte = pedidos.filter((p) => p.caminho === "/automations/7/requisitos" && p.metodo === "PUT").pop();
  expect((fonte?.corpo as { decisoes: { variaveis: Record<string, unknown> } }).decisoes.variaveis.SMTP_HOST)
    .toEqual({ usar: true, fonte: { tipo: "segredo", segredo: "smtp_biason", campo: "host" } });

  // Variável acrescentada à mão (opcional), em Mais opções.
  await page.getByTestId("mais-opcoes").locator("summary").click();
  await page.getByTestId("nome-acrescentada").fill("pasta_saida");
  await page.getByLabel("Obrigatória").uncheck();
  await page.getByTestId("incluir-acrescentada").click();
  const put = pedidos.filter((p) => p.caminho === "/automations/7/requisitos" && p.metodo === "PUT").pop();
  expect((put?.corpo as { decisoes: { extras: unknown[] } }).decisoes.extras).toEqual([
    { nome: "API_SENHA", sensivel: true, obrigatorio: true }, { nome: "PASTA_SAIDA", sensivel: false, obrigatorio: false }]);

  // Dados: a máquina e o dump; o Portal começa quando a versão chega e a tela mostra os passos reais.
  await page.getByTestId("proxima-etapa").click();
  await expect(page).toHaveURL(/etapa=dados$/);
  // A máquina num cartão: se está conectada e se a versão já chegou lá.
  const maquinas = page.getByTestId("prep-maquina");
  await expect(maquinas.locator("[data-maquina=mch_65]")).toContainText("conectada");
  await expect(maquinas.locator("[data-maquina=mch_65]")).toContainText("v0.4.0 a caminho: começa quando chegar");
  await expect(maquinas.locator("[data-maquina=mch_10]")).toContainText("desconectada");
  await expect(page.getByTestId("trilha-dos-dados").locator("li").first()).toHaveAttribute("data-estado", "atual");
  await maquinas.getByRole("radio", { name: "MAQ65" }).check();
  await expect(page.getByTestId("trilha-dos-dados").locator("li").first()).toHaveAttribute("data-estado", "feito");
  await expect(page.getByTestId("soltar-dump")).toBeVisible();  // o foco é importar: escolher ou arrastar os bancos
  await expect(page.getByTestId("bancos-declarados")).toContainText("dados/empresas.db");
  await page.getByTestId("dump-caminho").click();
  await page.getByTestId("prep-caminho").fill("C:\\Dumps\\folha.db");
  await expect(page.getByTestId("dump")).toContainText("arquivo SQLite");
  await expect(page.getByTestId("dump")).toContainText("combina com sqlite");
  await page.getByTestId("prep-salvar").click();
  expect(pedidos.find((p) => p.caminho === "/automations/7/dados/preparacao")?.corpo)
    .toEqual({ maquina_id: "mch_65", tipo: "importar", caminho: "C:\\Dumps\\folha.db" });
  // ADR-078: a etapa termina com os dados recebidos; a restauração acontece no envio às máquinas, sem espera nem
  // "Tentar agora" aqui (e sem precisar voltar a esta etapa).
  await expect(page.getByTestId("dados-recebidos")).toContainText("Dados recebidos.");
  await expect(page.getByTestId("dados-recebidos")).toContainText("Enviar e preparar nas máquinas");
  await expect(page.getByTestId("espera-da-preparacao")).toHaveCount(0);
  await expect(page.getByTestId("tentar-preparacao")).toHaveCount(0);
  await expect(page.getByTestId("trilha-dos-dados").locator("li").nth(2)).toHaveAttribute("data-estado", "no_envio");
  await page.screenshot({ path: `${TELAS}/assistente-dados-escolhido-1440.png`, fullPage: true, animations: "disabled" });

  // Voltar ao ENV: o que foi configurado continua (está no Portal). Assinar e instalar; recarregar abre o mesmo passo.
  await page.getByTestId("etapa-anterior").click();
  await page.getByTestId("mais-opcoes").locator("summary").click();
  await expect(page.getByTestId("acrescentada")).toHaveCount(2);
  await page.getByTestId("proxima-etapa").click();
  await expect(page).toHaveURL(/etapa=dados$/);
  await expect(page.getByTestId("proxima-etapa")).toContainText("Assinar e instalar");
  await page.getByTestId("proxima-etapa-topo").click();
  await expect(page).toHaveURL(/etapa=implantacao$/);
  await expect(page.getByTestId("passo-assinar")).toHaveAttribute("data-feito", "nao");
  await page.reload();
  await expect(page.getByTestId("configurar")).toHaveAttribute("data-etapa", "implantacao");
  await page.screenshot({ path: `${TELAS}/assistente-implantacao-1440.png`, fullPage: true, animations: "disabled" });
  expect(erros).toEqual([]);
});

test("Assinar e instalar: o dump escolhido sobe em partes; sem chave, o admin instala na etapa; a distribuição retomada chega a Pronta para executar", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 1000 });
  const req = requisitos13({});
  const semDados = dados("copia");
  let dd: Record<string, unknown> = { ...semDados, conjunto: { ...semDados.conjunto, principal: null }, maquinas: [], backups: [],
    pendencias: [], operacoes: [], candidatas: [{ id: "mch_65", nome: "MAQ65", conectada: true }], preparacao: null };
  let chaveInstalada = false;
  let declarada = false;
  let assinada = false;
  const conteudo = Buffer.alloc(9 * 1024 * 1024 + 7, 3);  // duas partes de até 8 MB
  const partes: string[] = [];
  let tamanhoDoEnvio = 0;
  const maquinaPronta = { id: 1, maquina_id: "mch_65", nome: "MAQ65", online: true, classe_na_previa: "compativel", estado: "pronta",
    etapa: "disponivel", progresso: 100, motivos: [], erro_codigo: null, erro: null, historico: [{ estado: "pronta", em: em(-30), detalhe: null }],
    atualizado_em: em(-30), iniciado_em: em(-300), terminado_em: em(-30) };
  const distribuicao = { id: "dst_9", versao: { id: 32, automation_id: 7, automacao: "Integração Contábil", chave: "dominio.ic", versao: "0.4.0" },
    criada_por: "TI Biason", criada_em: em(-300), situacao: "concluida", contagem: { pronta: 1 }, limite_simultaneas: 10, maquinas: [maquinaPronta] };
  const { erros, pedidos } = await preparar(page, (r, caminho, corpo) => {
    if (caminho === "/automations/7") return resposta(AUTOMACAO_7);
    if (caminho === "/segredos") return resposta({ segredos: [] });
    if (caminho === "/automations/7/requisitos") return resposta(req);
    if (caminho === "/automations/7/dados" && r.method() === "GET") return resposta(dd);
    if (caminho === "/automations/7/dados/envios" && r.method() === "POST") {
      const pedido = corpo as { nome: string; tamanho: number };
      tamanhoDoEnvio = pedido.tamanho;
      return resposta({ id: "den_1", nome: pedido.nome, tamanho: pedido.tamanho, recebido: 0, sha256: null, concluido: false, expira_em: em(86400) }, 201);
    }
    if (caminho === "/automations/7/dados/envios/den_1" && r.method() === "PUT") {
      const inicio = Number(new URL(r.url()).searchParams.get("inicio"));
      partes.push(String(inicio));
      const recebido = Math.min(tamanhoDoEnvio, inicio + 8 * 1024 * 1024);
      return resposta({ recebido, tamanho: tamanhoDoEnvio });
    }
    if (caminho === "/automations/7/dados/envios/den_1/concluir") {
      return resposta({ id: "den_1", nome: "dados.zip", tamanho: tamanhoDoEnvio, recebido: tamanhoDoEnvio, sha256: "c".repeat(64), concluido: true, expira_em: em(86400) });
    }
    if (caminho === "/automations/7/dados/preparacao/tentar") return resposta(dd);
    if (caminho === "/automations/7/dados/preparacao" && r.method() === "PUT") {
      dd = { ...dd, preparacao: { maquina_id: "mch_65", maquina_nome: "MAQ65", tipo: "importar", envio_id: "den_1", envio_nome: "dados.zip",
        envio_tamanho: conteudo.length, escolhida_em: em(0) } };
      return resposta(dd);
    }
    if (caminho === "/publicacao/automacoes/7") {
      return resposta({ ...PUBLICACAO, declaracao_valida: declarada, declaracao_codigo: declarada ? null : "SEM_DECLARACAO",
        assinar_no_portal: chaveInstalada, impedimento_no_portal: chaveInstalada ? null : "sem_configuracao",
        versoes: { 32: { estado: assinada ? "assinada" : "aguardando", pode_assinar: !assinada, assinada_em: assinada ? em(-400) : null,
          key_id: null, hash_do_manifesto: null } } });
    }
    if (caminho === "/publicacao/declaracao") {
      declarada = true;
      return resposta({ situacao: "recebida", sequencia: 2, valida_ate: em(86400 * 300) }, 201);
    }
    if (caminho === "/publicacao/chave-do-portal") {
      chaveInstalada = true;
      return resposta({ key_id: "5cc8fd3f7f702680", assinar_no_portal: true }, 201);
    }
    if (caminho === "/distribuicoes" && r.method() === "GET") return resposta([{ ...distribuicao, maquinas: undefined, limite_simultaneas: undefined }]);
    if (caminho === "/distribuicoes/dst_9") return resposta(distribuicao);
    if (caminho === "/automations/7/formulario") return resposta({ origem: "manifesto", versao: 0, pode_editar: true, item: null, entrada: [], tipos: [], colunas: [] });
    if (caminho === "/automations/7/itens/destinos") return resposta([{ id: "mch_65", nome: "MAQ65" }]);
    if (caminho === "/automations/7/sources") return resposta([{ id: 1, automation_id: 7, type: "github", integration_id: 3, owner: "biason",
      repository: "robos", branch: "main" }]);
    if (caminho === "/automation-versions/32") return resposta({ id: 32, automation_id: 7, version: "1.2.0", status: "ready",
      source_commit_sha: "c0ffee1234567890c0ffee1234567890c0ffee12", artifact_size: 2_400_000, runtime_id: "python", source_path: null });
    return undefined;
  });

  // Dados: escolher o arquivo; sobe em duas partes, o Portal confere e a escolha leva o envio (não um caminho).
  await abrir(page, "/automations/publicar?automacao=7&publicada=32&etapa=dados");
  await page.getByTestId("prep-maquina").getByRole("radio", { name: "MAQ65" }).check();
  // Os dois bancos de uma vez (e um arquivo que não é desta automação, que fica de fora).
  await page.getByTestId("arquivo-do-dump").setInputFiles([
    { name: "empresas.db", mimeType: "application/octet-stream", buffer: conteudo },
    { name: "progresso.db", mimeType: "application/octet-stream", buffer: Buffer.from("SQLite format 3\u0000") },
    { name: "leia-me.txt", mimeType: "text/plain", buffer: Buffer.from("x") }]);
  await expect(page.locator("[data-caminho='dados/empresas.db']")).toHaveAttribute("data-escolhido", "sim");
  await expect(page.locator("[data-caminho='dados/progresso.db']")).toHaveAttribute("data-escolhido", "sim");
  await expect(page.getByTestId("arquivos-fora")).toContainText("leia-me.txt");
  await page.screenshot({ path: `${TELAS}/assistente-dados-importar-1440.png`, fullPage: true, animations: "disabled" });
  await expect(page.getByTestId("prep-enviar")).toContainText("Enviar e salvar (2 arquivos)");
  await page.getByTestId("prep-enviar").click();  // empacota num .zip, sobe em partes e salva a escolha
  await expect(page.getByTestId("dump-enviado")).toBeVisible();
  expect(partes).toEqual(["0", String(8 * 1024 * 1024)]);
  expect((pedidos.find((p) => p.caminho === "/automations/7/dados/envios")?.corpo as { nome: string }).nome).toBe("dados.zip");
  expect(pedidos.find((p) => p.caminho === "/automations/7/dados/preparacao")?.corpo)
    .toEqual({ maquina_id: "mch_65", tipo: "importar", envio_id: "den_1" });
  await expect(page.getByTestId("dump-enviado")).toContainText("dados.zip");
  // As empresas não vão pelo navegador: o Portal põe no cadastro quando a máquina restaura (ADR-076).
  expect(pedidos.some((p) => p.caminho.startsWith("/automations/7/itens/importar"))).toBe(false);

  // Assinar e instalar: sem chave no Portal, o admin instala ali mesmo; depois, o botão de assinar.
  await page.getByTestId("proxima-etapa-topo").click();
  await expect(page).toHaveURL(/etapa=implantacao$/);
  // A revisão do que vai ser instalado: de onde vem, o commit e o pacote, e o que falta.
  await expect(page.getByTestId("revisao")).toHaveCount(0);  // 17/12/2026: as três etapas logo no alto
  await expect(page.getByTestId("passo-assinar")).toBeVisible();
  // Servidor novo, sem declaração de chaves: primeiro a declaração, ali mesmo; depois a chave.
  await expect(page.getByTestId("enviar-declaracao")).toContainText("SEM_DECLARACAO");
  await page.getByTestId("declaracao-arquivo").setInputFiles({ name: "declaracao-de-chaves-seq2.json", mimeType: "application/json",
    buffer: Buffer.from('{"declaracao": {}}') });
  await page.getByTestId("enviar-declaracao-confirmar").click();
  await expect(page.getByTestId("instalar-chave")).toBeVisible();
  await page.getByTestId("chave-arquivo").setInputFiles({ name: "chave-conteudo-privada.pem", mimeType: "application/x-pem-file",
    buffer: Buffer.from("-----BEGIN ENCRYPTED PRIVATE KEY-----\nabc\n-----END ENCRYPTED PRIVATE KEY-----\n") });
  await page.getByTestId("chave-senha").fill("senha-da-chave");
  await page.getByTestId("instalar-chave-confirmar").click();
  await expect(page.getByTestId("assinar-aqui")).toContainText("Assinar a v");
  expect((pedidos.find((p) => p.caminho === "/publicacao/chave-do-portal")?.corpo as { senha: string }).senha).toBe("senha-da-chave");
  await expect(page.getByTestId("motivo-de-enviar")).toContainText("depois da assinatura");

  // Já assinada e enviada (recarregou): retoma a distribuição desta versão e mostra Pronta para executar.
  assinada = true;
  await page.reload();
  await expect(page.getByTestId("assinada")).toBeVisible();
  await expect(page.getByTestId("passo-enviar")).toHaveAttribute("data-feito", "sim");
  // Instalada, mas o dump ainda não foi importado: nada de "pronta para executar" nem de Executar.
  await expect(page.getByTestId("falta-os-dados")).toContainText("falta preparar os dados");
  await expect(page.getByTestId("executar-agora")).toHaveCount(0);
  // Os dados na linha da própria máquina; nada segura a importação, então a tela pede ao Portal para começar, sozinha.
  await expect(page.locator("[data-maquina=MAQ65]").getByTestId("dados-da-maquina")).toBeVisible();
  await expect.poll(() => pedidos.filter((p) => p.caminho === "/automations/7/dados/preparacao/tentar").length, { timeout: 10_000 })
    .toBeGreaterThan(0);
  await expect(page.getByTestId("passo-pronta")).toHaveAttribute("data-feito", "nao");
  await page.screenshot({ path: `${TELAS}/assistente-esperando-os-dados-1440.png`, fullPage: true, animations: "disabled" });
  // A importação terminou na máquina (dados validados na principal): a tela libera sozinha, sem recarregar.
  dd = { ...dd, preparacao: null, conjunto: { ...(dd.conjunto as object), principal: "mch_65" }, maquinas: [semDados.maquinas[0]] };
  await expect(page.getByTestId("pronta")).toContainText("Pronta em MAQ65", { timeout: 15_000 });
  await expect(page.getByTestId("dados-validados")).toContainText("Dados restaurados e validados nesta máquina");
  // A confirmação na etapa 3, com os atalhos: executar, abrir a automação ou ajustar as variáveis.
  await expect(page.getByTestId("sucesso")).toContainText("está pronta para executar");
  await page.screenshot({ path: `${TELAS}/assistente-pronta-1440.png`, fullPage: true, animations: "disabled" });
  await page.getByTestId("executar-agora").click();
  await expect(page.getByRole("dialog")).toBeVisible();
  expect(erros).toEqual([]);
});
