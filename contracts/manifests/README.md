# Manifesto da automação (`automation.yaml`)

Contrato 1.3: [`automation-manifest.schema.json`](automation-manifest.schema.json). Aceita os manifestos 1.0, 1.1 e 1.2.

| Versão | O que trouxe |
|---|---|
| 1.0 | identidade, runtime, entrada, execução, parâmetros, itens, etapas |
| 1.1 (09/12/2026) | `sdk.minimo`, `requisitos.programas`, `configuracao` |
| 1.2 (09/12/2026) | programas com versão e obrigatoriedade, `requisitos.acessos`, `segredos`, `testes.prontidao` e `publicacao` (regras do pacote). Declarar `'1.2'` liga as regras mais exigentes do validador (teste de prontidão e segredos declarados viram erro) |
| 1.3 (11/12/2026) | `ambiente` (toda variável de ambiente que o código lê: tipo, obrigatoriedade, sensível, padrão, validação, escopo e de que segredo vem), `persistencia` (o que fica entre execuções: tipo, tecnologia, versão da estrutura, arquivos, conexão, capacidades) e `manutencao` (as rotinas dos dados, `modulo:funcao`; as prontas do SDK em `portal_automacoes.dados.padrao`). `ambiente` e `persistencia` são obrigatórios no 1.3 (mesmo vazios); o validador cobra variável lida e não declarada, banco aberto sem `persistencia` e `arquivos`/`banco_local` sem `validar`, `backup` e `restaurar` (ADR-071; dados em `contracts/dados/v1`) |

Acréscimos opcionais sem versão nova: `itens.juntos` (18/12/2026, ADR-083): o pedido vira uma execução só com todos os
itens, para a automação que trata vários ao mesmo tempo (`rodar_lote(janelas=...)`, SDK 0.16.0). Portal ou Agent mais
antigo ignora o campo.

Mudança no contrato é sempre compatível com o que já foi publicado: campo novo é opcional e regra nova mais exigente
vale só para quem declara a versão nova.

- **Guia campo a campo, com exemplo completo:**
  [`skills/portal-automacao/references/manifesto.md`](../../skills/portal-automacao/references/manifesto.md)
  (um teste confere que o guia cita todo campo do contrato e que o exemplo passa nele).
- **Exemplos válidos e inválidos:** `contracts/examples/{valid,invalid}/documents/automation-manifest--*.json`.
- **Quem confere:** o Portal, ao importar (ZIP, GitHub, pasta da máquina, nova versão), recusa o que estiver fora,
  com o campo e o motivo (`MANIFEST_CONTRACT_INVALID`); o SDK confere o mesmo contrato antes, na máquina de quem
  escreve (`portal-automacoes validar`). Versões já guardadas continuam sendo lidas mesmo se o contrato ficou mais
  exigente.
- **Cópia no SDK:** `sdk/python/portal_automacoes/contrato/` tem uma cópia idêntica (um teste do SDK confere).
  Mudou o contrato aqui, copie para lá.
