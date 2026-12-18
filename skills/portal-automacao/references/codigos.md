# Códigos do `portal-automacoes validar` e do `portal-automacoes pacote`

Cada achado traz o código, a gravidade, o arquivo e a linha, o problema e como resolver. **Erro** impede publicar;
**aviso** é fora do padrão. `--corrigir` resolve sozinho os marcados como corrigíveis (sem risco: só cria arquivo que
falta ou acrescenta bloco que não existe no fim do `automation.yaml`). Fonte: `sdk/python/portal_automacoes/conformidade`.

## Manifesto

| Código | Gravidade | O que é | Como resolver |
|---|---|---|---|
| `MANIFESTO_AUSENTE` | erro | falta o `automation.yaml` | `portal-automacoes nova` cria um; ou converta o `portal/automacao.json` |
| `MANIFESTO_ILEGIVEL` | erro | o YAML não lê (aspas, recuo) | corrija na linha indicada |
| `CONTRATO` | erro | um campo fora do contrato (falta, tipo, formato) | veja o campo em `manifesto.md` |
| `MANIFESTO_DUPLICADO` | aviso | há `portal/automacao.json` além do `automation.yaml` | deixe só o `automation.yaml` (serve aos dois modos); se o código ainda lê o antigo, o achado diz onde: troque a leitura antes de apagar |
| `PROGRAMA_REPETIDO` | erro | o mesmo programa duas vezes em `requisitos.programas` (ex.: `excel` e `{id: excel}`) | deixe uma declaração só |
| `RUNTIME_VERSAO_SEM_ASPAS` | aviso | `runtime.version` sem aspas (3.10 vira 3.1) | `version: '3.12'` |
| `SEM_TEMPO_LIMITE` | aviso | sem `execution.timeout_seconds` | acrescente, com folga sobre o maior lote |

## Como inicia

| Código | Gravidade | O que é | Como resolver |
|---|---|---|---|
| `ENTRADA_NAO_ENCONTRADA` | erro | o módulo ou o arquivo do `entrypoint` não existe | confira o nome (pacote/arquivo a partir da raiz, sem `src.`) |
| `FUNCAO_NAO_ENCONTRADA` | erro | o módulo não define a `function` do `entrypoint` | crie a função ou corrija o nome |
| `LAYOUT_SRC` | aviso | o código está em `src/`: no modo agente o Agent procura na raiz e em `application/` | mova o pacote para a raiz |
| `SEM_COMANDO_DIRETO` | aviso | o tipo de entrada não dá comando no modo direto | `direto: {comando: "python -m ..."}` |

## Python, SDK e dependências

| Código | Gravidade | O que é | Como resolver |
|---|---|---|---|
| `PYTHON_VERSION_AUSENTE` | aviso, corrigível | falta o `.python-version` (é ele que diz ao Agent qual Python usar) | `--corrigir` cria com a versão exata deste Python quando ela é a do `runtime.version` |
| `PYTHON_VERSION_INVALIDA` | erro | o `.python-version` não diz uma versão do Python | escreva a versão completa, ex.: `3.12.10` |
| `PYTHON_VERSION_DIVERGENTE` | aviso | `.python-version` e `runtime.version` diferentes | deixe iguais |
| `PYTHON_FORA_DO_REQUIRES` | erro | o `.python-version` não atende o `requires-python` | ajuste um dos dois |
| `SDK_NAO_USADO` | erro | o código não usa o SDK: o Portal não vê nada | `with Automacao.conectar() as a:` |
| `SDK_SEM_VERSAO_MINIMA` | aviso, corrigível | o yaml não diz a versão mínima do SDK | `--corrigir` acrescenta `sdk: {minimo: ...}` |
| `SDK_DESATUALIZADO` | erro | a automação pede um SDK mais novo que o desta máquina | atualize o SDK |
| `SDK_FORA_DAS_DEPENDENCIAS` | aviso | o `portal-automacoes-sdk` não está nas dependências | acrescente ao `pyproject.toml` com `>=` a versão mínima |
| `SDK_SEM_VERSAO` | aviso | o SDK está nas dependências sem versão (ou pelo GitHub) | use `portal-automacoes-sdk>=X.Y.Z` |
| `SEM_DEPENDENCIAS` | erro | o código usa bibliotecas de fora e o projeto não declara nenhuma | `[project] dependencies` no `pyproject.toml` |
| `DEPENDENCIA_NAO_DECLARADA` | aviso | uma biblioteca importada não está nas dependências | acrescente (o aviso diz o nome do pacote, ex.: `pywin32`) |
| `DEPENDENCIA_FORA_DO_REQUIREMENTS` | erro | o `[project] dependencies` do `pyproject.toml` pede uma biblioteca que não está no `requirements.txt`: a máquina instala só o `requirements.txt` e o teste de prontidão "Bibliotecas instaladas" reprova (0.11.1) | acrescente `nome==versão` ao `requirements.txt`; se ela só serve no PC de desenvolvimento (gravar, depurar), mova para `[project.optional-dependencies]` |
| `ARQUIVO_NAO_COMPILA` | erro | erro de sintaxe | corrija na linha indicada |

