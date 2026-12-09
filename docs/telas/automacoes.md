# Automações

O Catálogo das automações: o que dá para rodar, de que categoria é, se está rodando ou na fila e como foi a última execução. Cada automação tem a sua página, com o que roda agora, os itens, as entradas, os arquivos entregues, o histórico e a parte técnica (versões, disparos, segredos e acessos).

## Lista de automações (`/automations`)

### O que aparece

- **Busca** por nome ou slug, filtro **Todas as categorias** e o botão **Arquivadas (N)**, que troca a lista para as arquivadas ("Voltar ao Catálogo" desfaz).
- Botão **Nova automação** (só para quem gerencia automações).
- Um cartão por automação, com:
  - categoria e nome (clicar no cartão abre a página da automação);
  - marcas: **Arquivada**, **Inativa**, **Rodando (N)** (pisca enquanto há execução) e **N na fila**;
  - descrição (ou "Sem descrição.");
  - a última execução ("Última há 2 h · Concluída") ou "Ainda não rodou";
  - botões **Executar** ou **Restaurar** (nas arquivadas), e os ícones **Editar** e **Arquivar** para quem gerencia.
- A lista mostra só as automações das categorias que a pessoa pode ver (admin vê todas). Rodando, fila e última execução se atualizam sozinhos (a cada 30 s ou 60 s, e ao vivo quando há aviso do Painel).

### O que dá para fazer

- **Executar**: abre a janela de execução (a mesma da página da automação; ver abaixo). O botão só aparece se a automação está ativa, não arquivada, e a pessoa pode executá-la.
- **Editar** (lápis): formulário com nome, slug, descrição, categoria, executor, prioridade padrão (`critical`, `high`, `normal`, `low`), tempo limite (s), tentativas, Ativa, **Gatilho** e **Workers por prioridade**.
  - Gatilho **Agendamento**: cria ou muda o agendamento da automação (Todo dia, Dias da semana, Mensal ou Data específica, horário e fuso).
  - Gatilho **Manual** ou **Webhook** com um agendamento já existente: o agendamento é **arquivado** ao salvar.
  - Gatilho **Webhook** não cria webhook: só aponta para a tela Webhooks.
  - Workers por prioridade: é gravado, mas o despacho pela Fila não usa essa preferência.
- **Arquivar** (caixa): pede confirmação. A automação sai do Catálogo e não pode mais ser executada; histórico, itens, campos e auditoria ficam guardados.
- **Restaurar**: volta a automação ao Catálogo (ativa).
- **Nova automação**: ver "Como uma automação entra no Portal".

## Página da automação (`/automations/{id}`)

### Cabeçalho

Nome, link para o Catálogo, "Rodando agora (N)" ou "Parada", quantos estão na fila, a descrição e o botão **Executar** (desabilitado se arquivada). Automação arquivada mostra um aviso com o botão **Restaurar**.

As abas ficam no endereço (`#geral`, `#itens`, `#campos`, `#arquivos`, `#historico`, `#tecnico`), então dá para mandar o link de uma aba. A volta da assinatura chega como `#tecnico&assinatura=...`: vale a aba (a primeira parte), e o resto a tela lê e tira do endereço.

### Janela Executar

- Se a automação tem itens (os do manifesto ou, sem eles, os que ela declarou no `automation.yaml`; o pedido exige de 1 a 2000): lista dos itens **ativos** com busca, **Marcar todos / os achados**, **Limpar** e **Incluir as filiais de cada matriz escolhida** (marcado por padrão; a filial aparece como "vai com a matriz"). O botão mostra quantos vão: "Executar 12 empresa(s)".
- **Informações do pedido**: os campos de entrada da automação (aba Entradas), já com os valores padrão. Campo com erro fica marcado com o motivo.
- **Máquina (opcional)**, no fim e fechada: o pedido vai à máquina configurada para a automação. **Escolher outra** abre a lista das máquinas elegíveis (considera a configuração e a publicação da automação), só para mandar este pedido a uma delas. O início depende da disponibilidade da máquina e da admissão pelo Agent. Pela Janela da Máquina, a máquina já vem definida e o campo não aparece. Veja os [pacotes de teste do Agent](../../agent/exemplos/README.md).
- O Portal confere tudo antes de pôr na fila: automação arquivada ou inativa é recusada; precisa haver versão publicada; de 1 a 2000 itens (automação sem itens roda sem escolher nada); parâmetros até 64 KB.
- Ao pedir, a execução vai para a Fila com a última versão publicada. Pedido igual que já estava na fila não é repetido (o aviso diz quantos).

### Aba Visão geral

- **Agora**: o monitor de cada execução desta automação rodando, ao vivo (ou relendo a cada 30 s).
- **Para executar**: o que a automação pede (o tipo de item e os campos; `*` = obrigatório), com o link "Ver as entradas".
- **Na fila**: posição, itens, início previsto e duração estimada de cada pedido, com o link para a Fila.
- **Últimas execuções**: as 5 mais recentes, com o link "Ver o histórico".

### Aba Itens (também em `/automations/{id}/itens`)

O cadastro do que a automação processa (empresas, clientes...). O nome da aba vem do manifesto ("Empresas").

- Contagem "N ativos de M", busca por código ou nome e **Filtros** (Ativos, Inativos, Todos; padrão: Ativos).
- Cada item mostra código, nome, "filial de X" (quando é filial) e as colunas que mudam o tempo do trabalho marcadas como sim.
- Para quem edita itens, cada item mostra também o tamanho das listas dele (ex.: "Rubricas ignoradas: 3"). Clicar abre o cadastro do item.
- Marcar itens abre uma barra no rodapé com **Executar** (abre a janela Executar com esses itens).
- Para quem edita itens:
  - **Novo** e **Editar** (lápis): código (não muda depois), grupo/matriz (se a automação tem grupo), nome, as colunas do item e **Ativo** (inativo não aparece para executar). Atributos guardados sem coluna aparecem como "Também guardado".
  - **Lista de registros** (coluna que a automação declara como lista com colunas; ex.: as rubricas ignoradas da Integração Contábil, com rubrica e descrição): uma tabela em ordem do primeiro campo, com **X** para tirar a linha. Embaixo ficam os campos para **Acrescentar** (Enter também acrescenta). Valor repetido no primeiro campo e campo obrigatório vazio não entram. Nada é gravado antes de **Salvar**. O Portal confere cada linha (ex.: código precisa ser número inteiro) e mostra a linha com erro.
  - **Importar**: lê o `empresas.db` da Integração Contábil (`.db` ou `.sqlite`, até 20 MB), mostra Novos, Alterados (com o que mudou), Iguais e erros, e só grava ao clicar **Gravar N**. Com erro, não grava. Até 5000 itens por vez.
  - **Cadastro mandado pela automação**: quando a automação manda a tabela de itens dela ao conectar, aparece um aviso ("A automação mandou o cadastro de empresas dela...") com **Ver e aprovar** e **Descartar**. Nada entra sem aprovação; dá para escolher linha a linha. Linhas com erro não entram.
- Toda mudança em item vai para a auditoria.

### Aba Entradas

Os campos da automação, em duas listas:

