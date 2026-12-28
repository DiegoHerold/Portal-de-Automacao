# Fila

Mostra quem espera para rodar, em qual máquina deve rodar, quando começa, quando termina e por que
ainda não começou. Também é onde se decide o que fazer com jobs perdidos.

## O que aparece

- **Topo**: "Atualizada às HH:MM:SS", com bolinha verde quando a tela recebe avisos ao vivo e
  amarela quando não (aí relê a cada 30 s). Botão **Atualizar**.
- **Resumo** (faixa escura):
  - **Esperando**: jobs na fila;
  - **Telas livres**: máquinas online, sem sessão bloqueada, sem job perdido e com a tela
    livre, sobre o total;
  - **Fila termina**: horário previsto para o último job terminar, ou "Sem previsão" com quantos
    jobs não têm previsão;
  - **Perdidos**: jobs aguardando decisão (em destaque quando há algum).
- **Jobs perdidos** (só quando há): um cartão por job, com automação, máquina, horário em que se
  perdeu, itens e motivo.
- **Máquinas**: um cartão por máquina com a situação (Online, Sem sinal, Sessão bloqueada, Job
  perdido), "Tela livre" ou "Tela ocupada" e o que roda nela por tipo (Tela, Navegador, Segundo
  plano), com "termina em ~N min" ou o motivo de não haver previsão. Quem não é admin vê que a
  máquina está ocupada, mas não por qual job.
- **Esperando**: a lista de jobs, na ordem da fila, com:
  - posição; automação, tipo (Tela, Navegador, Segundo plano) e itens (até 4, depois "+N");
  - máquina prevista (selo "fixa" quando o job só pode rodar naquela máquina) e, embaixo, a ordem de
    máquinas que vale para o job ("ordem: A › B", a do pedido ou a da automação; "só A" no modo aguardar);
  - início → término previstos e "começa em ...";
  - estimativa (ou "pelo menos N" quando só parte das etapas tem histórico, ou "Sem previsão");
  - prioridade, com setas para subir e baixar ("0 → 50" quando subiu esperando na fila);
  - os motivos da espera, em amarelo (por exemplo: rodando pela primeira vez, máquina sem sinal,
    sessão do Windows bloqueada, nenhuma máquina tem esta automação, job atual da máquina já
    passou da estimativa, versão sem assinatura válida) e as etapas sem histórico.

Um pedido com vários itens vira um job por grupo (a matriz com as filiais) ou por item. A automação que
trabalha em várias janelas declara `itens.juntos: true` no `automation.yaml`, e o pedido vira um job só,
com todos os itens (ADR-083).

A estimativa (28/12/2026, ADR-098) é a mesma do Histórico › Quanto tempo leva, aprendida das últimas execuções que
deram certo, com os itens do job (cada um com o seu tempo) e as janelas: preparação + itens ÷ janelas + encerramento.
Só sem nenhuma execução que deu certo vale a soma das etapas ("pelo menos N", "Sem previsão"). Rodando, o que falta
conta os itens que ainda não começaram e o que falta dos que estão rodando.

Motivos que citam uma automação que a pessoa não vê aparecem sem o nome dela.

## Visão simples (sem Detalhes técnicos)

Quem não tem a funcionalidade **Detalhes técnicos** (o Operator; ver Papéis, ADR-082) vê outra fila, montada pelo servidor (`simples: true` em `GET /fila`):

- **Resumo**: Em execução, Aguardando e "A fila termina".
- **Em execução**: o que roda agora, com automação, itens, desde quando e o término previsto; abre o Acompanhar.
- **Aguardando execução**: na ordem da fila, com posição, automação e itens, previsão de início e de término e por
  que espera, em texto simples ("aguardando a vez", "aguardando o ambiente de execução ficar disponível").
- Execução de uma automação que a pessoa não vê aparece como **Outra automação em execução** ou **Outra automação
  aguardando execução**: só a posição e a previsão, sem nome, itens, solicitante, link ou ação. A resposta da API
  não traz nada disso (`anonima: true`), para ninguém.
- Sem máquinas, ordem de máquinas, tipo de execução, prioridade efetiva nem rastro do despacho.
- Com `fila.gerenciar`: prioridade e cancelar nas próprias execuções, e Continuar / Recomeçar nas interrompidas.

## Como a fila escolhe o próximo

- Ordem: prioridade maior primeiro; depois quem tem posição manual; depois a ordem de chegada do
  pedido; dentro do mesmo pedido, os jobs mais longos primeiro (sem estimativa vai por último).
