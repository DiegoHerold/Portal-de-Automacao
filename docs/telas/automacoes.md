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
  - botões **Executar** ou **Restaurar** (nas arquivadas), e os ícones **Editar**, **Arquivar** e **Apagar** para quem gerencia (nas arquivadas, só **Apagar**).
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
- **Apagar** (lixeira, também nas arquivadas): **definitivo**. A janela diz o que acontece antes de chamar o Portal; com execução rodando (ou já entregue a uma máquina), o Portal recusa e a janela mostra o motivo.
  - a automação sai do Catálogo **e** das Arquivadas, e não tem Restaurar; a página dela passa a dar "não encontrada";
  - o que esperava na fila (e job perdido esperando decisão) é cancelado;
  - agendamentos são arquivados, webhooks desligados e as instâncias diretas revogadas (sessões cortadas na hora; códigos de inscrição ainda não usados deixam de valer); como fica arquivada por baixo, sai também da distribuição para as máquinas;
  - o histórico das execuções e a auditoria continuam guardados, com o nome;
  - a chave fica livre: publicar a mesma automação de novo cria uma automação **nova**, sem o histórico da apagada (diferente de arquivada, que publicar traz de volta).
- **Nova automação**: ver "Como uma automação entra no Portal".

## Página da automação (`/automations/{id}`)

### Cabeçalho

Nome, link para o Catálogo, "Rodando agora (N)" ou "Parada", quantos estão na fila, a descrição e o botão **Executar** (desabilitado se arquivada). Automação arquivada mostra um aviso com o botão **Restaurar**.

As abas ficam no endereço (`#geral`, `#itens`, `#campos`, `#configuracao`, `#requisitos`, `#arquivos`, `#historico`, `#tecnico`), então dá para mandar o link de uma aba. A volta da assinatura chega como `#tecnico&assinatura=...`: vale a aba (a primeira parte), e o resto a tela lê e tira do endereço.

### Janela Executar

- Se a automação tem itens (os do manifesto ou, sem eles, os que ela declarou no `automation.yaml`; o pedido exige de 1 a 2000): lista dos itens **ativos** com busca, **Marcar todos / os achados**, **Limpar** e **Incluir as filiais de cada matriz escolhida** (marcado por padrão; a filial aparece como "vai com a matriz"). O botão mostra quantos vão: "Executar 12 empresa(s)".
- **Informações do pedido**: os campos de entrada da automação (aba Entradas), já com os valores padrão. Campo com erro fica marcado com o motivo.
- **Máquina (opcional)**, no fim e fechada: o pedido vai à máquina configurada para a automação. **Escolher outra** abre a lista das máquinas elegíveis (considera a configuração e a publicação da automação), só para mandar este pedido a uma delas. O início depende da disponibilidade da máquina e da admissão pelo Agent. Pela Janela da Máquina, a máquina já vem definida e o campo não aparece. Veja os [pacotes de teste do Agent](../../agent/exemplos/README.md).
- O Portal confere tudo antes de pôr na fila: automação arquivada ou inativa é recusada; precisa haver versão publicada; de 1 a 2000 itens (automação sem itens roda sem escolher nada); parâmetros até 64 KB; e, no modo agente, os valores obrigatórios da aba Requisitos (faltando, `422` "Faltam valores para executar: …", com o que falta).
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

### Aba Configuração

Os valores que a automação lê em cada máquina (os campos de `configuracao` do `automation.yaml` da versão publicada mais nova; nunca segredo).

- **Geral**: um campo por item, pelo tipo (texto, texto longo, número, inteiro, sim/não, data, mês/ano, lista, e-mail, pasta, JSON), com o obrigatório marcado, a ajuda e o padrão como dica. Campo sem valor usa o padrão. Obrigatório sem valor nem padrão aparece em "Falta preencher".
- **Por máquina**: as máquinas que têm alguma versão da automação ou valores próprios. Cada uma mostra o que usa (o próprio, o geral ou o padrão); **Mudar nesta máquina** abre só os campos e **Usar o geral em tudo** tira os valores próprios.
- Salvar manda a mudança às máquinas afetadas, que refazem a configuração, os testes de prontidão e o registro da versão.
- Sem versão publicada: "Nenhuma versão publicada"; versão sem campos: "Esta versão não pede configuração". Quem não pode editar só vê.

### Aba Requisitos

As variáveis de ambiente e os segredos que a versão publicada mais nova usa. O Portal acha tudo no pacote ao preparar a publicação (análise `biason-requisitos/1` do SDK: `os.environ`/`os.getenv`, `.env.example`, `a.segredo(...)` e as variáveis que um segredo alimenta). A pessoa não digita nome de variável: só preenche os valores.

- **De onde vem cada valor** (contrato 1.3, ADR-071): as variáveis declaradas no `ambiente` do `automation.yaml`, com o tipo, obrigatória ou opcional, sensível e a fonte atual. A pessoa só escolhe a fonte e clica **Aplicar**: **Digitar o valor** (vai ao segredo próprio), **Usar o padrão** (quando declarado; o Portal entrega o padrão, nada fica guardado) ou **Campo de um segredo** (um segredo que já existe no cofre, escolhido na lista com os campos dele, ou uma chave nova, que nasce no primeiro valor do cartão dele; o segredo é ligado à automação, nunca copiado). Variável de escopo `maquina` mostra "Digitar (um valor por máquina)" e se preenche em **Por máquina**. Variável obrigatória declarada não pode ir para "Fora da execução" (`422`). Trocar a fonte muda a marca do ambiente: as máquinas refazem os testes, sem publicar de novo.
- **Situação**: "Tudo preenchido: a automação pode executar." ou **Falta preencher** com as variáveis e os segredos sem valor (e o motivo: não existe, desativado, não ligado, vencido ou falta valor).
- **Variáveis da automação**: um campo por variável (o nome é o rótulo, com a descrição do `.env.example`), obrigatório ou opcional. Os valores ficam num segredo próprio da automação (`ambiente.<chave>`, criado no primeiro Salvar); variável sensível (senha, token, chave) é campo oculto.
- **Acesso \<segredo\>** (ex.: Dominio): os campos do segredo que a automação pede, com a variável que cada um vira ("vira DOMINIO_DB_PASSWORD"). Campo oculto é de senha: vazio mantém o valor guardado ("guardado (digite para trocar)"). Segredo opcional tem **Não usar**. O valor digitado é conferido pelo tipo e pela `validacao` do `automation.yaml` (inteiro, número com mínimo e máximo, e-mail, endereço, sim/não, JSON, opções, tamanho, expressão); fora disso, `422` com a mensagem. Campo com padrão mostra "usa o padrão" quando vazio; campo de escopo `maquina` no cartão geral diz "um valor por máquina".
- **Salvar** em cada cartão manda só o que mudou. Salvar um cartão não apaga o que se digitou em outro.
- **Novidades** (numa versão nova): "Em relação à vX, só isto é novo: …" (variável nova, que ficou obrigatória ou sensível, ou que vem de outro segredo). O resto continua com os valores e as escolhas de antes.
- **Variáveis de ambiente** (o formulário, no alto): uma linha por valor que a automação recebe (as variáveis e os campos dos segredos em uso), com obrigatória/opcional, sensível, com valor/falta, onde fica guardado (cofre da automação ou o segredo) e o campo para digitar (sensível oculto, com o olho para mostrar). **Arraste o arquivo .env** (ou **Escolher arquivo** / **Colar o conteúdo**): o arquivo é lido no navegador e preenche os campos na hora, com o resumo do que foi lido (preenchidas, novas, valor por máquina, que usam o padrão, linhas fora do formato `NOME=valor`); as que a versão não declara aparecem em **Novas no .env**, marcadas para incluir, com o valor e "sensível". **Salvar** grava tudo de uma vez pelo mesmo caminho do preencher (as novas viram variáveis acrescentadas). Em cada linha, **Guardar num segredo** (ou **Trocar**): um segredo que já existe, com o campo, ou **Novo segredo** (chave sugerida pelo nome da variável), que nasce no primeiro valor salvo; **Voltar ao cofre da automação** desfaz.
- **Mais opções**, fechado: De onde vem cada valor, Variáveis acrescentadas e Fora da execução.
- **Variáveis acrescentadas**: as que o pacote não declara, mas a automação lê do ambiente. **Incluir** com o nome (letras, números e sublinhado), sensível (sugerido pelo nome) e obrigatória ou opcional; depois, **Tornar opcional/obrigatória** e tirar. O valor se preenche em Variáveis da automação. Aparece também quando a versão não declara nada.
- **Fora da execução (N)**, fechado: o que aparece no projeto mas a execução não usa (só no exemplo, como as `OPENADAPT_*`, ou marcado como não usar), com **Usar**.
- **Por máquina**: cada máquina que recebeu a automação, **Pronta** ou o que falta, e **Valor só nesta máquina**: os mesmos cartões, com "usa o geral" no campo sem valor próprio. O valor da máquina (`<segredo>.maquina.<id>`) vale por cima do geral, campo a campo. Variável de escopo `maquina` só vale com o valor da própria máquina (o geral não serve): enquanto falta, a máquina mostra o que falta e o Executar nela é recusado.
- **Avisos para quem mantém a automação**, fechado: o que a análise estranhou (segredo pedido e não declarado no `automation.yaml`, sensível lido direto do ambiente).
- Salvou: as máquinas afetadas recebem uma revisão nova do estado desejado e refazem os testes de prontidão com os valores novos (o estado desejado leva só os nomes e a marca, nunca valor).
- O Portal Biason da máquina pede os valores ao Portal na hora dos testes e da execução e entrega só ao processo da automação, como variáveis de ambiente: nunca em disco, em log ou na linha de comando, e os sensíveis viram `***` nos logs e no resultado dos testes. Faltando obrigatório, a máquina fica **Aguardando configuração** e o Executar é recusado.
- Versão publicada antes da análise: "Publique a versão de novo (o mesmo pacote serve)". Sem nada a preencher: "Esta versão não usa variáveis de ambiente nem segredos". Quem não pode editar vê os valores dos campos visíveis e "guardado" nos ocultos.