- **Informações do pedido**: pedidas a cada execução (ex.: competência).
- **Colunas de cada item** (só se a automação tem itens): guardadas no cadastro de cada item (ex.: pasta de destino).

Cada campo tem nome (a chave é gerada do nome na criação e não muda depois), tipo (Texto, Texto longo, Número, Número inteiro, Sim ou não, Data, Mês/ano, Lista de opções, E-mail, Pasta, Dados avançados JSON), Obrigatório, valor padrão, ajuda e, nas colunas, **Muda o tempo** (entra na estimativa). Lista de opções pede as opções, uma por linha. Dá para subir, descer, remover e criar (**Novo campo**). **Salvar campos** só habilita quando algo mudou.

Regras:
- A automação manda os campos dela ao conectar: o Portal só acrescenta, o que foi editado aqui continua valendo, e o que ela deixou de mandar fica marcado **fora de uso** (não é pedido ao executar). Campos que vieram dela têm a marca "da automação".
- As colunas de uma lista de registros (ex.: rubrica e descrição das rubricas ignoradas) vêm da automação e esta tela não as muda. Se a automação passa a mandar outras, vale o que ela mandou.
- Enquanto ninguém salvou, valem os campos sugeridos pelo manifesto; ao salvar, passam a valer os desta tela.
- Campo novo chega à automação no pedido, mas só tem efeito se o código dela usar esse campo.
- Apagar uma coluna não apaga o que já está guardado nos itens.
- Se outra pessoa salvou antes, a gravação é recusada ("Recarregue e refaça").
- Os mesmos campos conferem o pedido do botão Executar e dos webhooks.

### Aba Arquivos

O que a automação entregou (planilhas, TXT, o resultado de cada lote), do mais novo ao mais antigo, 50 por vez, com busca por parte do nome ou pelo código exato do item e **Carregar mais**. Só entram arquivos na situação "disponível". Cada arquivo mostra o item (ou "do lote"), quando e o tamanho, e o botão **Baixar**. As imagens dos passos não entram aqui. Cada download vai para a auditoria.

### Aba Histórico

Todas as execuções desta automação, 30 por vez, com **Carregar mais**. Cada linha leva à execução.

### Aba Técnico

- **Versões e publicação**: a origem do pacote (GitHub `dono/repositório @ branch`, upload de um ZIP ou "cadastrada à mão") e a lista de versões, com situação e runtime.
  - **Publicar nova versão** (para quem gerencia automações): abre Publicar automação já com esta automação (`/automations/publicar?automacao={id}`); com origem GitHub, a conexão, o repositório e o ramo dela já vêm escolhidos. Ver "Publicar automação".
  - **Verificar atualização** (só com origem GitHub): compara o último commit da pasta da automação com o importado e avisa se há versão nova. Não importa nada sozinho.
  - **Nova versão**: manifesto YAML (precisa ter `schema_version`, `runtime` e `entrypoint`; o `automation.id` deve ser a chave da automação), notas da versão e origem (repositório, branch, tag, commit, build).
  - Por versão: **Pacote** (envia o ZIP; limite de tamanho em Governança > Limites), **Validar** (manifesto com erro deixa a versão bloqueada), **Publicar** (exige pacote válido e a versão de runtime publicada, salvo automação externa; a versão publicada anterior passa a depreciada), **Depreciar** e **Bloquear** (motivo opcional). Todas pedem confirmação.
  - **Assinatura** (publicação assinada, Fase 2 do Agent novo): ao lado da situação, o selo da assinatura de cada versão com pacote:
    - **Aguardando assinatura**: versão com pacote ainda sem assinatura (não vai a nenhuma máquina por um Agent);
    - **Publicada (assinada)**: o manifesto foi assinado pelo Azure Key Vault ou neste PC, com a chave de conteúdo (passe o mouse: a chave e quando);
    - **Sem assinatura**: versão de antes da publicação assinada (também não vai ao Agent; pode ser assinada);
    - automação externa (modo direto) não tem selo: não tem pacote a assinar e não muda.
  - **Assinar e publicar** (no lugar de Publicar, para quem publica versões desta automação, com o Key Vault configurado **ou** com a raiz criada e uma declaração válida com chave de conteúdo; numa versão já publicada sem assinatura, **Assinar**): abre a janela com o que vai ser assinado — tipo, chave e nome da automação, versão e a mínima aceita, commit, SHA-256 do pacote, tamanho e quantos arquivos do ZIP são conferidos um a um, **Como roda** (a entrada que o Agent vai usar, tirada do `automation.yaml`: tipo, script ou módulo e função, argumentos e o modo — tela, navegador ou segundo plano), o **hash do manifesto**, a chave (e o key_id declarado, com o número da declaração), até quando o pedido vale e o manifesto inteiro (recolhido). Esse hash fica fixo: é exatamente o que vai ser assinado. Versão `browser-playwright` ainda não é assinada (o Agent não roda): a janela mostra o motivo.
    - **Com o Key Vault** (pedido vale 10 minutos): **Entrar com a conta de publicação e assinar** leva ao login Microsoft da conta de publicação, que pede a senha e o Authenticator de novo. Na volta:
      - deu certo: o aviso "Versão assinada e publicada" e o selo muda;
      - recusada: "Assinatura recusada." com o motivo (não é a conta de publicação, outra organização, cancelado, venceu ou já usado, a versão ou o pacote mudou, raiz não criada, declaração que não vale, chave do Key Vault fora da declaração, Key Vault sem permissão ou fora do ar, assinatura que não confere — "Nada foi gravado").
    - **Sem o Key Vault, neste PC** (pedido vale 24 h), três passos na janela: **1. Baixar pedido** (`pedido-de-assinatura.json`), **2. Assinar neste PC** (o comando `python tools\publicacao\publicacao.py assinar-automacao --pedido pedido-de-assinatura.json --saida manifesto-assinado.json`, que mostra o mesmo hash e pede SIM e a senha da chave de conteúdo; `tools/publicacao/README.md`) e **3. Enviar assinatura** (escolher o `manifesto-assinado.json`). O Portal confere a cadeia inteira antes de gravar: deu certo, o aviso "Versão assinada e publicada" e a janela fecha; recusado, o motivo aparece no alto da janela ("O manifesto assinado enviado não confere. Nada foi gravado." com o porquê, pedido vencido ou já usado, a versão mudou), nada é gravado e o pedido continua aberto para enviar de novo.
  - Sem a raiz de confiança criada, a lista avisa "A raiz de confiança ainda não foi criada: nenhuma versão pode ser assinada." A situação da publicação fica em Configurações › Publicação.
  - **Assinar e enviar para máquinas**: com o Key Vault configurado, quem pode publicar e gerenciar máquinas escolhe um ou mais Agents aprovados na janela de assinatura. A janela mostra a origem disponível, a entrada, o manifesto e os hashes. Depois de revisar, confirme os destinos e reautentique-se na Microsoft. O Portal valida o ZIP e confere os bytes com o manifesto antes de assinar e vincular a versão aos destinos. A conferência estrutural não substitui a revisão do código e da origem.
  - **Distribuir** (botão principal da versão publicada e assinada, para quem gerencia máquinas e publica versões desta automação): abre a tela Distribuir, que mostra o que cada máquina tem e o que falta antes de mandar a versão. Ver "Distribuir uma versão".
  - **Enviar e acompanhar**: em versão já publicada e assinada, adiciona ou retira destinos e mostra **Aguardando Agent**, **Preparando ambiente**, **Pronta** ou **Falha no preparo**. Cada Agent baixa e confere o pacote. Para Python, baixa também a versão assinada indicada no pacote e monta o ambiente virtual com as wheels locais. Quando ficar pronta, use **Executar** para pedir a execução.
  - Clicar numa versão abre o detalhe: Resumo, Pacote, Validação (erros com campo, valor recebido e esperado), Origem e Técnico (JSON).
