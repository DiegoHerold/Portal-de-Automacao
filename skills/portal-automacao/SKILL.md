---
name: portal-automacao
description: Cria ou leva ao padrão uma automação (robô, RPA) da Biason para o Portal de Automações, em programa Windows (como a Domínio) ou site (eCAC, DET, Portal NFS-e). O padrão inclui o automation.yaml do contrato oficial, o SDK portal_automacoes (lote por item, etapas, parar e cancelar, continuar de onde parou, prints, arquivos, segredos e e-mail pelo Portal), testes sem o Portal e o validador portal-automacoes validar, que confere tudo com arquivo, linha e correção. Use sempre que pedirem para criar, começar, estruturar, planejar, corrigir ou publicar uma automação, automatizar um processo num programa ou site, ou "fazer igual à integração contábil", mesmo sem citar o Portal. Também vale para acrescentar etapas ou levar ao padrão uma automação que já existe.
---

# Automação no padrão do Portal

O padrão é verificável por máquina: `portal-automacoes validar` diz o que está fora (arquivo, linha, problema e
como resolver), `portal-automacoes testar --rodar` roda a automação sem o Portal e confere os eventos e
`portal-automacoes prontidao` roda os testes de prontidão. **A automação só está pronta quando `validar` e `testar`
passam sem erro** e os testes de prontidão passam nesta máquina ou têm o motivo de não passar aqui dito no relatório. Não declare pronto pelo que parece certo: rode os dois e
mostre a saída.

A fonte da verdade é o código do SDK (`sdk/python/portal_automacoes` no repositório do Portal) e o contrato
(`contracts/manifests/automation-manifest.schema.json`). Os arquivos de `references/` resumem os dois e um teste do
Portal confere que eles não inventam método nem campo. Havendo diferença, vale o código.

## O que ler

1. `references/sdk.md`: a API do SDK que a automação usa. Leia sempre.
2. `references/manifesto.md`: o `automation.yaml`, campo a campo. Leia sempre.
3. Conforme o tipo, **um** destes (os dois, se a automação mistura):
   - `references/desktop.md`: programas Windows (Domínio, Excel, sistemas próprios);
   - `references/web.md`: sites (eCAC, DET, Portal NFS-e, prefeituras).
4. `references/prontidao.md`: os testes de prontidão, que o Agent roda na máquina de destino. Leia ao chegar ao
   passo 5.
5. `references/codigos.md`: quando o `validar` apontar um código e a correção não for óbvia.

**Referência real:** a Integração Contábil da Domínio Folha (`C:\Users\diego\Desktop\Projetos\Integração contabil`)
é a automação mais completa que já roda pelo Portal. Use para ver como um problema de tela foi resolvido; o núcleo
(lote, parar, cancelar, retomar, falar com o Portal) agora vem do SDK e **não se copia** de lá. Nunca leia nem cite
o conteúdo de `dados/`, `execucoes/` ou `.env` de nenhum projeto.

**Biblioteca biason-packs** (`C:\Users\diego\Desktop\Projetos\biason-packs`): peças de cada sistema (sessão da
Domínio, Outlook, Excel, eCAC) e o contexto já levantado (telas, avisos, cenários, decisões). Antes de planejar,
siga o `LEIA-PRIMEIRO.md` de lá e importe o que já existe. O núcleo de execução vem do SDK, não da biblioteca.
O que for de um sistema e servir a outra automação volta para a biblioteca (`scripts/salvar.py` de lá).

## Fluxo de trabalho

### 1. Entender o processo

Pergunte o que não estiver claro, numa rodada só:

| Pergunta | Por que importa |
|---|---|
| Qual programa ou site? Tem ambiente ou empresa de teste? | desktop ou web, e onde validar sem risco |
| Qual é o **item**: empresa, CNPJ, funcionário, nota? | é a unidade do lote, do progresso e da continuação (`itens` no yaml) |
| O que se informa ao pedir (competência, período, modo)? | vira `parametros` no yaml; nunca vem de planilha |
| De onde vêm os itens e os dados deles? | itens e `atributos` vêm do Portal; cadastro local só com `direto.cadastro` |
| Qual é o passo a passo manual hoje? Há prints ou vídeo? | vira a lista de etapas |
| O que identifica o item na tela (empresa ativa, CNPJ logado)? | identidade é conferida sempre: errar o item é o pior erro |
| O que sai no fim (arquivos, onde, com que nome)? | `a.arquivo(...)` e o que conta como "concluído" |
| Alguma etapa não pode ser cortada no meio (gravar, transmitir)? | `a.ao_cancelar` e onde consultar `a.deve_parar()` |
| Quem recebe aviso, e de quê? | `a.email(...)` pelo Portal |
| Usa a tela da máquina, um navegador ou nada visível? | `execution.mode`: tela, navegador ou segundo_plano |

### 2. Planejar e pedir aprovação

Antes de criar arquivos, mostre um plano curto:

- as **etapas** (chave e nome), o que cada uma faz e **como sabe que terminou certo** (a evidência que o código
  confere);
- os **parâmetros** e o que é um **item** (com os atributos);
- o que vem da biason-packs, o que é novo;
- os **riscos** (telas instáveis, avisos, captcha, certificado digital).

Espere a aprovação.

### 3. Criar o projeto

