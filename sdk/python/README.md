# SDK Python do Portal de Automações

Para a automação contar ao Portal o que está fazendo: etapas, itens, progresso, log,
passos com imagem e itens que precisam de uma pessoa. O mesmo código funciona no
**modo agente** (a automação fala só com o Agent local) e no **modo direto** (fala
direto com o Portal por HTTPS). O modo vem da configuração, nunca do código.

Contrato: [`contracts/automation-events/v1`](../../contracts/automation-events/v1/README.md).

## Instalação

```powershell
pip install .\sdk\python            # eventos
pip install .\sdk\python[imagens]   # com imagens dos passos (Pillow)
```

## Criar, conferir, testar e empacotar (0.10.0; prontidão, configuração e pacote na 0.11.0)

```powershell
portal-automacoes nova minha_automacao --nome "Minha automação" --item Empresa --modo tela
portal-automacoes conferir [pasta] [--job ARQ] [--rodar | --sem-rodar] [--sem-prontidao] [--sem-pytest] [--json]
portal-automacoes validar [pasta] [--corrigir] [--json]
portal-automacoes testar [pasta] [--rodar] [--job tests/job_exemplo.json]
portal-automacoes prontidao [pasta] [--json] [--so CHAVE] [--configuracao maquina.json]
portal-automacoes pacote [pasta] [--saida pacote.zip] [--json] [--sem-validar]
portal-automacoes manutencao <acao> [pasta] [--json] [--arquivo F] [--identidade U] [--nova-identidade U] [--estrutura-alvo N] [--substituir]
```

- `nova` cria o projeto já no padrão: `automation.yaml` (contrato 1.3), o código no lote padrão, um teste de
  prontidão, `pyproject.toml` com o SDK, `.python-version` com a versão exata (`--python 3.12.10`; com `3.12`, a
  deste Python quando é a mesma), testes que rodam sem o Portal, `tests/job_exemplo.json` e `docs/etapas.md`.
- `conferir` (0.15.0) faz tudo de uma vez e mostra o que falta para publicar: o `validar`, os testes do projeto, a
  automação sem o Portal (menos a de tela, que abre o programa: essa só com `--rodar`), os testes de prontidão e o
  pacote, num relatório organizado pelas seções da lista de critérios
  ([`skills/portal-automacao/references/criterios.md`](../../skills/portal-automacao/references/criterios.md)). Cada
  linha é **ok**, **ERRO** (impede publicar), **AVISO** (fora do padrão), **REVISAR** (só uma pessoa garante: pendência,
  cancelar, continuação, arquivos entregues) ou **FAZER** (o que configurar no Portal depois de publicar). Sai com 1 se
  algo impede publicar. Rode com o Python da pasta do projeto (o `.venv` dele): é com ele que os testes e a
  prontidão rodam.
- `validar` confere o projeto: o `automation.yaml` contra o contrato
  ([`contracts/manifests`](../../contracts/manifests/README.md)), a entrada, o uso do SDK, as etapas do código contra
  as declaradas, `.python-version`, dependências, segredos e caminhos fixos. Cada achado traz código, arquivo, linha
  e como resolver (lista em [`skills/portal-automacao/references/codigos.md`](../../skills/portal-automacao/references/codigos.md));
  `--corrigir` aplica só o que não tem risco. Sai com 1 se houver erro.
- `testar` valida, roda os testes do projeto e, com `--rodar`, a automação de verdade com o Portal desligado
  (`PORTAL_MODO=desligado`; os eventos vão para o arquivo de `PORTAL_REGISTRO_ARQUIVO`), conferindo que a execução
  terminou bem, que cada item do job foi feito e que as etapas usadas estão declaradas. Desde a 0.15.0, o que vai por
  fora dos eventos (arquivos, imagens, e-mails) fica anotado em `<registro>.entregas.jsonl` e aparece no resumo.
- `prontidao` (0.11.0) roda os testes de prontidão: os do padrão (Python do `.python-version`, dependências
  instaladas, SDK mínimo, entrada encontrada, configuração obrigatória com valor, endereços de `requisitos.acessos`)
  e os de `testes.prontidao` do `automation.yaml`, cada um num processo próprio com tempo limite. Teste que não
  confere nada é reprovado; `t.nao_verificavel` num obrigatório deixa a máquina não pronta. Sai com 0 só se todos os
  obrigatórios passaram; `--json` é o resultado que o Agent manda ao Portal. Também roda como
  `python -m portal_automacoes prontidao`. Guia: [`skills/portal-automacao/references/prontidao.md`](../../skills/portal-automacao/references/prontidao.md).