- Prioridade (17/12/2026, ADR-079): o pedido sem prioridade usa a prioridade padrão da automação
  (Técnico › Como roda). Na fila, sobe um nível a cada 30 minutos de espera (Baixa → Normal → Alta),
  até Alta; Crítica e Alta não mudam. Um job rodando nunca é interrompido por outro.
- Máquinas em ordem (ADR-079): com a lista da automação (Técnico › Como roda) ou a do pedido
  (Executar, que vale sobre a da automação), o job só vai às máquinas da lista, habilitadas, e à
  primeira livre na ordem: uma máquina livre deixa o job para a que vem antes na lista quando esta
  também está livre. No modo "aguardar", só a preferencial (a primeira habilitada). A máquina que
  recebe a automação depois entra no fim da lista. Com a lista e nenhuma habilitada, o job espera
  com "nenhuma máquina habilitada para esta automação". Sem lista, como abaixo.
- O despacho é atômico: uma rodada por vez no Portal (trava do PostgreSQL até o commit), então
  duas rodadas não entregam o mesmo job nem a mesma vaga. A rodada repassa as máquinas até nada mais
  sair; entrega que não dá numa máquina (ex.: a automação direta dela sem sinal) segue para a
  próxima da lista naquela rodada (no modo aguardar, espera).
- Cada entrega grava no job o rastro: a preferencial, a usada, o motivo de ter ido para uma
  alternativa (ocupada, sem sinal, sessão bloqueada, job perdido, não apta), a ordem, o modo, a
  prioridade pedida e a aplicada e quanto esperou. O Acompanhar da execução mostra isso.
- Cada job vai para a máquina compatível que fica livre antes. Compatível é a máquina com Agent
  habilitado ou com instância direta aprovada daquela automação. Automação com dados (aba Dados, ADR-071): a máquina
  com os dados bloqueados (transferência, migração, manutenção), a antiga principal e a cópia independente ficam fora
  da vez: a automação com dados executa só na principal ou em quem usa o banco dela.
- **Versão pronta na máquina** (21/12/2026): do Agent 0.5.0 em diante, o job só vai à máquina em que a versão terminou a
  implantação (o último relatório diz disponível, ou o último andamento diz ok). As outras saem da vez, em vez de
  recusar e receber de novo. Sem nenhuma pronta, o job espera com "a versão ainda não está pronta em nenhuma máquina
  que pode receber este job" e sai sozinho quando uma ficar pronta. Técnico › Como roda mostra a mesma situação.
- **Memória**: `resources.memory_mb` do `automation.yaml` é a memória livre que a máquina precisa ter (512 MB sem
  declarar). Faltando, o job espera na fila. Automação de tela e de navegador não é encerrada por memória (vai o maior
  teto que o Agent aceita, 16 GB); na de segundo plano, o mesmo número é o teto, e o Agent encerra tudo ao passar dele.
- **Última conferência antes de entregar** (21/12/2026): se a máquina escolhida reprova (memória ou disco livre, sessão do
  Windows, tela ocupada, Agent) ou o Agent recusa, o job volta à fila e o motivo aparece com o nome da máquina, por
  exemplo "MAQ10: tem 1800 MB de memória livre e a automação pede 3072 MB". Até sair, o início fica sem previsão. O Portal
  tenta de novo sozinho, com espera de 5 s a 5 min.
- **Prazo na fila com máquina livre** (21/12/2026, ADR-085): o job que passa 15 minutos na fila sem começar, com máquina
  livre para ele, sai da fila sozinho. Fica **cancelado**, com o motivo real no job (por exemplo "MAQ10: tem 1800 MB de
  memória livre e a automação pede 3072 MB"), e o Continuar põe na fila de novo. Quem recebe avisos de erro ou de término
  é avisado.
  - Só conta o tempo com máquina livre para aquele job. Máquina ocupada, sem sinal, bloqueada, fora da lista da automação
    ou sem os dados dela não conta, nem o tempo com o limite de execuções ao mesmo tempo atingido ou com o Portal parado.
    No modo direto, a máquina só conta com o programa da automação aberto.
  - O tempo soma: se a máquina ocupa e libera de novo, a conta continua de onde estava. Quando o job começa a rodar, zera.
  - Versão que não fica pronta em nenhuma máquina para onde o job iria também conta.
  - A partir do primeiro minuto, a Fila mostra há quanto tempo e quando sai. O prazo muda em Governança › Limites (Tempo
    na fila com máquina livre); 0 desliga.
- Automação de tela: no máximo um job por máquina, somando modo agente e modo direto.
- Job que retoma um job perdido (Continuar) só vai para a máquina onde parou, a não ser que a
  automação guarde o progresso fora da máquina.
- A previsão e o despacho usam as mesmas regras. O despacho roda na hora quando algo muda (job novo, cancelar, máquina
  que fica livre, Agent que conecta) e, de reserva, a cada 5 s. O job entregue a um Agent já recebe a oferta na mesma
  rodada, e a oferta e o "pode começar" chegam ao Agent na hora (ADR-089).
- O limite do sistema "execuções ao mesmo tempo" (tela Limites) segura os jobs na fila.
- Publicação assinada (Fase 2 do Agent novo): job de versão com pacote só vai a um Agent se a versão
  estiver assinada e a assinatura valer pela cadeia da raiz. Senão, fica na fila com o motivo "a
  versão não tem assinatura válida" e o código (por exemplo `SEM_ASSINATURA`,
  `DECLARACAO_VENCIDA`), sem ir e voltar; sai assim que a versão é assinada em Automações ›
  Técnico. Automação do modo direto não passa por isso.