## Portal, etapas e itens

| Código | Gravidade | O que é | Como resolver |
|---|---|---|---|
| `COMUNICACAO_FORA_DO_SDK` | erro | o código chama a API do Portal ou lê o token do job | use só os métodos da `Automacao` |
| `VARIAVEL_DO_PORTAL` | aviso | o código lê uma variável que é do SDK (`PORTAL_JOB_ARQUIVO`...) | `a.parametros`, `a.itens` ou `job_atual()` |
| `ETAPAS_NAO_DECLARADAS` | aviso, corrigível | o código usa etapas e o yaml não declara nenhuma | `--corrigir` declara as usadas (revise os nomes) |
| `ETAPA_NAO_DECLARADA` | aviso | uma etapa do código não está em `etapas:` | declare, ou use uma declarada |
| `ETAPA_SEM_USO` | aviso | etapa declarada que o código não usa | apague a declaração ou use a etapa |
| `ITENS_NAO_DECLARADOS` | aviso | o código trabalha por item e o yaml não diz o que é um item | `itens: {nome: ..., chave: ...}` |
| `COMPETENCIA_COM_OUTRO_NOME` | aviso | um parâmetro `mes_ano` sem "competencia" na chave: o Painel, o Histórico e os Arquivos não mostram a competência da execução | se ele é a competência, chave `competencia` (e o código que a lê) |
| `SEM_PARADA` | aviso | o código não trata parar nem cancelar | `a.rodar_lote`, `a.dormir`, `@a.ao_cancelar` ou `a.deve_parar()` |
| `JANELAS_SEM_ITENS_JUNTOS` | aviso | o código usa `rodar_lote(janelas=...)` e o Portal mandaria um item por execução | `juntos: true` em `itens:` |
| `SEM_TESTES` | aviso | o projeto não tem `tests/test_*.py` | o `portal-automacoes nova` traz um modelo |

## Prontidão, segredos e configuração (contrato 1.2)

Com `schema_version: '1.2'` as regras desta seção que dizem "erro (1.2)" impedem publicar; nas automações 1.0 e 1.1
são aviso, para não quebrar o que já roda.

| Código | Gravidade | O que é | Como resolver |
|---|---|---|---|
| `SEM_TESTE_DE_PRONTIDAO` | erro (1.2), aviso | automação que o Agent instala sem `testes.prontidao`: ninguém sabe se a máquina consegue rodar | declare os testes e escreva cada função (veja `prontidao.md`) |
| `TESTE_DE_PRONTIDAO_NAO_ENCONTRADO` | erro | `funcao` aponta para módulo ou função que não existe | crie `def nome(t):` no módulo ou corrija `modulo:funcao` |
| `TESTE_DE_PRONTIDAO_REPETIDO` | erro | dois testes com a mesma `chave` | uma chave por teste |
| `TESTE_SEM_CONFERENCIA` | erro | a função não chama `t.conferir` nem `t.nao_verificavel`, ou confere um valor fixo (`t.conferir(True, ...)`) | confira algo real da máquina; quando não der, `t.nao_verificavel("motivo")` |
| `SEGREDO_NAO_DECLARADO` | erro (1.2), aviso | o código lê `a.segredo("x")` e `x` não está em `segredos:` | declare o segredo (chave e campos) |
| `SEGREDO_SEM_USO` | aviso | segredo declarado que o código não lê | apague a declaração ou use o segredo |
| `CONFIGURACAO_NAO_DECLARADA` | erro | o código lê `a.config("x")` (ou `t.config`) e `x` não está em `configuracao:` (ao rodar, dá `KeyError`) | declare o campo em `configuracao:` |

