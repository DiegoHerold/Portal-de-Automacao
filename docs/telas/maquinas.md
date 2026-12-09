# Máquinas

Linha do tempo de cada máquina: o que rodou, o que roda agora e o que a fila prevê. Para quem
gerencia, também é onde entram os Agents (pedidos de cadastro com o código de conferência), onde se
cadastram, editam e apagam máquinas e onde se aprovam as automações em modo direto.

## O que aparece

- **Baixar o Portal Biason** (o Agent; só para quem gerencia): um botão no topo, ao lado de **Gerenciar**, sem passo a
  passo. A dica do botão mostra a versão e o tamanho do instalador que vem no projeto. Sem instalador no projeto, o
  botão fica desligado e a dica diz como gerar (`agent\build\montar.ps1 -ParaOProjeto`).
- **Pedidos de cadastro** (só para quem gerencia, e só quando há pedido esperando), no topo:
  - um pedido por máquina que instalou o Agent: nome da máquina, hostname, versão do Agent, IP,
    "pediu há…" e "vence em…" (o pedido vence em 7 dias);
  - o **código de conferência** em letra grande (`XXXXX-XXXXX`), o mesmo que a máquina mostra;
  - o selo da identidade: **TPM (declarado)** (a máquina disse que guarda a chave no TPM) ou
    **Identidade fraca** (chave em software, pode ser copiada);
  - **Nome repetido** quando já existe máquina, Agent ou outro pedido com o mesmo nome;
  - **Cadastro de novo** quando a máquina pediu outro cadastro pela janela do Portal Biason depois de ter o Agent
    revogado (mesma instalação, chave nova). Aí o "Nome repetido" do próprio nome não aparece;
  - os botões **Recusar** e **Aprovar**.
- **Janela da linha do tempo**: 3 h (2 h antes e 1 h depois de agora), 12 h (6 + 6, padrão) ou
  24 h (12 + 12).
- **Linha do tempo** (uma faixa por máquina):
  - blocos **Concluído** (azul), **Rodando** (verde) e **Previsto** (cinza-claro);
  - bloco com borda tracejada quando o fim não é conhecido. Rodando sem previsão vai até agora;
    previsto sem término vai até o fim da janela;
  - linha vermelha marcando **agora**; marcas de hora e o dia ("hoje", "amanhã", "ontem") quando
    vira o dia;
  - ao passar o mouse: automação, itens e horário de início → fim;
  - bloco de automação que a pessoa não vê aparece como "Ocupada", sem nome nem itens e sem link.
  - Janela longa rola na horizontal; ao abrir, o "agora" fica a um terço da área visível.
  - O nome de cada máquina abre o **detalhe da máquina** com o Inventário (ver abaixo).
- Rodapé: "Atualiza sozinha" quando recebe avisos ao vivo; senão "Relendo a cada minuto".
- Para quem gerencia, o botão **Gerenciar** (no topo) abre:
  - **Máquinas cadastradas**, em tabela:
    - **Máquina**: nome (clicar abre o detalhe com o Inventário), grupo e ambiente ("Fiscal · Produção"; sem
      grupo, só o ambiente) e a situação quando não está "ativa";
    - **Tipo**: Dedicada ou PC de funcionário; no PC de funcionário, o horário da pessoa
      ("Seg a Sex, 07:00–19:00"); "Até N em segundo plano"; e o anel de atualização ("Anel: Piloto" ou
      "Anel: Todas");
    - **Agent**: "Sem Agent", ou a conexão (Online, Offline...) e a situação quando não está
      habilitado; "Em quarentena" ou "Revogado"; o selo da identidade; hostname, versão e "último
      sinal há…" ("ainda não conectou" antes da primeira conexão); a versão do Portal Biason ("Portal Biason
      0.2.0 → 0.3.0" quando ainda vai trocar) com o andamento da troca (Em dia, Baixando, Conferindo a
      assinatura, Preparando, Esperando a máquina ficar livre, Trocando de versão, Em observação, Voltou para a
      anterior, Falhou; com o motivo quando há, ex.: "Voltou para a anterior: a versão nova caiu ao subir"); e os
      botões Quarentena (ou Aprovar de novo) e Revogar. Sem a leitura das versões, aparece só "Agent x.y.z". O Agent
      revogado fica aqui até ser apagado em [Agents](agent.md); apagado, a máquina mostra "Sem Agent";
    - Editar e Apagar (ícones);
  - **Cadastrar máquina**;
  - **Conectar uma automação direta** (código de uso único).
