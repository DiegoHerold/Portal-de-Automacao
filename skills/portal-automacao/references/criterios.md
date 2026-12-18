# Critérios do Portal (o que precisa estar certo para a automação funcionar bem lá)

Tudo o que o Portal usa da automação, onde se declara e quem confere. **validar** = `portal-automacoes validar` (o
código entre parênteses é o achado, ver `codigos.md`); **testar** = `portal-automacoes testar --rodar`; **prontidão**
= `portal-automacoes prontidao`, que o Agent roda na máquina de destino; **revisão** = ninguém confere sozinho: é você
quem garante, e diz no relatório.

`portal-automacoes conferir` (SDK 0.15.0) roda tudo e mostra o resultado nestas mesmas seções; o que ele marca
REVISAR é o que fica com você. Use esta lista duas vezes: no plano (passo 2 do SKILL.md, para não esquecer nenhuma decisão) e na entrega (passo 7,
marcando cada linha).

## 1. Identidade e publicação

| Critério | Onde | Confere |
|---|---|---|
| `automation.id` estável: é a chave no Portal; trocar cria outra automação | `automation.yaml` | validar (`CONTRATO`) e revisão |
| `automation.version` semver, uma nova a cada publicação (versão publicada não muda) | `automation.yaml` | validar (`CONTRATO`); o Portal avisa conteúdo igual |
| Nome e descrição em português de quem opera (aparecem no Catálogo e no Painel) | `automation.name`, `description` | revisão |
| Python exato (`3.12.10`) e cada dependência `nome==versão` | `.python-version`, `requirements.txt` | validar/pacote (`PYTHON_SEM_VERSAO_EXATA`, `DEPENDENCIA_SEM_VERSAO_EXATA`) |
| SDK na versão mínima que a automação usa | `sdk.minimo`, `pyproject.toml` | validar (`SDK_SEM_VERSAO_MINIMA`, `SDK_DESATUALIZADO`) |
| O pacote só leva o que roda (sem testes, `.env`, dados, chaves) | `.gitignore`, `.deployignore`, `publicacao:` | pacote (`ARQUIVO_SENSIVEL`, `SEGREDO_NO_PACOTE`) |
| Nada grava na pasta do código (o pacote é assinado e conferido arquivo a arquivo) | código: `a.pasta_de_dados()`, `a.config(...)` | revisão; validar acusa caminho fixo (`CAMINHO_ABSOLUTO`) |

## 2. O pedido: parâmetros e itens

| Critério | Onde | Confere |
|---|---|---|
| Tudo o que se informa ao pedir está em `parametros`, nunca em planilha ou arquivo da máquina | `parametros:` | revisão |
| A competência se chama `competencia` e é `mes_ano`: o Painel, o Histórico e os Arquivos mostram "Competência MM/AAAA" a partir dela, e o formulário Executar já sugere o mês anterior | `parametros:` | validar (`COMPETENCIA_COM_OUTRO_NOME`) |
| Campo com valor fixo tem `padrao`; obrigatório só o que não tem como adivinhar | `parametros:` | revisão |
| Os mesmos campos servem ao Executar, à agenda, aos webhooks e aos fluxos: nada que só uma pessoa na tela saberia preencher | `parametros:` | revisão |
| O item está declarado (nome, chave, grupo da matriz): é a unidade da escolha, do progresso, da continuação e do "parar depois do item" | `itens:` | validar (`ITENS_NAO_DECLARADOS`) |
| Os dados de cada item vêm dos `atributos` (viram as colunas da aba Itens); os que mudam o tempo, em `afetam_trabalho` | `itens.atributos` | revisão |

## 3. O que o Portal mostra enquanto roda

| Critério | Onde | Confere |
|---|---|---|
| Cada etapa usada no código está declarada, com nome legível: é por elas que o Portal estima o tempo (sem histórico, a Fila diz "Sem previsão") | `etapas:` + `with a.etapa(...)` | validar (`ETAPA_NAO_DECLARADA`, `ETAPA_SEM_USO`); testar |
| Etapa que roda uma vez por execução tem `por_item: false` | `etapas:` | revisão |
| Progresso e resumo por item (o lote padrão faz) | `a.rodar_lote`, `a.resumo(...)` | testar |
| Passos com a tela nos pontos que alguém vai querer ver (login feito, empresa aberta, relatório gerado, falha) | `a.passo(..., imagem=...)` | revisão |
| Log em português, sem senha nem dado sensível (os valores dos segredos já viram `***`) | `a.log(...)` | validar (`SEGREDO_NO_CODIGO`) e revisão |
| Espera longa na mesma tela aparece como espera, não como travada | `a.espera(...)`, `a.log(..., espera=True)` | revisão |
| Tempo fora do controle da automação (reinício, fila externa) fica fora da estimativa | `with a.pausa(...)` | revisão |
| Várias janelas ao mesmo tempo: cada uma com o seu item, o print da própria janela e o que elas dividem protegido | `a.rodar_lote(..., janelas=)`, `itens.juntos` | validar (`JANELAS_SEM_ITENS_JUNTOS`) e testes do projeto |

## 4. O resultado

