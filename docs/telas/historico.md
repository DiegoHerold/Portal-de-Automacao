# Histórico

Mostra o que já rodou: quando, quanto tempo levou comparado ao previsto e como terminou. Também
mostra quanto cada execução e cada etapa costumam levar: a previsão aprendida daqui (ADR-098) é a mesma da Fila,
do Painel, do Acompanhar e da Agenda. Daqui se
abre a tela **Acompanhar** de qualquer execução.

## O que aparece

Duas abas no topo (a escolhida fica na URL, `?aba=tempos`):

### Execuções

- **Resumo do período**: Execuções, Concluídas (inclui "concluída com atenção"), Com falha (falhou,
  tempo esgotado ou perdida) e Tempo médio (só das concluídas).
- **Período**: Hoje, 7 dias (padrão), 30 dias ou Tudo. Os dias contam no fuso de São Paulo.
- **Filtros** (escondidos atrás do botão "Filtros", com o número de filtros ativos):
  - situação: Todas, Concluídas (inclui "concluída com atenção"), Com falha (inclui tempo esgotado e perdida),
    Canceladas: os mesmos grupos dos números do topo;
  - automação;
  - busca por nome da automação, item ou nome do item (ex.: 5081), sem diferença de maiúsculas.
  - "Limpar filtros" desfaz os três.
  - Desde 28/12/2026 os filtros valem para o período inteiro: antes eram aplicados só às 120 execuções mais recentes,
    e uma automação que rodou pouco aparecia vazia. O resumo do topo acompanha o período, a automação e a busca.
- **Lista agrupada por dia** ("Hoje", "Ontem", depois o dia da semana e a data), com a quantidade
  do dia. Cada linha mostra:
  - automação, itens (e "e mais N"), máquinas e a mensagem de falha, quando houver;
  - horário de início → fim;
  - duração e a comparação com o previsto no início: "N acima do previsto" (amarelo) ou "N abaixo
    do previsto" (verde) quando a diferença passa de 1 min e de 10%; senão "dentro do previsto";
    "sem previsão no início" quando não havia estimativa;
  - selo da situação.
- **Carregar mais** no fim da lista (40 por vez).
- Só aparecem execuções terminadas. A lista e o resumo relêem a cada 60 s.

### Quanto tempo leva

Escolha a automação. Duas visões (22/12/2026, ADR-092), **Por execução** (a padrão) e **Por item**. Todo tempo aqui
é exato ("48 s", "4 min 12 s", "1 h 03 min"), nunca "< 1 min"; na aba Execuções, a duração também.

**Por execução** (para automação que não precisa ser vista empresa a empresa, como o DET):
- **A próxima execução deve levar** (28/12/2026, ADR-098): o número em destaque, aprendido das últimas 10 execuções que
  deram certo, e de onde vem cada parte, numa barra com três pedaços:
  - **Preparação**: do início ao primeiro item (abrir o programa, entrar);
  - **N itens**: cada item com a mediana das 5 últimas vezes dele (item novo: o tempo típico de um item), divididos
    pelas janelas;
  - **Encerramento**: do último item ao fim (relatório, e-mail).
- Embaixo, o que entrou na conta: quantos itens e de onde (quem roda a lista inteira usa todos os itens ativos;
  as outras, a quantidade típica), quanto um item leva numa janela, a folga da troca de item nas janelas, e a máquina.
  "Nunca rodou com N janelas" quando a simulação pede janelas que nenhuma execução usou.
- **Por máquina** (quem tem Detalhes técnicos): quanto cada máquina costuma levar a mais ou a menos que as outras.
- Campos **Itens**, **Janelas** e **Máquina** simulam outra execução.
- Execução antiga, sem o tempo de cada item: vale a conta anterior ("N item(ns) em J janela(s) · X por item").
- As últimas execuções terminadas (até 12), cada uma com: quando e a situação; itens (quantos ok e com erro);
  janelas; a máquina (com Detalhes técnicos); o tempo exato do início ao fim, com a barra (em amarelo o tempo parado
  esperando uma pessoa ou um reinício, "X trabalhando · Y esperando"), e "preparação · itens · encerramento"; e o tempo
  por item (quanto um item ocupa uma janela). A espera de uma janela só (o CAPTCHA de uma delas) não conta como
  parada quando as outras seguem. Clicar abre **Acompanhar**.

**Por item**:
- Escolha um item (lista com filtro por código ou nome; se a lista de itens não
  carregar, um campo para digitar o código).
