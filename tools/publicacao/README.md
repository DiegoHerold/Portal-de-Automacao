# Publicação neste PC (Portal Biason e automações)

As versões do Portal Biason (o Agent) e as versões de automação são assinadas **neste PC**, por quem publica, com
chaves cifradas com senha que nunca vão para o repositório nem para o Portal. O Portal recebe o que já vem assinado e
só distribui: quem invadir o Portal não consegue mandar código para as máquinas (plano do Agent, D1 e seção 5). A
raiz (`tools/raiz`) diz quais chaves valem. Formato: `contracts/release/v1/README.md`.

São duas chaves, cada uma com um estrago diferente se vazar:

| Chave | Assina | Arquivos em `%USERPROFILE%\Portal Biason - chaves\` |
|---|---|---|
| `agent` | versões do Portal Biason | `chave-agent-privada.pem` (cifrada) e `chave-agent.pem` |
| `conteudo` | versões de automação | `chave-conteudo-privada.pem` (cifrada) e `chave-conteudo.pem` |

## Antes, uma vez

1. **A raiz** (se ainda não existe): siga `tools/raiz/README.md`, "Criar a raiz". Ela fica no pendrive; o
   `raiz.pem` público vai para `contracts/release/v1/raiz/raiz.pem` (commit).
2. **As duas chaves**, neste PC:

   ```
   python tools\publicacao\publicacao.py criar-chave --papel agent
   python tools\publicacao\publicacao.py criar-chave --papel conteudo
   ```

   Cada uma pede uma senha (16 caracteres ou mais, não aparece) duas vezes. Nunca sobrescreve uma chave que já
   existe. Guarde as senhas num cofre de senhas; faça uma cópia da pasta num pendrive.
3. **A declaração** (diz à máquina que as chaves valem):

   ```
   python tools\publicacao\publicacao.py pedido --sequencia 1 --saida pedido-de-declaracao.json
   python tools\raiz\raiz.py assinar --pedido pedido-de-declaracao.json --raiz E:\raiz-privada.pem --raiz-publica E:\raiz.pem
   ```

   O `pedido` leva as chaves públicas da pasta e exige as duas (`agent` e `conteudo`): a declaração nova substitui a
   vigente, e o papel que faltar deixa de valer nas máquinas. Confira os `key_id` que a ferramenta da raiz mostra com
   os que o `criar-chave` mostrou. Envie o `declaracao.json` no Portal, em **Configurações › Publicação › Enviar
   declaração assinada**. A sequência é a da declaração vigente mais 1 (a tela mostra o comando com o número certo).
   Vale 365 dias: renove antes (a tela avisa).
4. **O instalador com a raiz**: `agent\build\montar.ps1 -ParaOProjeto` (ele recusa sem a raiz). Máquinas com um
   instalador sem a raiz não aceitam versão nova nenhuma: instale de novo nelas.

## A cada versão do Portal Biason

1. Suba a versão em `agent\Directory.Build.props` (versão publicada não muda).
2. Monte e publique:

   ```
   .\agent\build\montar.ps1 -Publicar
   ```

   Pede a senha da chave `agent` e grava `agent\versoes\<versão>\` (`nucleo.zip` e `manifesto-assinado.json`, com o
   SHA-256 de cada arquivo). `-VersaoMinima 0.3.0` sobe o piso: depois de aceitar esta versão, nenhuma máquina aceita
   versão abaixo dele.
3. Faça o commit da pasta e leve ao Portal (`git pull` no .81). Em até 5 minutos o Portal confere a versão e manda
   para as máquinas do anel **piloto**; 24 h depois, se nenhuma voltou para a anterior e pelo menos uma está nela,
   vai para **todas**. Em **Agents › Versões do Portal Biason** dá para pausar, retomar e promover na hora.

## A cada versão de automação

Sem o Azure Key Vault, o botão **Assinar e publicar** (Automações › aba Técnico › Versões) mostra três passos:

1. **Baixar pedido**: o Portal monta o manifesto da versão (o pacote, cada arquivo do ZIP e a `entrada`, que diz
   ao Agent como rodar, tirada do `automation.yaml`) e baixa `pedido-de-assinatura.json`. O pedido vale 24 h.
2. **Assinar neste PC**, na pasta do projeto, com o pedido ao lado:

   ```
   python tools\publicacao\publicacao.py assinar-automacao --pedido pedido-de-assinatura.json --saida manifesto-assinado.json
   ```

   A ferramenta confere o pedido com o contrato (`contracts/release/v1/pedido-de-assinatura.schema.json`) e o hash do
   manifesto, mostra o que vai assinar (automação, versão, commit, SHA-256 e tamanho do pacote, número de arquivos,
   como roda e o hash), pede **SIM** e a senha da chave `conteudo` e grava `manifesto-assinado.json`. Confira o hash
   com o que a tela mostra. Nunca sobrescreve: se o arquivo de saída já existe, use outro `--saida`.
   Ela precisa do pacote `jsonschema`: o Python do backend já tem
   (`backend\.venv\Scripts\python.exe tools\publicacao\publicacao.py ...`); noutro Python, `python -m pip install jsonschema`.
3. **Enviar assinatura**: escolha o `manifesto-assinado.json`. O Portal confere a cadeia inteira (a raiz do
   repositório, a declaração vigente, a chave de papel `conteudo`, a assinatura, o manifesto igual ao do pedido e o
   pacote guardado, arquivo por arquivo) e só então publica. A versão passa a ir às máquinas.

Recusado no envio, nada é gravado e o pedido continua aberto: dá para enviar de novo o mesmo arquivo depois de
acertar a causa (por exemplo, enviar a declaração com a chave `conteudo`).

## Assinar no Portal (chave de conteúdo no servidor, Agent 0.5.0)

Desde o ADR-066 as versões de automação podem ser assinadas **no próprio Portal**: a chave de conteúdo fica no
servidor, **cifrada**, e quem publica digita a senha uma vez por operação (vale para todas as versões escolhidas
nela). A senha não fica gravada em lugar nenhum, a chave só é aberta na memória durante a operação e nunca vai para
as máquinas. 5 senhas erradas em 15 minutos bloqueiam a pessoa por 15 minutos. A chave `agent` continua só neste
PC.

Para instalar (uma vez; use uma chave **nova**, com senha própria e forte):

1. Numa pasta nova, crie a chave e traga a pública da chave `agent`, que o pedido também exige:

   ```
   python tools\publicacao\publicacao.py criar-chave --papel conteudo --pasta C:\chave-do-portal
   copy "%USERPROFILE%\Portal Biason - chaves\chave-agent.pem" C:\chave-do-portal\
   ```
2. Faça a declaração com a sequência seguinte (`pedido --sequencia N --pasta C:\chave-do-portal`), assine com a
   raiz e envie em **Configurações › Publicação**, como em "Antes, uma vez". A chave de conteúdo antiga deixa de
   valer: versões já publicadas continuam valendo.
3. Copie **só** `chave-conteudo-privada.pem` e `chave-conteudo.pem` para uma pasta do servidor que só o usuário do
   Portal lê (no .81: `chmod 700` na pasta, `600` nos arquivos) e ponha o caminho em `PUBLICACAO_PASTA_DA_CHAVE` no
   `backend/.env`. A senha **não** vai no `.env`. Reinicie o Portal.
4. Em **Automações › versão › Assinar** aparece o campo da senha. Sem a pasta, ou com uma chave que a declaração
   vigente não aceita, a tela continua com a assinatura neste PC.

## O Python das automações (uma vez por versão do Python)

As automações Python rodam num Python assinado, nunca no da máquina. Ele vem do
[python-build-standalone](https://github.com/astral-sh/python-build-standalone/releases) (o arquivo
`cpython-<versão>+<data>-x86_64-pc-windows-msvc-install_only.tar.gz`):

1. Baixe e extraia; dentro fica a pasta `python` (com o `python.exe`).
2. Assine neste PC, com a chave `conteudo`:

   ```
   python tools\publicacao\publicacao.py assinar-runtime --pasta C:\baixados\python --versao 3.13.9
   ```

   A ferramenta roda o `python.exe` para conferir a versão, deixa de fora o que a máquina não usa (testes, IDLE, Tk,
   documentação, cabeçalhos, `Scripts`, `site-packages` e `__pycache__`) e grava `agent\runtimes\python\3.13.9\`
   (`runtime.zip` e `manifesto-assinado.json`).
3. Leve a pasta ao servidor do Portal (`agent/runtimes/` do projeto, ou a pasta de `AGENT_RUNTIMES_DIR`). O Agent
   baixa e confere o Python quando prepara uma versão enviada para aquela máquina ou quando recebe a primeira
   execução que o usa. As próximas aproveitam o runtime em cache.

O pacote de cada automação Python diz qual Python usa e leva as dependências, tudo dentro da assinatura dela:

- `.python-version`: a versão exata (`3.13.9`), a mesma de um runtime publicado;
- `requirements.txt` com `--hash` em cada linha (por exemplo `pip-compile --generate-hashes` ou
  `uv pip compile --generate-hashes`) e a pasta `wheels\` com as wheels `win_amd64` de cada uma, o SDK incluído
  (`pip wheel . -w wheels`). Sem `requirements.txt`, o venv fica só com a biblioteca padrão.

Na máquina, cada versão da automação ganha o próprio venv, montado uma vez só com essas wheels (sem internet, sem
compilar nada), e roda com `python -I -B`.

## Se perder a chave ou a senha

Crie outra chave (`criar-chave` noutra pasta, ou apague a antiga), faça uma declaração nova com a sequência seguinte
com ela e envie no Portal. A chave antiga deixa de valer quando a declaração nova chega às máquinas. Se a chave
vazou, faça o mesmo **na hora**.

## Comandos

- `criar-chave --papel agent|conteudo [--pasta P]`
- `pedido --sequencia N [--dias 365] [--pasta P] [--saida pedido-de-declaracao.json]` (as chaves públicas da pasta; exige as duas)
- `assinar-versao --pasta <núcleo publicado> --versao V --versao-minima M --saida agent\versoes\V [--commit SHA] [--chave arquivo]`
- `assinar-automacao --pedido pedido-de-assinatura.json [--saida manifesto-assinado.json] [--chave arquivo]`
  (padrão da chave: `chave-conteudo-privada.pem` da pasta das chaves)
- `assinar-runtime --pasta <pasta python extraída> --versao V [--saida agent\runtimes\python\V] [--chave arquivo]`
  (chave `conteudo`)

Testes: `backend/tests/contracts/test_publicacao_do_agent.py` (a versão do Agent assinada aqui passa na mesma
conferência do Portal), `backend/tests/contracts/test_publicacao_de_automacao.py` (a automação assinada aqui, e as
recusas da ferramenta), `backend/tests/db/test_publicacao.py` (pedido, envio e publicação pelo Portal) e
`backend/tests/db/test_agent_atualizacao.py` (uma versão assinada aqui chega a uma máquina de verdade). O Python:
`test_publicacao_do_agent.py` (o que entra no `runtime.zip`), `backend/tests/db/test_versoes_do_agent.py` (o Portal só
entrega runtime válido) e `backend/tests/db/test_agent_execucao_dotnet.py` (uma automação Python roda numa máquina de
verdade com o Python assinado aqui).
