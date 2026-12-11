# Estado desejado (`desired-state/v1`)

- `desired-state.schema.json`: o que a máquina deve ter (`agent.desired_state`, do Portal para o Agent).
- `desired-state-status.schema.json`: o andamento de cada item (`agent.desired_state.status`, do Agent para o Portal).
- `deteccao-casos.json`: os casos que o Portal (`backend/modules/fleet/domain/deteccao.py`) e o Agent
  (`agent/src/Biason.Agent.Core/Requisitos/`) conferem nos testes. Mudou uma regra abaixo: mude os casos, e os dois
  lados precisam continuar passando.

## Requisitos e regras de detecção (Fase 3, 09/12/2026)

Cada automação do estado desejado pode trazer `requisitos`: o modo (`tela`, `navegador`, `segundo_plano`), os
programas do `automation.yaml` com as regras do catálogo de componentes do Portal, e os acessos. O Agent confere antes
de preparar a versão; faltando algo obrigatório, conta o item como `nao_atende`, com os motivos, e não prepara.
O Portal usa as mesmas regras sobre o inventário (`agent.profile.updated.inventario`) para dizer, antes de distribuir,
se cada máquina é compatível.

As regras são declarativas: nada roda na máquina. Um componente é **achado** se qualquer uma das regras dele acha
alguma coisa; as versões achadas são as de tudo o que as regras acharam.

| Tipo | Onde procura | Como compara `padrao` | Versão |
|---|---|---|---|
| `programa` | `inventario.programas[].nome` | expressão regular, sem diferença de maiúsculas, em qualquer parte do nome | `versao` do programa |
| `executavel` | `inventario.executaveis[].nome` | igual, sem diferença de maiúsculas | `versao` do executável |
| `servico` | `inventario.servicos[].nome` | igual, sem diferença de maiúsculas | não tem |
| `odbc` | `inventario.drivers_odbc[]` | expressão regular, sem diferença de maiúsculas, em qualquer parte | não tem |
| `runtime` | `inventario.runtimes[].chave` | igual | `versao` do runtime |

A expressão regular é o pedaço comum entre Python e .NET: letras, `.`, `[...]`, `^`, `$`, `*`, `+`, `?`, `{m,n}`,
`|`, `(...)`, `\d`, `\s`, `\w` e `\` antes de um símbolo. O Portal recusa no cadastro qualquer `(?`, `\1`... e
expressões com mais de 200 caracteres. O Agent roda com limite de 100 ms; passou disso, não achou.

## Versões

A versão instalada vale pelos números do começo, separados por ponto: `16.0.18129.20158` → 16, 0, 18129, 20158;
`1.8.0_391` → 1, 8, 0; `2024 R1` → 2024. Sem número no começo, a versão é desconhecida.

A faixa é como no pip: cláusulas separadas por vírgula, todas precisam valer. Operadores: `>=`, `<=`, `>`, `<`, `==`,
`!=` e `~=`. Na comparação, a versão mais curta ganha zeros no fim (`16` é `16.0.0.0`). `==16.*` e `!=16.*` comparam
só o começo. `~=2.1` é `>=2.1, ==2.*`; `~=2.1.3` é `>=2.1.3, ==2.1.*`.

Um requisito **atende** quando o componente é achado e: não há faixa, ou alguma versão achada cabe na faixa. A versão
que aparece é a maior achada (com faixa, a maior que cabe nela). Com faixa e
sem versão conhecida (serviço, driver ou versão sem número), não atende. Sem regras (componente fora do catálogo), o
requisito fica **não conferido**: o Portal mostra "requer intervenção" antes de distribuir, e o Agent não barra por ele
(quem distribuiu já viu o aviso; os testes de prontidão da implantação conferem se funciona).

O estado desejado precisa caber em `max_message_bytes` (64 KB, `protocol/v1/limits.json`). Se os requisitos não
couberem, o Portal manda primeiro os das automações que ainda não estão prontas na máquina e deixa sem `requisitos` as
que não couberem; sem `requisitos`, o Agent prepara sem conferir.

## Acessos

`https://host[:porta][/caminho]` ou `host:porta`. O Agent abre uma conexão TCP com até 5 s de espera (`https` sem porta
usa 443, `http` usa 80) e não manda nada por ela. O Portal não confere acessos: só a máquina sabe se alcança.

## Implantação (Fase 4)

O Portal que entende a Fase 4 manda `recursos: ["inventario", "implantacao"]` no estado desejado. Sem o recurso
(Portal antigo), o Agent conta só o que o contrato básico aceita: não manda `inventario`, `etapa`, os estados
`testando` e `aguardando_configuracao`, o `agent.implantacao.relatorio` nem a recusa `IMPLANTACAO_PENDENTE` (usa
`falhou` com o código e `PACKAGE_PREPARATION_FAILED`). As regras de segurança valem nos dois casos.

As dez etapas, nesta ordem (`etapa` no andamento, `etapas` no relatório):

