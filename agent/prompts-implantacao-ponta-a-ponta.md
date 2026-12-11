# Prompt: do GitHub até "Pronta para executar" na máquina (Agent 0.5.0)

Quando o usuário pedir para seguir este trabalho, leia este arquivo inteiro e faça a **primeira fase pendente** da
tabela de andamento. Se ele indicar uma fase, confira os pré-requisitos dela antes. **Pare ao fim de cada fase** e
espere a aprovação dele antes de começar a próxima.

## Objetivo

Uma pessoa importa uma automação do GitHub no Portal, publica, assina e envia para uma máquina. O Agent prepara tudo
na máquina: runtime, dependências, configuração, segredos, programas e testes. Só então a versão fica **Pronta para
executar**.

Se qualquer coisa não funcionar, mesmo pequena, a pessoa vê no Portal e na janela da máquina:

- qual etapa falhou;
- por quê, com a causa de primeira mão;
- o que fazer, e quem faz.

O código do erro e a frase são os mesmos nos dois lugares.

A régua é: **a primeira execução depois de "Pronta" não pode falhar por algo que dava para conferir antes.**

Este é o foco da próxima versão do Agent (0.5.0) e do processo de publicação e distribuição no Portal. Não implemente
nada fora disso sem pedido do usuário.

## Regras

- Siga o `AGENTS.md`: o Portal é o Control Plane e o Agent é o Execution Plane; monolito modular; contratos
  versionados em `contracts/`; nada de mock escondendo integração ausente; um documento por aba em `docs/telas/`;
  decisão nova de arquitetura vira uma linha em `docs/decisoes.md`; nada de relatório de fase em `docs/`.
- **Não reinicie o Portal por conta própria**: o `restart` aplica migrations no banco real. Peça antes. `next dev` só
  com `NEXT_DIST_DIR=.next-e2e` (os testes de tela já fazem isso). Os testes nunca usam a pasta real de
  armazenamento.
- O Agent roda como LocalService e ninguém é administrador nas máquinas: só componentes portáteis se instalam
  sozinhos.
- Montar e assinar o Agent exige a senha do usuário neste PC. Peça **uma vez só**, no fim, junto com a instalação na
  MAQ65, por atualização. Nunca use `REINSTALL=ALL` no MSI.
- A segurança não cai para facilitar:
  - pacote e runtime assinados;
  - o Agent não fala com o GitHub;
  - o download vem só do Portal;
  - nada de segredo, token ou URL com token no log;
  - prints continuam cifrados.
- O repositório da Integração Contábil (`C:\Users\diego\Desktop\Projetos\Integração contabil`) é do usuário. Mudança
  lá só com o OK dele, mostrando o diff antes. Já descartaram mudanças feitas lá sem pedido.
- O aceite é com componentes reais: o Portal local, o Agent instalado na MAQ65 e automações reais (o eco em
  `agent/eco` e a Integração Contábil). Teste automatizado não substitui o aceite.
- Visual: siga o ADR-020 e o `docs/design-system.md`. O usuário quer telas limpas, texto maior, poucos elementos e
  destaque para andamento e erro.

## O que acontece hoje

Diagnóstico de 10/12/2026, no Portal local e no Agent 0.4.0 da MAQ65. Fontes:
`C:\ProgramData\Portal Biason\logs\nucleo-20261210.jsonl` e as tabelas `implantacoes_de_maquina`,
`distribuicao_maquinas` e `task_executions`. Reconfira tudo na Fase 0: esta lista não é completa.

1. **"Pronta" não quer dizer que roda.**
   - A Integração Contábil 0.3.2 passou 7 de 7 testes de prontidão e ficou disponível às 16:58.
   - As execuções das 16:53, 16:58 e 17:17 falharam em segundos com `ErroDominio: sem usuário e senha da Domínio`: o
     segredo `dominio` não estava ligado à automação. Faltava também `EMAIL_ADMIN`.
   - O `automation.yaml` dela declara o contrato 1.1, sem `segredos`. O Portal não tinha como cobrar o segredo, e
     nada impediu o Executar.