- **Ligação na máquina** (só automação direta e só para quem gerencia máquinas): a mesma lista da Nova automação > Instalada numa máquina (máquina inscrita, conectada, se apresentou, primeiro teste), conferida sozinha. A contagem total do Portal e a quantidade enviada na última declaração da máquina aparecem como informações distintas. Durante a consulta ou em caso de erro, a tela indica o estado da contagem. Sem nenhuma máquina inscrita, escolhe-se a máquina e **Gerar código** mostra os comandos para a máquina.
- **Como roda**: tipo (executor), prioridade padrão, tempo limite e tentativas extras; e **Onde roda**: as máquinas inscritas para esta automação no modo direto, com versão, último sinal e situação (Aprovada, Esperando aprovação, Em quarentena, Revogada). Só quem gerencia máquinas vê essa lista. Link "Gerenciar em Máquinas".
- **Disparos automáticos**: os agendamentos da automação (regra e Ligado/Desligado) e os webhooks dela (último uso e situação), com links para a Agenda e para Webhooks. Sem nenhum: "Roda só quando alguém pede."
- **Segredos que usa** (só para quem vê Segredos): os segredos ligados, que a automação lê com `a.segredo("chave")`, com campos, último uso e situação. Quem gerencia Segredos pode **Ligar** um segredo e desligar (X).
- **Acessos**: explica que o acesso normal vem dos times (pela categoria) e leva às **Exceções de acesso**.
- **Para quem desenvolve** (recolhido): ID, chave, slug e o JSON da automação.

## Acesso da automação (`/automations/{id}/acessos`)

"Quem pode o quê nesta automação": as exceções, por pessoa ou por time.

- **Dar acesso**: escolher uma pessoa ou um time que ainda não está na tabela; entra com "Ver execuções".
- Tabela com uma linha por pessoa ou time e as caixas: **Ver execuções**, **Ver telas e logs** (imagens de cada passo e o log ao vivo, com dados de clientes), **Editar itens**, **Executar** e **Controlar** (parar e retomar). Cada caixa grava na hora; tirar todas retira o acesso.
- Uma ação puxa outras: Ver telas e logs, Executar e Editar itens dão Ver execuções; Controlar dá Executar e Ver execuções.
- Sem exceções, valem só as permissões da categoria (pelos times), que dão "Ver execuções" e "Executar", nunca telas e logs.
- Toda mudança vai para a auditoria.

## Distribuir uma versão (`/automations/{id}/versoes/{versaoId}/distribuir`)

Manda uma versão assinada para as máquinas escolhidas. Antes, mostra o que cada máquina tem e o que falta para rodar a versão. Entra-se pelo botão **Distribuir** da versão, na aba Técnico.

### O que aparece

- No alto: o link para a aba Técnico, "Distribuir vX" e a versão (chave, modo — Usa a tela, Usa o navegador ou Segundo plano —, o Python que ela pede e o selo **Assinada**).
- **Distribuições desta versão**: as 5 mais recentes, com a situação, "N de M prontas", problemas, quantas na fila, quem criou e quando. Clicar abre a distribuição.
- Seis quadros, um por classe, com quantas máquinas há em cada uma. Clicar num quadro filtra a lista por ela; clicar de novo desfaz.
  - **Compatível**: tem tudo o que a versão pede.
  - **Compatível com instalação**: falta algo que o Portal Biason instala sozinho (ex.: o Python da versão).
  - **Requer intervenção**: falta algo que alguém precisa instalar ou conferir na máquina.
  - **Incompatível**: a máquina não roda esta versão (sistema, tela ou memória).
  - **Offline**: o Portal Biason da máquina não está conectado; espera na fila até voltar.
  - **Não verificada**: sem inventário, ou com inventário de mais de 24 h; a máquina confere ao receber.
- **Filtros** (escondidos atrás do botão, que mostra quantos estão ligados): busca pelo nome (sem acento conta igual), grupo, ambiente, conexão (online ou offline), compatibilidade, aplicativo disponível, automação instalada e versão instalada desta automação (ou "Sem esta automação").
- Uma linha por máquina:
  - a caixa para escolher, o ponto de conexão (verde = online), o nome, grupo e ambiente, o tipo e "inventário há…" (ou "sem inventário");
  - a classe;
  - a versão desta automação na máquina: **Pronta nesta versão**, "Instalada: vX" ou "Sem esta automação"; e, se a máquina já está numa distribuição, o link "Em distribuição: <estado>";
  - o motivo principal (o que mais pesa) ou "Atende a tudo o que a versão pede.";
  - **Ver os N requisitos** abre a lista inteira, cada um com a situação: **Impede**, **Precisa de alguém**, **O Portal instala**, **A máquina confere**, **Opcional, não tem** ou **Atende**, e o detalhe.
  - Máquina incompatível não tem caixa ativa e diz por quê: "Não dá para escolher: incompatível (requisito: detalhe)."
- A lista mostra só máquinas ativas com o Portal Biason aprovado e habilitado. Sem nenhuma: "Nenhuma máquina para distribuir".

### O que dá para fazer

- Escolher uma, várias ou todas. **Marcar as N que podem receber** marca as que estão à vista (com filtro, só as do filtro) e deixa de fora as incompatíveis.
- **Distribuir para N máquinas** (o botão principal; sem escolha, "Escolha as máquinas") abre o resumo antes de criar:
  - a versão e as máquinas escolhidas, com quantas de cada classe;
  - o que o Portal Biason vai instalar e em quais máquinas;
  - o que precisa de alguém (essas máquinas ficam como **Não atende** até alguém resolver);
  - as offline (recebem quando voltarem), as não verificadas (conferem ao receber), as que já estão prontas nesta versão (entram já prontas), as que já estão em outra distribuição e as incompatíveis que ficaram de fora;
  - o que acontece: até N máquinas (o limite do Portal todo) baixam ou preparam ao mesmo tempo; as outras esperam na fila.
- **Distribuir** (no resumo) cria a distribuição e abre a tela dela. Erro do Portal aparece na própria janela, sem fechar.
- Versão sem assinatura: a tela mostra o motivo do Portal ("Assine a versão na janela do Portal Biason antes de distribuir.").

## Distribuição (`/automations/{id}/distribuicoes/{distribuicaoId}`)

Acompanha uma distribuição: em que pé está cada máquina, o que espera e por quê.

### O que aparece

