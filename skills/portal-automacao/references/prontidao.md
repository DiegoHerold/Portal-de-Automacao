# Testes de prontidão (`portal-automacoes prontidao`)

Fonte: `sdk/python/portal_automacoes/prontidao.py`. O contrato está em `testes.prontidao` do `automation.yaml`
(veja `manifesto.md`).

## Para que servem

Respondem a uma pergunta: **esta máquina consegue rodar esta versão?** O Agent roda os testes na máquina de destino,
com o Python e o ambiente da versão, ao instalar. A versão só fica disponível ali se todos os obrigatórios passarem.

Não confunda com os testes do projeto (`tests/test_*.py`, pytest): esses provam que o código faz o certo, com o
sistema simulado, na máquina de quem desenvolve. Os de prontidão provam que **a máquina** tem o que a automação
precisa.

| Tipo | Onde roda | Quem roda | O que prova |
|---|---|---|---|
| unidade e integração (`tests/`) | máquina de quem desenvolve | `portal-automacoes testar` | o código faz o certo com o sistema simulado |
| execução sem o Portal | máquina de quem desenvolve | `portal-automacoes testar --rodar` | a automação de verdade abre e fecha cada item, com as etapas declaradas |
| prontidão | máquina de destino | o Agent, ao instalar (e `portal-automacoes prontidao` à mão) | programa, pasta, acesso e configuração estão lá |

## O que o SDK já confere sozinho

Sem escrever nada, o `prontidao` roda os testes do padrão que se aplicam ao projeto:

| Chave | Confere |
|---|---|
| `padrao.python` | o Python é o do `.python-version` |
| `padrao.dependencias` | cada dependência do `pyproject.toml` (ou `requirements.txt`) está instalada na versão pedida |
| `padrao.sdk` | o SDK instalado atende `sdk.minimo` |
| `padrao.entrada` | o módulo do `entrypoint` é encontrado |
| `padrao.configuracao` | cada campo obrigatório de `configuracao` tem valor nesta máquina |
| `padrao.acessos` | cada endereço de `requisitos.acessos` responde (só abre a conexão; não envia nada) |

Os programas de `requisitos.programas` quem confere é o Agent, pelo catálogo de componentes do Portal (como
detectar e que versão aceitar ficam lá, não no código da automação).

## Escrever um teste

Declare no `automation.yaml`:

```yaml
testes:
  prontidao:
  - chave: dominio_instalada
    nome: A Domínio está instalada
    funcao: dominio_folha.prontidao:dominio_instalada
    tempo_limite_s: 30
```

E escreva a função, que recebe o verificador `t`:

```python
from pathlib import Path

from portal_automacoes import Verificador


def dominio_instalada(t: Verificador) -> None:
    pasta = Path(t.config("pasta_dominio"))
    executavel = pasta / "contabil.exe"
    t.conferir(executavel.is_file(), f"{executavel} existe", "existe" if executavel.is_file() else "não existe")
```

O verificador:

- `t.conferir(condicao, esperado, obtido=None, *, seguir=False)`: registra a conferência; falhou, reprova o teste na
  hora (`seguir=True` anota e continua, para mostrar todas as falhas; o teste sai reprovado do mesmo jeito);
- `t.nao_verificavel("motivo")`: não dá para conferir sozinho (precisa de uma pessoa). Num teste obrigatório, a
  máquina fica **não pronta**, esperando alguém conferir: nunca conta como aprovado;
- `t.config("chave")`: a configuração desta máquina, a mesma que `a.config` lê na automação;
- `t.alcanca("https://host" ou "host:porta")`: abre uma conexão TCP e diz se respondeu;
- `t.evidencia(imagem_ou_arquivo, "rótulo")` e `t.capturar_tela("rótulo")`: guardam evidência (a imagem passa pela
  mesma conferência das imagens dos passos; tela em branco é recusada);
- `t.log("texto")`: uma linha no resultado do teste;
- `t.pasta` e `t.manifesto`: a pasta da versão e o `automation.yaml` já lido.

## Regras (o validador e o `prontidao` conferem)

- **Teste que não confere nada é reprovado.** O validador recusa função sem `t.conferir` nem `t.nao_verificavel`, e
  `t.conferir(True, ...)` com valor fixo (`TESTE_SEM_CONFERENCIA`); ao rodar, teste que termina sem nenhuma
  conferência sai reprovado.
- **Nada de operação real.** Pode abrir o programa e fechar, ler, listar, consultar, gravar e apagar um arquivo de
  teste na pasta de trabalho. Não pode lançar, transmitir, enviar e-mail, gravar no sistema do cliente ou mexer em
  dado de produção. Na dúvida, `t.nao_verificavel` com o que precisa ser conferido.
- **Cada teste roda num processo próprio**, com o tempo limite dele: travou, é reprovado por tempo.
- `usa_a_tela: true` no teste que abre janela ou programa visível: ele só roda com a sessão da pessoa aberta.
- Configuração obrigatória sem valor reprova o teste que a lê, com o nome do campo.

## Rodar

```powershell
portal-automacoes prontidao                       # todos, com o resultado de cada um
portal-automacoes prontidao --so dominio_instalada
portal-automacoes prontidao --json                # o resultado inteiro, o mesmo que o Agent manda ao Portal
$env:PORTAL_CONFIG_PASTA_DOMINIO = "D:\Contabil"  # configuração desta máquina para testar
```

Sai com 0 se todos os obrigatórios passaram, 1 se não, 2 se não deu para ler o projeto. Na máquina de quem
desenvolve, um teste pode falhar por falta do programa: isso não é defeito do teste. Diga no relatório o que só foi
conferido na máquina de destino.
