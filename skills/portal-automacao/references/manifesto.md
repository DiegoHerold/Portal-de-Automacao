# `automation.yaml` (contrato 1.3)

O manifesto da automação: o único que o projeto tem, o mesmo nos dois modos (agente e direto). O Portal confere com o
contrato ao importar; o `portal-automacoes validar` confere o mesmo contrato antes. Fonte:
`contracts/manifests/automation-manifest.schema.json` no repositório do Portal (exemplos válidos e inválidos em
`contracts/examples/*/documents/automation-manifest--*.json`).

## Exemplo completo

```yaml
schema_version: '1.3'
automation:
  id: dominio.integracao_contabil      # minúsculas, números e . _ -; não muda depois de publicada
  name: Integração Contábil · Folha    # o nome na tela
  version: 1.2.0                       # semver; cada publicação, uma versão nova
  description: Integração contábil da folha, por empresa.
runtime:
  id: python
  version: '3.12'                      # entre aspas: sem aspas, 3.10 vira 3.1
entrypoint:
  type: python-module
  module: dominio_folha.pela_janela    # python -m <module>, a partir da raiz do projeto
execution:
  mode: tela                           # tela | navegador | segundo_plano
  timeout_seconds: 43200
sdk:
  minimo: 0.13.0                       # a versão do SDK que a automação precisa
parametros:                            # o que se informa ao pedir uma execução
- chave: competencia
  rotulo: Competência
  tipo: mes_ano
  obrigatorio: true
itens:                                 # o que é um item
  nome: Empresa
  chave: codigo
  grupo: matriz_codigo
  atributos:                           # JSON Schema dos dados de cada item
    type: object
    properties:
      codigo: {type: string, title: Código}
      matriz_codigo: {type: string, title: Matriz}
etapas:                                # as chaves que o código usa em a.etapa(...)
- chave: iniciar
  nome: Abrir a Domínio
  por_item: false
- chave: rubricas
  nome: Conferir rubricas
configuracao:                          # o que muda de uma máquina para outra; o código lê com a.config("chave")
- chave: pasta_dominio
  rotulo: Pasta da Domínio
  tipo: pasta
  padrao: 'C:\Contabil'
  obrigatorio: true
segredos:                              # o que o código lê com a.segredo("chave"); o valor fica no cofre do Portal
- chave: dominio
  campos: [usuario, senha]
ambiente:                              # 1.3: TODA variável que o código lê (os.environ, os.getenv); [] se nenhuma
- nome: DOMINIO_DB_USER
  descricao: Usuário do banco da Domínio
  segredo: {chave: dominio, campo: usuario}   # vem do cofre: o valor não é digitado de novo
- nome: DOMINIO_ODBC_DSN
  descricao: Fonte ODBC da Domínio nesta máquina
  tipo: texto
  padrao: DominioFolha
  escopo: maquina                      # cada máquina tem o seu valor
  validacao: {tamanho_maximo: 60}
persistencia:                          # 1.3: o que fica entre execuções; {tipo: nenhuma} quando nada fica
  tipo: banco_local
  tecnologia: sqlite
  estrutura: 2                         # a versão da estrutura dos dados que esta versão espera
  arquivos: [base/empresas.db]         # relativos à pasta de dados (a.pasta_de_dados())
manutencao:                            # 1.3: as rotinas dos dados (modulo:funcao); as prontas do SDK servem a SQLite e arquivos
  validar: portal_automacoes.dados.padrao:validar
  inicializar: portal_automacoes.dados.padrao:inicializar
  backup: portal_automacoes.dados.padrao:backup
  restaurar: portal_automacoes.dados.padrao:restaurar
  migrar: dominio_folha.dados:migrar   # os passos de migração são da automação
requisitos:                            # o que a máquina precisa ter
  programas:
  - dominio-folha                      # pela chave do catálogo de componentes do Portal
  - id: excel
    versao: '>=16'
    obrigatorio: false                 # sem ele, só avisa
  acessos: ['DB-BIASON.intranet.biason.net:2638']
testes:                                # rodam na máquina de destino ao instalar (portal-automacoes prontidao)
  prontidao:
  - chave: dominio_instalada
    nome: A Domínio está instalada
    funcao: dominio_folha.prontidao:dominio_instalada
    tempo_limite_s: 30
publicacao:                            # além do .gitignore e do .deployignore
  incluir: ['modelos/*.xlsx']
  excluir: ['planilhas_de_teste/']
direto:                                # só para o modo direto
  cadastro: python -m dominio_folha.cadastro_portal
```

## Campos