- `pacote` (0.11.0) é o empacotador único, o mesmo que o Portal usa ao publicar do GitHub ou de uma pasta
  (`portal_automacoes/pacote.py`). Decide o que entra nesta ordem: segurança (`.env`, chaves, `.git/`: nunca entra) →
  ambientes e caches (`.venv/`, pasta com `pyvenv.cfg`, `node_modules/`) → `publicacao.incluir` → padrões do Portal,
  `.gitignore`, `.deployignore` e `publicacao.excluir` (a última linha que casa vence). Mostra o relatório (o que
  entra, o que fica fora e por quê, os maiores arquivos, os sensíveis e as pendências), roda o `validar` e procura
  chaves em formato conhecido nos arquivos que entram. Com `--saida` e sem erro, monta o ZIP determinístico (mesmo conteúdo,
  mesmo SHA-256) com o manifesto de publicação ao lado. `--json` devolve o relatório inteiro. Sai com 1 se algo impede.
- `manutencao` (0.13.0) roda uma rotina de manutenção dos dados (`manutencao` do `automation.yaml` 1.3): `validar`,
  `inicializar`, `backup`, `restaurar`, `migrar`, `verificar_estrutura`, `diagnosticar`, `replicar` e `testar_backup`,
  na pasta de `PORTAL_PASTA_DE_DADOS`. O Agent roda como `python -m portal_automacoes manutencao ... --json` e lê o
  resultado `biason-manutencao/1`. As rotinas prontas para SQLite e arquivos ficam em `portal_automacoes.dados.padrao`
  (backup consistente com o banco em uso, restauração conferida pelo SHA-256 e trocada de uma vez, identidade e
  estrutura gravadas dentro dos dados, migração em passos com backup de proteção). Guia:
  [`skills/portal-automacao/references/sdk.md`](../../skills/portal-automacao/references/sdk.md), seção 9; contrato:
  [`contracts/dados/v1`](../../contracts/dados/v1/README.md). O validador (0.13.0) cobra no 1.3 toda variável de
  ambiente lida em `ambiente`, banco aberto com `persistencia` declarada e as rotinas de manutenção existentes.

A skill [`skills/portal-automacao`](../../skills/portal-automacao/SKILL.md) ensina a IA a seguir esse caminho
(`skills\instalar.ps1` instala no Claude Code desta máquina).

### Lote padrão (0.10.0)

```python
from portal_automacoes import Automacao, ErroDeNegocio, Item, ItemIgnorado

def processar(a: Automacao, item: Item) -> None:
    if item.atributos.get("ativo") is False:
        raise ItemIgnorado("inativo")
    with a.etapa("rubricas"):
        if not a.parametros.get("competencia"):
            raise ErroDeNegocio("falta a competência")
        ...

with Automacao.conectar() as a:
    a.rodar_lote(lambda item: processar(a, item), preparar=abrir, finalizar=lambda r: a.log(r.resumo()))
```

`a.rodar_lote` lê os itens do job (`a.itens`), põe cada grupo junto (a matriz primeiro), abre e fecha cada item,
mostra o progresso, atende "parar depois do item" e decide pelo tipo do erro: `ItemIgnorado` (ignorado, com o
motivo), `ErroDeNegocio` e `ErroTemporario` (erro do item, o lote segue), `ErroFatal` (o lote para). Qualquer outra
exceção vira erro do item com o lugar do código no log. Algum item com erro: a execução termina com atenção;
nenhum deu certo: `ErroDoLote` e erro. O resumo ("8 ok, 1 com erro") vai para o Portal. Na execução continuada,
`item.ja_feita("etapa")` diz o que já terminou antes.

#### Várias janelas ao mesmo tempo (0.16.0)

Para site ou programa que aceita mais de uma janela na mesma máquina. `janelas=3` trata três itens ao mesmo tempo;
`abrir_janela(numero)` abre e fecha cada janela, e o que ela entrega chega no segundo argumento de `processar`:

```python
@contextmanager
def abrir(numero):
    with sync_playwright() as p:              # um Playwright por janela: ele só funciona na thread que o abriu
        navegador = p.chromium.launch(headless=False)
        try:
            yield navegador.new_page()
        finally:
            navegador.close()

def processar(item, pagina):
    with a.etapa("consulta"):
        a.passo("Lista aberta", imagem=pagina.screenshot())   # o print desta janela, gravado no item dela

a.rodar_lote(processar, janelas=3, abrir_janela=abrir, primeira_sozinha=True)
```

No `automation.yaml`, declare `itens.juntos: true`; sem isso o Portal manda um item (ou grupo) por execução e as outras
janelas não têm o que fazer (o `validar` avisa, `JANELAS_SEM_ITENS_JUNTOS`).

- É uma execução só: um progresso, um resultado, um "Parar". O Portal mostra uma tela ao vivo por janela.
- As janelas abrem uma de cada vez e pegam o próximo item da mesma fila; um grupo fica inteiro na mesma janela.
- `primeira_sozinha=True`: as outras só abrem depois que a primeira terminou um item sem erro (o login vale para todas).
- Janela que se perde (fechada, sem login): levante `JanelaPerdida("motivo")`. Ela sai, e o item dela volta para a
  fila e outra janela faz (0.16.3; uma vez só: se derrubar a segunda janela também, fica com erro). Janela que sai no
  primeiro item dela (não entrou) não conta essa vez: o problema é dela (0.16.4). Quem acabou a fila espera enquanto
  outra janela está num item, porque ele ainda pode voltar. As outras terminam a lista; sem nenhuma, o lote para com
  esse motivo.
- O que as janelas dividem (um dicionário, um arquivo) precisa de `threading.Lock` na automação.
- Print é da janela (`pagina.screenshot()`), nunca da tela inteira: ela mostraria as três.
- Threads próprias, sem o lote: `with a.janela():` dá à thread o seu próprio item.

| Método (0.10.0) | O que faz |
|---|---|
| `a.parametros`, `a.itens` | Os do job (vazios fora de um job) |
| `a.rodar_lote(processar, itens=None, preparar=, finalizar=, por_grupo=True, grupo_depende_do_primeiro=False, janelas=1, abrir_janela=None, primeira_sozinha=False)` | O laço por item padrão (janelas: 0.16.0); devolve `ResultadoDoLote` |
| `a.tentar(funcao, vezes=3, espera_s=5, erros=(ErroTemporario,))` | Repete o que falha de passagem, esperando mais a cada vez |
| `a.dormir(segundos)` | Espera que atende o cancelamento na hora |
| `a.handler_de_log(nivel)` | `logging` do Python para o Portal |
| `a.marcar_atencao()`, `a.resumo_da_execucao(texto)` | Situação e resumo do fim da execução |

## Uso

```python
from portal_automacoes import Automacao

with Automacao.conectar(versao_automacao="2.3.0") as a:
    with a.etapa("iniciar"):
        a.log("Abrindo a Domínio")
        a.passo("Domínio carregada", tipo="abriu", imagem=print_da_janela())
    for empresa in empresas:
        with a.item(empresa.codigo, rotulo=empresa.nome, grupo=empresa.matriz,
                    configuracao={"separar_por_custo": empresa.separa}):
            with a.etapa("rubricas", tarefas_previstas=len(centros)) as etapa:
                for i, centro in enumerate(centros, 1):
                    a.progresso(i, len(centros), f"centro {centro}")
                    ...
                    etapa.tarefa_concluida()
            if pendentes:
                a.atencao("Rubricas a parametrizar",
                          colunas=[("codigo", "Rubrica"), ("descricao", "Descrição")],
                          linhas=[{"codigo": r.codigo, "descricao": r.descricao} for r in pendentes])
            a.resumo("50 relatórios")
        if a.deve_parar():          # "Parar depois do item atual", pedido no Portal
            break
```