- No alto: "Distribuição de vX", quem criou e quando, o link **distribuir de novo** (volta à tela Distribuir) e a situação: **Em andamento**, **Concluída**, **Com problemas** (acabou e alguma falhou, não atende ou ficou bloqueada) ou **Cancelada**.
- **Andamento**: "X de Y máquinas prontas", uma barra com as partes prontas, em curso, na fila e com problema, a contagem por estado e o limite de máquinas ao mesmo tempo. Em andamento, "Relendo a cada 5 s"; no fim, "Terminou" (com quantos problemas).
- Uma linha por máquina, com os problemas primeiro, depois as que estão andando, as da fila e as prontas:
  - o ponto de conexão, o nome e o estado: **Na fila**, **Enviada**, **Baixando** (com a barra e a porcentagem), **Conferindo** (assinatura e pacote), **Preparando** (Python e dependências), **Pronta**, **Falhou**, **Não atende**, **Bloqueada** ou **Cancelada**;
  - por quê: "Esperando vaga: até N máquinas baixam ou preparam ao mesmo tempo.", "Esperando a máquina voltar: ela está offline.", o erro (com o código) ou, em Não atende e Bloqueada, os requisitos que faltam;
  - os horários: quando começou e terminou, ou há quanto tempo mudou;
  - **Histórico (N)**: abre a linha do tempo dos estados da máquina, com hora e detalhe.
- A tela relê a cada 5 s enquanto a distribuição está em andamento e para quando ela termina.
- Vaga: só conta máquina com o Portal Biason conectado. A que cai no meio do download libera a vaga para a próxima da fila e, quando volta, continua de onde parou.
- Se a versão sai da máquina antes de ficar pronta (alguém tirou a máquina nos destinos da versão, ou a automação ficou inativa), a linha termina como **Falhou** (`RETIRADA_DOS_DESTINOS` ou `VERSAO_INDISPONIVEL`) e libera a vaga.

### O que dá para fazer

- **Tentar de novo** (em Falhou, Não atende e Bloqueada): a máquina volta para a fila. Bloqueada é conferida de novo; se ainda for incompatível, o aviso mostra o motivo do Portal.
- **Cancelar a fila** (só em andamento e com máquina na fila): a janela diz o que acontece — as que ainda estão na fila saem dela e ficam como **Cancelada**; as já enviadas continuam: baixam, conferem e preparam até o fim.

## Publicar automação (`/automations/publicar`)

Publica uma versão no catálogo a partir do GitHub ou de uma pasta deste computador. Antes de publicar, o Portal mostra o relatório: o que entra no pacote, o que fica fora e por quê, e as pendências. Quem empacota é sempre o Portal, com o empacotador do SDK (`portal_automacoes.pacote`): as regras do que entra e do que fica fora são as mesmas pelos dois caminhos. O Agent nunca fala com o GitHub.

Entra-se por **Nova automação › Publicar do GitHub ou de uma pasta** (a primeira opção, marcada **Recomendado**) ou pela aba Técnico › **Publicar nova versão** (`?automacao={id}`: o título diz "Nova versão de X"). O alto da tela mostra os passos: Origem, Relatório, Envio (só pasta) e Publicar.

### Origem

- **GitHub**: a conexão (só as que não estão desativadas; ver Configurações › Integrações), o repositório (vem escolhido quando há um só) e a referência:
  - **Ramo** (começa no ramo padrão), **Tag** (com o commit dela) ou **Commit** (o hash inteiro, 40 caracteres; o abreviado é recusado na tela);
  - **Preparar**: o Portal baixa do GitHub aquele commit exato e monta o relatório. Sem conexão, a tela leva a Integrações.
- **Pasta local**: **Escolher a pasta** (o navegador pergunta se pode enviar os arquivos; nada sai ainda).
  - A tela manda ao Portal só a lista (caminho e tamanho de cada arquivo) e o texto das regras: `.gitignore` e `.deployignore` de qualquer pasta e, na raiz, `automation.yaml`, `.python-version` e `requirements.txt` (até 1 MB cada).
  - Pastas que nunca entram (`.git`, `.hg`, `.svn`, `.venv`, `venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.tox`, `.nox` e qualquer pasta com `pyvenv.cfg`) vão numa linha só cada, com quantos arquivos e o tamanho. O resumo diz quantos arquivos foram lidos e quantas pastas foram somadas.

### Relatório

- No alto: nome e versão do `automation.yaml`, a origem (GitHub `dono/repositório @ referência (ramo, tag ou commit) · commit abc1234`, ou a pasta), a chave e a situação: **Aguardando envio**, **Enviando**, **Pronto para publicar**, **Com pendências**, **Publicado** ou **Descartado**.
- **Resumo**: quantos arquivos entram e o tamanho, quantos ficam fora e o pacote (o começo do SHA-256; na pasta, "Depois do envio"). Se a versão já está no catálogo com o mesmo conteúdo, avisa: publicar só aponta para ela, e nada muda nas máquinas.
- **Pendências**: os erros primeiro. Cada uma com o código, onde (`arquivo:linha`), o que acontece e **Como resolver**. Erro impede publicar; aviso não.
- **Sensíveis**: o que parece ter senha ou chave (ex.: `.env`) e ficou fora pela regra de segurança.
- **Por que ficam fora**: cada motivo (Segurança, Sempre fora, Padrão do Portal, `.gitignore`, `.deployignore`, `publicacao.excluir`), com quantos arquivos, o tamanho e exemplos.
- **O que entra**: os maiores arquivos e a lista inteira (recolhida; mostra até 2000 e "e mais N"), com a regra que trouxe o arquivo de volta, quando há.

### Envio (só pasta)

- **Enviar o pacote**: o navegador monta o ZIP (sem compressão, só com os arquivos aprovados no relatório, em ordem, com data fixa: os mesmos arquivos dão sempre o mesmo ZIP), calcula o SHA-256 e manda em partes de 8 MB. A barra mostra "Já no Portal: X de Y".
  - Parte que falha (Portal fora do ar, 5xx ou 429) tenta de novo até 3 vezes, esperando 1, 2 e 4 s. Se o Portal diz que já tem outra quantidade (409), o envio continua de onde ele diz.
  - **Parar** interrompe; **Continuar o envio** retoma do que já chegou.
- Recarregou a página: o rascunho fica no endereço (`?rascunho=`). A tela mostra quanto já chegou e pede a mesma pasta de novo; com os mesmos arquivos, o ZIP sai igual e o envio continua. A tela confere a pasta antes de enviar: arquivo que falta pede a mesma pasta do relatório; arquivo que mudou de tamanho pede para começar de novo.
- No fim, o Portal confere o tamanho e o SHA-256 (diferente: zera o envio e pede de novo), abre o ZIP aceitando só os arquivos aprovados, com o tamanho do relatório, monta o pacote e refaz o relatório. A situação vira **Pronto para publicar** ou **Com pendências**.
- Limite: até 5.000 arquivos no pacote, pelos dois caminhos. Quando o relatório mostra só os primeiros 2.000, a tela busca no Portal a lista inteira do que entra antes de montar o ZIP.

### Publicar