- Nenhum horário é inventado: sem histórico, a previsão fica vazia e o motivo aparece.

## O que dá para fazer

- **Por que espera** (ícone de interrogação): explica a posição (prioridade, posição manual,
  horário do pedido), a máquina escolhida e quando ela fica livre.
- **Subir / baixar prioridade**: muda a prioridade em 1 a cada clique. Só para job que ainda não
  começou.
- **Cancelar job**: pede confirmação. O job sai da fila e nada é desfeito em máquina nenhuma; para
  rodar depois, é preciso pedir de novo. Só para job que ainda não começou.
- **Job perdido — Continuar**: o job volta para a fila e retoma do último ponto registrado. Se o
  progresso ficou na máquina, só roda nela e espera ela voltar. A tela da máquina é liberada.
  Antes, confira na máquina se a automação não ficou parada no meio de uma tela.
- **Job perdido — Recomeçar do zero**: descarta o progresso e o job volta para a fila desde o
  início, para qualquer máquina compatível. Itens já feitos serão feitos de novo: confira se isso
  não duplica lançamentos.

Jobs perdidos nunca voltam para a fila sozinhos. Eles surgem quando a máquina com Agent para de
responder no meio do job. No modo direto não há job perdido: 2 min sem comunicação cancelam a
execução com erro e liberam a máquina.

## Quem pode

- `fila.ver` (ou `automacoes.ver`): abre a tela. Só aparecem jobs e perdidos das automações em que
  a pessoa pode ver execuções.
- `fila.gerenciar`: mudar prioridade, cancelar job e decidir jobs perdidos. Além disso, a pessoa
  precisa poder executar a automação daquele job.
- Os botões aparecem para todos; sem a permissão, a API recusa e a tela mostra o erro.
- Admin vê qual job ocupa cada máquina e pode tudo.
- Jobs de automações que a pessoa não vê aparecem anonimizados (posição e previsão), sem cancelar nem abrir.

## Por dentro

- Tela: `frontend/src/app/(dashboard)/fila/page.tsx`,
  `frontend/src/components/fila/fila-manager.tsx`, `frontend/src/components/fila/fila-simples.tsx` (visão simples),
  `frontend/src/lib/fila.ts`
- API:
  - `GET /fila` — jobs, perdidos e máquinas com previsões e motivos (relida a cada 30 s). Cada job
    traz `prioridade` (a pedida, a que as setas mudam), `prioridade_efetiva` (com o envelhecimento),
    `maquinas_em_ordem [{id, nome}]`, `ordem_do_pedido` e `aguardar_preferida`. Traz `em_execucao` (o que roda,
    anonimizado quando a pessoa não vê a automação) e `simples`; na visão simples, os jobs vêm por
    `backend/modules/dispatch/application/visao_simples.py` e `maquinas` vem vazio.
  - `GET /fila/avisos` — SSE que avisa "mudou" quando a fila muda.
  - `PATCH /fila/jobs/{job_id}` — prioridade (e posição manual).
  - `POST /fila/jobs/{job_id}/cancelar` — cancela job que não começou.
  - `POST /fila/jobs/{job_id}/decisao` — `{"decisao": "continuar" | "recomecar"}` para job perdido.
- Regras no backend: `backend/modules/dispatch/api/fila.py`,
  `backend/modules/dispatch/domain/fila.py` (ordem, previsão, escolha de máquina),
  `backend/modules/dispatch/application/use_cases/queue.py` (`VerFila`, `DespacharFila`, textos
  dos motivos), `backend/modules/orchestration/application/use_cases/queue.py`
  (`DecidirJobPerdido`), `backend/workers/tasks/dispatch_tasks.py` (despacho a cada 5 s),
  `backend/modules/dispatch/infrastructure/repositories/sqlalchemy_queue_view.py`
  (`politica_de_despacho`, `travar_despacho`).