## Variáveis de ambiente e dados (contrato 1.3)

Com `schema_version: '1.3'` os "erro (1.3)" impedem publicar. Antes do 1.3: as variáveis só são comparadas se o
manifesto já tiver `ambiente:`, e o que diz "erro (1.3)" vira aviso.

| Código | Gravidade | O que é | Como resolver |
|---|---|---|---|
| `VARIAVEL_NAO_DECLARADA` | erro (1.3), aviso | o código lê `os.environ["X"]`/`os.getenv("X")` (ou `persistencia.conexao` cita `X`) e `X` não está em `ambiente:` | declare em `ambiente:` (`nome`, `descricao`, `tipo`; `segredo: {chave, campo}` se vem do cofre) |
| `VARIAVEL_SEM_USO` | aviso | variável declarada em `ambiente:` que o código não lê pelo nome escrito | apague a declaração ou leia a variável |
| `VARIAVEL_SEGREDO_NAO_DECLARADO` | erro | `ambiente[].segredo.chave` não está em `segredos:` | declare o segredo (chave e campos) |
| `PERSISTENCIA_NAO_DECLARADA` | erro (1.3), aviso | o código abre banco (`sqlite3`, `psycopg`, `pymysql`, `pyodbc`, `sqlalchemy`...) e `persistencia.tipo` é `nenhuma` | declare `persistencia:` (tipo, tecnologia, estrutura, arquivos) e as rotinas em `manutencao:` |
| `MANUTENCAO_INCOMPLETA` | erro (1.3), aviso | `persistencia` `arquivos` ou `banco_local` sem `manutencao.validar`, `backup` e `restaurar` | aponte para as prontas (`portal_automacoes.dados.padrao:backup`...) ou escreva as suas |
| `MANUTENCAO_NAO_ENCONTRADA` | erro | uma rotina de `manutencao:` aponta para módulo ou função que não existe (no projeto ou, para `portal_automacoes.`, no SDK) | crie `def nome(m):` no módulo ou corrija `modulo:funcao` |

## Segredos, caminhos e endereços

| Código | Gravidade | O que é | Como resolver |
|---|---|---|---|
| `SEGREDO_NO_CODIGO` | erro | senha, token ou chave escrita num arquivo (o valor não aparece no achado) | cofre do Portal e `a.segredo("chave")`; troque a senha se já foi para o Git |
| `CREDENCIAL_EM_VARIAVEL` | aviso | a credencial vem de variável de ambiente da máquina | cofre do Portal e `a.segredo("chave")` |
| `CAMINHO_ABSOLUTO` | aviso | caminho fixo da máquina (`C:\...`, `\\servidor\...`) | parâmetro `pasta`, configuração ou caminho relativo; programa em `requisitos.programas` |
| `ENDERECO_FIXO` | aviso | endereço da rede interna no código | o do Portal vem do SDK; outros, da configuração |

Texto de ajuda com "ex.:" ou "exemplo" não conta como caminho nem endereço. Nos testes, só formatos de token
conhecidos contam como segredo (token de mentira é normal em teste).

## Pacote (`portal-automacoes pacote` e Publicar automação)