- **Com pendências**: a tela pede para corrigir e mostra **Preparar de novo** (no GitHub, prepara de novo a mesma referência e descarta o rascunho antigo; na pasta, descarta e volta à escolha da pasta).
- **Pronto para publicar**: "Nova versão de X" (a chave já existe no catálogo) ou "Automação nova no catálogo", que pede a **Categoria**. Vindo do Técnico de uma automação e com outra chave no `automation.yaml`, a tela avisa que a versão vai para outra automação.
- **Publicar versão X**: grava a versão no catálogo (não muda depois). Deu certo: "Versão X publicada no catálogo. Falta assinar: abra o Portal Biason neste PC › Assinar versões", com **Abrir a automação** (aba Técnico). Só a versão assinada vai para as máquinas. Versão repetida com o mesmo conteúdo: "A versão X já estava no catálogo".
- **Descartar e voltar** (enquanto o rascunho está aberto): pede confirmação e diz o que acontece (o relatório e o que já foi enviado saem do Portal; nada é publicado; para publicar depois, começa-se de novo pela origem).
- O rascunho vale 24 h (`PUBLICACAO_RASCUNHO_HORAS`) sem publicar; a tela mostra até quando. Vencido ou descartado, mostra **Começar de novo**.

## Como uma automação entra no Portal

Toda automação tem um manifesto (`automation.yaml`; contrato 1.2, que aceita os 1.0 e 1.1, em `contracts/manifests/automation-manifest.schema.json`, guia em `contracts/manifests/README.md`). Todo manifesto que entra (ZIP, GitHub, pasta da máquina, nova versão) é conferido com o contrato: fora dele, a prévia mostra o campo e o motivo e a versão não entra. A mesma conferência roda antes, na máquina de quem escreve, com `portal-automacoes validar`. O `automation.id` do manifesto é a chave da automação no Portal: importar de novo um manifesto com a mesma chave acrescenta uma versão à automação que já existe. Na automação instalada numa máquina, o Portal monta o manifesto sozinho.

O caminho recomendado para automação que o Agent roda é **Publicar do GitHub ou de uma pasta** (Nova automação, a primeira opção, ou Técnico › Publicar nova versão): ver "Publicar automação". Na janela Nova automação, o ZIP e o GitHub de antes ficam embaixo, em "Importação antiga (pacote para o Agent)".

0. **Instalada numa máquina** (Nova automação > Instalada numa máquina; o caminho de quem já tem a automação pronta numa máquina, como a Integração Contábil):
   - informa-se nome, categoria, o que ela faz (opcional), como executa (usa a tela, usa o navegador ou segundo plano), a máquina (dá para cadastrar outra ali) e o tempo máximo (1 a 72 h, padrão 12);
   - **Criar e gerar o código**: o Portal cria a automação (chave tirada do nome, sem acento; nome repetido ganha `-2`), publica a versão 1.0.0 com o manifesto mínimo (`entrypoint.type: "externa"`) e gera o código de inscrição já com a máquina;
   - a tela mostra o passo a passo na máquina, cada passo com o comando inteiro e o botão **Copiar comando** (funciona também com o Portal aberto por `http://` e IP; se o navegador recusar, o comando fica selecionado para o Ctrl+C): 1. instalar ou atualizar o SDK (`pip install --upgrade --no-cache-dir`, no Python da automação: sem cache porque a URL é sempre a mesma; sem `--force-reinstall`, que subiria todas as dependências e quebraria as da automação), 2. inscrever (`portal-automacoes inscrever ...` com o código, na pasta da automação; marca "Feito" quando a máquina se inscreve; com o comando de início no `automation.yaml`, o SDK 0.9.1 segue direto para o `trabalhar` na mesma janela, com o teste de conexão, e `--nao-trabalhar` só inscreve; o `--portal` é o endereço que a outra máquina alcança: com o Portal aberto por `localhost`, o Portal manda junto com o código o IP desta máquina na rede, com a mesma porta, e sem rede a tela avisa para trocar o localhost), 3. deixar trabalhando (`portal-automacoes trabalhar ...`: quando a inscrição foi rodada na pasta com o `automation.yaml`, o SDK 0.8.0 manda como a automação inicia, tirado do `entrypoint` ou de `direto.comando`, e o comando já vem completo, com a origem escrita embaixo; sem o arquivo, é completado pelo campo "Como a automação é iniciada"; na mesma inscrição, já aprovada, o SDK manda também as entradas (`parametros`) e o item (`itens`) do arquivo, e o `trabalhar` manda de novo sempre que começa: os campos do Executar aparecem sem cadastro manual). Os passos ficam à vista até a máquina conectar; o botão **Ir para a automação** fica preso ao rodapé da janela. Embaixo, a lista do que falta, conferida sozinha a cada poucos segundos: **Máquina inscrita** (entra aprovada, pelo código), **Conectada** (último sinal e a versão do SDK), **Entradas e cadastros** (o que ela pede e quantos itens há no cadastro; as entradas vêm do `automation.yaml` e o cadastro do comando em `direto.cadastro`, que o SDK roda na máquina e cuja lista, com o Portal ainda sem itens, entra direto no cadastro; sem `direto.cadastro`, a tela sugere importar na aba Itens) e **Teste de conexão** (o `trabalhar`, ao ligar, confere que o Portal responde, que o programa da automação existe na máquina, que o Python dela acha o módulo do `python -m`, e o que deu a leitura do `automation.yaml` e do cadastro; com problema, o passo fica vermelho com o que falhou e o que fazer). Máquina com SDK anterior ao 0.9.0 (que não manda as entradas nem faz o teste): o passo mostra o aviso e o comando para atualizar. Com tudo certo, a lista diz "Pronta para executar", com o link da página da automação e a última execução, se houver;
   - o que ela pede para executar, o que é um item e a tabela de itens ela manda ao se conectar. Com o Portal ainda sem nenhum item, essa primeira tabela entra direto no cadastro (sem erro de validação); depois, diferença vira prévia na aba Itens.
1. **Enviar pacote ZIP** (Nova automação > Importação antiga > Enviar pacote ZIP): o ZIP deve ter o `automation.yaml` na raiz ou dentro de uma única pasta. O Portal valida o manifesto e empacota; mostra nome, chave, versão, runtime, tamanho, SHA-256, erros e se a versão já foi importada (nesse caso o pacote não é guardado de novo: o da versão que já existe não muda). Se válido, preenche-se o mesmo formulário do Editar e clica-se **Criar automação**. **Cancelar** descarta o envio. A prévia expira em 30 minutos.
2. **Importar do GitHub** (Nova automação > Importação antiga > Importar do GitHub): conectar a conta (GitHub App), escolher o repositório, o branch e **Carregar projetos**. O Portal lê o `automation-workspace.yaml` da raiz e lista os `automation.yaml` encontrados, marcando inválidos, já importados e chaves repetidas. Escolhe-se um, **Configurar automação** e **Criar automação**. Depois, pushes no repositório marcam "há versão nova" na origem (webhook do GitHub), e **Verificar atualização** confere na hora.
3. **Nova versão na aba Técnico**: manifesto colado e pacote enviado à parte, depois Validar e Publicar.
4. **Automação externa (modo direto) com manifesto próprio**: manifesto com `entrypoint.type: "externa"`. Publica sem pacote nem runtime do Portal; a automação já está instalada na máquina e fala com o Portal pelo SDK Python (`sdk/python/`, pacote `portal_automacoes`). A máquina se inscreve com um código de uso único gerado em Máquinas; com a máquina escolhida no código, entra aprovada, senão é aprovada lá. Ao conectar, ela manda os campos e a tabela de itens, que aparecem nas abas Entradas e Itens. O caminho 0 faz o mesmo sem escrever o manifesto.

