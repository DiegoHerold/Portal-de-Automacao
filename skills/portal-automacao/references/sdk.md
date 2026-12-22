# SDK `portal_automacoes` (o que a automação usa)

Fonte: `sdk/python/portal_automacoes` no repositório do Portal (`automacao.py`, `lote.py`, `erros.py`). O mesmo
código fala com o Agent (modo agente), direto com o Portal (modo direto) ou com ninguém (desligado, para testar): o
modo vem do ambiente, nunca do código.

## Índice

1. Conectar
2. O lote padrão
3. Tipos de erro
4. Etapas, itens e o que o Portal mostra
5. Parar, cancelar e esperar
6. Arquivos, configuração, segredos e e-mail
7. Laço próprio (sem o lote padrão)
8. Testar sem o Portal
9. Dados entre execuções e rotinas de manutenção

## 1. Conectar

```python
from portal_automacoes import Automacao

def main() -> None:
    with Automacao.conectar() as a:
        executar(a)
```

`with` abre a execução no Portal e fecha com a situação certa: ok, atenção (algum item pediu atenção ou deu erro),
erro (exceção que escapou) ou interrompida (parada ou cancelamento). `a.parametros` e `a.itens` são os do job.

## 2. O lote padrão

```python
from portal_automacoes import Automacao, ErroDeNegocio, Item, ItemIgnorado

def processar(a: Automacao, item: Item) -> None:
    if item.atributos.get("ativo") is False:
        raise ItemIgnorado("inativo")
    with a.etapa("rubricas"):
        ...

def executar(a: Automacao):
    return a.rodar_lote(lambda item: processar(a, item), preparar=lambda: abrir(a), finalizar=lambda r: fechar(a, r))
```

`a.rodar_lote(processar, itens=None, *, preparar=None, finalizar=None, por_grupo=True, grupo_depende_do_primeiro=False, janelas=1, abrir_janela=None, primeira_sozinha=False)`:

- lê os itens do job (ou os que você passar), põe cada grupo junto, com o item que é o próprio grupo (a matriz)
  primeiro;
- abre e fecha cada item no Portal, mostra o progresso, decide pelo tipo do erro (seção 3);
- `preparar()` roda uma vez antes; `finalizar(resultado)` uma vez depois (também quando pedem para parar; não no
  cancelamento);
- `grupo_depende_do_primeiro=True`: se a matriz der erro, as filiais do grupo ficam ignoradas;
- devolve `ResultadoDoLote` (`ok`, `atencao`, `erros`, `ignorados`, `parado`, `fatal`, `resumo()`); o resumo
  ("8 ok, 1 com erro") vai para o Portal.

`Item`: `chave`, `rotulo`, `grupo`, `configuracao`, `atributos`, `nome` (rótulo ou chave) e, na execução continuada,
`retomada`. `item.ja_feita("etapa")` diz se a etapa terminou na execução anterior: pule o que já foi feito.

### Várias janelas ao mesmo tempo (SDK 0.16.0)

Só quando o site ou programa aceita mais de uma janela na mesma máquina e o lote é longo. Comece com uma; meça com
duas e três antes de subir (o processador satura e o site pode bloquear). O máximo é 10.

```python
from contextlib import contextmanager
from portal_automacoes import JanelaPerdida

@contextmanager
def abrir(numero):
    with sync_playwright() as p:          # um Playwright por janela: ele só funciona na thread que o abriu
        navegador = p.chromium.launch(headless=False)
        try:
            yield navegador.new_page()    # chega no segundo argumento de processar
        finally:
            navegador.close()

def processar(item, pagina):
    with a.etapa("consulta"):
        if pagina.is_closed():
            raise JanelaPerdida("a janela foi fechada")
        a.passo("Lista aberta", imagem=pagina.screenshot())

a.rodar_lote(processar, janelas=int(a.config("janelas")), abrir_janela=abrir, primeira_sozinha=True)
```

- No `automation.yaml`, `itens.juntos: true`: sem isso o Portal manda um item (ou grupo) por execução e as outras
  janelas ficam sem trabalho. Deixe o número em `configuracao:` (`janelas`), para ajustar por máquina.
- Cada janela é uma thread com o seu item: etapas, passos, logs, pausas e pendências saem separados sozinhos, e o
  Portal mostra uma tela por janela. Continua sendo uma execução só, com um resultado.