| Método | Evento |
|---|---|
| `with Automacao.conectar()` | `execucao.iniciada` / `execucao.concluida` (`ok`, `erro`, `interrompida`, `atencao`) |
| `with a.etapa(chave, tarefas_previstas=)` | `etapa.iniciada` / `etapa.concluida`; exceção vira `erro`. `tarefas_previstas` é o total da etapa no job; numa retomada, informe o total de novo e chame `tarefa_concluida()` só para o que esta tentativa fizer |
| `with a.item(chave, rotulo=, grupo=, configuracao=)` | `item.iniciado` / `item.concluido` |
| `a.progresso(atual, total, rotulo)` | `progresso` |
| `a.log(texto, nivel="info", espera=False)` | `log` |
| `a.passo(rotulo, tipo="acao", imagem=)` | `passo`; a imagem vai por fora e o evento leva só o id |
| `a.arquivo(caminho, nome=, item=)` | Sem evento: planilha, TXT etc. (até 100 MB) vão para a aba **Arquivos** do Catálogo, ligados à execução e ao item atual |
| `a.espera(rotulo, desde)` | `espera.atualizada` |
| `a.atencao(motivo, colunas, linhas, acoes, titulo=…, orientacao=…, contexto=…, campos=…, destino=…, cancelavel=…)` | `atencao` (dentro de um item); os nomeados montam o formulário da pendência (0.14.0) |
| `a.respostas_da_pendencia(item)` | Na continuação, o que a pessoa respondeu e vale só nela (0.14.0) |
| `with a.pausa("reinicio", detalhe)` | `pausa.iniciada` / `pausa.concluida`: tempo fora da estimativa |
| `with a.aguardar_pessoa(motivo, orientacao=, prazo_s=600, imagem=) as espera` | `pausa` com motivo `pessoa` (0.17.0, ADR-094): alguém precisa agir na máquina (ex.: CAPTCHA). Vira pendência ao vivo e aviso na hora; `espera.conferir()` levanta `PessoaNaoResolveu` (um `ErroFatal`) depois do prazo, e o Portal para a execução se ela seguir parada. Sem `with`: `espera.concluir("resolvido")` |
| `a.deve_parar()`, `a.verificar_parada()`, `a.cancelamento_pedido()` | Consulta os comandos do Portal |
| `a.ao_cancelar(funcao)`, `a.ao_parar(funcao)` | Chamadas na hora em que o pedido chega (0.4.0) |
| `a.email(para, assunto, html=, texto=, cc=, cco=, anexos=, chave=)` | Sem evento: o Portal manda o e-mail (0.5.0) |
| `a.email_enviado_pela_maquina(para, assunto, meio=)` | Sem evento: registra no Portal um e-mail mandado pela máquina |
| `a.segredo(chave, campo=)`, `a.segredos(*chaves)` | Sem evento: acesso (usuário, senha...) ligado à automação no Portal (0.5.0) |

### Parte do trabalho (0.6.0)

Quando um fluxo do Portal **divide o trabalho de um item entre máquinas** (ex.: os 50 TXT da Planet em 5
partes), cada job recebe só a sua fatia. Declare no manifesto, em `execucao`, `"aceita_partes": true` e
processe só a fatia:

```python
from portal_automacoes import job_atual, parte_do_trabalho

parte = parte_do_trabalho(job_atual())          # no modo direto, também: job.parte
arquivos = parte.fatias if parte else todos_os_arquivos()   # sem parte: o trabalho inteiro
```

`parte.indice` (1, 2, 3...) e `parte.total` dizem qual é a parte. As partes que falharem voltam para o fluxo
em `fatias_com_erro`, e ele pode repetir só elas.

### E-mail pelo Portal (0.5.0)

O padrão é a automação pedir e o Portal mandar (Microsoft Graph, remetente do Portal), com tudo
registrado na tela **E-mails**:

```python
a.email("analista@cliente.com.br", "Folha 10/2026", html="<p>...</p>", cc=["gestor@biason.net"],
        anexos=["resultado.csv"], chave="folha-10-2026")
```

| Situação | O que acontece |
|---|---|
| Aceito | `{"email_id", "situacao": "enviado"}` ou `"na_fila"` (o Graph falhou por um momento; o Portal tenta de novo sozinho) |
| Domínio fora da lista do Portal, anexo proibido (.exe...), dados inválidos | `EmailRecusado` com o motivo (fica registrado no Portal) |
| Anexos acima de 2,5 MB | `EmailRecusado`: entregue com `a.arquivo()` e mande o link |
| Portal fora do ar, execução encerrada, Agent anterior à 0.7.0 do SDK | `EmailIndisponivel` |
| Modo desligado (desenvolvimento) | Não manda nada; escreve no log local |