Na criação pelo ZIP ou GitHub, a categoria é obrigatória. A primeira versão já entra publicada se a versão de runtime pedida estiver publicada; senão (e nas versões seguintes), fica para publicar na aba Técnico.

## Quem pode

- **Ver** (`automacoes.ver`, que dá `automation.read`): abre a lista e as páginas. A lista e a página mostram só automações das categorias em que a pessoa pode ver (pelos times dela ou permissões próprias).
- **Gerenciar** (`automacoes.gerenciar`, que dá `automation.create`, `automation.update`, `automation.publish` e `automation.block`): mostra Nova automação, Editar, Arquivar e Restaurar na lista; libera importar (ZIP e GitHub) e as Exceções de acesso.
- Publicar automação: `automacoes.gerenciar` (a tela, o botão Publicar nova versão do Técnico e todas as rotas de `/publicacao/rascunhos`; sem ela, a tela diz "Só quem gerencia automações publica"). As conexões do GitHub pedem a mesma permissão.
- Instalada numa máquina: criar pede "criar" na categoria escolhida; gerar o código e a lista de ligação pedem `maquinas.gerenciar` (sem ela, a automação é criada e a tela avisa que o código não saiu).
- Conferências do backend por automação:
  - editar, arquivar e restaurar: "editar" na categoria (`automation.update`);
  - executar (botão Executar e itens): ação **Executar** na automação; o botão do cartão depende também do Painel (`painel.ver`);
  - ver itens e entradas: **Executar** ou **Editar itens**; os atributos dos itens, editar, importar e aprovar o cadastro da automação: **Editar itens**;
  - Arquivos: **Ver telas e logs**;
  - Acesso da automação: `automacoes.gerenciar`;
  - "Onde roda": `maquinas.gerenciar`; Segredos que usa: `segredos.ver` / `segredos.gerenciar`.
- Na aba Técnico, as ações de versão (Nova versão, Pacote, Validar, Publicar, Depreciar, Bloquear) aparecem para quem abre a aba e, no backend, só exigem login.
- **Distribuir** e a **Distribuição**: quem gerencia máquinas (`maquinas.gerenciar`) **e** publica versões da automação (ação "aprovar" na categoria; `pode_publicar` em `GET /publicacao/automacoes/{id}`). O botão Distribuir do Técnico só aparece com as duas; sem `maquinas.gerenciar`, as telas dizem quem pode. O backend confere as duas em cada rota.
- **Assinar e publicar**: quem publica versões da automação (ação "aprovar" na categoria, `automation.publish`, que vem com `automacoes.gerenciar`). Com o Key Vault, também a conta Microsoft de publicação (`PUBLICACAO_OID_DO_PUBLICADOR`), no locatário do Portal; a permissão é conferida de novo na volta da Microsoft. Neste PC, também quem tem a chave de conteúdo e a senha dela (fora do Portal). O selo da assinatura aparece para quem vê a automação.
- O botão Restaurar da página e o Executar do cabeçalho aparecem para todos; o backend confere ao clicar.
- Admin vê e faz tudo.

## Por dentro

- Tela:
  - Lista: `frontend/src/app/(dashboard)/automations/page.tsx`, `frontend/src/components/automations/automations-manager.tsx`, `automation-card.tsx`, `automation-form.tsx`, `new-automation-dialog.tsx`, `nova-instalada.tsx`, `zip-import-flow.tsx`, `github-import-flow.tsx`, `frontend/src/lib/automation-config.ts`
  - Página: `frontend/src/app/(dashboard)/automations/[id]/page.tsx`, `frontend/src/components/automacao/automacao-view.tsx`, `executar-automacao.tsx`, `arquivos-da-automacao.tsx`, `tecnico-da-automacao.tsx`, `ligacao-da-automacao.tsx`, `frontend/src/components/automations/automation-versions-panel.tsx`, `assinar-versao.tsx`, `frontend/src/lib/publicacao.ts`
  - Itens: `frontend/src/app/(dashboard)/automations/[id]/itens/page.tsx`, `frontend/src/components/itens/itens-da-automacao.tsx`, `proposta-da-automacao.tsx`
  - Entradas: `frontend/src/components/campos/editor-de-campos.tsx`, `campo-de-entrada.tsx`, `frontend/src/lib/campos.ts`
  - Acesso: `frontend/src/app/(dashboard)/automations/[id]/acessos/page.tsx`, `frontend/src/components/acessos/acessos-da-automacao.tsx`
  - Distribuir e Distribuição: `frontend/src/app/(dashboard)/automations/[id]/versoes/[versaoId]/distribuir/page.tsx`, `frontend/src/app/(dashboard)/automations/[id]/distribuicoes/[distribuicaoId]/page.tsx`, `frontend/src/components/distribuicao/distribuir-versao.tsx` (prévia, filtros, escolha e resumo), `acompanhar-distribuicao.tsx` (andamento, tentar de novo, cancelar a fila), `distribuicoes-da-versao.tsx`, `motivos.tsx`, `frontend/src/lib/distribuicao.ts` (tipos, chamadas, filtros, resumo da escolha, ordem e "por quê"), classes e estados em `frontend/src/lib/status.ts`
  - Publicar: `frontend/src/app/(dashboard)/automations/publicar/page.tsx`, `frontend/src/components/publicar/publicar-automacao.tsx`, `origem-github.tsx`, `origem-pasta.tsx`, `relatorio-do-rascunho.tsx`, `envio-do-pacote.tsx`, `acao-do-rascunho.tsx`, `frontend/src/lib/publicar.ts` (lista da pasta, partes do envio), `frontend/src/lib/zip-sem-compressao.ts` (ZIP sem compressão, CRC-32, SHA-256), situações em `frontend/src/lib/status.ts`
