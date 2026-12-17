# Documentação do Portal de Automações

Comece pela [visão geral](visao-geral.md) (arquitetura, módulos, como rodar e testar). As decisões de arquitetura
estão em [decisoes.md](decisoes.md) e as regras visuais das telas em [design-system.md](design-system.md).

Cada aba do Portal tem um documento com o que aparece, o que dá para fazer, quem pode e, em "Por dentro", os
arquivos e as rotas da API que ela usa. Mudou uma tela? Atualize o documento dela no mesmo trabalho.

## Abas do Portal

**Monitorar**
- [Painel](telas/painel.md): o que está rodando agora, máquinas e alertas.
- [Fila](telas/fila.md): o que espera para rodar, em que ordem e com que previsão.
- [Máquinas](telas/maquinas.md): as máquinas, o que cada uma roda e se está livre.
- [Histórico](telas/historico.md): execuções que já rodaram e o acompanhamento de cada uma.
- [Pendências](telas/pendencias.md): o que espera uma pessoa (itens em atenção e decisões de fluxo).

**Operação**
- [Execuções](telas/execucoes.md): pedir e acompanhar execuções de automações.
- [Fluxos](telas/fluxos.md): programas em passos que usam automações (editor em cartões, execução ao vivo).
- [Webhooks](telas/webhooks.md): chamadas de fora que disparam automações.
- [Agendamentos](telas/agendamentos.md): agenda e regras de quando cada automação roda.

**Catálogo**
- [Automações](telas/automacoes.md): o cadastro de cada automação, versões, itens, campos, arquivos e acessos.
- [Categorias](telas/categorias.md): grupos de automações.
- [Runtimes](telas/runtimes.md): os ambientes em que as automações rodam.

**Infraestrutura**
- [Agents](telas/agent.md): o programa que roda nas máquinas e a ligação com o Portal.
- [Janela da máquina](telas/janela-da-maquina.md): a página que o Portal Biason abre na máquina (só aquela máquina).
- [Artefatos](telas/armazenamento.md): os arquivos que as automações geraram (antes "Armazenamento").

**Segurança**
- [Auditoria](telas/auditoria.md): quem fez o quê e quando.
- [Segredos](telas/segredos.md): senhas e chaves que as automações usam.
- [Contas de serviço](telas/contas-de-servico.md): acesso de sistemas e automações sem pessoa.

**Pessoas e acesso**
- [Usuários](telas/usuarios.md) · [Times](telas/times.md) · [Papéis](telas/papeis.md) (o modelo de permissões) ·
  [Organizações](telas/organizacoes.md)

**Governança**
- [Limites](telas/limites.md): limites do sistema e como criar um novo.
- [Retenção](telas/retencao.md): limpeza automática de dados antigos.
- [E-mails](telas/emails.md): o correio central e o histórico de envios.

**Conta**
- [Configurações](telas/configuracoes.md): senha e acesso, notificações, áreas do Portal e integração com o GitHub.
- [Login](telas/login.md): entrar com código, convite e sessão.

## Outras documentações

- Contratos (protocolo Portal-Agent, eventos da automação, manifesto, fluxos): `contracts/`. O manifesto da
  automação (`automation.yaml`, contrato 1.2): `contracts/manifests/README.md`.
- SDK para escrever automações (criar, validar e testar, lote padrão): `sdk/python/README.md`.
- Skill para a IA criar ou levar ao padrão uma automação: `skills/portal-automacao/` (instala com
  `skills\instalar.ps1`).
- Ligar uma automação numa máquina Linux (usuário, pasta, serviço do systemd, portas): [automacao-no-linux.md](automacao-no-linux.md).
- Agent novo (desenho, segurança, atualização automática e fases): [agent/plano.md](agent/plano.md).
- Configurar o login Microsoft e a publicação assinada (Entra, Key Vault, chave raiz no pendrive):
  [microsoft-login-e-publicacao.md](microsoft-login-e-publicacao.md).