### Aba Dados

Onde ficam os dados que a automação guarda entre execuções (ADR-071, `contracts/dados/v1/`), a partir da `persistencia` do `automation.yaml` da versão mais nova. O Portal guarda só o registro (conjunto, máquinas, operações, backups): banco, dumps e backups ficam nas máquinas, nunca no Portal.

- Versão sem persistência (ou contrato anterior ao 1.3): "Esta automação não guarda dados entre execuções".
- **Banco de dados da automação** (preparação inicial, ADR-073; enquanto a principal não tem os dados): a máquina que fica com os dados (entre as que têm o Portal Biason aprovado, mesmo antes de a versão chegar) e como preparar: **Banco novo, ou adotar o que já está na máquina**, **Importar os dados**, o foco do quadro (15/12/2026, ADR-075): a lista dos arquivos que a automação guarda (`persistencia.arquivos`) e um lugar para soltar ou escolher **um ou mais de uma vez**, cada um indo para o declarado de mesmo nome (arquivo de outro nome fica de fora, com aviso); **Enviar e salvar** empacota num `.zip` com os caminhos declarados, sobe e já salva a escolha; o banco que não vier fica o da máquina, ou nasce vazio (SDK 0.13.1). Banco novo e backup ficam em **Outras formas de preparar**. O envio sobe em partes de 8 MB com a barra e retoma se a rede cair; o Portal guarda cifrado, confere o tamanho e o SHA-256, a máquina baixa, confere e restaura, e o Portal apaga o arquivo depois de restaurado ou em 24 h sem uso; ou **Já está na máquina**: o caminho na máquina ou numa pasta de rede que a conta que executa alcança. A tela mostra o formato pelo nome do arquivo e se combina com a tecnologia declarada, e o Agent confere tamanho e integridade antes de restaurar) ou **Restaurar um backup** registrado. Com o `empresas.db` entre os bancos, quando a máquina termina de restaurar, o Portal põe também as empresas no cadastro de itens (ADR-076: o mesmo Importar da aba Itens, gravando novas e alteradas sem apagar nenhuma), e o andamento diz quantas entraram ("Já aparecem no Executar") ou por que não entraram, com o link para a aba Itens. Com os dados já prontos, o quadro lembra que as empresas do Executar ficam na aba Itens. **Salvar a escolha**: o quadro diz por que ainda não começou ("Esperando: …": a versão ainda instalando e em que etapa, a máquina desconectada, outra operação nos dados aberta, que se cancela na aba Dados) e tem **Tentar agora**, que confere de novo sem enviar o dump outra vez e apaga uma recusa guardada. Quando a versão fica instalada (parada na etapa de configuração esperando os dados), ou quando termina a operação que a segurava, o Portal inicia a operação de sempre, a escolha some e o quadro mostra os passos reais. Importar por aqui substitui: antes do restaurar vai um backup de proteção do que houver na máquina (pulado se ela não tem dados). Recusada pelo que já existe (por exemplo, dados na pasta), a escolha fica com o motivo. **Trocar** e **Desfazer a escolha**. Com os dados já preparados (uma atualização), não há escolha: nada é restaurado sozinho, e importar por cima só pelas ações da máquina, com backup de proteção antes. Banco externo: só a explicação (os dados ficam no servidor do banco).
- **Pendências** (o que falta: definir a principal, principal desconectada, validação que falhou, estrutura para migrar) ou "Dados prontos".
- **Resumo**: o conjunto e a tecnologia, a principal (conectada ou não), a estrutura dos dados e a que a versão pede (compatível, precisa migrar, incompatível, ainda não lida) e o começo da identidade gravada dentro dos dados.
- **Máquinas**: cada máquina que recebeu a automação com o papel (**Principal**, **Usa o banco da principal**, **Cópia independente**, **Antiga principal**), desconectada, bloqueada (transferência, migração, transferida), a última validação e a estrutura. A primeira máquina vira a principal; as outras, cópia independente com identidade própria. A automação executa só na principal (ou em quem usa o banco dela): a cópia guarda os dados, mas não recebe execuções, e o Executar escolhendo uma cópia é recusado com o motivo. Ações: **Tornar principal** (sem principal ainda), trocar entre cópia e usar o banco da principal (quando a persistência permite), **Importar dados** (na principal: os bancos escolhidos ou arrastados na tela, como na etapa Dados, ou o caminho de um dump que já está na máquina; substitui por padrão, com backup de proteção antes; restaurado o dump enviado, as empresas do `empresas.db` entram no cadastro e a operação mostra quantas), **Preparar os dados** (banco vazio, adotar o que já está na máquina, ou importar os bancos), **Validar**, **Backup**, **Migrar a estrutura** (quando a versão pede), **Receber cópia** e **Transferir a principal para cá**. Cada ação abre uma confirmação que diz o que vai acontecer.
- **Operações**: as últimas, com os passos (máquina de origem, de destino e do Portal), o estado de cada um e **Cancelar** enquanto andam (roda a recuperação: desbloqueia a origem e apaga os temporários; a origem nunca é apagada). Relê a cada 4 s com operação aberta.
- **Backups**: **Backup automático** (a cada N horas, guardar N dias, testar a restauração) e a lista com data, máquina, tamanho, estrutura e "restauração testada", com **Testar** e **Restaurar** (antes, um backup de proteção).
- Executar com dados bloqueados, sem principal, com a principal desconectada ou com estrutura incompatível é recusado (`422` com o motivo) e o Agent recusa a oferta (`DADOS_BLOQUEADOS`, `DADOS_INDISPONIVEIS`).

### Aba Arquivos

O que a automação entregou (planilhas, TXT, o resultado de cada lote), do mais novo ao mais antigo, 50 por vez, com busca por parte do nome ou pelo código exato do item e **Carregar mais**. Só entram arquivos na situação "disponível". Cada arquivo mostra o item (ou "do lote"), quando e o tamanho, e o botão **Baixar**. As imagens dos passos não entram aqui. Cada download vai para a auditoria.

### Aba Histórico

Todas as execuções desta automação, 30 por vez, com **Carregar mais**. Cada linha leva à execução.

### Aba Técnico

- **Versões e publicação**: a origem do pacote (GitHub `dono/repositório @ branch`, upload de um ZIP ou "cadastrada à mão") e a lista de versões, com situação e runtime.
  - **Publicar nova versão** (para quem gerencia automações): abre Publicar automação já com esta automação (`/automations/publicar?automacao={id}`); com origem GitHub, a conexão, o repositório e o ramo dela já vêm escolhidos e, num repositório com várias automações, a dela já vem marcada. Ver "Publicar automação".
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
    - **No Portal** (com a chave de conteúdo cifrada no servidor, `PUBLICACAO_PASTA_DA_CHAVE`, e aceita pela declaração vigente; tem precedência sobre o PC): a janela mostra o mesmo pedido e o hash, e pede só a **Senha da chave de conteúdo**. **Assinar no Portal** assina exatamente o pedido mostrado; a senha some do campo depois de cada tentativa. Senha errada: "Senha incorreta" (5 em 15 minutos bloqueiam por 15 minutos); recusa da versão: o motivo aparece na janela e nada é gravado.
    - **Sem o Key Vault, neste PC** (pedido vale 24 h), três passos na janela: **1. Baixar pedido** (`pedido-de-assinatura.json`), **2. Assinar neste PC** (o comando `python tools\publicacao\publicacao.py assinar-automacao --pedido pedido-de-assinatura.json --saida manifesto-assinado.json`, que mostra o mesmo hash e pede SIM e a senha da chave de conteúdo; `tools/publicacao/README.md`) e **3. Enviar assinatura** (escolher o `manifesto-assinado.json`). O Portal confere a cadeia inteira antes de gravar: deu certo, o aviso "Versão assinada e publicada" e a janela fecha; recusado, o motivo aparece no alto da janela ("O manifesto assinado enviado não confere. Nada foi gravado." com o porquê, pedido vencido ou já usado, a versão mudou), nada é gravado e o pedido continua aberto para enviar de novo.
  - Sem a raiz de confiança criada, a lista avisa "A raiz de confiança ainda não foi criada: nenhuma versão pode ser assinada." A situação da publicação fica em Configurações › Publicação.
  - **Assinar e enviar para máquinas**: com o Key Vault configurado, quem pode publicar e gerenciar máquinas escolhe um ou mais Agents aprovados na janela de assinatura. A janela mostra a origem disponível, a entrada, o manifesto e os hashes. Depois de revisar, confirme os destinos e reautentique-se na Microsoft. O Portal valida o ZIP e confere os bytes com o manifesto antes de assinar e vincular a versão aos destinos. A conferência estrutural não substitui a revisão do código e da origem.
  - **Distribuir** (botão principal da versão publicada e assinada, para quem gerencia máquinas e publica versões desta automação): abre a tela Distribuir, que mostra o que cada máquina tem e o que falta antes de mandar a versão. Ver "Distribuir uma versão".
  - **Enviar e acompanhar**: em versão já publicada e assinada, adiciona ou retira destinos e mostra **Aguardando Agent**, **Preparando ambiente**, **Pronta** ou **Falha no preparo**. Cada Agent baixa e confere o pacote. Para Python, baixa também a versão assinada indicada no pacote e monta o ambiente virtual com as wheels locais. Quando ficar pronta, use **Executar** para pedir a execução.
  - Clicar numa versão abre o detalhe: Resumo, Pacote, Validação (erros com campo, valor recebido e esperado), Origem e Técnico (JSON).