2. **A automação grava dentro da pasta assinada da versão**
   (`automacoes\dominio.integracao_contabil\0.3.x\pacote\execucoes\lotes\...`). Na conferência seguinte, o Agent
   acusa `pacote.pasta_diferente` e baixa a versão de novo. Isso aconteceu 4 vezes no dia.
3. **Os erros são vagos ou vêm cortados.** Os avisos do núcleo gravam só `em`, `nivel`, `evento` e `mensagem`, sem
   `dados`. Exemplos:
   - "o Portal recusou uma mensagem" (qual mensagem, com qual código?);
   - "a versão ainda não está pronta";
   - "um arquivo da execução não foi enviado" (qual arquivo, por quê?);
   - "a versão não passou nos testes de prontidão" (qual teste?);
   - no relatório da 0.2.0: "não deu para achar o módulo dominio_folha (código 3): ", com a causa vazia.
4. **A mesma falha aparece com códigos diferentes.** A Distribuição mostra a etapa `pre_instalacao` com
   `RUNTIME_UNAVAILABLE`. O relatório do Agent mostra a etapa `dependencias` com `RUNTIME_PREPARATION_FAILED`.
5. **O resumo da falha da execução não dá para ler.** A mesma frase aparece 3 vezes, o caminho vem cortado com "…" e
   linhas de log ficam coladas com " | ".
6. **Os horários se misturam.** O registro grava UTC, mas a mensagem diz "nova tentativa às 07:39:51" em hora local.
7. **A conexão cai com frequência.**
   - No dia: 28 `portal.inalcancavel`, 9 `portal.indisponivel` (HTTP 500 por 15 minutos de manhã), 7 `conexao.caiu`
     e uma queda de cerca de 30 minutos à tarde.
   - O Agent desta máquina fala com `https://localhost:8443`. Quem responde nesse endereço é um
     `node portal-https-20261210.cjs` avulso, fora do `portal.ps1`.
   - A janela mostra só "Portal indisponível", sem dizer por quê.
8. **O runtime Python é assinado à mão**, por `tools/publicacao assinar-runtime`. O `runtime.zip` do Python 3.12.10
   está em `agent/runtimes/python/3.12.10/`, fora do Git.
9. **Estranheza já anotada:** "Validar" uma versão muda a situação de `ready` para `draft`.

## Definição de "Pronta para executar"

Uma versão só fica Pronta numa máquina quando tudo abaixo foi conferido **nela**. Cada item aparece com ✓ ou ✗ no
Portal e na janela:

- o pacote foi baixado e a assinatura e cada arquivo conferem;
- o runtime da versão (Python X.Y.Z) está assinado, presente e roda;
- as dependências foram instaladas offline e conferidas por hash, e a entrada (módulo ou script) importa;
- a configuração obrigatória está preenchida, geral ou da máquina;
- cada segredo declarado está ligado à automação e tem os campos pedidos. A conferência não traz o valor e não grava
  nada dele;
- os programas e acessos declarados existem: por exemplo a Domínio, o Excel e uma pasta de trabalho gravável;
- os testes de prontidão foram aprovados, rodando com a mesma configuração e os mesmos segredos da execução real;
- existe uma pasta de dados gravável **fora** da pasta da versão.

Antes de cada execução, o Agent reconfere em poucos segundos o que pode ter mudado: segredo desligado, configuração
alterada, pasta sumida. Se algo mudou, ele recusa com o código certo, sem gastar a execução.

O Portal não aceita pedido de execução de versão que não esteja Pronta em nenhuma máquina que sirva. Ao recusar, ele
diz o que falta e onde resolver.

## Padrão dos erros e dos logs

Vale para o Portal, o Agent e o SDK.