- **Automações diretas** (para quem gerencia): cada instância direta com automação, máquina (ou o
  nome informado), situação (Aguardando aprovação, Aprovada, Em quarentena, Revogada) e o último
  sinal. A seção some quando não há nenhuma.

A tela relê a linha do tempo, a lista de máquinas e as versões do Portal Biason a cada 60 s, a linha do tempo também quando
chega aviso de mudança (com 1,5 s de espera para juntar avisos), e os pedidos de cadastro a cada
15 s.

## Inventário da máquina

O que o Portal Biason da máquina achou nela: sistema, runtimes, navegadores, programas e serviços. É com isso que a tela
Distribuir decide se a máquina roda uma versão (ver [automacoes.md](automacoes.md), "Distribuir uma versão").

Abre num painel lateral, pelo nome da máquina na linha do tempo ou em Gerenciar. O painel traz o nome, o grupo e o
ambiente e, embaixo:

- **Visto há…** (com a hora) e a versão do Portal Biason que mandou.
- **Desatualizado**, em âmbar, quando passou mais de 24 h sem inventário novo: ao distribuir, a máquina aparece como
  Não verificada.
- O resumo: sistema (nome, versão e build), arquitetura, processador e núcleos, memória, tela (tem sessão interativa
  ou só segundo plano), a conta com que o Portal Biason roda (com ou sem administrador), a pasta de dados (espaço livre,
  e se não dá para gravar) e cada disco com a barra do uso (vermelha a partir de 90%).
- **Runtimes** ("python 3.12.7 · do Portal" ou "da máquina") e **Navegadores** com a versão.
- **Automações preparadas**: cada automação e versão, **Pronta** ou **Preparando**.
- Recolhidos, com a quantidade no título: **Programas instalados** (nome, versão, fabricante e arquitetura),
  **Executáveis**, **Drivers ODBC** e **Serviços do Windows** (estado e início). Programas, executáveis e serviços têm
  busca.
- Máquina que ainda não mandou: "Esta máquina ainda não mandou o inventário. Ela manda quando o Portal Biason dela for
  atualizado." Outro erro mostra a mensagem e o botão para ler de novo.

O inventário só se lê aqui; quem manda é a máquina.

## O que dá para fazer

- **Abrir uma execução**: clicar num bloco concluído ou rodando leva a Acompanhar.
- **Baixar o Portal Biason**: baixa o `PortalBiasonSetup-<versão>.exe` atual com a sessão da pessoa (o
  download vai para a auditoria). O instalador não leva credencial: a máquina entra pelo pedido de cadastro.
- **Aprovar um pedido de cadastro** (janela "Aprovar o Agent de…"):
  1. **Código de conferência**: a pessoa **digita** o código que lê na tela da máquina (no fim da
     instalação, no botão Abrir; depois, clicando no ícone do Portal Biason perto do relógio). Aceita minúsculas e sem hífen; só letras A–Z e números 2–7.
     O Portal confere com o que calculou da chave da máquina.
  2. **Em qual máquina**: criar uma máquina nova (o nome vem do pedido e pode mudar) ou usar uma já
     cadastrada **sem Agent** (se houver uma sem Agent com o mesmo nome, ela já vem escolhida). No cadastro de
     novo, vem escolhida a máquina em que a instalação estava, com o aviso "Cadastro de novo" no topo da janela.
  3. **Como a máquina é usada**: os mesmos campos de cadastrar e editar (abaixo).
  - Identidade fraca mostra um aviso âmbar antes: aprove só se conhece a máquina e ela fica num
    lugar controlado.
  - Erros aparecem no topo da janela, sem fechar: código errado (422) — "O código de conferência
    não é o que a máquina mostra."; pedido já decidido ou vencido, máquina que já tem Agent, nome
    em uso ou limite "Agents cadastrados" atingido (409, e a lista é relida).
  - Aprovado: o pedido some, a máquina (nova ou escolhida) fica ligada ao Agent e ele conecta
    sozinho na próxima tentativa (ver [agent.md](agent.md), "Como um Agent se liga").