**Itens em atenção com o botão "Continuar processo"**: passe `continuar=[chaves dos itens]`.
O Portal põe o botão no lugar de `{{continuar}}` no html (ou no fim do e-mail). A pessoa resolve
o que faltava, aperta o botão (com login no Portal) e só esses itens entram na fila de novo. Vale
uma vez; continuar pelo Portal também invalida o botão.

```python
a.email(responsavel, "Rubricas a parametrizar", html="<p>...</p>{{continuar}}", continuar=["5081"])
```

Mandou pela máquina (Outlook, SMTP)? Avise: `a.email_enviado_pela_maquina(para, assunto,
meio="outlook", anexos=[...])`. O Portal só registra; se ele não responder, o aviso vai para o log
local e a automação segue. Campos ocultos de segredos viram `***` no assunto e no corpo.

### Segredos (0.5.0)

Senhas e acessos ficam no Portal (Segurança > Segredos), não no `.env` de cada máquina. Um
segredo junta os campos de um acesso (Domínio: usuário, senha e banco):

```python
with Automacao.conectar() as a:
    dominio = a.segredo("dominio")            # Segredo: dominio["usuario"], dominio["senha"], dominio.get("banco")
    senha = a.segredo("dominio", "senha")     # só um campo, em texto
    tudo = a.segredos("dominio", "smtp")      # vários num pedido só
```

1. Cadastre o segredo no Portal com a chave (`dominio`) e os campos. Cada campo é **oculto**
   (senha: nunca aparece no Portal, vira `***` no log) ou **visível** (usuário, banco).
2. Ligue o segredo à automação: aba **Técnico** da automação, bloco **Segredos que usa**.
3. Na execução, `segredo()` pede ao Portal com o token do job. Só sai o que está ligado à
   automação, ativo e dentro da validade, e só enquanto a execução está ativa.

| Situação | O que acontece |
|---|---|
| Liberado | Devolve os campos. Ficam só na memória; o SDK não pede de novo na mesma execução. `repr()` mostra só os nomes |
| Campo que não existe | `KeyError` dizendo quais campos o segredo tem |
| Não ligado, desativado, vencido ou execução encerrada | `SegredoIndisponivel` com a chave e o motivo (nunca o valor) |
| Portal fora do ar | `SegredoIndisponivel` ("Portal indisponível"); a automação decide se espera ou encerra |
| Modo desligado (desenvolvimento) | Lê `PORTAL_SEGREDO_DOMINIO` (JSON com os campos) ou `PORTAL_SEGREDO_DOMINIO__SENHA` (um campo) |
| Modo agente (0.7.0) | O SDK pede pelo pipe; o Agent pede ao Portal com o escopo da tentativa e também mascara os campos ocultos em tudo o que sai. Agent anterior: `SegredoIndisponivel` |

- Os campos ocultos viram `***` em todo evento (log, passo, atenção) antes de ir para a fila
  local, e no log local do SDK. O Portal faz o mesmo ao receber. Valores com menos de 4
  caracteres não são mascarados (apagariam palavras comuns).
- Cada entrega e cada recusa ficam na auditoria do Portal (qual automação, execução e versão).
- Trocar um valor no Portal vale para o próximo pedido; uma execução que já pegou o valor segue
  com ele.

### Parar, cancelar e sem comunicação (0.4.0)

O SDK atende os pedidos do Portal sozinho, em qualquer automação:

| Pedido | O que o SDK faz |
|---|---|
| **Parar depois do item atual** | O próximo `item()`/`iniciar_item()` não começa: levanta `ParadaSolicitada`. Chama `ao_parar` na hora |
| **Cancelar agora** | Chama `ao_cancelar` na hora, e a automação tem 60 s para encerrar sozinha. Sem nada registrado (e sem consultar `deve_parar`), ou passado o prazo, o SDK interrompe a thread principal (`KeyboardInterrupt`, como um Ctrl+C) e registra a execução como interrompida |
| **2 min sem falar com o Portal** | Avisa no log local na primeira falha ("tentando por até 120 s") e, sem retorno, cancela do mesmo jeito: a automação não segue às cegas |
| **O Portal encerrou o job** (401/409) | Cancela do mesmo jeito |

- Quando a automação roda num processo só dela (`portal-automacoes trabalhar -- comando`), o SDK
  encerra o processo 15 s depois da interrupção, se ela continuar presa (código de saída 130).
- Rodando dentro do `trabalhar(instancia, executar)`, a interrupção do SDK não derruba o
  `trabalhar`: ele avisa e espera o próximo job. Erro inesperado da automação também não o
  derruba. O Ctrl+C de uma pessoa continua saindo.
