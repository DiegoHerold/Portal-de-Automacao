# Automação desktop (programas Windows)

Padrões tirados da Integração Contábil (`src/dominio_folha/dominio.py`, `janela.py`, `monitoramento.py` e
`relatorios.py`). Leia o `dominio.py` antes de escrever o módulo do sistema novo: os comentários explicam cada
armadilha da Domínio, e a maioria se repete em outros programas. Peças prontas de cada sistema (sessão da Domínio,
Outlook, Excel) ficam na biason-packs: importe de lá antes de escrever.

`execution.mode: tela`: a automação ocupa a máquina sozinha (mouse e teclado são reais).

## Ferramentas

- **`uiautomation`:** acha controles por AutomationId, nome, título e classe. É a base do controle direto.
- **`win32gui` / `win32process` / `psutil`** (pacotes `pywin32` e `psutil`): janelas, processo dono e encerramento.
- **`pyautogui`:** só quando o controle não responde à UI Automation, como digitar numa DataWindow.
- **`mss` + Pillow + `PrintWindow` (win32ui):** a imagem da própria janela, para `a.passo(..., imagem=...)`.
- **`win32com.client`:** Excel (ler xls irregulares) e Outlook.

Toda biblioteca importada vai para `dependencies` do `pyproject.toml` (o validador cobra: `DEPENDENCIA_NAO_DECLARADA`).

## Padrões do módulo do sistema

| Padrão | Na referência | Por quê |
|---|---|---|
| Começar do zero | `encerrar_instancias` (terminate → kill, só processos do usuário) e depois `iniciar`, no `preparar` do lote | estado herdado de uma execução anterior é a maior fonte de erro |
| Sinal de "carregado" | `barra_carregada`: espera um controle que só existe com o sistema pronto | tempo fixo quebra em máquina lenta e desperdiça em máquina rápida |
| Avisos conhecidos | `responder_avisos_conhecidos`: lista de títulos e botões na configuração | só o conhecido é respondido; janela desconhecida **não é fechada** (pode ser tela de carregamento) |
| Janelas filhas (MDI) | `janela_ou_filha_com_titulo` | diálogos MDI não aparecem em EnumWindows: procure entre as filhas da principal |
| Identidade | `trocar_empresa` + `empresa_ativa`: confere "NOME - CÓDIGO" na barra de status | errar o item é o pior erro: se não bater, `ErroDeNegocio` (ou `ErroTemporario` para tentar de novo) |
| Teclas reais | DataWindow (PowerBuilder) só aceita código digitado | valor por UI Automation não posiciona a lista |
| Arquivo pronto | `arquivo_estavel`: espera o tamanho parar de mudar; depois `a.arquivo(caminho)` | o sistema ainda pode estar gravando quando o arquivo aparece |
| Voltar ao início | `voltar_tela_inicial` / `recuperar` | entre itens, sai das telas abertas sem fechar o programa |
| Esperas | laço curto com `a.dormir(0.5)` até o controle aparecer, com tempo limite | o cancelamento corta na hora |
| Inspecionar | comando que despeja a árvore de controles | quando o sistema muda de versão, ajusta-se o seletor sem adivinhar |

**Seletores, títulos, AutomationIds e tempos limite ficam na configuração do projeto** (ex.: `config/ambiente.yaml`),
não soltos no código. Uma versão nova do sistema muda a configuração, não o código.

## Armadilhas já vistas

- **AutomationId repetido na mesma janela.** Na Domínio, o `1001` era o botão "..." e o Edit do combo ao mesmo tempo.
  Confirme o tipo de controle, não só o id.
- **Uma janela fecha outra.** Abrir o relatório fechava a de Rubricas, e por isso o Gerar roda duas vezes. Registre
  esse tipo de coisa em `docs/etapas.md`.
- **Uma chamada que nunca volta.** Uma chamada à UI Automation presa segura a thread: só o cancelamento (que fecha o
  programa no `ao_cancelar`) ou o tempo limite da execução soltam.
- **DPI e mais de um monitor.** Coordenadas e prints variam com a escala (`janela.py`: `escala_tela_pct`,
  `no_monitor_principal`). Prefira controles a coordenadas.
- **Excel e xls exportados por sistemas antigos.** Arquivos OLE irregulares que o `xlrd` recusa: leia pelo próprio
  Excel via COM (`relatorios.ler_xls_dominio`).
- **Chamada COM presa.** Excel ou Outlook presos não são cortados pelo cancelamento: rode-os com limite de tempo numa
  thread à parte.

## Cancelar e reiniciar no desktop

```python
@a.ao_cancelar
def fechar_programa() -> None:
    encerrar_instancias()   # solta qualquer tela travada; roda numa thread do SDK

def trocar_empresa_com_reinicio(a, item):
    a.tentar(lambda: trocar_empresa(item.chave), vezes=2, espera_s=5, erros=(ErroTemporario,))
```

- **Cancelar:** o SDK chama o `ao_cancelar` na hora e dá 60 s para a automação terminar; depois interrompe.
- **Reiniciar:** o programa travou num item → `ErroTemporario`; a função passada ao `a.tentar` encerra, abre de novo e
  volta ao item. Não reabra depois de um cancelamento: o `a.dormir` do `tentar` já para nele.

## Prints

- Peça a imagem à própria janela com `PrintWindow`: ela sai certa mesmo com outro programa na frente. Diálogos são
  janelas separadas e entram por cima.
- Mande no passo: `a.passo("Relatório gerado", imagem=imagem)`. Sem imagem, o passo entra só com o texto (nunca um
  quadro vazio ou de outro programa).
- O Portal guarda as imagens: não acumule prints em pasta local.

## Validação no real

1. Rode com um job de teste no ambiente ou empresa de teste: `portal-automacoes testar --rodar --job tests/job_teste.json`.
2. Atualize `docs/etapas.md` com a data, a versão do sistema, os tempos e o que se aprendeu (sem dados sensíveis).