- **Recusar um pedido**: janela de confirmação ("A máquina não entra no Portal. Para tentar de
  novo, alguém nela usa Pedir cadastro de novo na janela do Portal Biason.") com motivo opcional, que fica na
  auditoria.
- **Cadastrar máquina** e **Editar** (mesma janela):
  - nome (2 a 120 caracteres, sem repetir);
  - **tipo**: **Dedicada** (só do robô, que usa a tela a qualquer hora) ou **PC de funcionário**
    (uma pessoa trabalha nele);
  - **horário da pessoa**, só no PC de funcionário: dias da semana e das/às. Padrão sugerido: seg a
    sex, 07:00 às 19:00. Nesse horário o robô não usa a tela; em segundo plano roda a qualquer hora.
    Voltar para Dedicada apaga o horário;
  - **em segundo plano ao mesmo tempo**: 1 a 20, padrão 2. Automação de tela é sempre uma por vez.
  - **grupo** (opcional, até 80 caracteres; ex.: "Fiscal") e **ambiente** (**Produção**, o padrão, ou **Homologação**),
    só ao editar. Servem para filtrar as máquinas ao distribuir uma versão. Vão no mesmo `PATCH`, e só quando mudam;
    grupo apagado volta a ficar sem grupo.
  - **anel de atualização** (só ao editar): **Piloto (recebe primeiro)** recebe a versão nova do Portal Biason assim
    que ela sai; **Todas (estável)**, o padrão, recebe depois que ela passou pelo piloto. É salvo à parte, depois do
    resto e só quando muda; erro aparece no topo da janela, sem fechar. As versões e os anéis ficam em
    [Agents](agent.md) (botão **Versões**).
  - Máquina sem Agent também entra aqui; depois se aprovam nela as automações diretas. Editar vale
    para os próximos trabalhos; o que está rodando continua.
- **Quarentena** (Agent aprovado): a janela explica antes de chamar — a conexão cai na hora e o
  Agent para de receber trabalho; o que estiver rodando nele perde o contato e aparece como job
  perdido na Fila; volta com Aprovar de novo, na mesma máquina. Motivo opcional.
- **Aprovar de novo** (Agent em quarentena): volta a conectar e receber trabalho na mesma máquina.
  A janela lembra que quarentena automática quer dizer duas máquinas com a mesma identidade.
- **Revogar** (Agent aprovado ou em quarentena): **definitivo**. A conexão cai na hora e aquela
  identidade nunca mais entra; a máquina continua cadastrada, sem Agent. Para voltar, alguém na
  máquina usa **Pedir cadastro de novo** na janela do Portal Biason e alguém aprova aqui o código novo
  (a máquina já vem escolhida). Motivo opcional. Depois, o Agent revogado pode ser
  **apagado** em [Agents](agent.md) (some das telas; o histórico e a auditoria ficam).
- **Gerar código** para conectar uma automação direta: escolhe a automação e o Portal mostra um
  código de uso único, válido por 30 minutos. Ele aparece só uma vez (botão Copiar). É usado na
  máquina, no comando de inscrição do SDK. Escolhendo também a máquina ("Já aprovar em…"), a
  inscrição feita com esse código entra aprovada nela; com "Aprovar depois", fica esperando
  aprovação na seção Automações diretas. O mesmo código com máquina sai da Nova automação >
  Instalada numa máquina (ver [automacoes.md](automacoes.md)).
- **Aprovar** uma instância direta pendente ou em quarentena: é preciso escolher em qual máquina ela
  roda. **Quarentena** (instância aprovada): deixa de receber jobs até ser aprovada de novo.
  **Revogar**: definitivo; para voltar, a automação precisa se inscrever de novo.
- **Apagar máquina**: abre uma confirmação que mostra antes o que depende dela:
  - com execução rodando nela, não deixa apagar (espere terminar ou pare a execução);
  - com automações, Agents ou pedidos da fila ligados, pede "Apagar mesmo assim". As automações
    ficam sem máquina e voltam a esperar aprovação; o **Agent é revogado** e a conexão dele cai na
    hora (não existe Agent aprovado sem máquina; para usar aquele PC de novo, aprove o cadastro novo
    que a máquina pedir); os pedidos da fila presos a ela passam a poder rodar em qualquer máquina
    que sirva;
  - a máquina sai das telas e do despacho; o histórico das execuções continua com o nome dela.

Aprovar e recusar pedidos (e código errado na aprovação), quarentena, revogar, aprovar de novo,
cadastrar, alterar e apagar máquinas, mudar o anel, gerar código e decidir instâncias ficam registrados
na auditoria.

## Quem pode

- `maquinas.ver` (ou `painel.ver`): vê a linha do tempo. Nome, itens e link de cada bloco só das
  automações em que a pessoa pode ver execuções. Com `maquinas.ver`, o nome da máquina abre o Inventário (o backend
  pede `maquinas.ver` em `GET /maquinas/{id}/inventario`; com só `painel.ver`, o nome não abre nada). Não vê pedidos de cadastro, nem o botão
  Gerenciar, nem Automações diretas; a tela nem pede `/agents/cadastros` ou `/maquinas`.
- `maquinas.gerenciar`: Baixar o Portal Biason, pedidos de cadastro (aprovar, recusar), Gerenciar (cadastrar, editar e
  apagar máquinas; escolher o anel de atualização; ver a versão do Portal Biason de cada máquina; quarentena, aprovar
  de novo e revogar Agents; gerar código) e Automações diretas (aprovar, quarentena, revogar).
- Admin pode tudo.

## Por dentro

- Tela: `frontend/src/app/(dashboard)/maquinas/page.tsx`,
  `frontend/src/components/maquinas/maquinas-view.tsx` (linha do tempo, Gerenciar, Agent da máquina,
  quarentena/revogar, apagar, automações diretas),
  `frontend/src/components/maquinas/pedidos-de-cadastro.tsx` (pedidos e recusar),
  `frontend/src/components/agents/instalador-do-agent.tsx` (`BaixarPortalBiason`) e
  `frontend/src/lib/instalador-do-agent.ts` (baixar com a sessão),
  `frontend/src/components/maquinas/aprovar-agent.tsx` (aprovação),
  `frontend/src/components/maquinas/campos-da-maquina.tsx` (tipo, horário da pessoa e segundo plano,
  usado em cadastrar, editar e aprovar; o anel só ao editar),
  `frontend/src/components/maquinas/inventario-da-maquina.tsx` (detalhe da máquina e Inventário),
  `frontend/src/lib/maquinas-api.ts` (tipos, chamadas, código de conferência, grupo e ambiente), `frontend/src/lib/versoes-do-agent.ts` (anéis, versão e andamento por máquina, `PUT` do
  anel), `frontend/src/lib/status.ts` (`agentIdentidadeMeta`, `identidadeMeta`, `trocaDeVersaoMeta`).
- API:
  - `GET /painel/linha-do-tempo?horas_antes=&horas_depois=` — blocos por máquina (1 a 48 h).
  - `GET /painel/avisos` — SSE de mudança.
  - `GET /agents/instalador` — o instalador que vem no projeto (`maquinas.gerenciar` ou `agent.read`).
  - `GET /agents/instalador/arquivo` — o `PortalBiasonSetup.exe` (mesmas permissões; confere o SHA-256; auditado
    como `agent.instalador.baixado`).
  - `GET /maquinas/{id}/inventario` (`maquinas.ver`) — `{maquina_id, observado_em, recebido_em, desatualizado,
    agent_versao, sistema {nome, versao, build, arquitetura, processador, nucleos_logicos, memoria_mb, discos,
    sessao_interativa}, inventario}` (o `inventario` vem como a máquina mandou: runtimes, navegadores, automações,
    programas, executáveis, drivers ODBC, serviços, conta do serviço e pasta de dados); `404` sem inventário.
  - `GET /maquinas` — cada máquina com `tipo`, `horario_da_pessoa`, `simultaneas_segundo_plano`,
    `capacidade`, `grupo`, `ambiente` (`producao` ou `homologacao`), `anel` (`piloto` ou `estavel`) e `agent` (`{id, nome, hostname, identidade, forca, conectividade,
    situacao, versao, ultimo_sinal}` ou `null`; `null` também depois de o Agent revogado ser apagado em Agents).
  - `PUT /maquinas/{id}/anel` — `{anel: "piloto" | "estavel"}`; 422 outro valor; 404 máquina que não existe. Manda o
    estado desejado novo à máquina; auditado como `maquina.anel_alterado`.
  - `GET /agents/versoes` — em `maquinas`, por `maquina_id`: anel, `atual`, `desejada` e `andamento` (`state` e
    `error_code`). A tela só lê com `maquinas.gerenciar`; se falhar, a tabela só não mostra a versão.
  - `POST /maquinas` (`{nome, tipo?, horario_da_pessoa?, simultaneas_segundo_plano?}`, tipo padrão
    `dedicada`) e `PATCH /maquinas/{id}` (só o que vier muda; aceita também `grupo`, texto até 80 ou `null`, e
    `ambiente`, `producao` ou `homologacao`, que a tela manda só quando mudam) — 422 campo inválido (horário em
    máquina dedicada, dias fora de 1–7, hora fora de HH:MM, início igual ao fim, limite fora de
    1–20); 409 nome em uso.
  - `GET /maquinas/{id}/vinculos` — o que depende da máquina (as automações também aparecem no detalhe do Agent, em
    "Automações nesta máquina").
  - `DELETE /maquinas/{id}?confirmar=true` — apagar (409 com a lista sem `confirmar`; 409 com
    execução rodando).
  - `GET /agents/cadastros` — pedidos pendentes (`?todos=1` inclui recusados e vencidos dos últimos
    30 dias). No pendente, `maquina_anterior: {id, nome}` quando a mesma instalação já esteve numa máquina
    por um Agent revogado e essa máquina está livre; senão `null`.
  - `POST /agents/cadastros/{id}/aprovar` —
    `{codigo_conferencia, maquina_id | nova_maquina: {nome}, tipo, horario_da_pessoa?, simultaneas_segundo_plano?}`;
    422 código errado ou corpo inválido; 409 já decidido, vencido, máquina com Agent, nome em uso,
    limite; 404.
  - `POST /agents/cadastros/{id}/recusar` — `{motivo?}`.
  - `POST /agents/{agent_id}/quarentena` e `/revogar` (`{motivo?}`), `POST /agents/{agent_id}/reaprovar`
    — 409 transição inválida (revogado não volta; aprovar de novo sem máquina).
  - `GET /automations` — automações para o código de conexão.
  - `POST /automations/{id}/instancias-diretas/codigos` — gera o código (corpo opcional
    `{"maquina_id"}`: a inscrição entra aprovada nessa máquina; máquina inexistente ou inativa: 422). A resposta traz
    `portal`: com o Portal aberto por `localhost`, o endereço desta máquina na rede para o comando (senão `null`).
  - `GET /instancias-diretas`, `POST /instancias-diretas/{id}/{aprovar|quarentena|revogar}`.
- Regras no backend: `backend/modules/telemetry/api/painel.py` (linha do tempo),
  `backend/modules/dispatch/domain/linha_do_tempo.py`,
  `backend/modules/fleet/api/instancias_diretas.py` (máquinas e instâncias diretas),
  `backend/modules/fleet/api/cadastro_agents.py` (pedidos, aprovar, recusar, quarentena, revogar),
  `backend/modules/fleet/api/versoes_do_agent.py` (anel da máquina e versões),
  `backend/modules/fleet/application/use_cases/cadastro_agent.py`,
  `backend/modules/fleet/domain/maquina.py` (tipo, horário da pessoa, limite em segundo plano, grupo e ambiente),
  `backend/modules/fleet/api/inventario.py` e `backend/modules/fleet/infrastructure/inventarios.py` (inventário; o
  "desatualizado" vem de `backend/modules/fleet/domain/compatibilidade.py`),
  `backend/modules/fleet/domain/identidade.py` (código de conferência, situações e transições),
  `backend/modules/fleet/application/remover_maquina.py`,
  `backend/modules/fleet/domain/instancia_direta.py`.
- Testes de tela: `frontend/e2e/agents-cadastro.spec.ts` (pedidos, aprovar, recusar, quarentena,
  revogar, editar, papel que só vê), `frontend/e2e/times-e-maquinas.spec.ts` (apagar máquina),
  `frontend/e2e/versoes-do-agent.spec.ts` (anel da máquina e versão do Portal Biason com o andamento) e
  `frontend/e2e/instalador-do-agent.spec.ts` e `frontend/e2e/agents-enxuto.spec.ts` (só o botão Baixar o Portal
  Biason, sem passo a passo) e `frontend/e2e/distribuicao.spec.ts` (Inventário e o `404`, grupo e ambiente na lista e
  no Editar, quem só vê abre o Inventário pela linha do tempo).