- As janelas abrem uma de cada vez e pegam o próximo item da mesma fila; um grupo fica inteiro na mesma janela.
  `primeira_sozinha=True`: as outras esperam a primeira terminar um item sem erro (o login vale para todas).
- `JanelaPerdida("motivo")`: a janela fechou ou perdeu o acesso. Ela sai, o item volta para a fila e outra janela faz
  (SDK 0.16.3; uma vez só, depois fica com erro; janela que sai no primeiro item dela não conta, 0.16.4), e as outras seguem; `a.tentar` não repete. Sem nenhuma janela, o lote para com esse motivo.
- Dicionário, lista ou arquivo usado por mais de uma janela: `threading.Lock`. Nada de Playwright, COM ou conexão
  SQLite aberto numa janela e usado em outra.
- Print da janela (a página), nunca da tela inteira. As janelas não podem ficar minimizadas nem cobertas por inteiro.
- Fora do lote, uma thread própria que abre item usa `with a.janela():`.

## 3. Tipos de erro

| Levante | Quando | O que acontece |
|---|---|---|
| `ItemIgnorado("motivo")` | o item não precisa ser feito | item ignorado, com o motivo; o lote segue |
| `ErroDeNegocio("o que falta")` | o dado ou a regra impede (tentar de novo não adianta) | item com erro; o lote segue |
| `ErroTemporario("o que falhou")` | falha passageira (rede, tela lenta) | `a.tentar` repete; se não passar, erro do item |
| `JanelaPerdida("motivo")` | a janela deste item fechou ou perdeu o acesso (várias janelas) | a janela sai; o item volta para a fila e outra janela faz (uma vez só; sem outra janela, fica com erro) |
| `ErroFatal("motivo")` | não adianta seguir (programa não abre, senha errada) | o lote para; execução com erro |
| qualquer outra exceção | bug ou caso não previsto | erro do item, com o lugar no código no log; o lote segue |

Nenhum item deu certo: `ErroDoLote` e a execução termina com erro. Todos os erros acima herdam de
`ErroDaAutomacao` (use para capturar só os erros da automação, nunca para engolir um bug).

`a.tentar(funcao, *, vezes=3, espera_s=5.0, erros=(ErroTemporario,), rotulo=None)` roda `funcao()` e repete nos
`erros` listados, esperando mais a cada vez; cada falha vai ao log como aviso.

## 4. Etapas, itens e o que o Portal mostra

- `with a.etapa("chave", tarefas_previstas=None) as etapa:` mede o tempo da etapa (a chave precisa estar em
  `etapas:` do yaml). `etapa.tarefa_concluida()` conta tarefas.
- `a.log("texto", nivel="info")`: níveis `debug`, `info`, `aviso`, `erro`, `critico`. `espera=True` para "ainda
  gerando...".
- `a.passo("rótulo", tipo="acao", imagem=None)`: um passo da trajetória (`tipo`: `acao`, `abriu`, `fechou` ou
  `falha`); `imagem` é uma imagem do Pillow ou os bytes de um arquivo de imagem (a tela do momento). Sem imagem, entra
  só o texto. Imagem recusada (`ImagemRecusada`: corrompida, sem o Pillow) ou Portal fora do ar não derrubam nada: o
  passo entra só com o texto e o motivo vai ao log como aviso. A imagem é a tela com dados de clientes: no Portal, só
  quem tem **Ver telas e logs** na automação vê.
- `a.espera("Gerando o relatório", desde=inicio_iso)`: ainda na mesma tela, sem imagem nova (o Portal mostra há
  quanto tempo); `desde` em ISO 8601 com fuso.
- `a.progresso(atual, total, rotulo=None)`: o lote padrão já faz por item.
- `a.resumo("texto curto")`: resumo do item atual (sem valor sensível).
- `a.atencao("motivo", colunas=(), linhas=(), acoes=())`: o item precisa de uma pessoa (ex.: rubricas a
  parametrizar); termina como atenção, e a execução também.
  Com o formulário (SDK 0.14.0), a pessoa resolve na própria pendência do Portal:
  ```python
  a.atencao("2 rubricas sem conta", colunas=[("codigo", "Rubrica"), ("descricao", "Descrição")], linhas=rubricas,
            titulo="Rubricas sem conta contábil", orientacao="Escolha a conta de cada rubrica.",
            contexto={"Empresa": empresa, "Competência": competencia},
            campos=[{"chave": "debito", "titulo": "Conta de débito", "tipo": "escolha", "obrigatorio": True,
                     "opcoes": [{"valor": c.codigo, "rotulo": c.nome} for c in contas], "sugestao_de": "sugerida"}],
            destino={"tipo": "lista_do_item", "lista": "rubricas_parametrizadas", "chave": "codigo"})
  ```
  `destino="lista_do_item"`: as respostas vão para o cadastro do item e chegam nas próximas execuções pelos
  atributos. `{"tipo": "resposta"}` (o padrão): só na continuação; leia com `a.respostas_da_pendencia(item)`. As
  opções vêm da automação (o Portal não consulta sistemas externos) e o evento inteiro cabe em 64 KB.
