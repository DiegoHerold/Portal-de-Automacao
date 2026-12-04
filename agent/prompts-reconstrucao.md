# Prompts da reconstrução do Agent

O console local do Portal Biason deve abrir com o Portal fora do ar e permitir acompanhar e parar execuções desta máquina. Depois da validação do piloto, a sequência trata o início offline e a continuidade durante quedas prolongadas.

Em 03/12/2026, ficou definido que a janela do Agent é a interface instalada. O acesso a execuções é confirmado no próprio console. O Portal segue enviando versões e despachando execuções pelo canal do Agent. As referências à abertura da janela web nos aceites anteriores são históricas.

## Sequência e retomada

A próxima etapa de implementação é **7. Iniciar automações autorizadas offline**, após revisão da proposta da etapa 6.

| Etapa | Entrega | Situação |
| --- | --- | --- |
| 0 | Revisão do desenho original do Agent | Revisada em 02/12/2026. A Fase 0 do plano original consta como aprovada em 27/11/2026. A sequência da reconstrução começa na etapa 1. |
| 1 | Projeto do console e matriz de estados | Concluída em 02/12/2026. Desenho da Visão geral, matriz de estados e ações e ordem de migração conferidos no [projeto do console](../docs/agent/plano.md#projeto-do-console-local-da-máquina). |
| 2 | Interface local no instalador | Concluída em 02/12/2026. MSI 0.3.0 instalado na máquina de teste com o Portal indisponível desde a primeira abertura. Conferidos os estados independentes, as quatro abas, a navegação por teclado e a janela estreita na escala nativa de 100% (96 DPI). Escala de 150% emulada no Edge. HTML, CSS e JS instalados conferidos por hash. Reconexão com o cadastro anterior, abertura da janela online e retorno ao console verificados. |
| 3 | Execuções e logs pelo canal local | Implementada em 02/12/2026. Teste com Portal e núcleo reais executou o script `teste-agent-cancelamento`, desligou o Portal e confirmou tentativa ativa e logs pendentes após reabrir o pipe. Testes do núcleo cobriram SID sem concessão, permissão de logs e expiração. MSI, API e frontend foram atualizados neste PC. No WebView2 instalado, confirmado o aviso **Agent parado** e a indisponibilidade das execuções. O serviço voltou a conectar. Falta publicar a automação de teste no Portal local e repetir o acompanhamento offline na janela instalada. |
| 4 | Parada local com sincronização | Implementada em 02/12/2026. Teste com Portal e núcleo reais confirmou parada offline, clique repetido, encerramento do processo e um único evento de cancelamento após reconectar. Testes cobriram recusa sem permissão, concessão vencida e preservação do estado oficial após expiração do lease. Falta repetir a parada pelo botão na janela instalada após fechar o aceite da etapa 3. |
| 5 | Validação do instalador para o piloto | Validação parcial em 03/12/2026. Setup e MSI conferidos, atualização preservou o cadastro e o console reabriu sem Portal e com o serviço parado. O usuário dispensou a instalação em outro PC e autorizou avançar. O aceite da execução pela janela instalada e as verificações visuais restantes seguem registrados abaixo. |
| 6 | Proposta de protocolo para início offline | Entregue para revisão em 03/12/2026. ADR-050 e [proposta de contrato](../contracts/execution-offline/README.md) cobrem o commit antecipado, a admissão local, a revogação, a reconciliação e os testes do piloto. |
| 7 | Piloto de início offline | Em implementação. Primitivas de assinatura, verificação e consumo persistente. O caso de uso de despacho valida as reservas e travas, sela e registra o commit antecipado na mesma transação em testes. Pendentes a negociação e a criação das ofertas preparadas, a chave delegada em operação, a retenção das travas até a reconciliação, o lançamento no núcleo e o aceite ponta a ponta. A MAQ65 pode usar o Portal local para o piloto. |
| 8 | Continuidade durante queda prolongada | Pendente |

Quando o usuário pedir **continuar**, leia o bloco comum e execute a primeira etapa pendente da sequência. Quando ele indicar uma etapa, leia o prompt correspondente e confira os pré-requisitos. Trabalhe nas etapas autorizadas no pedido.

Após cada etapa, registre na tabela o resultado do aceite e aponte a próxima etapa. Marque **Concluída** depois de verificar os critérios de aceite. Se houver um bloqueio, registre o que falta. Avise o usuário no chat assim que cada etapa concluir, com o nome da etapa, o que foi validado e a próxima etapa. Use uma mensagem de aviso no chat quando disponível. Se a solicitação cobrir várias etapas, envie o aviso antes de iniciar a próxima.

## Bloco comum

Leia `AGENTS.md`, `docs/design-system.md`, `docs/telas/janela-da-maquina.md` e a seção relevante de `docs/agent/plano.md`. Preserve as funções e permissões da janela durante a migração. Trabalhe sobre as alterações existentes e preserve trabalho paralelo.

Use a identidade Biason do ADR-020. Consulte a WinUI Gallery para navegação e estados de aplicativos Windows, e o Fluent UI React para padrões de avisos, progresso e confirmação. Reaproveite React, os componentes do Portal e Lucide. A camada visual usa WinForms e WebView2 com a interface instalada na máquina. [WinUI Gallery](https://github.com/microsoft/WinUI-Gallery) · [Fluent UI React](https://fluent2.microsoft.design/components/web/react) · [Conteúdo local no WebView2](https://learn.microsoft.com/microsoft-edge/webview2/concepts/working-with-local-content)

O Portal decide o trabalho e mantém o estado oficial global. O núcleo do Agent observa e controla os processos desta máquina. A janela consulta o núcleo pelo canal local do Windows. O núcleo identifica a conta, confere suas permissões e faz a validação final de admissão. O início de uma execução exige `execution.commit`.

Valide os fluxos entregues com o núcleo e a interface reais. Atualize `docs/telas/janela-da-maquina.md` quando mudar o comportamento da tela. Registre novas decisões de arquitetura em `docs/decisoes.md`. Use a tabela acima para guardar o resultado do aceite e retomar o trabalho.

## 1 Projetar o console

Desenhe a experiência de **Visão geral**, **Automações**, **Execuções** e **Diagnóstico**. Dê prioridade à execução em andamento na Visão geral. Use uma navegação compacta, o nome da máquina e estados separados para o Agent e o Portal. Mostre etapa, item quando houver, tempo decorrido, progresso quando informado, últimas linhas de log e **Parar** sempre à vista.

Mostre o que ocorre com Portal indisponível, Agent parado, sincronização pendente e nenhuma execução ativa. Use textos reais em português. Para cada dado ou ação, indique a origem, quem pode acessar e o que a interface mostra quando o dado está indisponível ou a ação está bloqueada. Inventarie as funções existentes da janela que precisam ser preservadas e os componentes reaproveitáveis.

**Aceite.** Entregue o desenho da Visão geral, a matriz de estados e ações e a ordem de migração das funções existentes. Esta etapa é de projeto.

## 2 Instalar a interface junto com o Agent

Implemente a estrutura visual aprovada. Empacote HTML, JavaScript, CSS e ícones compilados no instalador. Sirva esses arquivos por uma origem virtual do WebView2 mapeada para a pasta instalada. Restrinja as mensagens privilegiadas à origem local do console. Preserve o acesso às funções que ainda dependem do Portal durante a transição.

Mostre estados independentes para o serviço local e a conexão com o Portal. Quando ainda faltar integração para um dado da tela, mostre a situação real. A navegação deve aparecer mesmo sem sessão web e sem acesso ao Portal.

**Aceite.** Abra uma instalação com o Portal já indisponível e confira se a navegação e o estado local aparecem. Teste teclado, janela estreita e escala do Windows. Inspecione o pacote para verificar que ele contém os recursos usados pela tela.

## 3 Mostrar execuções e logs locais

Conecte **Visão geral** e **Execuções** ao núcleo pelo canal local autenticado. Reaproveite as observações das tentativas, os logs e a persistência existentes. Versione as novas mensagens. Mostre execuções ativas, andamento e histórico disponível nesta máquina. Identifique os eventos pendentes de sincronização. Carregue logs e histórico em partes e preserve a retenção e o mascaramento de segredos do projeto.

Defina a regra de leitura offline antes de expor dados no canal. O núcleo identifica a conta Windows pelo canal e verifica a autorização de leitura para aquela máquina e execução. Registre de onde vem essa autorização, qual é sua validade sem conexão e o que aparece ao vencer. Restrinja a leitura de logs e detalhes de acordo com a permissão efetiva.

**Aceite.** Inicie `teste-agent-cancelamento` pelo Portal para ter tempo de observar os logs. Corte a conexão, feche e reabra a janela e confira o estado real pelo núcleo. Cubra uma conta sem acesso, uma autorização vencida e o caso em que o serviço está parado.

## 4 Fazer Parar funcionar offline

Implemente **Parar** pelo canal local. O núcleo identifica a conta Windows e verifica a autorização efetiva de controle offline, incluindo validade e escopo. Localize a tentativa pelo identificador gerenciado pelo Agent e reaproveite o cancelamento do núcleo.

Mostre **Parando** até o núcleo confirmar o desfecho. Grave autoria, pedido e resultado com identificadores estáveis. Sincronize de forma idempotente ao reconectar. Se o Portal já tiver encerrado a tentativa, preserve o estado oficial e reconcilie a observação local.

**Aceite.** Inicie `teste-agent-cancelamento` pelo Portal. Corte a conexão, reabra o console e pare a execução antes de expirar o lease. Confirme que a árvore de processos encerrou e que o Portal registra um único cancelamento após a reconexão. Cubra clique repetido, conta sem permissão, autorização vencida e reconexão após a expiração do lease.

## 5 Validar o instalador para o piloto

Valide em uma instalação limpa e em uma atualização de máquina cadastrada. Confirme que o instalador leva os arquivos corretos e que o console os carrega do disco. Exercite as funções existentes da janela e o controle de execução entregue até a etapa 4.

**Aceite.** Instale ou atualize com o Portal disponível, desligue o Portal antes de abrir a janela pela primeira vez e confirme que o console carrega. Cubra Portal disponível, Agent parado, reabertura da janela, perda de conexão durante uma execução e reconexão. Inspecione tema claro e escuro, escala do Windows e teclado. Registre por cenário se passou e se a versão está pronta para o piloto.

| Cenário em 03/12/2026 | Resultado |
| --- | --- |
| Setup, MSI e arquivos instalados | Passou. O MSI extraído do Setup, os recursos do console e os binários da bandeja e do núcleo conferiram por SHA-256. |
| Atualização de máquina cadastrada e primeira abertura offline | Passou com o Portal já indisponível. Endereço e cadastro preservados. |
| Reabertura e serviço parado | Passou. A janela reabriu e mostrou **Agent parado**. O serviço foi restaurado. |
| Tema, largura e teclado | Tema claro verificado na janela instalada. Teclado e temas claro e escuro passaram no Edge sem rede, com escalas de 100% e 150% emuladas. Falta repetir o tema escuro e a escala ampliada no WebView2 instalado. |
| Desconexão, parada e sincronização em ambiente descartável | Passou. Os três testes cobriram reabertura do pipe após a queda, parada offline com sincronização e preservação do resultado oficial após expiração do lease. O PostgreSQL usado no teste voltou ao estado anterior. |
| Instalação limpa em outro Windows | Dispensada pelo usuário. |
| Portal disponível, queda durante execução e reconexão na janela instalada | Pendente. O Portal local estava desligado e não há publicação assinada de `teste-agent-cancelamento` no catálogo local. |

## 6 Definir o protocolo de início offline

Proponha o contrato de execução offline. O Agent atual exige `execution.commit` e confirmação da primeira renovação do lease antes de lançar. Explique como o Portal pode autorizar e comprometer a execução previamente e como a admissão local validaria isso sem rede.

Defina identidade do operador, máquina, versão, entradas permitidas, validade, consumo único, recursos reservados, revogação, reinício do Agent e sincronização. Descreva como o Portal evita que duas máquinas processem o mesmo trabalho e como resolve eventos repetidos ou atrasados. Considere o tempo de validade de permissões que o Agent pode verificar quando está desconectado.

**Aceite.** Entregue a proposta de ADR, as mudanças de contrato, os casos de falha e os testes para revisão. A implementação do lançamento fica na etapa 7, com o protocolo definido.

## 7 Iniciar automações autorizadas offline

Implemente o piloto com o protocolo aprovado. Comece com `teste-agent-ok` e `teste-agent-cancelamento`, com entradas previamente definidas e disponíveis na máquina. O núcleo valida operador, máquina, versão, `execution.commit`, validade, assinatura, runtime preparado e capacidade. Consuma cada autorização no máximo uma vez, com armazenamento durável.

Em **Automações**, indique o que pode ser iniciado offline e mostre o motivo quando **Executar** estiver indisponível. Grave andamento e resultado na máquina. Na reconexão, sincronize usando o mesmo identificador de execução.

**Aceite.** Cubra início offline, pedido repetido, reinício do Agent, autorização vencida, revogação após sincronização, pacote alterado e runtime ausente. Confirme que o Portal recebe um único registro após o reenvio.

## 8 Manter uma execução durante queda prolongada

Trate a continuidade de uma execução já iniciada pelo Portal. Analise a expiração do lease e as travas de máquina, itens e outros recursos. Registre o protocolo de reserva antes de alterar o despacho. O Portal emite uma reserva limitada para automações habilitadas. Enquanto ela vale, nenhuma outra máquina pode assumir o mesmo trabalho.

O Agent aplica a regra de encerramento na expiração da reserva e registra o desfecho. O console indica até quando a execução pode continuar sem sincronizar. Reconcilie resultados tardios preservando o estado oficial do Portal.

**Aceite.** Use duas máquinas. A primeira começa uma execução e perde a conexão. Verifique que a segunda não recebe o mesmo trabalho enquanto a reserva vale. Cubra reconexão a tempo, expiração, reinício do Agent e resultado tardio. Confirme que a reconciliação não dispara nova execução nem sobrescreve uma tentativa posterior.