O mesmo empacotador roda no PC e no Portal (`sdk/python/portal_automacoes/pacote.py`). Ele decide o que entra nesta
ordem: segurança (chaves, `.env`, `.git/`: nunca entra, nem com `incluir`) → ambientes e caches (`.venv/`, qualquer
pasta com `pyvenv.cfg`, `node_modules/`, `__pycache__/`) → `publicacao.incluir` → padrões do Portal, `.gitignore`,
`.deployignore` e `publicacao.excluir` (a última linha que casa vence; `!` traz de volta; pasta fora leva tudo, como
no Git) → entra. `portal-automacoes pacote` mostra o relatório e monta o ZIP; com `--json`, o relatório inteiro.

| Código | Gravidade | O que é | Como resolver |
|---|---|---|---|
| `PACOTE_SEM_MANIFESTO` | erro | o `automation.yaml` não está na raiz ou ficou fora | publique a pasta raiz do projeto |
| `PACOTE_VAZIO` | erro | nada entra no pacote | confira as regras de exclusão |
| `PACOTE_GRANDE` | erro | o que entra passa do limite do Portal | veja os maiores arquivos e tire o que não vai para as máquinas |
| `PACOTE_COM_MUITOS_ARQUIVOS` | erro | mais de 5.000 arquivos | tire ambientes, dados e saídas |
| `ARQUIVO_GRANDE_DEMAIS` | erro | um arquivo passa de 100 MB (o Portal recusa) | tire do pacote e deixe a automação buscá-lo onde ele está |
| `ARQUIVO_GRANDE` | aviso | um arquivo passa de 50 MB e vai para todas as máquinas a cada versão | se não precisa para rodar, `publicacao.excluir` |
| `ARQUIVO_SENSIVEL` | aviso | um arquivo sensível ficou fora sozinho (chave, `.env`) | nada a fazer no pacote; guarde o valor no cofre do Portal |
| `SEGREDO_NO_PACOTE` | erro | um arquivo que vai para as máquinas tem uma chave ou token em formato conhecido | tire do arquivo, use `a.segredo` e troque a chave |
| `CAMINHO_INVALIDO` | erro | caminho que não serve no Windows (`CON`, `..`, `:`, ponto no fim, mais de 200 letras) | renomeie |
| `CAMINHO_REPETIDO` | erro | dois arquivos que só mudam maiúsculas | deixe um só |
| `CODIGO_FORA_DO_PACOTE` | erro | o `entrypoint` ou um teste de prontidão está numa pasta que fica fora (ex.: `tests/`) | mova o código ou use `publicacao.incluir` |
| `DEPENDENCIAS_FORA_DO_PACOTE` | erro | o `requirements.txt` ou o `pyproject.toml` ficou fora | `publicacao.incluir` |
| `PYTHON_SEM_VERSAO_EXATA` | erro | modo agente: o `.python-version` não diz `3.N.M` (a máquina instala o Python exato) | ex.: `3.12.10`, de um Python publicado no Portal |
| `DEPENDENCIA_SEM_HASH` | erro | modo agente, pacote montado no PC: uma linha do `requirements.txt` sem `==` e `--hash` | publique pelo Portal (basta `nome==versão`) ou `pip-compile --generate-hashes` |
| `DEPENDENCIAS_SEM_WHEELS` | erro | modo agente, pacote montado no PC: falta a wheel de uma dependência em `wheels/` | publique pelo Portal (ele busca as wheels) ou `pip download -r requirements.txt --only-binary=:all: --platform win_amd64 -d wheels` |
| `WHEEL_COM_HASH_DIFERENTE` | erro | a wheel não é a que o `requirements.txt` trava | tire o hash da linha (o Portal calcula) ou baixe a wheel de novo |
| `LISTA_INVALIDA` | erro | o navegador mandou somada uma pasta que não é das que ficam sempre fora | escolha a pasta de novo |
| `DESCRICAO_SUBSTITUIDA` | aviso | o projeto tem um `.portal/automacao.json`: o pacote leva o que o Portal gera do `automation.yaml` (o Agent lê dele na máquina) | tire o arquivo do projeto |
| `ATALHO_IGNORADO` | aviso | atalho (link) não entra | copie o conteúdo para dentro do projeto, se precisar |
| `PASTA_ILEGIVEL` | aviso | não deu para ler uma pasta | confira as permissões |
| `ARQUIVO_ILEGIVEL` | aviso | não deu para ler um arquivo | confira as permissões |