- `with a.pausa("motivo", detalhe=None):` tempo fora do controle da automação (reinício, espera externa): fica fora
  da estimativa. Quando início e fim ficam em lugares diferentes: `a.iniciar_pausa("motivo")` e
  `a.concluir_pausa("motivo")`.
- `with a.aguardar_pessoa("CAPTCHA no gov.br", orientacao="...", prazo_s=600, imagem=png) as espera:` alguém precisa
  agir na máquina agora (0.17.0, ADR-094). O Portal mostra em Pendências na hora, com o print, e avisa quem acompanha.
  Dentro da espera, chame `espera.conferir()` a cada volta: passou o prazo, levanta `PessoaNaoResolveu` (um `ErroFatal`)
  e a execução termina com o motivo. Sem `with`: guarde a espera (um `EsperaPorPessoa`, com `restante_s` e `vencida`) e
  feche com `espera.concluir("resolvido")`. Ver
  `web.md`, "Captcha e confirmação humana".
- `a.item_com_atencao`: o item aberto já pediu atenção (ele vai terminar como atenção, não como ok).
- `logging` do Python para o Portal: `logging.getLogger().addHandler(a.handler_de_log())`.

## 5. Parar, cancelar e esperar

- **Parar depois do item** (pedido no Portal): o lote padrão termina o item atual e não começa outro.
- **Cancelar**: o SDK chama quem registrou `@a.ao_cancelar` e dá 60 s para a automação encerrar; depois interrompe.
  Feche no `ao_cancelar` o que precisa (ex.: o programa travado).
- `a.dormir(segundos)`: espera que atende o cancelamento na hora. Use no lugar de `time.sleep`.
- `a.deve_parar()` / `a.verificar_parada()`: entre passos longos, para atender o pedido sem esperar o item acabar.
  `a.verificar_parada()` levanta `ParadaSolicitada`, que o lote padrão e o `with Automacao.conectar()` tratam (a
  execução fica **interrompida**, com o motivo em `a.motivo_da_parada`). Não capture `ParadaSolicitada`.
- `a.cancelamento_pedido()`: só o cancelar (não o "parar depois do item"); para decidir se fecha tudo na hora.
- `@a.ao_parar`: chamada assim que chega o "parar depois do item atual" (ex.: avisar no log que vai parar ao fim da
  empresa). O item atual continua.
- Etapa que não pode ser cortada no meio (gravar, transmitir): não consulte a parada dentro dela.

```python
@a.ao_cancelar
def fechar_tudo() -> None:
    navegador.close()          # roda numa thread do SDK: só feche, não abra etapa nem item daqui
```

## 6. Arquivos, configuração, segredos e e-mail

- `a.arquivo(caminho, nome=None)`: arquivo entregue (planilha, TXT): aparece no Portal, ligado ao item atual. No modo
  agente o nome vai sem espaço nem acento (`lote 12 resultado.csv` chega como `lote_12_resultado.csv`, 0.11.2).
- `a.config("pasta_dominio")`: o que muda de uma máquina para outra, declarado em `configuracao:` do yaml. O valor
  vem do Portal para a máquina, senão de `PORTAL_CONFIG_<CHAVE>`, senão do `padrao`. Obrigatório sem valor levanta
  `ConfiguracaoAusente`; chave fora de `configuracao:` levanta `KeyError` (o validador acusa antes).
- `a.segredo("dominio")` devolve os campos do segredo ligado à automação no Portal; `a.segredo("dominio", "senha")`,
  um campo. Os valores nunca vão para log nem evento (viram `***`). Senha nunca no código nem em variável de
  ambiente da máquina. Segredo que não vier (não ligado, desativado, Portal fora do ar) levanta `SegredoIndisponivel`
  e já fica como aviso no log da execução, com a chave e o motivo (0.11.2): não precisa repetir com `print`.
