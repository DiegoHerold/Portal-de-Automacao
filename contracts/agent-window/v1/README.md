# Leitura local do console do Agent

O pipe `PortalBiason.Janela` mantém a saudação `{"tipo":"ola","versao":1}`.
Após `ok`, o cliente pode enviar pedidos `janela.leitura.v1` em linhas JSON UTF-8.
O núcleo usa o SID obtido do token do pipe. A bandeja verifica o proprietário do
pipe antes de transmitir a sessão ao núcleo.

| Ação | Campos do pedido | Campos adicionais da resposta `ok` |
| --- | --- | --- |
| `autorizar` | `token` da sessão da janela da própria máquina | Nenhum |
| `esquecer` | Nenhum | Retorna `sem_acesso` |
| `listar` | `antes` opcional, cursor inteiro positivo | `ativas`, `historico`, `antes` |
| `logs` | `tentativa` e `antes` opcional | `logs` com `linhas` e `antes` |
| `catalogo` | Nenhum | `pacotes` com a chave e a versão dos pacotes presentes no Agent |

O pedido contém `tipo`, `acao` e `id` de correlação com 32 caracteres. A resposta
`janela.leitura.resposta.v1` repete `id` e informa `estado` como `ok`, `sem_acesso`,
`expirado` ou `indisponivel`. O limite do pipe é 64 KiB por linha.

A listagem traz nome, identificador, situação observada, etapa, item, progresso, início,
fim, indicador de sincronização pendente e permissão de log. Encerrada com erro, `etapa` é a
primeira que terminou com erro e `erro` traz a mensagem de falha enviada ao Portal (até 500
caracteres, já mascarada). Cada linha de log contém
`em`, `nivel` e `texto` (até 500 caracteres). As páginas têm até dez registros e um
cursor `antes` nulo quando não houver próxima página.

O núcleo valida a sessão online por HTTPS em
`POST /api/v1/janela/{agent_id}/leitura-local`, passando os identificadores das tentativas
observadas. O Portal verifica a vinculação da sessão, do Agent e de cada tentativa à
máquina, além das permissões de execução e de logs. O núcleo mantém as concessões
por SID e Agent por até 15 minutos em memória. Sair da janela online limpa a concessão.
Se o Portal ficar indisponível, a última concessão válida continua utilizável até expirar.
Os logs vêm da fila de saída pós-mascaramento e ficam disponíveis enquanto aguardam envio.

Para parar uma tentativa, o console envia `janela.parada.v1` com `acao: "parar"`,
`id` de correlação e `tentativa`. O núcleo confere a permissão de controle na concessão
da conta e o lease da tentativa. A resposta correlacionada informa `parando`,
`encerrada`, `lease_expirado`, `sem_acesso`, `expirado` ou `indisponivel`.
A listagem passa a informar `podeParar` e pode trazer `estadoOficial` após reconciliação.
O pedido aceito recebe um identificador estável. O núcleo inclui autoria e identificador
em `execution.cancelled.parada_local` e reenvia pelo fluxo durável de mensagens.
