# Runtimes

Um runtime é o ambiente em que o Agent roda o pacote de uma automação (por exemplo, `python-desktop`). Nesta tela se cadastram os runtimes e suas versões, e se decide quais versões estão publicadas e podem ser usadas.

A tela tem duas abas, que ficam no endereço: **Runtimes** (`/runtimes`, a de sempre) e **Componentes** (`/runtimes#componentes`, o que as automações pedem das máquinas).

## O que aparece

- **Busca** por nome ou chave e o botão **Novo runtime**.
- Um cartão por runtime com nome, chave, situação (`active` em verde; outros valores em cinza), descrição, quantidade de versões e a versão publicada ("Publicada: 1.0.0" ou "Sem versão publicada").
- **Detalhe do runtime** (painel lateral ao clicar no cartão), com o botão **Nova versão** no rodapé e três abas:
  - **Resumo**: chave, ID, situação, criado em, atualizado em, quantidade de versões e descrição.
  - **Versões**: cada versão com número, situação (rascunho, publicada, depreciada, bloqueada), sistema, arquitetura, Agent mínimo, data de criação, entrypoints, modos de execução e os metadados (quando houver), mais os botões de ação.
  - **Agents**: para cada versão que exige um Agent mínimo, quantos Agents cadastrados estão abaixo dessa versão. É só um aviso: quem decide se a execução é aceita é o Portal e o Agent, não esta aba.

## O que dá para fazer

- **Novo runtime**: chave, nome e descrição. A chave é ajustada enquanto se digita (minúsculas, sem acentos, só letras, números, `_`, `.` e `-`). Chave repetida é recusada ("Runtime already exists"). O runtime nasce `active`.
- **Nova versão** (no detalhe):
  - versão (ex.: `1.0.0`), sistema (padrão `windows`), arquitetura (padrão `x64`) e Agent mínimo (opcional);
  - entrypoints (padrão `python-function`) e modos de execução (padrão `interactive` e `background`): adicione ou remova itens; precisa ter ao menos um de cada;
  - metadados: pares chave/valor, ou um objeto JSON marcando "Editar metadata como JSON".
  - A versão nasce como rascunho.
- **Publicar**: pede confirmação. Disponível para versões que não estão publicadas, depreciadas nem bloqueadas.
- **Depreciar**: pede confirmação. Só para versões publicadas. Novos usos devem preferir outra versão.
- **Bloquear**: pede confirmação e um motivo opcional. Disponível para qualquer versão não bloqueada.
- Versão depreciada ou bloqueada não volta a ser publicada.
- Não há como editar ou apagar um runtime ou uma versão por esta tela.
- Criar runtime e criar versão usam `Idempotency-Key`: clicar duas vezes não cria em dobro.

Criação, publicação, depreciação e bloqueio vão para a auditoria.

## Por que a versão publicada importa

- Uma versão de automação com pacote só pode ser publicada se o runtime que o manifesto pede (`runtime.id` e `runtime.version`) existir e estiver **publicado**. Sem versão de runtime publicada, a publicação da automação é recusada.
- Na hora de distribuir uma execução, o Portal só oferece a versão da automação se a versão de runtime dela continuar publicada. Depreciar ou bloquear o runtime tira essas automações da distribuição.
- Automações em modo direto (entrypoint `externa`, instaladas na própria máquina) não usam runtime do Portal.
- O Catálogo inclui `powershell` `5.1.0` para as automações com scripts do Windows PowerShell. O Agent usa o executável que já vem com o Windows.
- Para uma automação Python enviada a máquinas pela aba **Técnico**, o pacote declara a versão exata em `.python-version`. O Agent baixa e confere o runtime assinado dessa versão e monta o ambiente com as wheels e os hashes do pacote. O andamento aparece em **Enviar e acompanhar**.

## Aba Componentes (`/runtimes#componentes`)

Os componentes são o que as automações pedem das máquinas no `automation.yaml` (Python, Excel, Chrome...) e como o Portal acha cada um no inventário da máquina. A tela Distribuir usa esse catálogo para dizer se cada máquina atende a versão (ver [automacoes.md](automacoes.md), "Distribuir uma versão"). O Portal Biason instala sozinho só o que é do Portal (hoje, o Python); o resto alguém instala, com as instruções daqui.

### O que aparece