Todo erro tem:

| Campo | O que leva |
| --- | --- |
| `codigo` | Código estável de um catálogo único em `contracts/errors/`, o mesmo no Agent, no Portal e na tela. Ninguém traduz para outro código mais genérico. |
| `etapa` | Uma das dez etapas da implantação, ou a fase da execução. |
| `alvo` | A automação, a versão, a máquina e o objeto concreto: arquivo, módulo, segredo, teste ou endereço. |
| `causa` | A frase de primeira mão: o stderr, a exceção, o status HTTP com o corpo resumido. Nunca vazia. Se precisar cortar, corta no fim e informa o tamanho total. |
| `o_que_fazer` | Uma ação concreta e quem faz: no Portal, na máquina ou no código da automação. |
| `detalhe` | Onde ver mais: o arquivo de log e a linha, o id da tentativa ou da implantação, o `correlation_id`. |

Regras gerais:

- Uma falha gera uma mensagem. Nada de repetir a frase nem de colar linhas de log no resumo: o resumo tem uma linha
  e o log completo fica a um clique.
- Os logs são JSONL com `dados` estruturados em todo aviso e todo erro.
- O registro guarda o horário em UTC e a tela mostra a hora local, com a mesma regra em todo lugar.
- `erro` quer dizer que algo parou. `aviso` quer dizer que vai tentar de novo sozinho.
- Repetições se agrupam, por exemplo "18 tentativas desde 15:57; a última: TLS recusado (certificado vencido)".
- Nunca entram segredos, tokens nem URLs com token.

## Andamento

| Fase | Entrega | Situação |
| --- | --- | --- |
| 0 | Reproduzir e medir | Pendente |
| 1 | Erros e logs precisos | Pendente |
| 2 | Conexão estável com o Portal | Pendente |
| 3 | Runtimes robustos | Pendente |
| 4 | Prontidão completa e "Pronta para executar" | Pendente |
| 5 | Um caminho só no Portal | Pendente |
| 6 | Agent 0.5.0 e aceite de ponta a ponta | Pendente |

## Fase 0: reproduzir e medir

Não mude comportamento nesta fase. Instrumentar para enxergar é permitido.

- Faça o caminho inteiro de hoje com componentes reais: Nova automação (GitHub) → conferência → publicar → assinar →
  enviar para a MAQ65 → implantação → Executar. Faça uma vez com o eco e outra com a Integração Contábil.
- Para cada tropeço, registre:
  - o passo;
  - o que a pessoa viu na tela;
  - o que o log diz, com arquivo e linha;
  - a causa real;
  - o código atual.
- Junte os 9 itens do diagnóstico acima.
- Entregue no chat:
  - a tabela de tropeços;
  - a proposta do catálogo de códigos (código, etapa, frase, o que fazer);
  - as mudanças de contrato necessárias;
  - a lista de correções, com a fase em que cada uma entra.
- Pare e peça aprovação.

## Fase 1: erros e logs precisos

- Crie em `contracts/errors/` o catálogo único de códigos da implantação, da preparação e da execução, com o schema
  do objeto de erro da seção "Padrão dos erros e dos logs". O Agent, o Portal e o SDK usam o catálogo, conferido por
  teste de contrato.
- A Distribuição e o relatório da implantação mostram o código e a etapa que o Agent mandou.
- Núcleo e vigia gravam `dados` em todo aviso e todo erro, agrupam as repetições e seguem a regra única de horário.
  "O Portal recusou uma mensagem" passa a dizer o tipo, o `message_id` e o código da recusa.
- O resumo da falha da execução vira uma linha clara, com um link para o log inteiro. Nada de texto repetido nem
  cortado no meio.
