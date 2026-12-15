# Dados das automações (`dados/v1`)

Agent 0.5.0, 11/12/2026 (ADR-071 e ADR-072). O Portal administra **onde** estão os dados de cada automação e coordena as
operações; o conteúdo (banco, dump, backup) fica nas máquinas ou num local autorizado e **nunca** passa pelo Portal.

- `pedido.schema.json`: `agent.dados.pedido` (Portal → Agent, comando): um passo de uma operação.
- `andamento.schema.json`: `agent.dados.andamento` (Agent → Portal, evento): etapas e resultado do passo.
- O item `dados` de cada automação no estado desejado (`desired-state/v1`).
- O manifesto declara a persistência e as rotinas: `persistencia` e `manutencao` do `automation.yaml` 1.3
  (`contracts/manifests/`).

## Conjunto de dados

Cada automação com `persistencia.tipo` diferente de `nenhuma` tem um **conjunto de dados** no Portal: a identidade
lógica (`persistencia.conjunto`, sem ela a chave da automação), a **identidade dos dados** (um UUID que fica gravado
dentro dos próprios dados), a tecnologia, a versão da estrutura e a **máquina principal** (a dona do conjunto oficial).

| Papel da máquina | O que significa |
|---|---|
| `principal` | tem o conjunto oficial; só ela grava nele (banco local) ou administra o servidor (banco compartilhado) |
| `usa_principal` | roda a automação contra o banco da principal, pela rede (só `banco_compartilhado` e `banco_externo`) |
| `copia` | tem uma cópia independente, com **outra identidade**: nunca é confundida com o oficial |
| `antiga_principal` | deixou de ser principal numa transferência: fica protegida contra gravação; os dados não são apagados |

`banco_externo`: nenhum Agent administra o servidor; o Portal guarda só as referências de conexão (variáveis e
segredo) e toda máquina é `usa_principal`.

Só uma máquina é `principal` de um conjunto (o Portal garante no banco). Réplica com promoção fica para quando uma
tecnologia declarar `capacidades.replicacao`; nada é promovido sozinho.

## Identidade e estrutura dentro dos dados

O Agent não confia na conexão: a rotina `validar` lê a identidade e a versão da estrutura **de dentro dos dados** e
devolve no resultado. O SDK grava e lê assim:

- SQLite: a tabela `portal_conjunto_de_dados (chave, valor)` com `identidade` e `estrutura` em cada banco do conjunto;
  a estrutura também em `PRAGMA user_version`.
- Arquivos: `portal-conjunto.json` na raiz da pasta de dados.
- Banco por rede: a mesma tabela, no esquema da automação.

Identidade diferente da esperada: `DADOS_IDENTIDADE_DIFERENTE`, e a máquina não fica pronta.

## Rotinas de manutenção

`manutencao` no `automation.yaml` aponta `modulo:funcao` no pacote assinado. O Agent roda **só** as declaradas, com
`python -I -B -X utf8 -c <partida> <resultado.json> manutencao <acao> <pasta da versão> --json [opções]` no venv da
versão instalada, pelo host de sessão, na conta que executa, com as variáveis de ambiente da execução e
`PORTAL_PASTA_DE_DADOS`. Opções: `--arquivo` (backup gerado ou a restaurar), `--identidade` (a esperada),
`--nova-identidade`, `--estrutura-alvo`, `--substituir`.

Saída (`biason-manutencao/1`): `{formato, acao, ok, codigo?, mensagem, identidade, estrutura, dados_presentes,
arquivo?: {caminho, tamanho, sha256}, verificacoes: [{nome, ok, detalhe}]}`. Código diferente de 0 ou `ok: false`:
o passo falha com o `codigo` da rotina ou `DADOS_ROTINA_FALHOU`. Sem a rotina declarada: `DADOS_ROTINA_AUSENTE`.

O SDK traz as rotinas prontas para SQLite e arquivos (`portal_automacoes.dados`); a automação só aponta para elas ou
escreve as suas (PostgreSQL, MySQL, SQL Server: com as ferramentas declaradas em `persistencia.ferramentas`).

## Operações que o Portal coordena

Cada operação vira passos (`agent.dados.pedido`), um por vez, cada um com `passo` próprio (pedido repetido não roda
de novo). O Portal só avança quando o passo anterior conta `concluido`.

| Operação | Passos |
|---|---|
| validar | `validar` na máquina |
| inicializar | `inicializar` na principal: pasta vazia → dados novos com a identidade; dados sem identidade (de antes do Portal) → **adota** (grava só a identidade e a estrutura); dados com outra identidade → `DADOS_IDENTIDADE_DIFERENTE` |
| usar o banco existente | o mesmo `inicializar`, que adota os dados que a principal já tem |
| backup | `backup` na principal; `testar_backup` quando pedido |
| restaurar | `backup` de proteção (sempre que houver dados), `restaurar` com `substituir` e `validar` |
| importar dump | `backup` de proteção (se já há dados e a pessoa pediu substituir), `restaurar` com `origem.tipo = caminho` (o dump já está na máquina ou numa pasta de rede: um backup `biason-backup/1`, a pasta com os arquivos declarados ou, com um só banco SQLite, o próprio `.db`) ou `origem.tipo = envio` (ADR-075: o arquivo que a pessoa escolheu ou arrastou no Portal; o Agent baixa de `GET /api/v1/agent-gateway/dados/operacoes/{operacao_id}/envio`, grava em `transferencias\<operacao>\envio.dump`, confere `tamanho` e `sha256` e apaga depois do restaurar; o Portal guarda o arquivo cifrado e apaga depois do restaurar ou em 24 h) e `validar` |
| copiar para outra máquina | `exportar` na principal → `receber` no destino → `restaurar` com `nova_identidade` → `validar` → `descartar` |
| transferir a principal | ver abaixo |
| migrar a estrutura | `bloquear` → `migrar` (proteção antes) → `validar` → `desbloquear`, só na principal e uma vez por conjunto |

