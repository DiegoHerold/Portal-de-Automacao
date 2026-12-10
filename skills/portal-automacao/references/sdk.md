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

`a.rodar_lote(processar, itens=None, *, preparar=None, finalizar=None, por_grupo=True, grupo_depende_do_primeiro=False)`:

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

## 3. Tipos de erro

| Levante | Quando | O que acontece |
|---|---|---|
| `ItemIgnorado("motivo")` | o item não precisa ser feito | item ignorado, com o motivo; o lote segue |
| `ErroDeNegocio("o que falta")` | o dado ou a regra impede (tentar de novo não adianta) | item com erro; o lote segue |
| `ErroTemporario("o que falhou")` | falha passageira (rede, tela lenta) | `a.tentar` repete; se não passar, erro do item |
| `ErroFatal("motivo")` | não adianta seguir (programa não abre, senha errada) | o lote para; execução com erro |
| qualquer outra exceção | bug ou caso não previsto | erro do item, com o lugar no código no log; o lote segue |

Nenhum item deu certo: `ErroDoLote` e a execução termina com erro.

`a.tentar(funcao, *, vezes=3, espera_s=5.0, erros=(ErroTemporario,), rotulo=None)` roda `funcao()` e repete nos
`erros` listados, esperando mais a cada vez; cada falha vai ao log como aviso.

## 4. Etapas, itens e o que o Portal mostra

- `with a.etapa("chave", tarefas_previstas=None) as etapa:` mede o tempo da etapa (a chave precisa estar em
  `etapas:` do yaml). `etapa.tarefa_concluida()` conta tarefas.
- `a.log("texto", nivel="info")`: níveis `debug`, `info`, `aviso`, `erro`, `critico`. `espera=True` para "ainda
  gerando...".
- `a.passo("rótulo", tipo="acao", imagem=None)`: um passo da trajetória (`tipo`: `acao`, `abriu`, `fechou` ou
  `falha`); `imagem` é uma imagem do Pillow ou os bytes de um arquivo de imagem (a tela do momento). Sem imagem, entra
  só o texto.
- `a.progresso(atual, total, rotulo=None)`: o lote padrão já faz por item.
- `a.resumo("texto curto")`: resumo do item atual (sem valor sensível).
- `a.atencao("motivo", colunas=(), linhas=(), acoes=())`: o item precisa de uma pessoa (ex.: rubricas a
  parametrizar); termina como atenção, e a execução também.
- `with a.pausa("motivo"):` tempo fora do controle da automação (reinício, espera externa): fica fora da estimativa.
- `logging` do Python para o Portal: `logging.getLogger().addHandler(a.handler_de_log())`.

## 5. Parar, cancelar e esperar

- **Parar depois do item** (pedido no Portal): o lote padrão termina o item atual e não começa outro.
- **Cancelar**: o SDK chama quem registrou `@a.ao_cancelar` e dá 60 s para a automação encerrar; depois interrompe.
  Feche no `ao_cancelar` o que precisa (ex.: o programa travado).
- `a.dormir(segundos)`: espera que atende o cancelamento na hora. Use no lugar de `time.sleep`.
- `a.deve_parar()` / `a.verificar_parada()`: entre passos longos, para atender o pedido sem esperar o item acabar.
- Etapa que não pode ser cortada no meio (gravar, transmitir): não consulte a parada dentro dela.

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
- `a.email(para, assunto, html=..., texto=..., anexos=...)`: o Portal manda o e-mail.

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
`PORTAL_REGISTRO_ARQUIVO`, gravados num arquivo (uma linha JSON por evento). É o que `portal-automacoes testar --rodar`
usa, com o job de `tests/job_exemplo.json`. Nos testes do projeto:

```python
a = Automacao.conectar(ambiente={"PORTAL_MODO": "desligado", "PORTAL_JOB_ARQUIVO": str(job),
                                 "PORTAL_REGISTRO_ARQUIVO": str(registro), "PORTAL_FILA_DIR": str(tmp_path)})
```

Testes de prontidão (a máquina de destino tem o que a automação precisa) são outra coisa: veja `prontidao.md`.

Outros: `job_atual()` (parâmetros e itens fora da `Automacao`), `parte_do_trabalho(job_atual())` (quando o Portal
divide o trabalho entre máquinas).