- Cada código tem um teste que provoca a falha e confere a frase.
- **Aceite:** provoque na MAQ65 pelo menos 10 falhas típicas. Por exemplo:
  - módulo de entrada que não existe;
  - wheel faltando;
  - hash diferente;
  - disco cheio simulado;
  - runtime não assinado;
  - teste de prontidão reprovado;
  - segredo não ligado;
  - configuração obrigatória vazia;
  - pasta sem permissão;
  - Portal fora do ar.

  Cada falha tem de aparecer igual na janela, na Distribuição e no log, com o que fazer.

## Fase 2: conexão estável com o Portal

- O HTTPS do Portal passa a ser gerido pelo `portal.ps1` e pelo `portal.sh`, espelhados, sem ponte avulsa. Use o
  certificado da CA interna da Biason. O Agent usa o mesmo tipo de endereço nesta máquina e no servidor
  192.168.1.81.
- Ao perder a conexão, o Agent mostra o motivo na janela e no `status.json`: DNS, TCP, TLS ou certificado, HTTP 5xx
  com o corpo, cadastro recusado (401 ou 403) ou mensagem recusada. Mostra também desde quando e o que fazer.
- No Portal, um erro 500 no gateway fica registrado com o `correlation_id`, e o Agent mostra esse id.
- **Aceite:** com permissão do usuário para parar o Portal, faça três testes: derrubar e subir o Portal, trocar o
  certificado e revogar o cadastro. Em cada um, a janela mostra o motivo certo em até 10 segundos e reconecta
  sozinha quando dá.

## Fase 3: runtimes robustos

- Assinar o Python pela janela da máquina (aba Assinar versões) e registrá-lo no catálogo de Runtimes do Portal. A
  prévia da distribuição avisa quando o runtime pedido não existe ou não está assinado, antes de enviar.
- Preparação:
  - download com retomada;
  - conferência e extração numa pasta temporária;
  - um venv por versão;
  - `pip` offline por hash;
  - espaço em disco conferido antes de começar;
  - tempo limite por etapa;
  - em caso de falha, o stderr do `pip` ou do Python na causa do erro.
- A pasta da versão fica só para leitura da conta que executa.
  - Cada automação ganha uma pasta de dados e cada execução uma pasta própria.
  - O SDK entrega esse caminho à automação.
  - O validador (`portal-automacoes validar`) acusa a escrita relativa à pasta do pacote quando der para detectar.
  - A conferência de integridade não falha por causa dos dados.
- "Preparar de novo", no Portal e na janela, refaz só a etapa que falhou.
- Limpeza das versões antigas e dos runtimes sem uso, com a regra mostrada na tela.
- **Aceite:** a Integração roda 3 vezes seguidas sem `pacote.pasta_diferente`. Um runtime sem assinatura é barrado
  já na prévia, com a frase do catálogo. Uma falha de `pip` mostra o pacote e o motivo.

## Fase 4: prontidão completa e "Pronta para executar"

- Contrato: declarar segredos (com os campos), configuração obrigatória, programas e acessos. O contrato 1.2 já tem
  parte disso: confira e complete.
- O validador acusa erro quando o código da automação chama um segredo que ela não declarou. Faça a detecção pelo
  pacote, quando for possível.
- No Agent, a etapa de configuração confere a configuração e os segredos ligados antes dos testes. Ele pergunta ao
  Portal se o segredo existe e tem os campos, sem trazer o valor. Os testes de prontidão rodam com a configuração e
  os segredos da execução real.
- Pré-voo antes de cada execução, como na definição acima.
- No Portal:
  - lista de prontidão por máquina;
  - Executar bloqueado com o que falta e um link para resolver (ligar o segredo, preencher a configuração);
  - resolver uma pendência recalcula a prontidão sem reenviar a versão.
- **Aceite:** a Integração sem o segredo `dominio` não fica Pronta. A frase é do tipo "Falta ligar o segredo
  `dominio` (usuário, senha, banco) em Técnico › Segredos que usa". Depois de ligar o segredo, ela fica Pronta sem
  reenvio e a execução passa da etapa da Domínio.