- `a.segredos("dominio", "ecac")`: vários segredos num pedido só (`{chave: Segredo}`).
- `a.email(para, assunto, html=..., texto=..., cc=..., cco=..., anexos=..., chave=..., continuar=...)`: o Portal manda
  o e-mail e devolve `{"email_id", "situacao"}` (`enviado` ou `na_fila`, que o Portal tenta de novo sozinho).
  `chave`: a mesma chave na mesma execução não manda de novo. `continuar`: chaves de itens em atenção; o e-mail leva o
  botão "Continuar processo". Recusado pelo Portal (domínio não permitido, anexo proibido): `EmailRecusado`; sem
  Portal: `EmailIndisponivel`. E-mail é aviso: capture os dois e siga, sem derrubar o item.
- `a.email_enviado_pela_maquina(para, assunto, meio="outlook", anexos=...)`: a automação já mandou pela máquina
  (Outlook, SMTP) e o Portal só registra. Prefira `a.email`.

## 7. Laço próprio (sem o lote padrão)

Para automação que já existe e não cabe no `rodar_lote`:

```python
with a.item(chave, rotulo=nome, grupo=matriz):
    with a.etapa("rubricas"):
        ...
```

ou, quando início e fim ficam em lugares diferentes do código: `a.iniciar_item(...)`/`a.concluir_item(situacao,
resumo)`, `a.iniciar_etapa(...)`/`a.concluir_etapa(...)` e `a.item_ignorado(chave, motivo)`. A situação do fim da
execução: `a.marcar_atencao()` e `a.resumo_da_execucao("texto")`.

## 8. Testar sem o Portal

`PORTAL_MODO=desligado` (o padrão sem Portal nem Agent): os eventos são conferidos contra o contrato e descartados; com
`PORTAL_REGISTRO_ARQUIVO`, gravados num arquivo (uma linha JSON por evento). O que vai por fora dos eventos
(arquivos de `a.arquivo`, imagens dos passos, e-mails) fica anotado em `<registro>.entregas.jsonl` (0.15.0), para o
teste conferir o que a automação entregou. É o que `portal-automacoes testar --rodar` e `portal-automacoes conferir`
usam, com o job de `tests/job_exemplo.json`. Nos testes do projeto:

```python
a = Automacao.conectar(ambiente={"PORTAL_MODO": "desligado", "PORTAL_JOB_ARQUIVO": str(job),
                                 "PORTAL_REGISTRO_ARQUIVO": str(registro), "PORTAL_FILA_DIR": str(tmp_path)})
```

Testes de prontidão (a máquina de destino tem o que a automação precisa) são outra coisa: veja `prontidao.md`.

Outros: `job_atual()` (parâmetros e itens fora da `Automacao`), `parte_do_trabalho(job_atual())` (quando o Portal
divide o trabalho entre máquinas: devolve uma `Parte` com `indice`, `total` e `fatias`, ou `None`).

Para diagnóstico (a automação raramente precisa):

- `a.modo`: `agente`, `direto` ou `desligado`; `a.pendentes` e `a.arquivos_pendentes`: eventos e arquivos ainda não
  confirmados pelo Portal; `a.fechar()`: o `with` já chama.
- `VERSAO_SDK`: a versão do SDK instalado.
- `EventoInvalido`: um evento fora do contrato (erro de programação; o teste do projeto pega antes do Portal).

## 9. Dados entre execuções e rotinas de manutenção

O que a automação guarda entre uma execução e outra (banco SQLite, cadastros, progresso) fica em
`a.pasta_de_dados()`, nunca na pasta do código (o pacote é assinado). No `automation.yaml` 1.3, declare em
`persistencia` (veja `manifesto.md`) e aponte as rotinas em `manutencao`. O Portal coordena backup, cópia para outra
máquina, transferência da máquina principal e migração; o conteúdo nunca passa por ele. O Agent roda as rotinas com:

```powershell
portal-automacoes manutencao <acao> [pasta] --json [--arquivo F] [--identidade U] [--nova-identidade U] [--estrutura-alvo N] [--substituir]
```