### Transferir a máquina principal (com recuperação)

1. `validar` no destino (versão instalada, rotinas, espaço).
2. `bloquear` na origem (`transferencia`), esperando as execuções em andamento.
3. `exportar` na origem (backup consistente + porta temporária).
4. `receber` no destino (retoma de onde parou).
5. `restaurar` no destino com a **mesma** identidade (é o mesmo conjunto oficial), `migrar` se a estrutura pede,
   `validar`.
6. Testes de prontidão do destino (o Portal manda o estado desejado novo e espera `pronta`).
7. O Portal troca a principal numa transação; a origem passa a `antiga_principal` com bloqueio `transferido`
   (`bloquear`), e as demais máquinas recebem o estado desejado novo.
8. `descartar` nas duas pontas.

Falhou antes do passo 7: o Portal manda `desbloquear` na origem e `descartar` no destino; a origem continua principal e
nada foi apagado. A operação fica `recuperada`, com o passo e o código da falha. Os dados da origem nunca são apagados.

## Transferência entre Agents (`biason-transferencia/1`)

O Portal autoriza e acompanha; os Agents transferem. O arquivo nunca passa pelo Portal.

- Quem **envia** abre, só durante a validade, uma porta TCP (`porta_de_transferencia` da configuração do Agent,
  padrão 47650) com TLS 1.2+ e um certificado ECDSA P-256 gerado para aquela operação. Conta ao Portal os endereços,
  a porta e a impressão SHA-256 do certificado.
- Quem **recebe** conecta e só aceita o certificado com aquela impressão. O servidor manda
  `{"desafio": <32 bytes base64>}\n`; o cliente responde
  `{"operacao_id", "prova": hex(HMAC-SHA256(token, desafio || operacao_id || impressao)), "desde": <byte>}\n`
  (a chave do HMAC são os 32 bytes do token decodificado do base64url; a mensagem, os 32 bytes do desafio seguidos de
  `operacao_id` e da impressão em hex minúsculo, ambos em UTF-8; a prova vai em hex minúsculo). Prova
  errada: a conexão fecha. Certa: `{"tamanho", "sha256", "desde"}\n` e os bytes de `desde` até o fim.
- O destino grava em `transferencias\<operacao>\<arquivo>.parcial` (pasta protegida do Agent), confere espaço livre
  antes (o dobro do tamanho), e ao fim confere o SHA-256 inteiro. Caiu no meio: reconecta com `desde` = o que já tem.
  SHA-256 diferente: apaga e falha com `DADOS_INTEGRIDADE`.
- Validade vencida: a porta fecha (`DADOS_TRANSFERENCIA_VENCIDA`); o Portal pode autorizar de novo, e o arquivo
  exportado continua até o `descartar`.
- Uma conexão por vez; a porta fecha no fim, na validade ou no `descartar`.

A regra do Windows Firewall que o instalador cria vale só para a porta de transferência, o programa do núcleo e a sub-rede
local (perfis domínio e particular). Sem comunicação direta entre as máquinas (firewall de rede, VLANs), o `receber`
falha com `DADOS_TRANSFERENCIA_FALHOU` e o motivo; a alternativa é um backup numa pasta de rede autorizada
(`argumentos.local`) restaurado pelo destino com `origem.tipo = caminho`.

## Bloqueio de gravação

`bloquear` grava o bloqueio no registro local do Agent (sobrevive a reinício). Com bloqueio, o Agent recusa ofertas da
automação com `DADOS_BLOQUEADOS` (recusa não é falha) e não roda testes que gravem. O estado desejado também leva o
bloqueio (`dados.bloqueio`): o que o Portal manda vale por cima do registro local quando chega.

## Estado desejado

O Portal que entende dados manda `"dados"` em `recursos`. `automations[].dados`: `{conjunto, identidade, papel, estrutura, tipo, tecnologia?, bloqueio, principal_disponivel}`.
Na implantação, depois de `configuracao`, o Agent roda `validar` (se a versão declara `manutencao.validar`) e só segue
para os testes de prontidão com os dados certos. Senão fica `aguardando_configuracao` com o motivo:

- `dados:sem_dados`: ainda não há dados (o Portal pede inicializar, importar ou receber);
- `dados:identidade`: a identidade lida é outra;
- `dados:estrutura`: a estrutura dos dados é maior que a da versão (versão antiga), ou menor e falta migrar;
- `dados:bloqueado`: bloqueio ativo (menos no destino de uma transferência, bloqueado com `transferencia` e ainda sem
  ser a principal: ele valida e roda os testes de prontidão, que não gravam, e continua recusando ofertas);
- `dados:principal_indisponivel`: papel `usa_principal` e a principal não está disponível.

O processo da automação recebe `PORTAL_CONJUNTO_DE_DADOS` (a identidade) e `PORTAL_ESTRUTURA_DOS_DADOS`.
