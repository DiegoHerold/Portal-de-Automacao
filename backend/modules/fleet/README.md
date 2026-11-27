# Fleet

Ownership: Agents, AgentInstances, cadastro e identidade do Agent, maquinas
(tipo, horario da pessoa, limite em segundo plano), instancias diretas,
capabilities, perfil da maquina, capacidade, sessao interativa, pools,
diagnosticos, atualizacoes e politicas administrativas do Agent.

## Cadastro e identidade do Agent (secao 6 de `docs/agent/plano.md`)

- Regras puras: `domain/identidade.py` (estados, transicoes, desafio de 60 s,
  sessao de 10 min, codigo de conferencia, mensagem assinada, identidade
  duplicada) e `domain/maquina.py` (campos da maquina). O comum com a
  instancia direta mora em `identidade.py`; `instancia_direta.py` so reexporta.
- Casos de uso: `application/use_cases/cadastro_agent.py` (pedido, aprovar,
  recusar, quarentena, revogar, aprovar de novo, desafio, sessao, conferencia
  da conexao). Repositorio: `infrastructure/repositories/sqlalchemy_agent_cadastro.py`.
- Rotas do Agent (sem login de pessoa): `gateway/agent_gateway/cadastro.py`.
  Autenticacao do Agent (sessao `ast_...` presa a instancia), um lugar so:
  `gateway/agent_gateway/authentication.py` (`agent_autenticado`).
- Rotas do administrador: `api/cadastro_agents.py` (`maquinas.gerenciar`).
- So o cadastro grava `agents.machine_id` e a identidade
  (`vincular_maquina`, `aprovar_identidade`, `mudar_identidade`); o
  repositorio geral (`sqlalchemy_fleet.py`) le mas nunca grava esses campos.
- Sem cadastro novo, `agents.identity_status` e `revogada` (falha fechada).

Removido (Fase 1 do Agent novo): o registro por token `reg_`, a credencial
`acp_` sem validade, as rotas `/agents/registration-tokens`, `/agents/register`,
`/agents/{id}/instances`, `/agents/{id}/credentials/*`, `POST/PUT /workers` e a
compatibilidade HTTP do gateway (`/agents:register`, heartbeat, `events:batch`,
`/agents/ws`).

Legado a migrar:

- `app/models/worker.py` (classe ORM antiga; tabela `workers` já é a mesma
  tabela física de `modules.fleet`, via `extend_existing` — remover a classe
  antiga é seguro, mas fica para o lote de limpeza de models compartilhados).

Removido (Fase de remoção do legado): `app/services/worker_service.py`,
`app/services/agent_gateway_service.py`, `app/api/v1/endpoints/workers.py`,
`app/api/v1/endpoints/agents.py` — sem consumidores restantes; `/workers` e
`/agents` já são servidos integralmente por `modules/fleet` e pelo Agent
Gateway oficial (`backend/gateway/agent_gateway`).

`Worker` e adaptador temporario de `Agent` (so leitura em `/workers`).