- **Busca** por nome ou chave e o botão **Novo componente** (só para quem gerencia).
- Uma tabela com:
  - **Componente**: nome e chave;
  - **Tipo**: Programa, Navegador, Runtime, Driver ou Serviço;
  - **Instalação**: "Portal · python" (o Portal Biason instala, com o runtime) ou "Manual", com "Precisa de administrador" quando é o caso;
  - **Como achar**: as regras ("Executável excel.exe") ou "Sem regras: não é conferido";
  - **Usado por**: quantas versões publicadas pedem o componente ("Nenhuma", "1 versão", "2 versões");
  - **Situação**: Ativo ou Desativado;
  - para quem gerencia, os ícones **Editar** e, conforme o uso, **Apagar** (ninguém usa) ou **Desativar**/**Reativar** (alguma versão publicada usa).

### O que dá para fazer

- **Novo componente** e **Editar** (mesma janela):
  - **Nome**; a **chave** vem do nome (minúsculas, sem acento, até 64) e não muda depois;
  - **Tipo** e **Descrição** (opcional);
  - **Como achar na máquina**: até 10 regras, cada uma com o tipo e o padrão (até 200 caracteres). Acha se qualquer regra achar. Sem regras, o componente não é conferido e a máquina aparece como Requer intervenção.
    - **Executável**: o nome exato registrado no Windows (ex.: `excel.exe`);
    - **Programa instalado**: expressão regular no nome da lista de programas (ex.: `^Microsoft Office`);
    - **Serviço do Windows**: o nome curto, exato (ex.: `Spooler`);
    - **Driver ODBC**: expressão regular no nome do driver;
    - **Runtime**: a chave do runtime (ex.: `python`);
  - **Instalação**: **Manual** (alguém instala; faltando, a máquina fica como Requer intervenção) ou **Portal Biason instala** (só o que é portátil e assinado pelo Portal), que pede o **Runtime que o Portal instala**;
  - **Instruções** (o que fazer quando falta; aparece na intervenção da máquina), **Origem oficial**, **Licença**, **Atualização**, **Precisa de administrador para instalar** e **Precisa reiniciar depois**;
  - **Onde roda**: o sistema (Windows) e as arquiteturas (`x64`, `x86`, `arm64`; ao menos uma);
  - **Ativo**.
  - A tela confere o mínimo antes de mandar (chave, nome, padrão vazio, runtime quando o Portal instala, arquitetura). O resto o Portal confere: expressão regular que não compila ou que usa o que o Portal não aceita (`(?`, `\1` a `\9`, `\k`, lookaround) volta com a mensagem do Portal no fim da janela, sem fechar.
- **Apagar** (só quando nenhuma versão publicada pede o componente): a janela diz que ele sai do catálogo e que, se uma versão nova pedir a mesma chave, as máquinas aparecem como Requer intervenção até alguém cadastrar de novo. Se o Portal recusar porque passou a ser usado (`409`), a janela oferece **Desativar em vez disso**.
- **Desativar** (componente pedido por versão publicada): a janela diz quantas versões pedem e que ele fica no catálogo como Desativado, com as regras guardadas. **Reativar** volta a valer, com as mesmas regras.

## Quem pode

- **Ver** (`runtimes.ver`, que dá `runtime.read`): mostra o item no menu e abre a tela.
- **Gerenciar** (`runtimes.gerenciar`, que dá `runtime.manage`): é a funcionalidade prevista para cadastrar runtimes.
- Hoje a tela mostra Novo runtime, Nova versão, Publicar, Depreciar e Bloquear para quem abre a tela, e as rotas de runtime no backend só exigem login: não conferem `runtime.read` nem `runtime.manage`.
- **Componentes**: `runtimes.ver` vê a lista (sem Novo componente nem os ícones); `runtimes.gerenciar` cria, edita, desativa e apaga. Aqui o backend confere as duas em cada rota.
- Admin vê e gerencia tudo.

## Por dentro

- Tela: `frontend/src/app/(dashboard)/runtimes/page.tsx`, `frontend/src/components/runtimes/runtimes-e-componentes.tsx` (as duas abas), `frontend/src/components/runtimes/runtimes-manager.tsx`, `frontend/src/lib/catalog-api.ts`, `frontend/src/lib/catalog-utils.ts`
- Componentes: `frontend/src/components/runtimes/componentes-manager.tsx` (lista, formulário, apagar, desativar), `frontend/src/lib/componentes.ts` (tipos, tipos de regra, conferência mínima, corpo do `POST`/`PUT`)
- API:
  - `GET /runtimes` — lista com as versões.
  - `POST /runtimes` — cria um runtime.
  - `POST /runtimes/{id}/versions` — cria uma versão.
  - `POST /runtime-versions/{id}/publish` — publica.
  - `POST /runtime-versions/{id}/deprecate` — deprecia.
  - `POST /runtime-versions/{id}/block` — bloqueia (com motivo opcional).
  - `GET /agents` — Agents cadastrados, para a aba Agents.
  - `GET /componentes` (`runtimes.ver`) — `[{chave, nome, tipo, descricao, regras [{tipo, padrao}], instalacao, runtime_chave, instrucoes, origem_oficial, licenca, precisa_admin, precisa_reiniciar, politica_de_atualizacao, sistemas, arquiteturas, ativo, criado_em, atualizado_em, usado_por}]`.
  - `POST /componentes` (`runtimes.gerenciar`) — cria (`201`); `422` com a mensagem (regra inválida, chave repetida...).
  - `PUT /componentes/{chave}` (`runtimes.gerenciar`) — a tela manda o componente inteiro (também para desativar e reativar, com `ativo` trocado).
  - `DELETE /componentes/{chave}` (`runtimes.gerenciar`) — `204`; `409` se alguma versão publicada pede o componente.
- Regras no backend:
  - `backend/modules/catalog/api/componentes.py` (rotas dos componentes), `backend/modules/catalog/application/componentes.py`, `backend/modules/catalog/domain/componentes.py` (tipos, regras e a conferência das expressões regulares)
  - `backend/modules/fleet/domain/deteccao.py` (como cada regra acha o componente no inventário) e `backend/modules/fleet/domain/compatibilidade.py` (o que falta vira Requer intervenção ou Compatível com instalação)
  - `backend/modules/catalog/api/routes.py` (rotas)
  - `backend/modules/catalog/application/use_cases/runtimes.py` (chave única, situações, auditoria)
  - `backend/modules/catalog/application/use_cases/versions.py` (publicar automação exige runtime publicado)
  - `backend/modules/catalog/domain/runtime.py`, `backend/modules/catalog/domain/states.py`
  - `backend/modules/dispatch/infrastructure/repositories/sqlalchemy_dispatch.py` (só distribui com runtime publicado)
- Testes de tela: `frontend/e2e/distribuicao.spec.ts` (Componentes: lista, novo com o `422` do Portal, editar, desativar o que está em uso, apagar o que não está, e quem só vê).