- API (principais):
  - `GET /automations`, `GET /automations/{id}` — lista e uma automação.
  - `PUT /automations/{id}` — editar; `DELETE /automations/{id}` — arquivar; `POST /automations/{id}/restaurar`.
  - `POST /automations/instalada` — Nova automação > Instalada numa máquina (`{nome, categoria_id, descricao?, modo, tempo_maximo_horas?}`; 422 com a mensagem); depois `POST /maquinas` (máquina nova), `POST /automations/{id}/instancias-diretas/codigos` com `{maquina_id}`.
  - `GET /automations/{id}/instancias-diretas` (com `declarada_em`, `declaracao {parametros, item, cadastro, tabela}`, `verificada_em` e `verificacao {ok, itens [{nome, ok, detalhe}], versao_sdk}`), `GET /automations/{id}/formulario`, `GET /automations/{id}/itens?limite=1`, `GET .../itens/proposta`, `GET /historico?automacao=&limite=1` — a lista de ligação.
  - `PUT /automations/{id}/worker-preferences`; `POST /schedules`, `PUT /schedules/{id}`, `DELETE /schedules/{id}` — o gatilho do Editar.
  - `GET /painel`, `GET /painel/recentes`, `GET /painel/executaveis`, `GET /fila`, `GET /historico?automacao=` — rodando, fila, última execução, quem executa e histórico.
  - `POST /automations/import/upload`, `POST /automations/import/{staging_id}/confirm`, `DELETE /automations/import/{staging_id}` — importação por ZIP (e confirmação da do GitHub).
  - `GET /integrations/github`, `POST /integrations/github/connect`, `GET /integrations/github/{id}/repositories`, `.../branches`, `POST .../discover`, `POST /integrations/github/{id}/import` — importação do GitHub.
  - Publicar automação:
    - `POST /publicacao/rascunhos/github` `{conexao_id, dono, repositorio, referencia, tipo: ramo|tag|commit}` — `201` com o rascunho e o relatório (o Portal baixa o commit exato); `GET /integrations/github/{id}/repositories`, `.../{dono}/{repositorio}/branches` e `.../tags` (`[{nome, commit}]`) — as escolhas da origem.
    - `POST /publicacao/rascunhos/pasta` `{pasta, arquivos: [{caminho, tamanho, quantos?}], textos: {caminho: texto}}` — `201` com o relatório pela lista; `relatorio.incluidos.lista` é o que o navegador põe no ZIP.
    - `GET /publicacao/rascunhos/{id}/arquivos` — a lista inteira do que entra (o relatório mostra no máximo 2.000); a tela busca quando a do relatório vem cortada.
    - `POST /publicacao/rascunhos/{id}/envio` `{tamanho, sha256}` — começa ou retoma; `envio.recebido` diz de onde continuar.
    - `PUT /publicacao/rascunhos/{id}/envio?inicio=N` (corpo: a parte do ZIP, `application/octet-stream`, até 16 MB; a tela manda 8 MB) — `{recebido}`; fora de ordem: `409` `{detail, recebido}`.
    - `POST /publicacao/rascunhos/{id}/envio/concluir` — confere tamanho e SHA-256, abre o ZIP e refaz o relatório.
    - `POST /publicacao/rascunhos/{id}/publicar` `{category_id?}` — `{automation_version_id, automation_id, ja_existia}`; sem a categoria da automação nova: `422`; não pronto ou pacote mudado: `409`.
    - `GET /publicacao/rascunhos/{id}` (abrir de novo pelo endereço) e `DELETE /publicacao/rascunhos/{id}` (descartar, `204`).
    - `GET /automations/{id}` e `GET /automations/{id}/sources` (vindo do Técnico), `GET /categories` (categoria da automação nova).
  - `GET /automations/{id}/formulario`, `PUT /automations/{id}/formulario` — entradas.
  - `GET|POST /automations/{id}/itens`, `PUT /automations/{id}/itens/{chave}`, `POST .../itens/importar/previa`, `POST .../itens/importar`, `GET|DELETE .../itens/proposta`, `POST .../itens/proposta/aprovar`, `POST .../itens/pedir-execucao` — itens e Executar.
  - `GET /automations/{id}/arquivos`, `GET /automations/{id}/arquivos/{arquivo}/baixar` — arquivos.
  - `GET /automations/{id}/sources`, `POST /automations/{id}:sync`, `GET|POST /automations/{id}/versions`, `POST /automation-versions/{id}/validate|publish|deprecate|block`, `POST /automation-versions/{id}/package-uploads`, `PUT /package-uploads/{id}/bytes`, `POST /package-uploads/{id}/complete|abort` — versões e pacote.
  - `GET /webhooks?automacao=`, `GET /schedules`, `GET /instancias-diretas`, `GET /segredos/da-automacao/{id}`, `POST|DELETE /segredos/da-automacao/{id}/{segredo}` — blocos do Técnico.
  - Publicação assinada:
    - `GET /publicacao/automacoes/{id}` (ver a automação) — `{configurada, assinar_no_pc, raiz_criada, declaracao_valida, declaracao_codigo, pode_publicar, versoes: {<id>: {estado, pode_assinar, assinada_em, key_id, hash_do_manifesto}}}`; `estado`: `aguardando`, `assinada`, `sem_assinatura` ou `nao_se_aplica`; `assinar_no_pc`: raiz criada e declaração válida com chave de conteúdo (não depende do Key Vault).
    - `POST /publicacao/versoes/{id}/pedido` — monta o manifesto do pacote guardado (com a `entrada`, de `entrypoint` e `execution.mode` do `automation.yaml`) e grava o pedido (hash fixo, 10 min, uso único): `201` com o que vai ser assinado (`pedido`, `tipo`, `chave`, `versao`, `versao_minima`, `commit`, `pacote {sha256, tamanho}`, `arquivos`, `entrada`, `hash_do_manifesto`, `chave_do_cofre`, `chaves_declaradas`, `declaracao`, `expira_em`, `manifesto`). Recusas `{erro, codigo?}`: `409` já assinada, raiz não criada (`RAIZ_INVALIDA`), declaração que não vale (ou sem chave de conteúdo) ou arquivo do pacote diferente do registrado; `422` sem pacote (modo direto), bloqueada/depreciada, não publicável ou entrada que o Agent não roda (`browser-playwright`, `automation.yaml` sem `entrypoint.path`/`module`); `403` sem permissão.
    - `POST /publicacao/versoes/{id}/pedido-no-pc` — o mesmo pedido para assinar neste PC, sem o Key Vault (vale 24 h), com as mesmas recusas; o `201` traz também `documento` (o `pedido-de-assinatura.json`, `contracts/release/v1/pedido-de-assinatura.schema.json`), que a tela baixa.
    - `POST /publicacao/versoes/{id}/assinatura` (multipart `arquivo`, até 64 KB; mesma permissão do pedido) — o `manifesto-assinado.json` feito no PC: confere a raiz do repositório, a declaração vigente, a chave de papel `conteudo`, a assinatura, o manifesto igual ao de um pedido aberto desta versão e o pacote guardado (tamanho, SHA-256 e cada arquivo); grava como o caminho do Key Vault (envelope, assinatura no pacote, pedido assinado, `publicacao.versao_assinada` com `origem: pc`, publica a versão). `201` `{situacao: "assinada", automation_id, versao_id, key_id, hash_do_manifesto}`. Recusa `422` `{erro, codigo, motivo}` (`publicacao.assinatura_recusada` na auditoria; o pedido continua aberto): `motivo` `envelope_invalido` com o `codigo` do contrato (`MANIFESTO_INVALIDO`, `CHAVE_DESCONHECIDA`, `PAPEL_ERRADO`, `ASSINATURA_INVALIDA`, `ABAIXO_DO_PISO`), `raiz_nao_criada` (`RAIZ_INVALIDA`), `declaracao_invalida` (o código da declaração), `pedido_invalido` (`PEDIDO_INVALIDO`: nenhum pedido aberto desta versão com esse manifesto, vencido ou já usado), `versao_mudou` (`VERSAO_MUDOU`, ou `TAMANHO_DIFERENTE`/`HASH_DIFERENTE` do pacote guardado), `nao_publicavel` (`NAO_PUBLICAVEL`); `413` acima de 64 KB; `403` sem permissão.
    - `POST /publicacao/versoes/{id}/assinar` `{pedido}` — `{url}` (Microsoft, `prompt=login`, escopo do Key Vault, PKCE) e o cookie do pedido (`HttpOnly; Secure; SameSite=Lax`, só no caminho do retorno). Pedido de outra versão ou pessoa: `404`; já usado: `409`; vencido: `410`.
    - `GET /publicacao/microsoft/retorno` — a volta da Microsoft: confere o fluxo, o locatário, a conta do publicador e a permissão, assina no Key Vault, confere a assinatura com a chave declarada e só então grava; redireciona para `/automations/{id}#tecnico&assinatura=assinada&versao=<id>` ou `#tecnico&assinatura=recusada&motivo=<motivo>[&codigo=<código>]&versao=<id>`.
    - Com a publicação do Key Vault desligada no `.env`, `pedido`, `assinar` e o retorno da Microsoft respondem 404; com `assinar_no_pc`, a tela usa `pedido-no-pc` e `assinatura`; sem os dois, fica o **Publicar** de antes.
  - `GET /automations/{id}/itens/destinos` — lista de máquinas elegíveis (`id`, `nome`), para quem pode executar a automação. O pedido envia `maquina_id` quando a pessoa escolhe uma máquina.
  - `GET|PUT /publicacao/versoes/{id}/destinos` — destinos e andamento do preparo. O PUT aceita `{maquinas, revisado}` e atualiza os destinos da versão assinada. Os mesmos campos opcionais na rota de assinatura online vinculam os destinos após a reautenticação e a publicação.
  - Distribuição (`maquinas.gerenciar` e publicar versões da automação):
    - `GET /distribuicoes/previa?versao_id=` — `{versao {id, automation_id, automacao, chave, versao, assinada, modo, python}, limite_simultaneas, maquinas [{id, nome, grupo, ambiente, tipo, online, classe, motivos [{requisito, situacao, detalhe}], inventario_em, versao_instalada, pronta_nesta_versao, automacoes_instaladas, componentes_achados, em_distribuicao}], resumo {total, por_classe}}`; versão sem assinatura: `409` com a mensagem.
    - `POST /distribuicoes` `{versao_id, maquinas: [id...], confirmado: true}` — `201` com a distribuição; a tela vai para ela. Sem `confirmado`: `422`.
    - `GET /distribuicoes?versao_id=&automation_id=` — as recentes (`{id, versao, criada_por, criada_em, situacao, contagem}`); a tela Distribuir relê a cada 15 s.
    - `GET /distribuicoes/{id}` — `{..., situacao, contagem, limite_simultaneas, maquinas [{maquina_id, nome, online, classe_na_previa, estado, progresso, motivos, erro_codigo, erro, historico [{estado, em, detalhe}], atualizado_em, iniciado_em, terminado_em}]}`; relida a cada 5 s em andamento.
    - `POST /distribuicoes/{id}/maquinas/{maquina_id}/tentar-de-novo` — sem corpo; só em `falhou`, `nao_atende` e `bloqueada` (bloqueada ainda incompatível: `409` com o motivo).
    - `POST /distribuicoes/{id}/cancelar` — as `na_fila` viram `cancelada`; as já enviadas seguem. Volta a distribuição e o `relatorio` (`canceladas`, `seguem`, `mensagem`).
    - `GET /publicacao/automacoes/{id}` (`pode_publicar` e o estado da assinatura) — o botão Distribuir do Técnico.
  - `GET|PUT /automations/{id}/acessos` — exceções de acesso.