Publicando pelo Portal (GitHub ou pasta), basta `nome==versão` em cada linha do `requirements.txt`: o Portal busca a
wheel de cada uma para Windows 64 bits no PyPI, confere o hash e o que cada uma pede, e põe as wheels e o
`requirements.txt` com hash no pacote. O `portal-automacoes-sdk` vem do próprio Portal, na versão dele,
mesmo sem linha no `requirements.txt`: deixe-o só no `pyproject.toml`, com `>=`.

| Código | Gravidade | O que é | Como resolver |
|---|---|---|---|
| `DEPENDENCIA_SEM_VERSAO_EXATA` | erro | uma linha do `requirements.txt` não é `nome==versão` (faixa, URL, opção do pip) | escreva a versão exata (ex.: `pyyaml==6.0.3`) |
| `DEPENDENCIA_REPETIDA` | erro | a mesma dependência em duas versões | deixe uma linha só |
| `DEPENDENCIA_SEM_WHEEL` | erro | a versão não existe no PyPI, foi retirada ou não tem wheel para Windows 64 bits com este Python | escolha uma versão com wheel `win_amd64` (ou pura, `py3-none-any`) |
| `DEPENDENCIA_EM_CONFLITO` | erro | uma dependência pede outra numa versão que a lista não tem | ajuste a versão de uma das duas |
| `DEPENDENCIA_PARA_OUTRO_PYTHON` | erro | a wheel pede outro Python (`Requires-Python`) | escolha uma versão que aceite o `.python-version` |
| `DEPENDENCIA_ACRESCENTADA` | aviso | uma dependência pedida por outra não estava na lista e entrou na versão mais nova aceita | fixe a linha no `requirements.txt` para publicar sempre o mesmo |
| `DEPENDENCIAS_DEMAIS` | erro | mais de 300 dependências | tire o que a automação não usa na máquina |
| `WHEEL_INVALIDA` | erro | a wheel não tem um `METADATA` legível | escolha outra versão |
| `WHEEL_PARA_OUTRA_MAQUINA` | erro | uma wheel do `wheels/` do repositório não instala em Windows 64 bits com este Python | tire do repositório: o Portal busca a certa |
| `SDK_EM_OUTRA_VERSAO` | erro | o `requirements.txt` pede um SDK diferente do que o Portal tem | tire a linha do `requirements.txt`: o Portal põe o SDK dele |
| `SDK_INDISPONIVEL` | erro | o Portal não tem a pasta do SDK para montar a wheel | avise quem cuida do Portal |
| `INDICE_INDISPONIVEL` | erro | o Portal não alcançou o PyPI, ou um arquivo chegou com hash diferente do publicado | prepare de novo; se repetir, confira a internet do servidor do Portal |

O Portal acrescenta, ao preparar a publicação: `EXTENSAO_RECUSADA` (erro: `.exe`, `.bat`, `.ps1`, `.js` e outros
que o tipo de entrada não usa), `VERSAO_JA_PUBLICADA` (erro: a mesma versão com outro conteúdo, e ela já foi assinada,
enviada ou executada; mude `automation.version` para o número sugerido), `VERSAO_SERA_SUBSTITUIDA` (aviso: a mesma
versão com outro conteúdo, mas nada a usou ainda; publicar põe o conteúdo novo no lugar dela, sem subir o número),
`RUNTIME_NAO_PUBLICADO` (aviso: publique o Python em Runtimes antes de assinar),
`AUTOMACAO_APAGADA` (aviso: o `id` é de uma automação apagada do catálogo; publicar traz ela de volta com esta versão,
e o histórico continua; se é outra automação, mude o `id`) e
`PORTAL_<código>` (erro do validador de ZIP do Portal) e `INDICE_INVALIDO` (erro: o endereço do índice de
pacotes configurado no Portal não é `https://`).