- **Ligação na máquina** (só automação direta e só para quem gerencia máquinas): a mesma lista da Nova automação > Instalada numa máquina (máquina inscrita, conectada, se apresentou, primeiro teste), conferida sozinha. A contagem total do Portal e a quantidade enviada na última declaração da máquina aparecem como informações distintas. Durante a consulta ou em caso de erro, a tela indica o estado da contagem. Sem nenhuma máquina inscrita, escolhe-se a máquina e **Gerar código** mostra os comandos para a máquina.
- **Como roda**: tipo (executor), prioridade padrão, tempo limite e tentativas extras; e **Onde roda**: as máquinas inscritas para esta automação no modo direto, com versão, último sinal e situação (Aprovada, Esperando aprovação, Em quarentena, Revogada). Só quem gerencia máquinas vê essa lista, e é aqui que decide cada instância (desde 10/12/2026 a seção saiu da tela Máquinas): **Aprovar** (pendente ou em quarentena, escolhendo a máquina ativa), **Quarentena** (aprovada: deixa de receber jobs até ser aprovada de novo) e **Revogar** (definitivo; para voltar, a automação se inscreve de novo). Link "Gerenciar em Máquinas".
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
  Se uma máquina entrou noutra distribuição desta versão enquanto a tela estava aberta (`MAQUINA_EM_DISTRIBUICAO`), o
  aviso traz **Acompanhar a distribuição aberta**, que leva à tela dela.
- Versão sem assinatura: a tela mostra o motivo do Portal ("Assine a versão na janela do Portal Biason antes de distribuir.").

## Distribuição (`/automations/{id}/distribuicoes/{distribuicaoId}`)

Acompanha uma distribuição: em que pé está cada máquina, o que espera e por quê.

### O que aparece

- No alto: "Distribuição de vX", quem criou e quando, o link **distribuir de novo** (volta à tela Distribuir) e a situação: **Em andamento**, **Concluída**, **Com problemas** (acabou e alguma falhou, não atende ou ficou bloqueada) ou **Cancelada**.
- **Andamento**: "X de Y máquinas prontas", uma barra e o resumo: **Concluídas**, **Em andamento**, **Aguardando intervenção** (aguardando configuração ou não atende), **Falharam** (falhou ou bloqueada) e **Na fila**, com as offline e as canceladas numa nota e o limite de máquinas ao mesmo tempo. Em andamento, "Relendo a cada 5 s"; no fim, "Terminou" (com quantos problemas).
- Uma linha por máquina, com os problemas primeiro, depois as que estão andando, as da fila e as prontas:
  - o ponto de conexão, o nome, o estado — **Na fila**, **Enviada**, **Baixando** (com a barra e a porcentagem), **Conferindo** (assinatura e pacote), **Preparando** (Python e dependências), **Testando** (testes de prontidão), **Aguardando configuração**, **Pronta**, **Falhou**, **Não atende**, **Bloqueada** ou **Cancelada** — e a etapa da implantação em que a máquina está;
  - por quê: "Esperando vaga: até N máquinas baixam ou preparam ao mesmo tempo.", "Esperando a máquina voltar: ela está offline.", o erro (com o código; `READINESS_FAILED` = reprovada nos testes de prontidão), em Não atende e Bloqueada os requisitos que faltam, e em Aguardando configuração os campos sem valor com o link **Abrir a configuração**, ou os segredos sem valor com o link **Abrir os requisitos**; em Falhou, o que aconteceu (do catálogo de erros, com o detalhe da máquina e o código) e **O que fazer**, com quem resolve;
  - os horários: quando começou e terminou, ou há quanto tempo mudou;
  - **Histórico (N)**: abre a linha do tempo dos estados da máquina, com hora e detalhe.
  - **Implantação**: o relatório que o Agent manda, com as dez etapas na ordem — Diagnóstico, Download, Integridade, Ambiente, Pré-instalação, Dependências, Configuração, Testes, Registro e Disponível — e, antes delas, "Aguardando agente" enquanto a máquina não mandou relatório. Cada etapa mostra a situação (pendente, em andamento, concluída, reaproveitada, falhou, aguardando ou pulada), a duração, o detalhe, o código do erro e **O que fazer**; o download mostra bytes, velocidade e tentativas. Os testes de prontidão aparecem item a item (obrigatório ou não, aprovado, reprovado ou não verificável, esperado e obtido); sem testes, o motivo (a versão fica disponível, mas não conta como aprovada). Só há barra quando a máquina manda o número.
- A tela relê a cada 5 s enquanto a distribuição está em andamento e para quando ela termina.
- Vaga: só conta máquina com o Portal Biason conectado. A que cai no meio do download libera a vaga para a próxima da fila e, quando volta, continua de onde parou.
- Se a versão sai da máquina antes de ficar pronta (alguém tirou a máquina nos destinos da versão, ou a automação ficou inativa), a linha termina como **Falhou** (`RETIRADA_DOS_DESTINOS` ou `VERSAO_INDISPONIVEL`) e libera a vaga.

### O que dá para fazer

- **Tentar de novo** (em Falhou, Não atende e Bloqueada): a máquina volta para a fila. Aguardando configuração não tem o botão: salvar a configuração faz a máquina continuar. Bloqueada é conferida de novo; se ainda for incompatível, o aviso mostra o motivo do Portal.
- **Cancelar a fila** (só em andamento e com máquina na fila): a janela diz o que acontece — as que ainda estão na fila saem dela e ficam como **Cancelada**; as já enviadas continuam: baixam, conferem e preparam até o fim.

## Publicar automação (`/automations/publicar`)

Publica uma versão no catálogo a partir do GitHub ou de uma pasta deste computador. Antes de publicar, o Portal mostra o relatório: o que entra no pacote, o que fica fora e por quê, e as pendências. Quem empacota é sempre o Portal, com o empacotador do SDK (`portal_automacoes.pacote`): as regras do que entra e do que fica fora são as mesmas pelos dois caminhos. O Agent nunca fala com o GitHub.

Entra-se por **Nova automação › Do GitHub** (a primeira opção, marcada **Recomendado**) ou **De uma pasta deste PC** (`?origem=pasta`), ou pela aba Técnico › **Publicar nova versão** (`?automacao={id}`: o título diz "Nova versão de X"). O alto da tela mostra os passos (12/12/2026): no GitHub, **Repositório** (com onde o assistente está: Conexão, Projeto, Ramo, Automações) e **Análise**; na pasta, Origem, Relatório e Envio; depois (15/12/2026): **ENV e segredos**, **Dados** (só quando a versão declara persistência) e **Assinar e instalar**. A Revisão saiu: o resumo do que falta fica no alto de Assinar e instalar.

A versão entra no catálogo ao fim da Análise (ainda sem ir às máquinas: só depois de assinada e distribuída), porque as variáveis, os segredos e os dados são da automação e ficam no Portal. ENV e segredos, Dados e Assinar e instalar trabalham sobre a **versão em configuração** (15/12/2026): a mais nova que ainda pode ir às máquinas, publicada ou aguardando assinatura; as abas Requisitos, Configuração e Dados usam a mesma. Endereço de uma versão que ficou para trás (substituída ou com outra mais nova) não para: a tela diz qual é a versão em configuração e oferece **Seguir com a versão Y**. Daí em diante o endereço é `?automacao={id}&publicada={versão}&etapa={env|dados|implantacao}` (o antigo `etapa=revisao` abre Assinar e instalar): os passos já liberados são clicáveis, os botões do passo anterior e do seguinte ficam **no alto** (ao lado de "Versão X publicada no catálogo. Passo N de M") e no pé, e recarregar ou voltar depois abre o mesmo passo com o que já foi configurado.

- **ENV e segredos**: a aba Requisitos inteira (preencher, importar `.env`, acrescentar variáveis, fontes, por máquina).
- **Dados**: o quadro Banco de dados da automação da aba Dados (máquina e preparação; o dump se escolhe ou arrasta ali mesmo; depois, os passos reais).
- **Assinar e instalar**: no alto, o que falta (variáveis e segredos; dados), cada linha com **Resolver**, que leva ao passo. Depois:
  1. **Assinar**: **Assinar a vX** (a senha da chave de conteúdo do Portal). Sem declaração de chaves válida (servidor novo), quem administra vê antes **Enviar a declaração** ali mesmo (o arquivo assinado pela raiz, `POST /publicacao/declaracao`); um `declaracao*.json` deixado na pasta da chave ou em `local/` (e nas pastas logo abaixo) do servidor é recebido sozinho quando a etapa consulta a assinatura, e aí a tela nem pede (`PUBLICACAO_PROCURAR_DECLARACAO_LOCAL`). Sem chave no Portal, quem administra vê **Instalar a chave** ali mesmo: o arquivo `chave-conteudo-privada.pem` (cifrado) e a senha dele; o Portal confere a senha e a declaração de chaves e guarda a chave (a senha não fica gravada). Quem não administra vê o pedido para um administrador instalar.
  2. **Enviar e preparar nas máquinas**, liberado depois da assinatura: a escolha das máquinas e, criada a distribuição, o acompanhamento de cada uma (download, ambiente, variáveis e segredos, dados e testes de prontidão). Recarregar retoma a distribuição mais nova desta versão.
  3. **Pronta para executar**: as máquinas que passaram nos testes de prontidão e **Executar agora** (o formulário de executar da automação).

### Origem: GitHub (o assistente)

Como o "Importar do GitHub" de antes, um passo de cada vez, na própria tela. A seta no alto de cada passo volta ao anterior.

- **Conexão**: só as que não estão desativadas (ver Configurações › Integrações). Com uma só, ou vindo do Técnico (a da automação), segue sozinho. Sem nenhuma, a tela leva a Integrações.
- **Repositório**: a lista para clicar, com a marca "privado"; acima de 8, uma busca. Com um só, ou vindo do Técnico (o da automação), segue sozinho.
- **Ramo**: começa no ramo da automação (vindo do Técnico) ou no padrão. Vindo do Técnico, com o repositório e o ramo da automação, a busca das automações roda sozinha (15/12/2026): a tela vai direto para Automações ou, com uma só, para a conferência. **Usar uma tag ou um commit** troca para **Tag** (com o commit dela) ou **Commit** (o hash inteiro, 40 caracteres; o abreviado é recusado na tela). **Procurar automações**: o Portal lê o commit mais novo do ramo (ou o da tag, ou o commit) e acha cada `automation.yaml`, sem baixar o repositório.
- **Automações**: quase sempre o repositório tem uma só, na raiz.
  - Uma só, sem erro: não há o que escolher, e a tela vai direto para a conferência.
  - Várias: uma caixa por automação, com o nome, `chave · vX · pasta <pasta ou "raiz do repositório">`, "Já no catálogo: X" ou "Apagada do catálogo — publicar traz de volta" e, em vermelho, o erro (essa não se escolhe). Vindo do Técnico, a da automação já vem marcada. **Conferir N automações**.
  - Nenhuma: "Nenhum automation.yaml neste commit", o texto para a IA criar a automação (ver "Texto para a IA") e **Procurar de novo**.
  - Repositório grande demais ou com mais de 50 automações: a tela avisa que pode haver outra fora da lista.