- Prazos: `PORTAL_PRAZO_CANCELAR_S` (60) e `PORTAL_LIMITE_SEM_PORTAL_S` (120).

```python
with Automacao.conectar(segundo_plano=True) as a:
    a.ao_cancelar(lambda: lote.cancelar(a.motivo_da_parada))   # fecha o programa na hora
    a.ao_parar(lambda: setattr(lote, "parar", True))           # termina o item e para
    ...
```

Garantias:

- Falha do Agent ou do Portal **nunca derruba a automação**: o evento fica numa fila em
  disco e é reenviado na ordem, sem duplicar.
- Evento fora do contrato é erro de programação e levanta `EventoInvalido` na hora.
- Imagem vazia, de uma cor só ou corrompida nunca sai da máquina.
- Arquivo entregue com o Portal fora do ar fica pendente e é tentado de novo até `fechar()`;
  o que não sair até lá é avisado no log local (o arquivo continua no disco). No modo agente,
  o arquivo é copiado para a pasta de artefatos da tentativa e o Agent o envia.
- Imagem dos passos no modo agente (0.7.0): vai pelo pipe; o Agent guarda cifrada (a chave só existe
  na memória dele) e apaga depois de enviar. Nenhum print fica em claro no disco.

## Configuração

| Variável | Modo | Uso |
|---|---|---|
| `PORTAL_MODO` | todos | `agente`, `direto` ou `desligado`. Sem ela: agente se houver pipe, direto se houver `PORTAL_URL`, senão desligado |
| `AUTOMATION_EVENTS_PIPE`, `AUTOMATION_EVENTS_TOKEN` | agente | Entregues pelo ExecutionHost |
| `PORTAL_URL` | direto | `https://...` (http é recusado) |
| `PORTAL_JOB_ID`, `PORTAL_JOB_TOKEN` | direto | Job e token do job; `Instancia.ambiente_do_job` os monta a partir do job recebido |
| `PORTAL_CA_ARQUIVO` | direto | CA da empresa em PEM, se ela não estiver no repositório do Windows |
| `PORTAL_FILA_DIR` | todos | Pasta da fila local |
| `PORTAL_PRAZO_CANCELAR_S` | todos | Prazo para a automação parar sozinha depois de "cancelar" (60) |
| `PORTAL_LIMITE_SEM_PORTAL_S` | agente, direto | Tempo sem comunicação até cancelar a execução (120) |
| `PORTAL_CONFIGURACAO_ARQUIVO` | todos | JSON `{"chave": valor}` com a configuração desta máquina (0.11.0): é o primeiro lugar onde `a.config` e `t.config` procuram |
| `PORTAL_CONFIG_<CHAVE>` | todos | Valor de um campo de `configuracao` para testar nesta máquina, depois do arquivo e antes do `padrao` do yaml |
| `PORTAL_PASTA_DA_AUTOMACAO` | todos | Pasta com o `automation.yaml` (padrão: a pasta atual), de onde `a.config` lê os campos e o padrão |

Não existe opção para desligar a validação do certificado.

## Máquina sem Agent: a instância pede os próprios jobs

Precisa do extra `direto` (`pip install portal-automacoes-sdk[direto]`).

Pela linha de comando, `portal-automacoes inscrever` rodado na pasta da automação (ou com `--pasta`) lê o
`automation.yaml` e manda ao Portal como ela inicia (0.8.0): a tela já mostra o `trabalhar` completo. O comando sai
do `entrypoint` (`python-module` → `python -m <módulo>`; `python-function` → `python -c "import m; m.f()"`;
`powershell-script` → `powershell -NoProfile -ExecutionPolicy Bypass -File <path>`; `executable` → `<path>`) ou de
`direto: {comando: "..."}`, que vale no lugar dele. Sem o arquivo, a inscrição segue e a tela pede o comando.