- Regras no backend:
  - `backend/modules/fleet/domain/compatibilidade.py` (as seis classes e a situação de cada requisito), `backend/modules/fleet/domain/deteccao.py` (como o inventário mostra que um componente está na máquina), `backend/modules/fleet/domain/requisitos.py`, `backend/modules/fleet/domain/distribuicao.py` (estados e situação da distribuição), `backend/modules/fleet/application/distribuicoes.py` (prévia, criar, tentar de novo, cancelar), `backend/modules/fleet/infrastructure/distribuicoes.py` (a fila com o limite: quem sai da fila e é enviada) e `backend/modules/fleet/api/distribuicoes.py` (rotas e quem pode)
  - `backend/modules/catalog/domain/componentes.py` (os componentes e as regras que o inventário confere; ver [runtimes.md](runtimes.md))
  - `backend/modules/catalog/api/routes.py`, `backend/modules/catalog/application/use_cases/automations.py`, `versions.py`, `packages.py` (catálogo, versões, publicação)
  - `backend/modules/catalog/api/publicacao.py`, `backend/modules/catalog/application/publicacao.py`, `backend/modules/catalog/domain/publicacao.py`, `backend/modules/catalog/infrastructure/publicacao/` (publicação assinada: pedido, entrada, assinatura no Azure Key Vault por REST ou recebida do PC, envelope; `contracts/release/v1`)
  - `tools/publicacao/publicacao.py` (`assinar-automacao`: assinar no PC com a chave de conteúdo)
  - `backend/modules/access/application/reautenticacao_microsoft.py` (o login Microsoft de novo da publicação)
  - `backend/gateway/agent_gateway/tentativas.py` (o pacote só sai para o Agent com a publicação válida pela cadeia)
  - `backend/modules/catalog/api/imports.py`, `api/github_integrations.py`, `application/use_cases/imports.py`, `infrastructure/import_packaging.py` (importação)
  - `backend/modules/catalog/infrastructure/rascunhos.py`, `backend/modules/catalog/api/rascunhos.py` (Publicar automação: rascunho, relatório, envio em partes, publicar) e `sdk/python/portal_automacoes/pacote.py` (o empacotador único: as regras do que entra e do que fica fora, e o pacote)
  - `backend/modules/catalog/infrastructure/github_conexao.py` (conexões do GitHub por token, usadas na origem GitHub)
  - `backend/modules/catalog/domain/manifest.py` (manifesto)
  - `backend/modules/catalog/api/itens.py`, `domain/itens.py` (itens e o pedido de execução)
  - `backend/modules/catalog/api/formulario.py`, `domain/formulario.py` (entradas; listas de registros com `estrutura`)
  - `backend/modules/catalog/application/listas.py` (acrescentar à lista de um item, usado pelas ações das Pendências)
  - `backend/modules/storage/api/arquivos_da_automacao.py` (arquivos)
  - `backend/modules/access/api/concessoes.py`, `application/concessoes.py`, `domain/concessao.py` (acesso por automação)
  - `backend/modules/fleet/api/instancias_diretas.py` (máquinas do modo direto)
  - `backend/modules/orchestration/triggers/api/webhooks.py` (`/webhooks/github`, aviso de versão nova)
- Testes de tela da distribuição: `frontend/e2e/distribuicao.spec.ts` (prévia com as seis classes, filtros, marcar todas, resumo e `POST`; `409` sem assinatura; releitura a cada 5 s; tentar de novo e cancelar a fila).