- **Conferência**: um rascunho para cada automação escolhida, um de cada vez ("Conferindo 2 de 3: X…"), todos do mesmo commit, o lido em Automações. Uma que não deu para conferir não impede as outras: o motivo aparece no alto do relatório.

### Origem: pasta deste PC

- **Escolher a pasta** (o navegador pergunta se pode enviar os arquivos; nada sai ainda).
  - A tela manda ao Portal só a lista (caminho e tamanho de cada arquivo) e o texto das regras: `.gitignore` e `.deployignore` de qualquer pasta e, na raiz, `automation.yaml`, `.python-version` e `requirements.txt` (até 1 MB cada).
  - Pastas que nunca entram (`.git`, `.hg`, `.svn`, `.venv`, `venv`, `node_modules`, `__pycache__`, `.pytest_cache`, `.mypy_cache`, `.ruff_cache`, `.tox`, `.nox` e qualquer pasta com `pyvenv.cfg`) vão numa linha só cada, com quantos arquivos e o tamanho. O resumo diz quantos arquivos foram lidos e quantas pastas foram somadas.

### Relatório

- Várias automações do mesmo repositório: no alto, uma troca com o nome e a situação de cada uma; embaixo, o relatório da escolhida. O endereço guarda todas (`?rascunho=<atual>&lote=<ids>`): recarregou, a tela abre as mesmas, na mesma escolha.
- No alto do relatório: nome e versão do `automation.yaml`, a origem (GitHub `dono/repositório @ referência (ramo, tag ou commit) · commit abc1234`, com `· pasta X` quando a automação não está na raiz, ou a pasta deste PC), a chave e a situação: **Aguardando envio**, **Enviando**, **Pronto para publicar**, **Com pendências**, **Publicado** ou **Descartado**.
- **Resumo**: quantos arquivos entram e o tamanho, quantos ficam fora e o pacote (o começo do SHA-256; na pasta, "Depois do envio"). Se a versão já está no catálogo com o mesmo conteúdo, avisa: publicar só aponta para ela, e nada muda nas máquinas.
- **Pendências**: os erros primeiro. Cada uma com o código, onde (`arquivo:linha`), o que acontece e **Como resolver**. Erro impede publicar; aviso não.
- **Sensíveis**: o que parece ter senha ou chave (ex.: `.env`) e ficou fora pela regra de segurança.
- **Dependências** (automação Python com `requirements.txt`): cada biblioteca com a versão, de onde veio (**PyPI**, **SDK do Portal** ou **Do repositório**), o tamanho e o começo do SHA-256; **Acrescentada** marca a que entrou por ser pedida por outra.
  - No `requirements.txt` basta `nome==versão` em cada linha (faixa como `>=6`, URL ou opção do pip é erro). O Portal busca no PyPI a wheel de cada uma para Windows 64 bits e o Python do `.python-version`, confere o SHA-256 com o publicado (e com o `--hash` da linha, quando há) e lê o que cada uma pede: a que falta entra na versão mais nova aceita, com aviso para fixar. Wheel só para Linux, versão retirada ou conflito entre versões é erro.
  - O `portal-automacoes-sdk` não está no PyPI: a wheel sai do SDK do próprio Portal, na versão dele (outra versão na linha é erro).
- O pacote leva também `.portal/automacao.json`, o `automation.yaml` já lido pelo Portal, para o Portal Biason da máquina saber os campos de configuração e se há testes de prontidão (ele não lê YAML). Fica nos arquivos assinados, com hash. Se o projeto trouxer um arquivo com esse nome, ele é trocado, com o aviso `DESCRICAO_SUBSTITUIDA`.
  - O pacote leva as wheels em `wheels/` e o `requirements.txt` reescrito com o hash de cada uma; o do repositório não muda. As wheels baixadas ficam guardadas no Portal pelo hash: preparar de novo não baixa outra vez.
- **Por que ficam fora**: cada motivo (Segurança, Sempre fora, Padrão do Portal, `.gitignore`, `.deployignore`, `publicacao.excluir`), com quantos arquivos, o tamanho e exemplos.
- **O que entra**: os maiores arquivos e a lista inteira (recolhida; mostra até 2000 e "e mais N"), com a regra que trouxe o arquivo de volta, quando há.

### Texto para a IA

- No fim do relatório, quando há alguma pendência (erro ou aviso), o cartão **Texto para corrigir com a IA**: o texto pronto, só para ler, e **Copiar** (vira "Copiado"; se o navegador recusar, o texto fica selecionado para o Ctrl+C). Com pendências, o cartão ao lado leva até ele.
- O texto leva:
  - o contexto: nome, chave e versão da automação, o repositório, o ramo ou a tag com o commit curto e a pasta (ou a raiz); na pasta deste PC, a pasta;
  - todas as pendências numeradas, os erros primeiro: `[ERRO]` ou `[AVISO]`, o código, `arquivo:linha`, o que acontece, o impacto e como resolver;
  - como corrigir: seguir o padrão do Portal (a skill `portal-automacao`, se a IA tiver), corrigir os erros e os avisos que fizerem sentido, explicando os que ficarem; nunca pôr senha, token ou dado de cliente no repositório (os segredos vêm do Portal); testes sem operação real e irreversível;
  - antes de terminar: `portal-automacoes validar` na pasta da automação até não sobrar erro e, se ela declara testes de prontidão, `portal-automacoes prontidao`; com a versão já no catálogo, subir o `version` do `automation.yaml` (com a sugestão, ex.: 1.2.0 → 1.2.1);
  - para fechar: commit e push no mesmo ramo (na tag, no ramo de onde ela saiu) e um resumo do que mudou.
- Embaixo: "Depois do push, clique em Preparar de novo.", com o botão.
- Sem nenhum `automation.yaml` no commit, o texto pede para levar o repositório ao padrão: criar o `automation.yaml` e a estrutura padrão com a skill, validar, commit e push no mesmo ramo. Depois, **Procurar de novo**.

### Envio (só pasta)

- **Enviar o pacote**: o navegador monta o ZIP (sem compressão, só com os arquivos aprovados no relatório, em ordem, com data fixa: os mesmos arquivos dão sempre o mesmo ZIP), calcula o SHA-256 e manda em partes de 8 MB. A barra mostra "Já no Portal: X de Y".
  - Parte que falha (Portal fora do ar, 5xx ou 429) tenta de novo até 3 vezes, esperando 1, 2 e 4 s. Se o Portal diz que já tem outra quantidade (409), o envio continua de onde ele diz.
  - **Parar** interrompe; **Continuar o envio** retoma do que já chegou.
- Recarregou a página: o rascunho fica no endereço (`?rascunho=`). A tela mostra quanto já chegou e pede a mesma pasta de novo; com os mesmos arquivos, o ZIP sai igual e o envio continua. A tela confere a pasta antes de enviar: arquivo que falta pede a mesma pasta do relatório; arquivo que mudou de tamanho pede para começar de novo.
- No fim, o Portal confere o tamanho e o SHA-256 (diferente: zera o envio e pede de novo), abre o ZIP aceitando só os arquivos aprovados, com o tamanho do relatório, monta o pacote e refaz o relatório. A situação vira **Pronto para publicar** ou **Com pendências**.
- Limite: até 5.000 arquivos no pacote, pelos dois caminhos. Quando o relatório mostra só os primeiros 2.000, a tela busca no Portal a lista inteira do que entra antes de montar o ZIP.

### Publicar

- **Com pendências**: a tela pede para corrigir e mostra **Preparar de novo** (no GitHub, prepara de novo a mesma referência e a mesma pasta, sem fixar o commit: o Portal lê o commit mais novo, o do push; o rascunho antigo é descartado e o novo fica no lugar dele; na pasta, descarta e volta à escolha da pasta).
- **Pronto para publicar**: "Nova versão de X" (a chave já existe no catálogo) ou "Automação nova no catálogo", que pede a **Categoria**. Vindo do Técnico de uma automação e com outra chave no `automation.yaml`, a tela avisa que a versão vai para outra automação.
- **O que a máquina vai precisar** (no relatório, depois das pendências; Agent 0.5.0): o resumo da análise do projeto feita pelo SDK (`relatorio.requisitos`, `biason-requisitos/1`): o Python exato e quantas dependências, os segredos com os campos (opcional quando é o caso), as variáveis que a execução lê (as que vêm de um segredo aparecem como "vêm dos segredos acima"; as que só ferramentas de desenvolvimento leem ficam fora), a configuração, os programas e os acessos, e os avisos e erros da análise (segredo lido e não declarado, Python sem versão exata...). Os valores se preenchem no passo seguinte, ENV e segredos (a aba Requisitos). Sem nada a preencher: "Nada para preencher". Se a análise falhar, a tela diz que os requisitos se ajustam depois na aba Requisitos.
- **Automação apagada do catálogo** (aviso `AUTOMACAO_APAGADA`): a tela avisa que publicar traz a automação de volta ao catálogo, com o histórico e os itens dela.
- **Publicar versão X**: grava a versão no catálogo. Versão repetida com o mesmo conteúdo: **Continuar com a versão X** segue dela, com o que já foi configurado.
- **Mesmo número, outro conteúdo** (15/12/2026): se nada usou a versão ainda (sem assinatura, envio a máquina, preparo, agenda ou execução), o aviso `VERSAO_SERA_SUBSTITUIDA` explica que o conteúdo novo toma o lugar dela e o botão vira **Publicar no lugar da versão X**: a anterior fica no histórico bloqueada como `X+substituida.<id>` (auditoria `automation_version.replaced`) e ENV, segredos, dados e configuração continuam. Se a versão já foi assinada, enviada, executada, agendada, bloqueada ou depreciada, é erro `VERSAO_JA_PUBLICADA`, com o motivo e o próximo número sugerido (ex.: "mude o version no automation.yaml para 1.0.1"); só aí o texto para a IA pede para subir o número. Com várias automações, cada uma se publica pelo próprio relatório; a publicada fica **Publicado** na troca do alto e as outras continuam abertas.
- **Depois de publicar**: "Versão X publicada no catálogo" e os passos ENV e segredos, Dados e Assinar e instalar (ver acima). Na assinatura: **Assinar a vX** abre a prévia e pede a senha da chave de conteúdo do Portal; com o Key Vault configurado como alternativa, **Assinar com a Microsoft**; quando disponível, **Assinar neste PC**. A tela distingue falta de permissão, versão indisponível, erro ao consultar a API, chave do servidor e declaração de confiança. Enquanto a versão pode ser assinada, a situação é conferida a cada 5 s; assinada, mostra a data e para de consultar. Antes da assinatura, o envio diz "Fica liberado depois da assinatura."; quem não gerencia máquinas vê o motivo.
  - No pé, **Abrir a automação** (aba Técnico) e **Publicar outra**.
