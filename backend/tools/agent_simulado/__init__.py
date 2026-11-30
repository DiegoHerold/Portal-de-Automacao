"""Agent simulado: o lado da máquina do protocolo Portal-Agent, em Python, contra um Portal de verdade.

Para que serve
--------------
- **Fase 1** (agora): provar o Portal de ponta a ponta pelo WebSocket real (HTTPS com CA de teste e
  banco descartável): ``backend/tests/db/test_agent_ponta_a_ponta.py`` (critério de aceite) e
  ``backend/tests/db/test_agent_gateway_robustez.py``.
- **Fase 3**: referência para comparar com o Agent .NET. As mesmas fórmulas (código de conferência,
  mensagem assinada), o mesmo contrato (``contracts/``, conferido pelo mesmo validador) e as mesmas
  regras abaixo; o que um faz e o outro não é divergência a resolver.

Peças
-----
- ``identidade.py``: chave ECDSA P-256 (em software), código de conferência, mensagem do desafio e
  assinatura em DER. Implementação própria, independente da do Portal.
- ``conexao.py``: HTTPS (``httpx``) e WebSocket ``wss`` (``websockets``), os dois só com a CA
  informada; uma thread lê o WebSocket.
- ``contratos.py``: o validador do Portal (``modules/shared/infrastructure/contracts.py``) visto do
  lado do Agent: o que sai e não segue o contrato levanta ``ContractViolation``; o que chega e não
  segue vai para ``AgentSimulado.violacoes``.
- ``agent.py``: ``AgentSimulado``, a API usada nos testes.

API (``AgentSimulado``)
-----------------------
- Cadastro e sessão (HTTPS): ``cadastrar()``, ``abrir_sessao(instancia=None)``,
  ``aguardar_aprovacao(timeout)``; ``codigo`` é o código de conferência que o administrador digita.
- Conexão: ``conectar(**handshake)`` (instância nova, sessão nova, ``agent.connect``),
  ``abrir_websocket(token=None)`` (só abre; para testar recusas), ``desconectar()``,
  ``esperar_queda(timeout)`` → ``Queda(codigo, desconexao, momento)``.
- Mensagens: ``enviar(tipo, payload)`` (confere o contrato), ``pedir(tipo, payload)`` (envia e
  espera o ``portal.ack``; ``portal.error`` levanta ``RecusaDoPortal``), ``resposta(enviada)``,
  ``reenviar(envelope)``, ``enviar_cru(dado)`` (sem conferir: robustez), ``receber(tipo, quando=)``,
  ``confirmar(comando, status)``, ``heartbeat()``, ``capacidades()``.
- Execução: ``aceitar(oferta)`` → commit, ``recusar(oferta, codigo)``, ``buscar_entrada(commit)``,
  ``baixar_pacote(oferta_ou_commit)``, ``renovar_lease(commit)``, ``iniciar(commit)``,
  ``eventos(commit, eventos_da_automacao)``, ``abrir_upload``/``subir``/``upload_concluido`` e
  ``enviar_print(commit, imagem_id, jpeg)``, ``concluir(commit, situacao, tipo=...)``.
- O que ficou registrado: ``violacoes`` (o teste exige vazio), ``recebidas`` (tudo o que chegou,
  inclusive repetições, com a hora de chegada), ``mensagens(tipo)``.

Regras que o simulador cumpre
-----------------------------
- Só ``https``/``wss`` com a CA fixada (o repositório do sistema não entra); nenhum redirecionamento
  seguido sozinho; ``upload_url`` de outra origem é recusada (``UrlDeOutraOrigem``). A única outra
  origem aceita é o ``302`` do pacote para o armazenamento, seguido sem a sessão.
- ``agent_instance_id`` novo a cada conexão; a sessão (token ``ast_…`` de 10 min) é presa a ele.
- Todo comando recebe ``agent.command.ack`` (``received``; ``rejected EXPIRED`` se chegou vencido).
  Repetido pelo ``command_id``: o mesmo ack de novo, sem entregar o comando outra vez ao teste.
  ``confirmar_comandos=False`` desliga o ack automático (teste do reenvio do Portal).
- Não inicia sem ``execution.commit`` (``SemCommit``) e renova o lease antes de iniciar.
- ``sent_at`` em UTC com ``Z``, corrigido pelo ``portal_time`` do ``agent.connected`` quando o
  relógio diverge mais que 5 s.
- O pacote só vale com o SHA-256 e o tamanho da oferta (``PacoteAdulterado``) e com a publicação
  assinada válida pela cadeia da raiz pinada (``raiz=``; padrão: ``contracts/release/v1/raiz/raiz.pem``),
  conferida com ``verificar_publicacao`` (``PublicacaoRecusadaPeloAgent``, com o código fixo).

``ip_de_origem`` põe ``X-Forwarded-For`` nas requisições, como o nginx faz: nos testes tudo sai de
127.0.0.1 e o cadastro aceita só 5 pedidos novos por IP por hora.
"""

from tools.agent_simulado.agent import (
    AgentSimulado,
    PacoteAdulterado,
    PublicacaoRecusadaPeloAgent,
    Queda,
    Recebida,
    RecusaDoPortal,
    RecusaHttp,
    SemAprovacao,
    SemCommit,
)
from tools.agent_simulado.conexao import ConexaoRecusada, UrlDeOutraOrigem, contexto_tls
from tools.agent_simulado.contratos import ContractViolation
from tools.agent_simulado.identidade import Identidade, codigo_de_conferencia, mensagem_do_desafio, nova_instancia

__all__ = [
    "AgentSimulado",
    "ConexaoRecusada",
    "ContractViolation",
    "Identidade",
    "PacoteAdulterado",
    "PublicacaoRecusadaPeloAgent",
    "Queda",
    "Recebida",
    "RecusaDoPortal",
    "RecusaHttp",
    "SemAprovacao",
    "SemCommit",
    "UrlDeOutraOrigem",
    "codigo_de_conferencia",
    "contexto_tls",
    "mensagem_do_desafio",
    "nova_instancia",
]