`<acao>`: `validar`, `inicializar`, `backup`, `restaurar`, `migrar`, `verificar_estrutura`, `diagnosticar`,
`replicar` (as declaradas) e `testar_backup` (restaura numa pasta temporária com a sua `restaurar` e roda a sua
`validar` lá; os dados reais não são tocados). A pasta de dados vem de `PORTAL_PASTA_DE_DADOS` (sem ela, falha).
Saída `biason-manutencao/1`: `{formato, acao, ok, codigo?, mensagem, identidade, estrutura, dados_presentes,
arquivo?: {caminho, tamanho, sha256}, verificacoes: [{nome, ok, detalhe}]}`; sai com 0 só quando `ok`.

**Rotinas prontas** (`portal_automacoes.dados.padrao`), para SQLite e arquivos, a partir de `persistencia.arquivos`:

| Rotina | O que faz |
|---|---|
| `validar` | lê de dentro dos dados a identidade e a estrutura (tabela `portal_conjunto_de_dados` em cada banco, `PRAGMA user_version`, `portal-conjunto.json` dos arquivos) e roda o `integrity_check` em cada banco; não grava nada |
| `inicializar` | cria os bancos (só com a marca) e as pastas e grava a identidade; dados que já existem sem identidade são **adotados** (só a marca é gravada); com `--substituir`, começa vazio |
| `backup` | zip `biason-backup/1`: cada banco pela API de backup do SQLite (consistente com a automação gravando) e conferido, os arquivos como estão e o `conjunto.json` com o SHA-256 de cada um |
| `restaurar` | de um backup (confere cada SHA-256 antes de trocar), de uma pasta com os arquivos no mesmo lugar relativo ou de um banco `.db` solto (conjunto de um banco só); copia, confere com `integrity_check`, grava a identidade (a `--nova-identidade` numa cópia independente) e troca de uma vez. A origem nunca muda |
| `migrar` | sem passos: só serve quando nada muda; migração de verdade é da automação (abaixo) |

**Regras que valem para qualquer rotina:** sem a rotina declarada, `DADOS_ROTINA_AUSENTE`; exceção,
`DADOS_ROTINA_FALHOU` (a mensagem não leva valor de variável nem segredo); `validar` sem dados, `DADOS_SEM_DADOS`, com
outra identidade, `DADOS_IDENTIDADE_DIFERENTE`, com estrutura maior que a de `persistencia.estrutura`,
`DADOS_ESTRUTURA_INCOMPATIVEL`, menor, `DADOS_MIGRACAO_PENDENTE`; `inicializar` e `restaurar` com dados presentes e sem
`--substituir`, `DADOS_JA_EXISTEM` (`inicializar` adota dados sem identidade e não faz nada com a mesma identidade);
`migrar` faz antes um backup de proteção com a sua `backup` em `.protecao` dentro da pasta de dados (mostrado como
`arquivo` no resultado).

**Rotina própria** recebe o contexto `m`: `m.pasta_de_dados`, `m.arquivo`, `m.identidade` (a esperada),
`m.nova_identidade`, `m.estrutura_esperada` (de `persistencia.estrutura`), `m.estrutura_alvo`, `m.substituir`,
`m.persistencia`, `m.conferir(nome, ok, detalhe)`, `m.informar(identidade=..., estrutura=..., dados_presentes=...)`,
`m.falhar(codigo, mensagem)`, `m.log(texto)`, `m.conjunto()` e `m.identidade_para_gravar()`. Migração com passos:

```python
from portal_automacoes.dados import padrao


def inicializar(m):
    padrao.inicializar(m)                 # o banco com a marca (ou adota o que já existe)


def _estrutura_2(conexao):
    conexao.execute("ALTER TABLE empresas ADD COLUMN ativa INTEGER NOT NULL DEFAULT 1")


def migrar(m):
    m.aplicar_migracoes({2: _estrutura_2})   # cada passo numa transação; a estrutura sobe junto
```

`m.aplicar_migracoes` recusa sem o backup de proteção (só roda pela `portal-automacoes manutencao migrar`). Num passo,
use `conexao.execute` (nunca `executescript`, que confirma a transação no meio). Com vários bancos, o passo pode
receber `(conexao, caminho_relativo)`.

- Dados (0.13.1): o `restaurar` padrão aceita também um `.zip` comum com os bancos de `persistencia.arquivos` (pelo caminho ou só pelo nome); o banco que não vier fica o da máquina, ou nasce vazio. É o que a etapa Dados do Portal monta quando a pessoa escolhe ou arrasta os bancos.