| Campo | Obrigatório | O que é |
|---|---|---|
| `schema_version` | sim | `'1.3'` (aceita `'1'`, `'1.0'`, `'1.1'` e `'1.2'` das automações antigas; a partir de `'1.2'` o validador cobra testes de prontidão e segredos declarados; com `'1.3'`, também `ambiente` e `persistencia`) |
| `automation` | sim | identidade: `id`, `name`, `version` (obrigatórios), `description`, `category` |
| `runtime` | sim | `id` (ex.: `python`) e `version` |
| `entrypoint` | sim | como inicia: `type` e o que o tipo pede (abaixo) |
| `execution` | sim | `mode` (obrigatório), `timeout_seconds` (sem ele, 300 s), `graceful_cancellation_seconds` |
| `sdk` | não (o validador cobra) | `minimo`: a versão mínima do SDK |
| `parametros` | não | campos do pedido de execução (abaixo); `parameters` é o nome antigo |
| `configuracao` | não | o que muda de uma máquina para outra (mesmo formato de `parametros`); o código lê com `a.config("chave")`, o teste de prontidão com `t.config("chave")`. Valor vem do Portal para cada máquina, senão de `PORTAL_CONFIG_<CHAVE>`, senão do `padrao`. Senha não é configuração: é segredo |
| `itens` | não | o que é um item: `nome`, `chave` (obrigatórios), `grupo`, `rotulo`, `atributos`, `afetam_trabalho`, `juntos` (`true`: o pedido vira uma execução só, com todos os itens, em vez de uma por grupo; só para quem trata vários ao mesmo tempo com `rodar_lote(janelas=...)`, SDK 0.16.0; o Executar pede todos os itens ativos por padrão e escolher fica opcional). A caixa "Incluir as filiais" só aparece com `grupo`. Com `selecionar: false`, executar usa todo o cadastro ativo, sem seleção de itens ou filiais (GOB); `juntos` continua controlando o job único |
| `etapas` | não (o validador cobra quando o código usa) | lista de `chave` (obrigatória), `nome`, `por_item`, `por_tarefa` |
| `requisitos` | não | `programas`: os programas que a máquina precisa ter, pela chave (`dominio-folha`) ou com versão e obrigatoriedade (`{id: excel, versao: '>=16', obrigatorio: false}`); `acessos`: endereços que a automação precisa alcançar (`https://host` ou `host:porta`), conferidos no diagnóstico |
| `segredos` | não (1.2 cobra quando o código usa) | os segredos que o código lê: `chave`, `campos`, `obrigatorio` (padrão true), `descricao`. O Portal mostra o que falta ligar antes de instalar |
| `testes` | não (1.2 cobra no modo agente) | `prontidao`: lista de `chave`, `nome`, `funcao` (`modulo:funcao`), `obrigatorio` (padrão true), `tempo_limite_s` (padrão 120), `usa_a_tela`, `descricao`. Veja `prontidao.md` |
| `ambiente` | sim no 1.3 (pode ser `[]`) | toda variável de ambiente que o código lê (abaixo). O Portal mostra os nomes na configuração e a pessoa só escolhe de onde vem cada valor; o Agent põe no processo. Na máquina não existe `.env` |
| `persistencia` | sim no 1.3 (pode ser `{tipo: nenhuma}`) | o que fica entre uma execução e outra (abaixo). Os dados nunca vão no pacote nem passam pelo Portal |
| `manutencao` | 1.3 cobra com `arquivos` ou `banco_local` | as rotinas dos dados, cada uma `modulo:funcao` (abaixo); o Agent roda só estas, pela `portal-automacoes manutencao` |
| `publicacao` | não | `incluir` e `excluir`: padrões no formato do `.gitignore`, aplicados depois dele e do `.deployignore`. `incluir` nunca vence a regra de segurança (`.env`, chaves, certificados) |
| `direto` | não | modo direto: `comando` (outro jeito de iniciar) e `cadastro` (comando que lista os itens da máquina) |
| `resources` | não | `memory_mb`: a memória livre que a máquina precisa ter para receber a execução; faltando, ela espera na fila. Sem declarar: 512. A de tela e a de navegador não são encerradas por memória; na de segundo plano, o mesmo número é o teto: passou dele, o Agent encerra tudo |
| `capabilities`, `exclusive_resources`, `schemas` | não | o que a máquina precisa ter e o que a automação ocupa sozinha |
| `id`, `name`, `version` soltos no topo | não | forma antiga da identidade (1.0); use o bloco `automation` |

### `entrypoint.type`

| Tipo | Pede | Inicia com |
|---|---|---|
| `python-module` | `module` | `python -m <module>` |
| `python-function` | `module` e `function` | `python -c "import <module>; <module>.<function>()"` |
| `powershell-script` | `path` (relativo) | `powershell -File <path>` |
| `executable` | `path` (relativo) | o executável |
| `externa`, `local` | nada | a automação roda fora (modo direto ou pasta da máquina) |

