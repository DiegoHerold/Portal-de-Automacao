# Publicação do Portal Biason (o Agent)

As versões do Portal Biason são assinadas **neste PC**, por quem monta o Agent, com uma chave cifrada com senha que
nunca vai para o repositório nem para o Portal. O Portal recebe a versão já assinada e só distribui: quem invadir o
Portal não consegue mandar código para as máquinas (plano do Agent, D1 e seção 5). A raiz (`tools/raiz`) diz quais
chaves valem. Formato: `contracts/release/v1/README.md`.

## Antes, uma vez

1. **A raiz** (se ainda não existe): siga `tools/raiz/README.md`, "Criar a raiz". Ela fica no pendrive; o
   `raiz.pem` público vai para `contracts/release/v1/raiz/raiz.pem` (commit).
2. **A chave do Agent**, neste PC:

   ```
   python tools\publicacao\publicacao.py criar-chave --papel agent
   ```

   Pede uma senha (16 caracteres ou mais, não aparece) duas vezes e grava em `%USERPROFILE%\Portal Biason - chaves\`:
   `chave-agent-privada.pem` (cifrada) e `chave-agent.pem` (pública). Nunca sobrescreve uma chave que já existe.
   Guarde a senha num cofre de senhas; faça uma cópia da pasta num pendrive.
3. **A declaração** (diz à máquina que a chave vale):

   ```
   python tools\publicacao\publicacao.py pedido --sequencia 1 --saida pedido-de-declaracao.json
   python tools\raiz\raiz.py assinar --pedido pedido-de-declaracao.json --raiz E:\raiz-privada.pem --raiz-publica E:\raiz.pem
   ```

   Confira o `key_id` que a ferramenta da raiz mostra com o que o `criar-chave` mostrou. Envie o `declaracao.json`
   no Portal, em **Configurações › Publicação › Enviar declaração assinada**. A sequência é a da declaração vigente
   mais 1 (a tela mostra o comando com o número certo). Vale 365 dias: renove antes (a tela avisa).
4. **O instalador com a raiz**: `agent\build\montar.ps1 -ParaOProjeto` (ele recusa sem a raiz). Máquinas com um
   instalador sem a raiz não aceitam versão nova nenhuma: instale de novo nelas.

## A cada versão

1. Suba a versão em `agent\Directory.Build.props` (versão publicada não muda).
2. Monte e publique:

   ```
   .\agent\build\montar.ps1 -Publicar
   ```

   Pede a senha da chave e grava `agent\versoes\<versão>\` (`nucleo.zip` e `manifesto-assinado.json`, com o SHA-256
   de cada arquivo). `-VersaoMinima 0.3.0` sobe o piso: depois de aceitar esta versão, nenhuma máquina aceita versão
   abaixo dele.
3. Faça o commit da pasta e leve ao Portal (`git pull` no .81). Em até 5 minutos o Portal confere a versão e manda
   para as máquinas do anel **piloto**; 24 h depois, se nenhuma voltou para a anterior e pelo menos uma está nela,
   vai para **todas**. Em **Agents › Versões do Portal Biason** dá para pausar, retomar e promover na hora.

## Se perder a chave ou a senha

Crie outra chave (`criar-chave` noutra pasta, ou apague a antiga), faça uma declaração nova com a sequência seguinte
só com ela e envie no Portal. A chave antiga deixa de valer quando a declaração nova chega às máquinas. Se a chave
vazou, faça o mesmo **na hora**.

## Comandos

- `criar-chave --papel agent [--pasta P]`
- `pedido --sequencia N [--dias 365] [--pasta P] [--saida pedido-de-declaracao.json]` (todas as chaves públicas da pasta)
- `assinar-versao --pasta <núcleo publicado> --versao V --versao-minima M --saida agent\versoes\V [--commit SHA] [--chave arquivo]`

Testes: `backend/tests/contracts/test_publicacao_do_agent.py` (a versão assinada aqui passa na mesma conferência do
Portal) e `backend/tests/db/test_agent_atualizacao.py` (uma versão assinada aqui chega a uma máquina de verdade).