| Critério | Onde | Confere |
|---|---|---|
| Cada falha com o tipo certo: ignorado, negócio, temporário, fatal (decide se o lote segue e o que a pessoa vê) | `ItemIgnorado`, `ErroDeNegocio`, `ErroTemporario`, `ErroFatal` | testar (situação do fim) e testes do projeto |
| Etapa só termina bem com o resultado **conferido** (arquivo lido de volta, texto da tela, empresa ativa) | código da etapa | revisão; quebrar de propósito e ver um teste falhar |
| Todo arquivo entregue vai ao Portal, ligado ao item (aparece em Arquivos, com a competência) | `a.arquivo(...)` | testar (evento `arquivo`) |
| E-mail pelo Portal (fica registrado e respeita os domínios permitidos); recusa não derruba o item | `a.email(...)` | revisão |
| Execução termina com a situação certa: ok, atenção, erro ou interrompida | `with Automacao.conectar()` | testar |

## 5. Quando precisa de uma pessoa

| Critério | Onde | Confere |
|---|---|---|
| O que a automação não pode decidir vira pendência, com título, orientação e o contexto do item | `a.atencao(..., titulo=, orientacao=, contexto=)` | revisão |
| Se a pessoa resolve escolhendo valores, a pendência traz o formulário e o destino (vai para o cadastro do item ou só para a continuação) | `a.atencao(..., campos=, destino=)` | testes do projeto |
| Na continuação, o item lê as respostas e segue de onde parou | `a.respostas_da_pendencia(item)`, `item.ja_feita(...)` | testes do projeto |
| Quem resolve precisa da permissão **Resolver pendências** na automação (Portal, aba Acesso) | Portal | revisão (dizer no relatório) |

## 6. Parar, cancelar e continuar

| Critério | Onde | Confere |
|---|---|---|
| "Parar depois do item" e "Cancelar" atendidos | `a.rodar_lote`, `a.dormir`, `a.deve_parar()` | validar (`SEM_PARADA`) |
| Ao cancelar, fecha o programa ou o navegador (60 s; depois o SDK interrompe) | `@a.ao_cancelar` | testes do projeto |
| Etapa que não pode ser cortada no meio (gravar, transmitir) não consulta a parada dentro dela | código | revisão |
| Esperas com `a.dormir` (atende o cancelar na hora), nunca `time.sleep` | código | revisão |
| Execução continuada pula o que já foi feito em cada item | `item.ja_feita("etapa")` | testes do projeto |

## 7. A máquina

| Critério | Onde | Confere |
|---|---|---|
| Modo certo: `tela` ocupa a máquina sozinha (nenhuma outra automação de tela junto); `navegador`; `segundo_plano` | `execution.mode` | revisão |
| Tempo limite com folga sobre o maior lote | `execution.timeout_seconds` | validar (`SEM_TEMPO_LIMITE`) |
| O que muda de uma máquina para outra (pastas, endereços) é configuração | `configuracao:` + `a.config(...)` | validar (`CONFIGURACAO_NAO_DECLARADA`, `CAMINHO_ABSOLUTO`, `ENDERECO_FIXO`) |
| Senhas e logins no cofre do Portal, ligados à automação | `segredos:` + `a.segredo(...)` | validar (`SEGREDO_NAO_DECLARADO`, `SEGREDO_NO_CODIGO`, `CREDENCIAL_EM_VARIAVEL`) |
| Toda variável de ambiente lida está declarada (na máquina não existe `.env`) | `ambiente:` | validar (`VARIAVEL_NAO_DECLARADA`, `VARIAVEL_SEM_USO`) |
| Programas e endereços que a máquina precisa ter | `requisitos:` | o diagnóstico da máquina no Portal |
| Um teste de prontidão para cada coisa da máquina que o padrão não confere sozinho (o programa abre, a pasta da rede responde, o certificado está instalado); a versão só fica disponível na máquina se passarem | `testes.prontidao` | validar (`SEM_TESTE_DE_PRONTIDAO`, `TESTE_SEM_CONFERENCIA`); prontidão |
| O que fica entre execuções está declarado, com as rotinas de backup, restauração e validação (só a máquina principal fica com os dados) | `persistencia:`, `manutencao:` | validar (`PERSISTENCIA_NAO_DECLARADA`, `MANUTENCAO_INCOMPLETA`, `MANUTENCAO_NAO_ENCONTRADA`) |
| Só fala com o Portal pelo SDK | código | validar (`SDK_NAO_USADO`, `COMUNICACAO_FORA_DO_SDK`) |

## 8. Depois de publicar (no Portal, não no código)

Não são do projeto, mas a entrega diz o que configurar. Tudo fica na página da automação:

- **Assinar e instalar**: a versão só vai às máquinas assinada; cada máquina baixa, prepara o ambiente, recebe as
  variáveis, os segredos e os dados, e roda os testes de prontidão.
- **ENV e segredos**: os valores das variáveis de `ambiente` e os segredos de `segredos` ligados à automação.
- **Dados** (com `persistencia`): qual máquina é a principal e o banco inicial.
- **Técnico › Como roda**: as máquinas em ordem de preferência, se espera a preferida ou vai para a próxima livre, e a
  prioridade padrão.
- **Acesso**: quem vê, executa, vê telas e logs, edita itens e resolve pendências.
- Agenda, webhooks e fluxos usam os mesmos `parametros`.

## Entrega: o que o relatório mostra

1. A saída do `validar` (0 erro), do `testar --rodar` e do `prontidao`.
2. Esta lista, seção por seção, com o que ficou de fora e por quê (ex.: "sem pendência: a automação não pede decisão").
3. O que foi validado no sistema real e o que só na simulação.
4. O que configurar no Portal depois de publicar (seção 8).