- Para o item: o total que costuma levar somando as etapas e, por etapa:
  - nome; "para este item" ou "uma vez por execução"; quantas vezes rodou e quantas com falha;
  - **tempo típico** (barra grossa): mediana das 5 últimas execuções concluídas da etapa naquele
    item; "sem histórico" quando não há base;
  - **última vez** (barra fina, amarela quando passou mais de 10% do típico) e quando foi;
  - tempo por tarefa, quando a etapa é medida por tarefa.

## O que dá para fazer

- Filtrar e buscar, como acima.
- Clicar numa execução para abrir **Acompanhar** (`/execucoes/{id}`).

## Acompanhar uma execução

Tela de uma execução, ao vivo enquanto roda. Abre a partir do Histórico, do Painel, da Fila, da
linha do tempo de Máquinas e das Pendências.

**O que aparece**

- Título com a automação, o número da execução, a versão e quando foi pedida. Indicador "Ao vivo" /
  "Reconectando" (sem conexão, relê a cada 30 s).
- **Faixa de números**: Situação (com etapa e item atuais), Decorrido, Falta (ou "Sem previsão" e
  o motivo), Término previsto (ou o horário em que terminou) e Progresso (atual/total).
- Itens aguardando uma pessoa (quando a execução já terminou), com o botão "Continuar processo"
  (ver Pendências).
- Linha da situação quando algo segura a execução (cancelando, parada pedida, sem comunicação,
  sem sinal...). Pausa aparece em faixa própria e não conta na estimativa. Quando a automação espera uma pessoa agir na máquina
  (ADR-094, ex.: CAPTCHA), a faixa traz o que fazer e o link **Ver em Pendências**.
- Ligação com a execução de origem ou com a continuação, quando houver.
- **Precisa de uma pessoa**: atenções levantadas pela automação, com item e motivo.
- **Tela agora / Última tela**: a imagem atual com "N s nesta tela", a trilha de passos com
  imagem, setas para voltar a passos anteriores, "Voltar ao vivo" e ampliar a imagem.
- **N telas ao mesmo tempo** (18/12/2026, ADR-083): quando a automação trabalha em várias janelas, no
  lugar da tela única aparece um quadro por janela, com o item dela, o último print, "N s nesta tela" e a
  etapa; a que espera uma pessoa (um CAPTCHA, por exemplo; ADR-094) fica destacada, com o motivo, e a linha da
  situação diz "1 de 3 janelas esperando uma pessoa". Clicar num quadro mostra só os passos e o log daquela
  janela; **Ver todas juntas** volta ao log inteiro. Cada print, etapa e linha de log fica gravado no item
  que a janela estava fazendo. Terminada a execução, os
  quadros ficam, com a última tela de cada janela e quantos itens passaram por ela.
- **Log ao vivo**: até as últimas 1000 linhas, com hora, item e cor por nível; acompanha o fim do
  log enquanto a pessoa não rolar para cima. Botão "Mostrar esperas / Ocultar esperas". Cada passo
  (ação registrada com print) também entra no log, com um ícone de câmera; com várias janelas e o log
  de todas junto, cada linha diz de qual **Tela** é. Com várias janelas, o alto do log tem o filtro
  **Todas · Tela 1 · Tela 2…** (o mesmo que clicar no quadro); clicar na etiqueta "Tela N" de uma linha
  também filtra.
- **Ao vivo sem pesar**: a tela recarrega no máximo a cada 3 s e um pedido por vez (o Painel e a janela
  da máquina também); as imagens vêm no máximo 4 de cada vez, as telas grandes antes das miniaturas, e
  a miniatura só é pedida quando aparece na trilha.
- **Imagem chegando**: o passo e o print chegam ao Portal separados (no modo agente, o Agent sobe o
  print logo depois). Enquanto o print não chegou, o quadro mostra "Imagem chegando…" e tenta de novo
  sozinho por cerca de 2 min; depois disso, "Imagem indisponível" com **Tentar de novo**. Se a
  automação não conseguiu mandar o print, o log diz por quê.
- **Etapas: estimativa e tempo real**: por etapa e item, a situação (A fazer, Fazendo, Feita,
  Erro, Interrompida), a estimativa, o tempo real e de onde veio a estimativa.
- **Onde roda**: um cartão por job com máquina, modo (direto ou Agent), tentativa, situação,
  itens, quanto falta e a falha. Embaixo (desde 17/12/2026), como a fila escolheu a máquina: a
  **Preferencial**, "Foi para a alternativa X:" com o motivo, a **Prioridade** (a pedida → a
  aplicada, quando subiu esperando) e quanto **Esperou na fila**.
- Sem "ver telas e logs", tela, passos e log são trocados por um aviso de conteúdo restrito.

**O que dá para fazer**