| Etapa | O que o Agent faz |
|---|---|
| `diagnostico` | confere os `requisitos` (Fase 3); faltando algo obrigatório, para antes de baixar (`nao_atende`) |
| `download` | baixa do Portal, retomando de onde parou; progresso, bytes, velocidade e tentativas reais |
| `integridade` | assinatura, hash do pacote e de cada arquivo, chave e versão iguais às do estado desejado |
| `ambiente` | extrai numa pasta temporária e só então move para `automacoes\<chave>\<versão>`; configuração e dados ficam fora da pasta da versão |
| `pre_instalacao` | o Python assinado pelo Portal (runtime) |
| `dependencias` | venv da versão com as wheels do pacote, sem internet, conferidas por hash |
| `configuracao` | grava `configuracoes\<chave>\configuracao.json` com os `valores`; campo obrigatório do `automation.yaml` sem valor (nem padrão): `aguardando_configuracao` |
| `testes` | `python -m portal_automacoes prontidao <pasta> --json --configuracao <arquivo>` no venv da versão |
| `registro` | confere a entrada e grava a versão como disponível no registro local, com a marca da configuração testada |
| `disponivel` | `ok`: a versão pode ser executada |

Testes: só valem para a versão que tem o SDK (contrato 1.2 ou `testes.prontidao`). Sem testes, o relatório diz
`testes.aplicavel: false` e o motivo; a versão fica disponível como antes (nunca conta como aprovada). Teste
obrigatório reprovado ou não verificável: situação `reprovada`, o andamento conta `falhou` com `READINESS_FAILED`, e a
versão não fica disponível.

Retomada: cada etapa concluída e ainda válida é `reaproveitada` (download no disco, venv marcado como pronto, testes
aprovados com a mesma configuração). Mudou a configuração: refaz `configuracao`, `testes` e `registro`. A execução de uma
versão que não está disponível é recusada com `IMPLANTACAO_PENDENTE`.

## Ambiente (Agent 0.5.0)

O Portal que manda `"ambiente"` em `recursos` pode pôr em cada automação o item `ambiente`:
`{marca, variaveis: [{nome, segredo, campo, obrigatorio}], faltando: [segredo]}`. São os nomes das variáveis de
ambiente da aba Requisitos e de qual campo de qual segredo vem cada uma, nunca os valores.

- Na etapa `configuracao`, segredo em `faltando` deixa a versão `aguardando_configuracao`, com os motivos
  `ambiente:<segredo>`. A marca do registro junta a da configuração e a do ambiente: mudou o plano ou a versão de um
  segredo, o Agent refaz `configuracao`, `testes` e `registro`.
- Antes dos testes e de cada execução, o Agent pede os valores (`POST /api/v1/agent-gateway/preparos/{chave}/{versao}/ambiente`,
  ver `contracts/enrollment/v1/README.md`) e os põe só no ambiente do processo: nunca em disco, em log ou na linha de
  comando. Os sensíveis são mascarados (`***`) na saída e no resultado dos testes.
- O Agent recusa nomes reservados (`PATH`, `SYSTEMROOT` e os da plataforma, como os que começam com `PORTAL_`,
  `AUTOMATION_`, `PYTHON` e `BIASON_`); as variáveis da plataforma sempre valem por cima.
- Falhas: o Portal não entregou os valores (`ENVIRONMENT_VALUES_UNAVAILABLE`) ou ainda falta valor
  (`ENVIRONMENT_VALUES_MISSING`). Nos testes, a versão fica aguardando. Na execução, a tentativa falha ao lançar com o
  código.

## Dados (Agent 0.5.0)

O Portal que manda `"dados"` em `recursos` pode pôr em cada automação o item `dados`
(`{conjunto, identidade, papel, estrutura, tipo, tecnologia?, bloqueio, principal_disponivel}`; guia em
`contracts/dados/v1/README.md`, "Estado desejado").

- Na etapa `configuracao`, depois de gravar a configuração e antes dos `testes`, o Agent roda a rotina `validar` da
  versão (se declarada) com a identidade esperada. Sem os dados certos, a versão fica `aguardando_configuracao` com
  `dados:sem_dados`, `dados:identidade` ou `dados:estrutura`. Com `bloqueio` ou a principal fora (`usa_principal`), a
  etapa aguarda (`dados:bloqueado`, `dados:principal_indisponivel`) sem gravar a versão como pendente no registro.
- A marca do registro junta a da configuração, a do ambiente e a dos dados (conjunto, identidade, estrutura, papel e
  tipo): mudou, refaz `configuracao`, `testes` e `registro`. Bloqueio e principal não entram na marca.
- `bloqueio` vale por cima do registro local do Agent quando a revisão chega (com valor, bloqueia; `null`, libera).
- Os testes e as execuções recebem `PORTAL_CONJUNTO_DE_DADOS` (a identidade) e `PORTAL_ESTRUTURA_DOS_DADOS`.