- **Descartar e voltar** (enquanto o rascunho está aberto): pede confirmação e diz o que acontece (o relatório e o que já foi enviado saem do Portal; nada é publicado; para publicar depois, começa-se de novo pela origem). Com várias automações, só a descartada sai da troca.
- O rascunho vale 24 h (`PUBLICACAO_RASCUNHO_HORAS`) sem publicar; a tela mostra até quando. Vencido ou descartado, mostra **Começar de novo**.

## Como uma automação entra no Portal

Toda automação tem um manifesto (`automation.yaml`; contrato 1.2, que aceita os 1.0 e 1.1, em `contracts/manifests/automation-manifest.schema.json`, guia em `contracts/manifests/README.md`). Todo manifesto que entra (ZIP, GitHub, pasta da máquina, nova versão) é conferido com o contrato: fora dele, a prévia mostra o campo e o motivo e a versão não entra. A mesma conferência roda antes, na máquina de quem escreve, com `portal-automacoes validar`. O `automation.id` do manifesto é a chave da automação no Portal: importar de novo um manifesto com a mesma chave acrescenta uma versão à automação que já existe. Na automação instalada numa máquina, o Portal monta o manifesto sozinho.

O caminho recomendado para automação que o Agent roda é **Publicar automação**: na janela Nova automação, **Do GitHub** (a primeira opção, marcada **Recomendado**) ou **De uma pasta deste PC**, ou Técnico › Publicar nova versão. Ver "Publicar automação". O GitHub tem um caminho só (o "Importar do GitHub" de antes saiu). Quem já tem um pacote ZIP pronto usa o link "Enviar pacote ZIP", no pé da janela.

0. **Instalada numa máquina** (Nova automação > Instalada numa máquina; o caminho de quem já tem a automação pronta numa máquina, como a Integração Contábil):
   - informa-se nome, categoria, o que ela faz (opcional), como executa (usa a tela, usa o navegador ou segundo plano), a máquina (dá para cadastrar outra ali) e o tempo máximo (1 a 72 h, padrão 12);
   - **Criar e gerar o código**: o Portal cria a automação (chave tirada do nome, sem acento; nome repetido ganha `-2`), publica a versão 1.0.0 com o manifesto mínimo (`entrypoint.type: "externa"`) e gera o código de inscrição já com a máquina;
   - a tela mostra o passo a passo na máquina, cada passo com o comando inteiro e o botão **Copiar comando** (funciona também com o Portal aberto por `http://` e IP; se o navegador recusar, o comando fica selecionado para o Ctrl+C): 1. instalar ou atualizar o SDK (`pip install --upgrade --no-cache-dir`, no Python da automação: sem cache porque a URL é sempre a mesma; sem `--force-reinstall`, que subiria todas as dependências e quebraria as da automação), 2. inscrever (`portal-automacoes inscrever ...` com o código, na pasta da automação; marca "Feito" quando a máquina se inscreve; com o comando de início no `automation.yaml`, o SDK 0.9.1 segue direto para o `trabalhar` na mesma janela, com o teste de conexão, e `--nao-trabalhar` só inscreve; o `--portal` é o endereço que a outra máquina alcança: com o Portal aberto por `localhost`, o Portal manda junto com o código o IP desta máquina na rede, com a mesma porta, e sem rede a tela avisa para trocar o localhost), 3. deixar trabalhando (`portal-automacoes trabalhar ...`: quando a inscrição foi rodada na pasta com o `automation.yaml`, o SDK 0.8.0 manda como a automação inicia, tirado do `entrypoint` ou de `direto.comando`, e o comando já vem completo, com a origem escrita embaixo; sem o arquivo, é completado pelo campo "Como a automação é iniciada"; na mesma inscrição, já aprovada, o SDK manda também as entradas (`parametros`) e o item (`itens`) do arquivo, e o `trabalhar` manda de novo sempre que começa: os campos do Executar aparecem sem cadastro manual). Os passos ficam à vista até a máquina conectar; o botão **Ir para a automação** fica preso ao rodapé da janela. Embaixo, a lista do que falta, conferida sozinha a cada poucos segundos: **Máquina inscrita** (entra aprovada, pelo código), **Conectada** (último sinal e a versão do SDK), **Entradas e cadastros** (o que ela pede e quantos itens há no cadastro; as entradas vêm do `automation.yaml` e o cadastro do comando em `direto.cadastro`, que o SDK roda na máquina e cuja lista, com o Portal ainda sem itens, entra direto no cadastro; sem `direto.cadastro`, a tela sugere importar na aba Itens) e **Teste de conexão** (o `trabalhar`, ao ligar, confere que o Portal responde, que o programa da automação existe na máquina, que o Python dela acha o módulo do `python -m`, e o que deu a leitura do `automation.yaml` e do cadastro; com problema, o passo fica vermelho com o que falhou e o que fazer). Máquina com SDK anterior ao 0.9.0 (que não manda as entradas nem faz o teste): o passo mostra o aviso e o comando para atualizar. Com tudo certo, a lista diz "Pronta para executar", com o link da página da automação e a última execução, se houver;
   - o que ela pede para executar, o que é um item e a tabela de itens ela manda ao se conectar. Com o Portal ainda sem nenhum item, essa primeira tabela entra direto no cadastro (sem erro de validação); depois, diferença vira prévia na aba Itens.
1. **Enviar pacote ZIP** (Nova automação › o link "Enviar pacote ZIP", no pé da janela): o ZIP deve ter o `automation.yaml` na raiz ou dentro de uma única pasta. O Portal valida o manifesto e empacota; mostra nome, chave, versão, runtime, tamanho, SHA-256, erros e se a versão já foi importada (nesse caso o pacote não é guardado de novo: o da versão que já existe não muda). Se válido, preenche-se o mesmo formulário do Editar e clica-se **Criar automação**. **Cancelar** descarta o envio. A prévia expira em 30 minutos.
2. **Do GitHub** (Nova automação › Do GitHub): é o assistente de "Publicar automação" (conexão, repositório, ramo, as automações do commit, o relatório de cada uma e publicar). Depois, pushes no repositório marcam "há versão nova" na origem (webhook do GitHub), e **Verificar atualização** confere na hora.
3. **Nova versão na aba Técnico**: manifesto colado e pacote enviado à parte, depois Validar e Publicar.
4. **Automação externa (modo direto) com manifesto próprio**: manifesto com `entrypoint.type: "externa"`. Publica sem pacote nem runtime do Portal; a automação já está instalada na máquina e fala com o Portal pelo SDK Python (`sdk/python/`, pacote `portal_automacoes`). A máquina se inscreve com um código de uso único gerado em Máquinas; com a máquina escolhida no código, entra aprovada, senão é aprovada lá. Ao conectar, ela manda os campos e a tabela de itens, que aparecem nas abas Entradas e Itens. O caminho 0 faz o mesmo sem escrever o manifesto.

Na criação pelo ZIP ou por Publicar automação, a categoria é obrigatória. Pelo ZIP, a primeira versão já entra publicada se a versão de runtime pedida estiver publicada; senão (e nas versões seguintes), fica para publicar na aba Técnico.

## Quem pode

- **Ver** (`automacoes.ver`, que dá `automation.read`): abre a lista e as páginas. A lista e a página mostram só automações das categorias em que a pessoa pode ver (pelos times dela ou permissões próprias).
- **Gerenciar** (`automacoes.gerenciar`, que dá `automation.create`, `automation.update`, `automation.publish` e `automation.block`): mostra Nova automação, Editar, Arquivar, Restaurar e Apagar na lista; libera publicar (GitHub ou pasta), enviar o ZIP e as Exceções de acesso.
- Publicar automação: `automacoes.gerenciar` (a tela, o botão Publicar nova versão do Técnico e todas as rotas de `/publicacao/rascunhos`; sem ela, a tela diz "Só quem gerencia automações publica"). As conexões do GitHub pedem a mesma permissão.
- Instalada numa máquina: criar pede "criar" na categoria escolhida; gerar o código e a lista de ligação pedem `maquinas.gerenciar` (sem ela, a automação é criada e a tela avisa que o código não saiu).
- Conferências do backend por automação:
  - editar, arquivar, restaurar e apagar: "editar" na categoria (`automation.update`);
  - executar (botão Executar e itens): ação **Executar** na automação; o botão do cartão depende também do Painel (`painel.ver`);
  - ver itens e entradas: **Executar** ou **Editar itens**; os atributos dos itens, editar, importar e aprovar o cadastro da automação: **Editar itens**;
  - Arquivos: **Ver telas e logs**;
  - Acesso da automação: `automacoes.gerenciar`;
  - "Onde roda" (ver e decidir as instâncias diretas): `maquinas.gerenciar`; Segredos que usa: `segredos.ver` / `segredos.gerenciar`.
