# Janela da máquina

A página que o Portal Biason (o Agent) abre na própria máquina: quem está ali vê o que roda nela, executa as
automações dela com as entradas de cada uma e para o que está rodando. **Só aquela máquina**; o resto fica no Portal.
Não está no menu: abre pelo ícone do Portal Biason ("Automações desta máquina") ou pelo atalho
`PortalBiason.Icone.exe --janela` (ADR-033).

## O que aparece

- **Cabeçalho:** o nome da máquina com o ponto verde (ligada ao Portal) ou cinza, quem entrou e **Sair**.
- **Rodando agora:** cada execução desta máquina com a etapa, o item, o progresso, há quanto tempo roda, a previsão
  de término, a linha de situação (parando, esperando, sem sinal…) e **Acompanhar**. **Parar** aparece para quem
  pode controlar a automação e pergunta como parar (depois do item ou agora), como no Painel.
- **Na fila desta máquina:** o que espera para rodar aqui, com a previsão.
- **Automações desta máquina:** as que esta máquina roda e que a pessoa vê, em linhas finas com um ponto azul quando
  está rodando. **Executar** (para quem pode executar) abre o mesmo formulário do Portal, com os itens e as entradas
  da automação; o pedido fica **preso a esta máquina**. Busca com Ctrl+K.
- Sem automação liberada: "Você não tem automações liberadas nesta máquina". Agent desabilitado no Portal: aviso
  âmbar e nenhum Executar.

## Quem pode

- Entra quem tem login no Portal (o mesmo login, com código ou Microsoft). Sem login, a página manda ao login e volta.
- Cada automação aparece pelas permissões dela: ver execuções ou executar; **Executar** com "Executar"; **Parar** com
  "Parar e retomar execuções".
- A sessão da janela sai sozinha depois de 15 minutos sem uso, e o login não fica guardado na máquina: fechar a
  janela encerra a sessão.

## Na máquina

- A janela é do ícone (WebView2, que já vem no Windows 11). Só abre o endereço do Portal configurado no Agent:
  navegação para outro endereço é cancelada e janela nova não abre. Sem DevTools e sem menu do navegador.
- O certificado do Portal vale se o Windows confia nele ou se a cadeia fecha na CA do Portal que veio no instalador,
  para o mesmo nome. Senão, ou sem conexão, a janela diz "Não foi possível abrir o Portal agora" (ou que o
  certificado não confere) no lugar da página.

## Por dentro

- Tela: `frontend/src/app/janela/[agentId]/page.tsx`, `frontend/src/components/janela/janela-da-maquina.tsx`
  (o formulário é `frontend/src/components/automacao/executar-automacao.tsx`, com `maquinaId`).
- Casca: `agent/src/Biason.Agent.Bandeja/JanelaDoPortal.cs` (e o botão em `JanelaDoStatus.cs`).
- API:
  - `GET /janela/{agent_id}` — a máquina do Agent, as automações que ela roda e que a pessoa vê (com o que pode fazer
    em cada uma), o que roda nela e a fila dela. Esta máquina roda a automação quando o Agent está habilitado e a
    versão publicada mais recente está assinada, ou quando há instância direta aprovada dela aqui. 404 se o Agent não
    existe, foi revogado ou não tem máquina.
  - `POST /automations/{id}/itens/pedir-execucao` com `maquina_id` — o Executar preso à máquina (cada job só roda
    nela). 422 se a máquina não roda a automação agora.
  - `POST /fila/execucoes/{id}/parar` — Parar (o mesmo da Fila).
  - `GET /painel/avisos` — atualiza a página quando algo muda.
- Testes: `backend/tests/db/test_janela_da_maquina.py`, `frontend/e2e/janela-da-maquina.spec.ts`,
  `agent/tests/Biason.Agent.Core.Tests/JanelaDoPortalTests.cs` (o certificado pela CA fixada).