- **Parar**, **Encerrar no Portal** e **Continuar** (com "controlar"), iguais aos do Painel.
- **Detalhes técnicos**: abre `/executions/{id}` (ver Execuções).
- Ampliar uma imagem fica registrado na auditoria; ver telas e miniaturas também, uma vez a cada
  10 min por pessoa e execução. Imagem apagada pela retenção não abre.

## Visão simples (sem Detalhes técnicos)

Quem não tem a funcionalidade **Detalhes técnicos** (o Operator; ver Papéis, ADR-082): as linhas trazem a competência e não trazem máquina, versão nem ids técnicos; a falha vem em
texto simples (o que aconteceu). No Acompanhar, a falha aparece com **o que fazer**, o log chama-se
"Detalhes da execução" e não aparecem "Onde roda", o rastro do despacho, a versão nem o botão Detalhes
técnicos. O corte é no servidor (`backend/modules/telemetry/application/visao_simples.py`).

## Quem pode

- Histórico: `historico.ver` (ou `automacoes.ver`). Só aparecem execuções das automações em que a
  pessoa pode ver execuções; o resumo conta só essas. A aba "Quanto tempo leva" pede ver execuções
  na automação escolhida.
- Acompanhar: não depende de funcionalidade do menu, só da automação: "ver execuções" para abrir,
  "ver telas e logs" para tela, passos e log, "controlar" para Parar, Encerrar e Continuar.
- Esta funcionalidade só tem o nível "ver".

## Por dentro

- Tela: `frontend/src/app/(dashboard)/historico/page.tsx`,
  `frontend/src/components/historico/historico-view.tsx`,
  `frontend/src/app/(dashboard)/execucoes/[id]/page.tsx`,
  `frontend/src/components/acompanhar/acompanhar-execucao.tsx`,
  `frontend/src/components/acompanhar/imagem-do-passo.tsx`, `frontend/src/lib/acompanhar.ts`
- API:
  - `GET /historico?dias=&situacao=&automacao=&busca=&limite=40&antes=` — execuções terminadas,
    com cursor. `situacao`: `concluidas`, `com_falha`, `canceladas` ou um status exato.
  - `GET /historico/resumo?dias=&automacao=&busca=` — os números do topo.
  - `GET /automations` — lista para os filtros.
  - `GET /automations/{id}/itens?limite=500`, `GET /automations/{id}/tempos?item=` — aba
    "Quanto tempo leva", por item.
  - `GET /automations/{id}/tempos/geral?itens=&janelas=&maquina=` — por execução: `{estimativa {segundos, por_item_s,
    itens, janelas, amostras, base (aprendida | por_item | execucao | sem_historico), texto, antes_s, itens_s, depois_s,
    aproveitamento, fator_maquina, maquina, com_tempo_proprio, ritmo_das_janelas (medido | suposto), origem_dos_itens
    (ativos | simulado | mediana)}, maquinas [{id, nome, fator, execucoes}] (só com Detalhes técnicos), execucoes
    [{execucao_id, situacao, iniciada_em, concluida_em, duracao_s, pausado_s, liquida_s, itens, itens_ok, itens_erro,
    janelas, por_item_s, antes_s, itens_s, depois_s, maquina}]}`
    (`backend/modules/telemetry/infrastructure/repositories/tempos_das_execucoes.py`; a conta em
    `estimar_execucao` de `backend/modules/telemetry/domain/estimativas.py`).
  - `GET /execucoes/{id}/acompanhar` — tudo da tela Acompanhar. Cada job traz `despacho`
    (`{preferencial, usada, alternativa, motivo, ordem, modo, prioridade_pedida, prioridade_aplicada,
    espera_s, em}`, ou `null` em job de antes de 17/12/2026; ADR-079).
  - `GET /execucoes/{id}/logs?depois=&limite=300&esconder_espera=&com_passos=true` — log ao vivo; com
    `com_passos`, os passos vêm como linhas de nível `passo` (com o `imagem_id`).
  - `GET /execucoes/{id}/imagens/{imagem_id}?tamanho=miniatura|media|cheia` — imagens.
  - `GET /execucoes/{id}/avisos` — SSE de mudança.
  - `GET /pendencias/execucoes/{id}` — itens aguardando uma pessoa.
- Regras no backend: `backend/modules/telemetry/api/painel.py` (Histórico e resumo),
  `backend/modules/telemetry/infrastructure/repositories/sqlalchemy_painel.py`,
  `backend/modules/telemetry/api/acompanhar.py`, `backend/modules/telemetry/api/routes.py`
  (tempos), `backend/modules/telemetry/domain/estimativas.py`,
  `backend/modules/telemetry/application/use_cases/estimates.py`,
  `backend/modules/telemetry/domain/acompanhamento.py`.