- Na aba Técnico, as ações de versão (Nova versão, Pacote, Validar, Publicar, Depreciar, Bloquear) aparecem para quem abre a aba e, no backend, só exigem login.
- **Configuração**: vê quem vê a automação; edita quem distribui (`maquinas.gerenciar` **e** publicar versões da automação), conferido também no backend.
- **Requisitos**: vê quem vê a automação (valor só dos campos visíveis); preenche quem publica versões da automação **e** gerencia segredos (`segredos.gerenciar`), conferido também no backend.
- **Dados**: vê quem vê a automação; faz as operações, troca os papéis e o backup automático quem publica versões da automação (`can_approve`), conferido também no backend (`pode_mudar` na resposta).
- **Distribuir** e a **Distribuição**: quem gerencia máquinas (`maquinas.gerenciar`) **e** publica versões da automação (ação "aprovar" na categoria; `pode_publicar` em `GET /publicacao/automacoes/{id}`). O botão Distribuir do Técnico só aparece com as duas; sem `maquinas.gerenciar`, as telas dizem quem pode. O backend confere as duas em cada rota.
- **Assinar e publicar**: quem publica versões da automação (ação "aprovar" na categoria, `automation.publish`, que vem com `automacoes.gerenciar`). Com o Key Vault, também a conta Microsoft de publicação (`PUBLICACAO_OID_DO_PUBLICADOR`), no locatário do Portal; a permissão é conferida de novo na volta da Microsoft. Neste PC, também quem tem a chave de conteúdo e a senha dela (fora do Portal). O selo da assinatura aparece para quem vê a automação.
- O botão Restaurar da página e o Executar do cabeçalho aparecem para todos; o backend confere ao clicar.
- Admin vê e faz tudo.

## Por dentro

- Tela:
  - Lista: `frontend/src/app/(dashboard)/automations/page.tsx`, `frontend/src/components/automations/automations-manager.tsx`, `automation-card.tsx`, `automation-form.tsx`, `new-automation-dialog.tsx`, `nova-instalada.tsx`, `zip-import-flow.tsx`, `frontend/src/lib/automation-config.ts`
  - Página: `frontend/src/app/(dashboard)/automations/[id]/page.tsx`, `frontend/src/components/automacao/automacao-view.tsx`, `executar-automacao.tsx`, `arquivos-da-automacao.tsx`, `tecnico-da-automacao.tsx`, `ligacao-da-automacao.tsx`, `frontend/src/components/automations/automation-versions-panel.tsx`, `assinar-versao.tsx`, `frontend/src/lib/publicacao.ts`
  - Itens: `frontend/src/app/(dashboard)/automations/[id]/itens/page.tsx`, `frontend/src/components/itens/itens-da-automacao.tsx`, `proposta-da-automacao.tsx`
  - Entradas: `frontend/src/components/campos/editor-de-campos.tsx`, `campo-de-entrada.tsx`, `frontend/src/lib/campos.ts`
  - Configuração: `frontend/src/components/configuracao/configuracao-da-automacao.tsx`, `campo-da-configuracao.tsx`, `frontend/src/lib/configuracao.ts`
  - Requisitos: `frontend/src/components/requisitos/requisitos-da-automacao.tsx`, `frontend/src/lib/requisitos.ts`
  - Dados: `frontend/src/components/dados/dados-da-automacao.tsx`, `frontend/src/lib/dados.ts`
  - Acesso: `frontend/src/app/(dashboard)/automations/[id]/acessos/page.tsx`, `frontend/src/components/acessos/acessos-da-automacao.tsx`
  - Distribuir e Distribuição: `frontend/src/app/(dashboard)/automations/[id]/versoes/[versaoId]/distribuir/page.tsx`, `frontend/src/app/(dashboard)/automations/[id]/distribuicoes/[distribuicaoId]/page.tsx`, `frontend/src/components/distribuicao/distribuir-versao.tsx` (prévia, filtros, escolha e resumo), `acompanhar-distribuicao.tsx` (andamento, tentar de novo, cancelar a fila), `implantacao-da-maquina.tsx` (as dez etapas e os testes; `frontend/src/lib/implantacao.ts`), `distribuicoes-da-versao.tsx`, `motivos.tsx`, `frontend/src/lib/distribuicao.ts` (tipos, chamadas, filtros, resumo da escolha, ordem e "por quê"), classes e estados em `frontend/src/lib/status.ts`
  - Publicar: `frontend/src/app/(dashboard)/automations/publicar/page.tsx`, `frontend/src/components/publicar/publicar-automacao.tsx` (várias automações, endereço, Preparar de novo), `passos.tsx`, `origem-github.tsx` (o assistente), `origem-pasta.tsx`, `relatorio-do-rascunho.tsx`, `envio-do-pacote.tsx`, `acao-do-rascunho.tsx`, `texto-para-a-ia.tsx`, `publicado.tsx` (assinar e enviar para as máquinas), `frontend/src/lib/publicar.ts` (lista da pasta, partes do envio, chamadas do GitHub), `frontend/src/lib/prompt-de-correcao.ts` (o texto para a IA), `frontend/src/lib/zip-sem-compressao.ts` (ZIP sem compressão, CRC-32, SHA-256), situações em `frontend/src/lib/status.ts`