```powershell
portal-automacoes nova <pasta_do_pacote> --nome "Nome no Portal" --item Empresa --modo tela
cd <pasta_do_pacote>
portal-automacoes validar
portal-automacoes testar --rodar
```

O projeto já sai no padrão e passando: `automation.yaml` 1.3, `<pacote>/principal.py` no lote padrão
(`a.rodar_lote`), `<pacote>/prontidao.py` com um teste de prontidão, `pyproject.toml` com o SDK, `.python-version`,
testes que rodam sem o Portal, `tests/job_exemplo.json` e `docs/etapas.md`. Troque no `automation.yaml` os
parâmetros, o item, as etapas, a configuração da máquina, os segredos e os requisitos pelos do plano; no código, o
miolo de `preparar` e `processar`.

Automação que já existe: rode `portal-automacoes validar` na pasta dela e siga do passo 5.

### 4. Construir as etapas, uma de cada vez

Para cada etapa:

1. **Declare** no `automation.yaml` (`etapas:`, chave e nome; `por_item: false` se roda uma vez só).
2. **Mapeie a tela** (veja o guia do tipo). Seletores, títulos e tempos ficam na configuração, não soltos no código.
3. **Implemente** dentro de `with a.etapa("chave"):`. Esperas com `a.dormir(...)` (atende o cancelamento);
   o que falha de passagem com `a.tentar(...)` e `ErroTemporario`.
4. **Confira o resultado** (arquivo gravado e lido de volta, texto da tela, empresa ativa). Sem conferência, a etapa
   não está pronta. Problema do dado: `ErroDeNegocio("o que falta")`. Precisa de uma pessoa: `a.atencao(...)`.
5. **Mostre o caminho** com `a.passo("rótulo", imagem=...)` nos pontos que alguém vai querer ver.
6. **Teste** com o sistema simulado (pytest) e, quando der, no real (`portal-automacoes testar --rodar` com um job
   de teste).
7. **Registre** em `docs/etapas.md`: o que faz, como se confere, data e versão do sistema em que foi validada.

Comece pela abertura/login e pela troca de identidade (empresa, CNPJ): todo o resto depende delas.
Seja honesto no status: etapa testada só na simulação fica como "não validada no real".

### 5. Declarar o que a máquina precisa e escrever os testes de prontidão

- O que muda de uma máquina para outra (pasta do programa, pasta de saída) vai em `configuracao:` e o código lê com
  `a.config("chave")`. Senha nunca: senha é `segredos:` + `a.segredo("chave")`.
- Programas e endereços que a automação usa vão em `requisitos:` (`programas`, `acessos`).
- Toda variável de ambiente que o código lê vai em `ambiente:` (1.3); a que vem do cofre, com `segredo: {chave,
  campo}`. O que fica entre execuções (banco, arquivos) vai em `persistencia:`, sempre em `a.pasta_de_dados()`, com as
  rotinas em `manutencao:` (as prontas do SDK servem para SQLite e arquivos; veja `references/sdk.md`, seção 9).
- Para cada coisa que precisa estar na máquina e o padrão não confere sozinho (o programa abre, a pasta da rede
  responde, o certificado está instalado), um teste em `testes.prontidao` que confere com `t.conferir`. Sem operação
  real. Veja `references/prontidao.md`.

### 6. Validar até zerar os erros

```powershell
portal-automacoes validar --corrigir   # aplica o que não tem risco (python-version, sdk.minimo, etapas usadas)
portal-automacoes validar              # o resto: cada achado diz arquivo, linha e como resolver
portal-automacoes testar --rodar       # testes do projeto + a automação de verdade, sem o Portal
portal-automacoes prontidao            # os testes de prontidão nesta máquina
```

**Erro** impede publicar; **aviso** é fora do padrão e se resolve ou se justifica no relatório. Não silencie um achado
mudando o código só para enganar a regra (ex.: montar a senha em pedaços): resolva a causa.

### 7. Verificar e entregar

- Rode a suíte inteira e mostre o resultado.
- Nos pontos críticos (identidade do item, cancelar, retomar, etapa só concluída com resultado conferido), quebre o
  código de propósito e confira que algum teste falha.
- `README.md` e `docs/etapas.md` em português simples, para quem opera.
- No relatório: a saída do `validar`, do `testar` e do `prontidao`, o que foi validado no real, o que foi só simulado,
  o que ficou pendente, os testes de prontidão que só a máquina de destino consegue conferir e os avisos que ficaram
  (com o porquê).

## Publicar

Com `validar` e `testar` sem erro, rode `portal-automacoes pacote`: ele mostra o que entra, o que fica fora e por
quê, e as pendências que impedem publicar (lista em `references/codigos.md`). Não monte ZIP à mão. Um repositório é
uma automação: publique pela tela Automações do Portal > Publicar automação, do GitHub (ramo, tag ou commit) ou da
pasta do projeto; o Portal usa o mesmo empacotador e o mesmo contrato, e a versão só roda depois de assinada na janela
do Portal Biason. No modo agente, o pacote leva o Python exato (`.python-version` com `3.N.M`) e as dependências do
`requirements.txt`: escreva só `nome==versão` em cada linha (sem faixas), e o Portal busca a wheel de cada uma para
Windows no PyPI, confere os hashes e põe tudo no pacote; o `portal-automacoes-sdk` vem do Portal, na versão dele.