## Fase 5: um caminho só no Portal

- Da Nova automação até "Pronta na MAQ65", uma tela com os passos:
  1. conferência;
  2. publicar;
  3. assinar;
  4. runtime;
  5. enviar;
  6. implantação, com as dez etapas ao vivo;
  7. prontidão;
  8. Pronta.
- Cada passo mostra a situação, o tempo, o erro do catálogo e um botão para resolver ou tentar de novo.
- A tela retoma de onde parou ao recarregar.
- As máquinas que têm a versão anterior já vêm marcadas.
- A aba Automações da janela da máquina mostra o mesmo andamento.
- Siga os documentos das abas (`docs/telas/automacoes.md`, `maquinas.md` e `janela-da-maquina.md`) e atualize-os
  no mesmo trabalho.
- **Aceite:** com o eco, partir do GitHub e chegar a uma execução concluída sem sair do caminho e sem abrir terminal.

## Fase 6: Agent 0.5.0 e aceite de ponta a ponta

- Leve o Agent à 0.5.0 (`agent/Directory.Build.props` e o MSI).
- Monte e assine com a senha do usuário (peça uma vez) e instale na MAQ65 por atualização.
- Roteiro de aceite:
  - o eco e a Integração Contábil, esta no contrato 1.2 com os segredos declarados (mudança no repositório dela só
    com o OK do usuário), vão do GitHub até 3 execuções concluídas seguidas;
  - as falhas do catálogo são provocadas de novo;
  - uma atualização de versão da automação na máquina e a volta para a anterior.
- Documentação:
  - `docs/telas/` das abas tocadas, `docs/telas/runtimes.md` e `agent/README.md`;
  - o ADR novo em `docs/decisoes.md`.
- **Aceite:** o roteiro inteiro sem nenhum passo manual fora da tela. Cada falha provocada aparece com código, causa
  e o que fazer, igual no Portal e na janela.

## Onde mexer

Ponto de partida, não lista fechada.

- **Agent:**
  - `agent/src/Biason.Agent.Core/Implantacao/` (relatório, testes de prontidão, configurações);
  - `Execucao/AmbientesPython.cs`, `Execucao/PacotesDeAutomacao.cs`, `Execucao/GerenteDeExecucoes.cs`;
  - `Versoes/PreparoAntecipado.cs`;
  - o registro em `Biason.Agent.Comum`;
  - a montagem em `agent/build/montar.ps1`.
- **Portal:**
  - `backend/modules/fleet/` (distribuições, implantações, preparos);
  - `backend/gateway/agent_gateway/`;
  - `backend/modules/catalog/` (publicação, rascunhos, configuração, runtimes);
  - `scripts/portal.ps1` e `scripts/portal.sh`.
- **SDK e validador:** `sdk/python/portal_automacoes/` (`prontidao.py`, `segredos.py`, `conformidade/`); a skill em
  `skills/portal-automacao/`.
- **Contratos:** `contracts/errors/`, `contracts/desired-state/v1/` (o relatório da implantação) e
  `contracts/manifests/` (o schema do `automation.yaml`).
- **Ferramentas:** `tools/publicacao/` (assinar o runtime).
- **Docs:** `docs/agent/plano.md`, `docs/telas/janela-da-maquina.md`, `docs/telas/automacoes.md`,
  `docs/telas/maquinas.md`, `docs/telas/runtimes.md`.

## Ao terminar cada fase

1. Atualize a tabela de andamento com o resultado do aceite, ou com o bloqueio e o que falta.
2. Avise no chat:
   - o nome da fase;
   - o que foi validado, com evidência (log, tela, teste);
   - o que ficou pendente;
   - qual é a próxima fase.
3. Peça aprovação e espere.
4. Não faça commit sem pedido. Quando ele pedir, o commit vai direto na `master`, e push só quando ele pedir.