- API (principais):
  - `GET /automations`, `GET /automations/{id}` — lista e uma automação.
  - `PUT /automations/{id}` — editar; `DELETE /automations/{id}` — arquivar; `POST /automations/{id}/restaurar`.
  - `POST /automations/{id}/apagar` — apagar de vez: `200` `{id, nome, canceladas_na_fila, agendamentos_arquivados, webhooks_desligados, instancias_revogadas}`; `409` com execução rodando; `404` inexistente ou já apagada. A linha fica (`automations.apagada_em`), com a chave e o slug terminando em `~apagada-<id>`; `automation.deleted` na auditoria, com a chave de antes. Apagada não aparece em `GET /automations` e dá `404` em `GET /automations/{id}`, Editar, Arquivar e Restaurar.
  - `POST /automations/instalada` — Nova automação > Instalada numa máquina (`{nome, categoria_id, descricao?, modo, tempo_maximo_horas?}`; 422 com a mensagem); depois `POST /maquinas` (máquina nova), `POST /automations/{id}/instancias-diretas/codigos` com `{maquina_id}`.
  - `GET /automations/{id}/instancias-diretas` (com `declarada_em`, `declaracao {parametros, item, cadastro, tabela}`, `verificada_em` e `verificacao {ok, itens [{nome, ok, detalhe}], versao_sdk}`), `GET /automations/{id}/formulario`, `GET /automations/{id}/itens?limite=1`, `GET .../itens/proposta`, `GET /historico?automacao=&limite=1` — a lista de ligação.
  - `PUT /automations/{id}/worker-preferences`; `POST /schedules`, `PUT /schedules/{id}`, `DELETE /schedules/{id}` — o gatilho do Editar.
  - `GET /painel`, `GET /painel/recentes`, `GET /painel/executaveis`, `GET /fila`, `GET /historico?automacao=` — rodando, fila, última execução, quem executa e histórico.
  - `POST /automations/import/upload`, `POST /automations/import/{staging_id}/confirm`, `DELETE /automations/import/{staging_id}` — importação por ZIP.
  - `GET /integrations/github` — as conexões do GitHub (o primeiro passo do assistente de Publicar automação).
  - Publicar automação:
    - `POST /publicacao/rascunhos/github/automacoes` `{conexao_id, dono, repositorio, referencia, tipo}` — `200` `{commit, truncado, automacoes: [{caminho, chave, nome, versao, erro, automacao_existente: {id, nome, arquivada} | null}]}`: cada `automation.yaml` do commit (até 50; a raiz é `caminho: ""`; fora os de `.venv`, `node_modules`, caches e pastas com `pyvenv.cfg`), lido só como texto, sem baixar o repositório nem gravar nada; `truncado`: a lista pode estar incompleta. Erros como os do rascunho do GitHub.
    - `POST /publicacao/rascunhos/github` `{conexao_id, dono, repositorio, referencia, tipo: ramo|tag|commit, caminho?, commit?}` — `201` com o rascunho (`caminho`: a pasta da automação, `""` = a raiz; `null` no rascunho da pasta local) e o relatório (o Portal baixa o commit exato, extrai só a pasta `caminho`, que vira a raiz do pacote, e, em automação Python, busca as wheels do `requirements.txt`; `relatorio.dependencias`: `[{nome, versao, arquivo, sha256, tamanho, fonte: indice|sdk|repositorio, pedida}]`). `commit` (o da lista de automações) é usado no lugar de resolver a referência, para as escolhidas saírem do mesmo commit. Pasta inválida: `422` "Pasta da automação inválida.". `relatorio.automacao_existente`: `{id, nome, arquivada}`; apagada traz o aviso `AUTOMACAO_APAGADA`, e publicar traz a automação de volta (auditoria `automation.restored`). `GET /integrations/github/{id}/repositories`, `.../{dono}/{repositorio}/branches` e `.../tags` (`[{nome, commit}]`) — as escolhas da origem.
    - `POST /publicacao/rascunhos/pasta` `{pasta, arquivos: [{caminho, tamanho, quantos?}], textos: {caminho: texto}}` — `201` com o relatório pela lista; `relatorio.incluidos.lista` é o que o navegador põe no ZIP.
    - `GET /publicacao/rascunhos/{id}/arquivos` — a lista inteira do que entra (o relatório mostra no máximo 2.000); a tela busca quando a do relatório vem cortada.
    - `POST /publicacao/rascunhos/{id}/envio` `{tamanho, sha256}` — começa ou retoma; `envio.recebido` diz de onde continuar.
    - `PUT /publicacao/rascunhos/{id}/envio?inicio=N` (corpo: a parte do ZIP, `application/octet-stream`, até 16 MB; a tela manda 8 MB) — `{recebido}`; fora de ordem: `409` `{detail, recebido}`.
    - `POST /publicacao/rascunhos/{id}/envio/concluir` — confere tamanho e SHA-256, abre o ZIP e refaz o relatório.
    - `POST /publicacao/rascunhos/{id}/publicar` `{category_id?}` — `{automation_version_id, automation_id, ja_existia}`; sem a categoria da automação nova: `422`; não pronto ou pacote mudado: `409`.
    - `GET /publicacao/rascunhos/{id}` (abrir de novo pelo endereço) e `DELETE /publicacao/rascunhos/{id}` (descartar, `204`).
    - `GET /automations/{id}` e `GET /automations/{id}/sources` (vindo do Técnico), `GET /categories` (categoria da automação nova).
    - `GET /publicacao/automacoes/{id}` — depois de publicar, o estado da assinatura da versão e `pode_publicar`; relido a cada 5 s enquanto `aguardando`.
  - `GET /automations/{id}/formulario`, `PUT /automations/{id}/formulario` — entradas.
  - Configuração:
    - `GET /automations/{id}/configuracao` (ver a automação) — `{versao {id, versao} | null, campos [{chave, rotulo, tipo, obrigatorio, padrao, opcoes, ajuda}], geral {valores, atualizado_em, atualizado_por}, maquinas [{maquina_id, nome, valores, atualizado_em, atualizado_por}]}`.
    - `PUT /automations/{id}/configuracao` `{valores}`, `PUT /automations/{id}/configuracao/maquinas/{maquina_id}` `{valores}`, `DELETE /automations/{id}/configuracao/maquinas/{maquina_id}` (quem distribui) — o mesmo corpo do GET; `null` ou vazio = sem valor. `422` "Confira os campos da configuração." com `details.campos {chave: mensagem}` (campo não declarado, tipo errado, fora das opções, texto acima de 4000). Mudou: revisão nova do estado desejado das máquinas afetadas e `automacao.configuracao.alterada` na auditoria (só as chaves, nunca os valores).
  - Requisitos:
    - `GET /automations/{id}/requisitos` (ver a automação) — `{automacao, versao {id, versao} | null, analisada, erro_da_analise, python, execucao, programas, acessos, plano {formato: "biason-variaveis/1", variaveis [{nome, segredo, campo, sensivel, obrigatorio, usar, descricao, origem, na_execucao, tipo, padrao, validacao, escopo, declarada, fonte}], segredos [{chave, nome, campos [{nome, oculto}], obrigatorio, usar, proprio, declarado}], divergencias [{codigo, gravidade, nome, mensagem}]}, segredos {chave: {existe, ligado, ativo, vencido, com_valor, faltando, versao, visiveis}}, faltando [{segredo, proprio, motivo, campos, variaveis, por_maquina?}], pronto, maquinas [{id, nome, faltando, proprios}], decisoes}`. `visiveis`: o valor só dos campos não ocultos.
    - `PUT /automations/{id}/requisitos` `{decisoes?, valores?: {segredo: {campo: valor}}, maquina_id?}` (publicar a automação **e** `segredos.gerenciar`) — o mesmo corpo do GET. Valor vazio mantém o atual; o segredo é criado no primeiro valor e ligado à automação; com `maquina_id`, vale só naquela máquina. `422` com a mensagem: segredo ou campo fora dos requisitos, valor que não é texto, máquina que não recebeu a automação, decisões fora do formato (até 60 variáveis, 20 segredos, 30 extras), valor fora do tipo ou da validação declarada, valor geral de variável de escopo `maquina`, obrigatória declarada desligada. `decisoes.variaveis.<NOME>.fonte`: `{tipo: "valor"}`, `{tipo: "padrao"}` ou `{tipo: "segredo", segredo, campo}` (o segredo próprio `ambiente.*` não serve). Auditoria pelos Segredos (`segredo.criado`, `segredo.campos_alterados`, `segredo.ligado`), nunca o valor. Depois: revisão nova do estado desejado das máquinas afetadas.
    - O GET traz também `versao_anterior {id, versao} | null` e `novidades [{nome, motivo}]` (o que a versão mais nova pede de diferente da anterior); `decisoes.extras [{nome, sensivel, obrigatorio, descricao}]` são as variáveis acrescentadas.
    - `POST /automations/{id}/requisitos/env` `{texto, aplicar?, substituir?, ignorar?: [NOME]}` (mesmas permissões do PUT) — `{itens [{nome, com_valor, situacao, sensivel, destino?, motivo?}], problemas, resumo, aplicaveis}`; com `aplicar`, também `aplicadas` e `requisitos` (o corpo do GET). `situacao`: `nova`, `preenche`, `substitui`, `religa`, `ja_tem_valor`, `sem_valor`, `invalida`, `usa_o_padrao`, `por_maquina` ou `ignorada`. Nunca devolve valor; o texto não é guardado nem vai a log (até 64 KB, `422`).
    - `POST /automations/{id}/itens/pedir-execucao` e `POST /execucoes` recusam com `422` "Faltam valores para executar: …" quando falta valor obrigatório para a máquina escolhida (ou para o geral).
  - Dados (`modules/storage/dados/`):
    - `GET /automations/{id}/dados` (ver a automação) — `{automacao, versao, declaracao {tipo, conjunto, tecnologia, estrutura, arquivos, capacidades, rotinas, conexao} | null, conjunto {id, chave, identidade, tipo, tecnologia, estrutura, estrutura_da_versao, compatibilidade, principal, principal_disponivel, conexao, politica_de_backup, proximo_backup_em, replicacao, operacoes_possiveis} | null, maquinas [{id, nome, papel, conectada, bloqueio, identidade, identidade_lida, estrutura, dados_presentes, validacao, validacao_codigo, validacao_detalhe, validado_em, versao_instalada, opcoes}], operacoes [{id, tipo, estado, automatica, origem, destino, versao, codigo, erro, criada_em, atualizada_em, terminada_em, passos [{chave, acao, titulo, onde, recuperacao, estado, detalhe, codigo}]}], backups [{id, tipo, maquina, maquina_nome, local, tamanho, sha256, estrutura, identidade, validacao, validado_em, criado_em, retencao_dias, tecnologia}], pendencias, pode_mudar}`. Nenhum conteúdo de dados.
    - `PUT /automations/{id}/dados/maquinas/{machine_id}` `{papel}`; `POST /automations/{id}/dados/operacoes` `{tipo, maquina_id?, destino_id?, caminho?, backup_id?, substituir?, estrutura_alvo?, local?}` (`201` com a operação; `409` com outra operação aberta, sem principal ou máquina desconectada; `422` com o motivo); `POST /automations/{id}/dados/operacoes/{op}/cancelar`; `PUT /automations/{id}/dados/backup-automatico` `{ativo, intervalo_horas, retencao_dias, testar, local?}`; `PUT /automations/{id}/dados/preparacao` `{maquina_id, tipo: inicializar|importar|restaurar, caminho?, backup_id?, envio_id?}`, `POST /automations/{id}/dados/preparacao/tentar` (`404` `SEM_PREPARACAO`) e `DELETE` (ADR-073; `409` `DADOS_JA_PREPARADOS` com a principal já validada, `422` com máquina sem Agent aprovado ou caminho que não é absoluto) (publicar versões da automação). O GET traz `candidatas [{id, nome, conectada}]` e `preparacao {maquina_id, maquina_nome, tipo, caminho?, backup_id?, envio_*?, escolhida_em, erro?, espera} | null` (`espera`: por que ainda não começou, ou `null`). Auditoria `conjunto_de_dados`; as máquinas afetadas recebem o estado desejado novo.
  - `GET|POST /automations/{id}/itens`, `PUT /automations/{id}/itens/{chave}`, `POST .../itens/importar/previa`, `POST .../itens/importar`, `GET|DELETE .../itens/proposta`, `POST .../itens/proposta/aprovar`, `POST .../itens/pedir-execucao` — itens e Executar.
  - `GET /automations/{id}/arquivos`, `GET /automations/{id}/arquivos/{arquivo}/baixar` — arquivos.
  - `GET /automations/{id}/sources`, `POST /automations/{id}:sync`, `GET|POST /automations/{id}/versions`, `POST /automation-versions/{id}/validate|publish|deprecate|block`, `POST /automation-versions/{id}/package-uploads`, `PUT /package-uploads/{id}/bytes`, `POST /package-uploads/{id}/complete|abort` — versões e pacote.
  - `GET /webhooks?automacao=`, `GET /schedules`, `GET /instancias-diretas`, `GET /segredos/da-automacao/{id}`, `POST|DELETE /segredos/da-automacao/{id}/{segredo}` — blocos do Técnico.
  - `POST /instancias-diretas/{id}/{aprovar|quarentena|revogar}` (aprovar com `{maquina_id}`) e `GET /maquinas` (as máquinas para aprovar) — as decisões em "Onde roda".
  - Publicação assinada:
    - `GET /publicacao/automacoes/{id}` (ver a automação) — `{configurada, assinar_no_pc, assinar_no_portal, impedimento_no_portal, raiz_criada, declaracao_valida, declaracao_codigo, pode_publicar, versoes: {<id>: {estado, pode_assinar, assinada_em, key_id, hash_do_manifesto}}}`. `estado` pode ser `aguardando`, `assinada`, `sem_assinatura` ou `nao_se_aplica`. `assinar_no_pc` exige raiz e declaração válida com chave de conteúdo. `assinar_no_portal` exige a chave privada cifrada acessível e a chave pública aceita pela declaração. `impedimento_no_portal` informa `sem_configuracao`, `sem_raiz`, `declaracao_invalida`, `chave_indisponivel`, `chave_fora_da_declaracao` ou `null`.
    - `POST /publicacao/versoes/{id}/pedido` — monta o manifesto do pacote guardado (com a `entrada`, de `entrypoint` e `execution.mode` do `automation.yaml`) e grava o pedido (hash fixo, 10 min, uso único): `201` com o que vai ser assinado (`pedido`, `tipo`, `chave`, `versao`, `versao_minima`, `commit`, `pacote {sha256, tamanho}`, `arquivos`, `entrada`, `hash_do_manifesto`, `chave_do_cofre`, `chaves_declaradas`, `declaracao`, `expira_em`, `manifesto`). Recusas `{erro, codigo?}`: `409` já assinada, raiz não criada (`RAIZ_INVALIDA`), declaração que não vale (ou sem chave de conteúdo) ou arquivo do pacote diferente do registrado; `422` sem pacote (modo direto), bloqueada/depreciada, não publicável ou entrada que o Agent não roda (`browser-playwright`, `automation.yaml` sem `entrypoint.path`/`module`); `403` sem permissão.
    - `POST /publicacao/versoes/{id}/pedido-no-pc` — o mesmo pedido para assinar neste PC, sem o Key Vault (vale 24 h), com as mesmas recusas; o `201` traz também `documento` (o `pedido-de-assinatura.json`, `contracts/release/v1/pedido-de-assinatura.schema.json`), que a tela baixa.
    - `POST /publicacao/versoes/{id}/assinatura` (multipart `arquivo`, até 64 KB; mesma permissão do pedido) — o `manifesto-assinado.json` feito no PC: confere a raiz do repositório, a declaração vigente, a chave de papel `conteudo`, a assinatura, o manifesto igual ao de um pedido aberto desta versão e o pacote guardado (tamanho, SHA-256 e cada arquivo); grava como o caminho do Key Vault (envelope, assinatura no pacote, pedido assinado, `publicacao.versao_assinada` com `origem: pc`, publica a versão). `201` `{situacao: "assinada", automation_id, versao_id, key_id, hash_do_manifesto}`. Recusa `422` `{erro, codigo, motivo}` (`publicacao.assinatura_recusada` na auditoria; o pedido continua aberto): `motivo` `envelope_invalido` com o `codigo` do contrato (`MANIFESTO_INVALIDO`, `CHAVE_DESCONHECIDA`, `PAPEL_ERRADO`, `ASSINATURA_INVALIDA`, `ABAIXO_DO_PISO`), `raiz_nao_criada` (`RAIZ_INVALIDA`), `declaracao_invalida` (o código da declaração), `pedido_invalido` (`PEDIDO_INVALIDO`: nenhum pedido aberto desta versão com esse manifesto, vencido ou já usado), `versao_mudou` (`VERSAO_MUDOU`, ou `TAMANHO_DIFERENTE`/`HASH_DIFERENTE` do pacote guardado), `nao_publicavel` (`NAO_PUBLICAVEL`); `413` acima de 64 KB; `403` sem permissão.
    - `POST /publicacao/assinar-no-portal` `{versoes: [id], senha, pedidos?: {<versão>: <pedido>}}` (até 20 versões, com permissão para publicar cada automação). O Portal abre a chave de conteúdo em memória e assina o pedido mostrado ou prepara um novo. `200` `{key_id, assinadas, recusadas, versoes}` inclui as contagens e o resultado de cada versão (`no-store`, `origem: portal`). `SEM_CHAVE_NO_PORTAL` retorna `404` sem configuração da chave e `409` quando a chave está indisponível ou inválida. Outras recusas incluem `409 CHAVE_DESCONHECIDA` para chave fora da declaração, `409 PEDIDO_INVALIDO`, `422 SENHA_INCORRETA`, `429 MUITAS_TENTATIVAS` e `403`/`404` para versão sem permissão ou inexistente. O Portal registra a assinatura e as recusas na auditoria sem gravar a senha.
    - `POST /publicacao/versoes/{id}/assinar` `{pedido}` — `{url}` (Microsoft, `prompt=login`, escopo do Key Vault, PKCE) e o cookie do pedido (`HttpOnly; Secure; SameSite=Lax`, só no caminho do retorno). Pedido de outra versão ou pessoa: `404`; já usado: `409`; vencido: `410`.
    - `GET /publicacao/microsoft/retorno` — a volta da Microsoft: confere o fluxo, o locatário, a conta do publicador e a permissão, assina no Key Vault, confere a assinatura com a chave declarada e só então grava; redireciona para `/automations/{id}#tecnico&assinatura=assinada&versao=<id>` ou `#tecnico&assinatura=recusada&motivo=<motivo>[&codigo=<código>]&versao=<id>`.
    - Com a publicação do Key Vault desligada no `.env`, `pedido`, `assinar` e o retorno da Microsoft respondem 404; com `assinar_no_pc`, a tela usa `pedido-no-pc` e `assinatura`; sem os dois, fica o **Publicar** de antes.
  - `GET /automations/{id}/itens/destinos` — lista de máquinas elegíveis (`id`, `nome`), para quem pode executar a automação. O pedido envia `maquina_id` quando a pessoa escolhe uma máquina.
  - `GET|PUT /publicacao/versoes/{id}/destinos` — destinos e andamento do preparo. O PUT aceita `{maquinas, revisado}` e atualiza os destinos da versão assinada. Os mesmos campos opcionais na rota de assinatura online vinculam os destinos após a reautenticação e a publicação.
  - Distribuição (`maquinas.gerenciar` e publicar versões da automação):
    - `GET /distribuicoes/previa?versao_id=` — `{versao {id, automation_id, automacao, chave, versao, assinada, modo, python}, limite_simultaneas, maquinas [{id, nome, grupo, ambiente, tipo, online, classe, motivos [{requisito, situacao, detalhe}], inventario_em, versao_instalada, pronta_nesta_versao, automacoes_instaladas, componentes_achados, em_distribuicao}], resumo {total, por_classe}}`; versão sem assinatura: `409` com a mensagem.
    - `POST /distribuicoes` `{versao_id, maquinas: [id...], confirmado: true}` — `201` com a distribuição; a tela vai para ela. Sem `confirmado`: `422`.
    - `GET /distribuicoes?versao_id=&automation_id=` — as recentes (`{id, versao, criada_por, criada_em, situacao, contagem}`); a tela Distribuir relê a cada 15 s.
    - `GET /distribuicoes/{id}` — `{..., situacao, contagem, limite_simultaneas, maquinas [{maquina_id, nome, online, classe_na_previa, estado, etapa, progresso, motivos, erro_codigo, erro, erro_explicado, historico [{estado, em, detalhe}], atualizado_em, iniciado_em, terminado_em}]}`; relida a cada 5 s em andamento. `erro_explicado` `{codigo, titulo, o_que_fazer, quem_resolve, tenta_de_novo}` vem do catálogo de erros (`contracts/errors/v1/catalogo.json`; para código de recusa de oferta, só o título; `null` sem código ou desconhecido); o mesmo em cada etapa com `error_code` da implantação.
    - `GET /distribuicoes/{id}/maquinas/{maquina_id}/implantacao` — o último relatório da máquina para a versão: `{situacao, revisao, iniciada_em, atualizada_em, recebido_em, etapas, testes, configuracao_faltando}` (formato de `contracts/desired-state/v1/implantacao-relatorio.schema.json`); `404` "A máquina ainda não mandou o relatório da implantação.". Com alguma máquina aguardando configuração, a tela lê também `GET /automations/{id}/configuracao` para mostrar o nome dos campos.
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
  - `backend/modules/catalog/api/configuracao.py`, `application/configuracao.py`, `domain/configuracao.py`, `infrastructure/configuracoes.py` (configuração geral e por máquina, conferida pelos campos da versão)
  - `backend/modules/catalog/domain/requisitos.py` (o plano das variáveis, a marca, o que falta), `application/requisitos.py` (ver, gravar, conferir antes de executar, entregar ao Agent), `infrastructure/requisitos.py`, `api/requisitos.py`; a análise do pacote em `sdk/python/portal_automacoes/requisitos.py`, guardada em `automation_versions.requisitos` ao publicar; as decisões em `requisitos_de_automacao`
  - `backend/gateway/agent_gateway/pedidos.py` (`POST /agent-gateway/preparos/{chave}/{versao}/ambiente`: os valores para os testes ou a execução, ver `contracts/enrollment/v1/README.md`)
  - `backend/modules/fleet/domain/implantacao.py`, `application/implantacoes.py`, `infrastructure/implantacoes.py`, `api/implantacoes.py` (o relatório da implantação que o Agent manda, `agent.implantacao.relatorio`)
  - `backend/modules/catalog/application/listas.py` (acrescentar à lista de um item, usado pelas ações das Pendências)
  - `backend/modules/storage/api/arquivos_da_automacao.py` (arquivos)
  - `backend/modules/access/api/concessoes.py`, `application/concessoes.py`, `domain/concessao.py` (acesso por automação)
  - `backend/modules/fleet/api/instancias_diretas.py` (máquinas do modo direto)
  - `backend/modules/orchestration/triggers/api/webhooks.py` (`/webhooks/github`, aviso de versão nova)
- Testes de tela de Nova automação e Publicar automação: `frontend/e2e/nova-automacao.spec.ts` (os caminhos da janela), `frontend/e2e/publicar-automacao.spec.ts` (o assistente com uma, várias e nenhuma automação; o endereço do lote; o texto para a IA; Preparar de novo; a espera da assinatura) e `frontend/e2e/prompt-de-correcao.spec.ts` (o texto para a IA, palavra por palavra).
- Testes de tela dos requisitos: `frontend/e2e/requisitos.spec.ts` (o que falta, a senha oculta, o `PUT` só com o que mudou, valor só numa máquina, Usar o que ficou fora, quem só vê).
- Testes de tela da distribuição: `frontend/e2e/distribuicao.spec.ts` (prévia com as seis classes, filtros, marcar todas, resumo e `POST`; `409` sem assinatura; releitura a cada 5 s; tentar de novo e cancelar a fila).