`argumentos`: lista de textos passados ao início. Caminhos sempre relativos à pasta, sem `..`.

### Campos de `parametros` e `configuracao`

Cada campo: `chave` (minúsculas, números e `_`) e `rotulo` (obrigatórios), `tipo`, e opcionalmente `obrigatorio`,
`padrao`, `ajuda`, `opcoes` (para `lista`, de 1 a 100), `estrutura` (para `json`) e `afeta_trabalho`. Tipos: `texto`, `texto_longo`, `numero`, `inteiro`,
`sim_nao`, `data`, `mes_ano`, `lista`, `email`, `pasta`, `json`.

### `ambiente` (1.3)

Cada variável: `nome` (obrigatório, maiúsculas como o código lê), `descricao`, `tipo` (`texto`, `inteiro`, `numero`,
`sim_nao`, `email`, `url`, `caminho`, `lista`, `json`; sem ele, texto), `obrigatorio` (padrão true: sem valor, a
máquina não fica pronta), `sensivel` (sem ele, o Portal decide pelo nome; sensível nunca tem `padrao`), `padrao`,
`validacao` (`expressao`, `minimo`, `maximo`, `tamanho_maximo`, `opcoes`), `escopo` (`geral`, padrão, ou `maquina`:
cada máquina com o seu valor) e `segredo` (`{chave, campo}`: o valor vem de um campo de um segredo de `segredos:`).
As variáveis que o Agent e o SDK já entregam (`PORTAL_*`) e as do Windows (`PATH`, `TEMP`...) não se declaram.

### `persistencia` (1.3)

`tipo` (obrigatório): `nenhuma`, `arquivos` (só arquivos na pasta de dados), `banco_local` (um banco que só a máquina
principal usa, ex.: SQLite na pasta de dados), `banco_compartilhado` (servidor de banco na principal, outras máquinas
pela rede) ou `banco_externo` (servidor que nenhum Agent administra). Com banco, `tecnologia` (`sqlite`,
`postgresql`, `mysql`, `mariadb`, `sqlserver`, `arquivos`, `outro`); com `arquivos` e `banco_local`, `arquivos` (os
arquivos e pastas dos dados, relativos à pasta de dados). Mais: `conjunto` (o nome lógico; sem ele, a chave da
automação), `versoes` (do banco, como no pip), `estrutura` (a versão da estrutura dos dados que esta versão espera:
maior que a dos dados, o Portal pede a migração; menor, a versão não roda sobre eles), `conexao` (`variaveis` de
`ambiente` e o `segredo` da conexão, nunca o valor), `ferramentas` (programas da manutenção, ex.: `pg_dump`) e
`capacidades` (`backup`, `restauracao`, `migracao`, `replicacao`, `uso_simultaneo`).

### `manutencao` (1.3)

`inicializar`, `backup`, `restaurar`, `migrar`, `validar`, `verificar_estrutura`, `diagnosticar` e `replicar`, cada
uma `modulo:funcao` que recebe o contexto `m`. As prontas para SQLite e arquivos ficam em
`portal_automacoes.dados.padrao` (veja `sdk.md`, seção 9). Com `persistencia` `arquivos` ou `banco_local`, `validar`,
`backup` e `restaurar` são obrigatórias.

## Regras que o contrato confere

- `id` no formato de chave; `version` semver completo (`1.0.0`, não `1.0`).
- `execution.mode` declarado (ou `interactive_session: true`, a forma antiga de tela).
- `python-module` com `module`; `python-function` com `module` e `function`; script e executável com `path`.
- `lista` com `opcoes`; programas de `requisitos` sem repetir; versão de programa como no pip (`>=16`, `>=10,<11`).
- `testes.prontidao[].funcao` no formato `modulo:funcao`; caminhos de `publicacao` relativos, sem `..`.
- Até 60 etapas, 60 parâmetros, 32 argumentos.
- 1.3: `ambiente` e `persistencia` presentes; nome de variável em maiúsculas; variável sensível sem `padrao`;
  `persistencia` com banco pede `tecnologia`, com `arquivos`/`banco_local` pede `arquivos`; rotinas no formato
  `modulo:funcao`.

O validador do SDK confere também o que o contrato não alcança: se o módulo existe, se as etapas do código estão
declaradas, se as funções de prontidão existem e conferem algo, se os segredos e a configuração que o código lê
estão declarados, `.python-version`, dependências, SDK, segredos escritos no código e caminhos; no 1.3, se toda
variável lida está em `ambiente`, se o banco que o código abre está em `persistencia` e se as rotinas de
`manutencao` existem (veja `codigos.md`).