```python
from portal_automacoes import Automacao
from portal_automacoes.instancia import Instancia, trabalhar

# Uma vez por máquina, com o código que o administrador gerou na automação (vale 30 min):
Instancia.inscrever("https://MAQ65.intranet.biason.net:8000", codigo="ABCD-EFGH-JKLM-NPQR",
                    nome="integracao-contabil", arquivo_ca=r"C:\caminho\Biason-Intranet-Root-CA.crt")

# Depois, sempre: espera jobs e roda um por vez.
def executar(job, ambiente):
    with Automacao.conectar(versao_automacao="2.0.0", ambiente=ambiente) as a:
        for item in job.itens:
            with a.item(item["chave"], rotulo=item.get("rotulo")):
                ...

trabalhar(Instancia.carregar("integracao-contabil"), executar, declaracao=montar_declaracao)
```

`declaracao` (um dicionário ou uma função que o monta) é enviada assim que a instância pode
receber jobs. Com ela, o Portal fica sabendo, sem cadastro manual:

```python
{
  "versao": "2.0.0",
  "parametros": [{"chave": "competencia", "rotulo": "Competência", "tipo": "mes_ano", "obrigatorio": True}],
  "itens": {"nome": "Empresa", "chave": "codigo", "grupo": "matriz_codigo",
            "colunas": [{"chave": "caminho_saida", "rotulo": "Pasta de destino", "tipo": "pasta"}]},
  "tabela": [{"chave": "5081", "rotulo": "Matriz", "atributos": {"caminho_saida": r"F:\Folha\5081"}}]
}
```

- `parametros`: o que o Portal pede ao executar. O Portal **só acrescenta**: campo novo entra,
  o que foi editado lá continua como está, e o que a automação deixou de mandar fica
  "fora de uso" (não some).
- `tabela`: vira uma **prévia** na aba Itens; alguém com "editar itens" aprova ou descarta.
  Se o Portal ainda não tem nenhum item, a primeira tabela (sem erro) entra direto no cadastro.
- Pela linha de comando: `portal-automacoes trabalhar --nome folha --declaracao declaracao.json -- ...`
- Sem `--declaracao`, o `trabalhar` manda o `parametros` e o `itens` do `automation.yaml` da pasta
  (`--pasta`, padrão a atual), como estão: no `itens`, `atributos` em JSON Schema vale no lugar de `colunas`
  (o Portal converte como na pasta local). A inscrição aprovada já manda o mesmo, para a tela mostrar os campos.
  A `tabela` (os registros, ex.: as empresas) não está no yaml: com `direto: {cadastro: "python -m minha_automacao.cadastro"}`,
  o SDK roda esse comando na pasta da automação e manda a lista JSON que ele imprime (a última linha JSON vale).
- O job roda o mesmo programa que o teste de conexão conferiu (SDK 0.9.2): o `python` do comando vira o
  caminho completo achado na PATH (a `.venv` ativa), e o comando roda na pasta da automação.
- Inscrever já liga (SDK 0.9.1): com o comando de início no `automation.yaml`, o `inscrever` segue direto para o
  `trabalhar` na mesma janela; `--nao-trabalhar` só inscreve. Para ligar de novo depois, o `trabalhar` de sempre.
- Teste de conexão (SDK 0.9.0): ao ligar, o `trabalhar` confere o Portal, o programa da automação, o módulo do
  `python -m` e a leitura do yaml e do cadastro, mostra no terminal e manda ao Portal (`Instancia.verificar`); a
  tela da ligação mostra o resultado.

- A chave privada é gerada na máquina e fica cifrada pelo DPAPI, no escopo do usuário que
  inscreveu: outro usuário ou outra máquina não a usa. O arquivo fica em
  `%LOCALAPPDATA%\PortalAutomacoes\instancias\`.
- Código gerado no Portal já com a máquina (Nova automação > Instalada numa máquina, ou
  Máquinas > Gerenciar > "Já aprovar em…"): a instância entra aprovada. Sem máquina, até o
  administrador aprovar e escolher a máquina, `trabalhar` só espera.
- Para automações que já existem, em que item e etapa começam e terminam em pontos
  diferentes do código: `iniciar_item`, `concluir_item`, `iniciar_etapa`,
  `concluir_etapa`. A emissão pode vir de mais de uma thread.

## Simuladores e testes

`simuladores/` tem o Portal simulado do modo direto (HTTPS com CA própria) e uma automação
de exemplo. O modo agente é testado contra um ExecutionHost de mentira
(`tests/test_transporte_agente.py`).

```powershell
..\..\backend\.venv\Scripts\python.exe -m pytest -q tests
cd ..\..\backend; .venv\Scripts\python.exe -m pytest -q tests\integration\test_automacao_modo_direto.py
```
