# Ferramenta da raiz

A raiz é a chave que diz quais chaves do Key Vault podem publicar versões. Ela só aparece na montagem,
uma vez por ano (para renovar a declaração) e numa emergência. Contrato: `contracts/release/v1/README.md`.

## Antes

- Um PC com Python 3.9 ou mais novo e o pacote `cryptography` (`python -m pip install cryptography`).
  Dá para levar o instalador do Python e o wheel do `cryptography` no próprio pendrive.
- Copie `raiz.py` para o pendrive. Não precisa do resto do repositório.
- A senha tem 16 caracteres ou mais e não aparece enquanto você digita. Guarde-a separada do pendrive.

## O jeito simples: a janela do Portal Biason (ADR-043)

Na janela da máquina, **Assinar esta pasta** faz tudo na primeira vez com uma senha só (a pessoa digita duas vezes): cria
a raiz e as chaves `agent` e `conteudo` cifradas com ela em `%USERPROFILE%\Portal Biason - chaves\`, assina a declaração e
o Portal grava `contracts/release/v1/raiz/raiz.pem` (faça o commit) e a declaração. Depois, monte o instalador de novo (ele
leva a raiz para as máquinas). A ferramenta abaixo continua valendo para quem prefere a raiz num pendrive, fora do PC.

## Tudo de uma vez (PC de quem publica, com o repositório)

`.\tools\raiz\configurar-assinatura.ps1 -Pendrive E:\` faz os passos abaixo e os de `tools/publicacao` em sequência
(raiz no pendrive, `raiz.pem` no repositório, chaves `agent` e `conteudo` neste PC, pedido e declaração assinada), pula
o que já existe e nunca sobrescreve. Depois, envie o `declaracao.json` no Portal e monte o instalador de novo.

## Criar a raiz (uma vez)

```
python raiz.py criar --pasta E:\
```

Grava no pendrive:

- `raiz-privada.pem`: a chave privada, **cifrada com a senha** (nunca fica em claro em lugar nenhum);
- `raiz.pem`: a chave pública.

Depois:

1. Copie `raiz.pem` para `contracts/release/v1/raiz/raiz.pem` no repositório e faça o commit.
2. Copie `raiz-privada.pem` para um segundo pendrive e guarde os dois no cofre.

A ferramenta nunca sobrescreve uma raiz que já existe na pasta.

## Assinar a declaração de chaves (na montagem e uma vez por ano)

1. O pedido com as chaves públicas. Chaves no PC de quem monta (como hoje, sem o Key Vault):
   `python tools\publicacao\publicacao.py pedido --sequencia N` (ver `tools/publicacao/README.md`). Com o Key
   Vault: no Portal, em Configurações → Publicação, "Preparar declaração" e baixar `pedido-de-declaracao.json`.
2. Rode:

   ```
   python raiz.py assinar --pedido pedido-de-declaracao.json --raiz E:\raiz-privada.pem --raiz-publica E:\raiz.pem
   ```

3. A ferramenta mostra cada chave (papel e key_id) e a validade. **Confira cada key_id com o que o
   Portal mostra.** Se bater, digite `SIM` e a senha.
4. Ela grava `declaracao.json` ao lado do pedido. Envie esse arquivo no Portal; ele confere com a raiz
   antes de valer.

A validade é a do pedido (365 dias por padrão); `--dias N` muda, até 366. Mais de um ano é recusado.

## Conferir

```
python raiz.py conferir --raiz-publica E:\raiz.pem --declaracao declaracao.json
python raiz.py conferir --raiz-publica E:\raiz.pem --raiz E:\raiz-privada.pem
```

A primeira diz se a declaração vale e até quando. A segunda pede a senha e confirma que a privada abre e
é desta raiz (bom fazer uma vez por ano, para saber que a senha e o pendrive continuam bons).

## Se perder o pendrive ou a senha

As chaves do Key Vault continuam valendo até a declaração vencer. Nesse prazo, crie uma raiz nova,
troque o `raiz.pem` do repositório e reinstale o Agent com ela (plano, seção 5.1).
