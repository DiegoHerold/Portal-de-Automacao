# Publicação assinada (release/v1)

Status: vigente (Fase 2 do Agent novo; a entrada e assinar no PC, Fase 5). Plano: `docs/agent/plano.md`, seção 5.

Uma versão (do Agent, de automação, de runtime ou de navegador) só é instalada se o manifesto dela
estiver assinado por uma chave que a raiz declarou, com o papel certo, e se o pacote bater com o
manifesto. O Portal confere antes de servir o pacote; o Agent confere de novo antes de abrir. As chaves
de papel ficam no Azure Key Vault ou, sem ele, num arquivo cifrado com senha no PC de quem publica
(`tools/publicacao`); para quem confere não muda nada.

```
raiz (ECDSA P-256, privada cifrada num pendrive)      pública em raiz/raiz.pem (Git; embutida no Agent)
  └─ assina a declaração de chaves                    declaracao-de-chaves (até 366 dias, sequência crescente)
       ├─ chave de papel agent    (Key Vault ou PC) ─┐
       └─ chave de papel conteudo (Key Vault ou PC) ─┴─ assinam o manifesto   manifesto-assinado
                                                          ├─ pacote: tamanho e SHA-256 (e cada arquivo do ZIP)
                                                          └─ automação: a entrada (como rodar)
```

## Arquivos

| Arquivo | O quê |
|---|---|
| `manifesto.schema.json` | O que a chave assina: tipo, chave, versão, piso, data, commit, pacote, entrada (automação), arquivos, dependências |
| `manifesto-assinado.schema.json` | Envelope `{manifesto, assinaturas}`; é o que o Agent recebe |
| `declaracao-de-chaves.schema.json` | `{declaracao, assinatura}`, assinada pela raiz |
| `pedido-de-declaracao.schema.json` | O que o Portal gera para a ferramenta da raiz assinar |
| `pedido-de-assinatura.schema.json` | O que o Portal gera para assinar uma versão de automação no PC (`tools/publicacao assinar-automacao`) |
| `common.schema.json` | Formatos comuns (sha256, key_id, data, versão, papel, chave pública, assinatura) |
| `codigos-de-recusa.json` | Os 10 códigos de recusa, com descrição |
| `test-vectors.json` | Vetores: JCS, key_id, assinatura, versões, declaração e cadeia inteira com ataques |
| `raiz/raiz.pem` | Raiz pública. Ainda não existe: vem da ferramenta `tools/raiz` |

Exemplos válidos e inválidos de cada schema: `contracts/examples/*/documents/` (`manifesto*`,
`declaracao-de-chaves*`, `pedido-de-declaracao*`, `pedido-de-assinatura*`).

## Formato

- **JSON canônico:** JCS (RFC 8785). Chaves ordenadas pelas unidades UTF-16 (não pelos code points);
  textos em UTF-8, escapando só `"`, `\` e controles U+0000 a U+001F (`\b \f \n \r \t` na forma curta,
  os outros em `\u00xx` minúsculo); `\/` vira `/`; DEL, U+0080 e U+2028 ficam literais.
- **Perfil do contrato:** só strings, inteiros, booleanos, null, listas e objetos. Inteiros em decimal,
  até ±(2^53-1); `-0` vira `0`. Recusa com `MANIFESTO_INVALIDO`: número com casa decimal ou expoente
  (mesmo `1.0`), chave JSON repetida, surrogate solto, NaN, texto que não é UTF-8, BOM.
- **key_id:** 16 primeiros hex (minúsculos) de SHA-256 do DER da SubjectPublicKeyInfo (ponto não
  comprimido: `ExportSubjectPublicKeyInfo()` no .NET, `public_bytes(DER, SubjectPublicKeyInfo)` no
  `cryptography`). Vale o DER, não o texto do PEM. Não depende do nome da chave no Key Vault.
- **Assinatura (ES256):** ECDSA P-256 com SHA-256 sobre os bytes do JCS. O digest (SHA-256 do JCS) é o
  `value` do `POST {vault}/keys/{chave}/sign` com `alg: ES256`. A assinatura vai em **IEEE P1363**
  (`r||s`, 64 bytes) em **base64url sem padding** (86 caracteres), como o Key Vault devolve. DER,
  padding `=`, base64 padrão (`+`, `/`) ou outro tamanho: não confere. `s` alto (n−s) também confere;
  não se exige s baixo. (O cadastro do Agent, `enrollment/v1`, usa DER: são coisas diferentes.)
- **Datas:** UTC até o segundo, com `Z` (`2026-11-27T12:00:00Z`).
- **Versões:** SemVer 2.0, comparadas pela precedência do SemVer (pré-lançamento antes do lançamento;
  identificadores numéricos por número, os outros por ASCII; metadados depois do `+` não contam).
- **Limites:** envelope até 1 048 576 bytes; declaração até 65 536; até 4 assinaturas, 8 chaves
  declaradas, 5 000 arquivos e 2 000 wheels.

### Manifesto

`formato` (`biason-release/1`), `tipo` (`agent`, `automacao`, `pasta`, `runtime`, `navegador`), `chave`, `versao`,
`versao_minima`, `publicado_em`, `commit` (opcional), `pacote {sha256, tamanho}`, `arquivos` (opcional:
`[{caminho, sha256, tamanho}]`, o pacote é um ZIP e a lista é exatamente a dos arquivos dele, sem as
pastas), `dependencias` (opcional: `{lock_sha256, wheels: [{nome, sha256}]}`) e `entrada` (obrigatória nos
tipos `automacao` e `pasta` e proibida nos outros). Tipo `agent` exige chave de papel `agent`; os outros, `conteudo`.

**Tipo `pasta` (Fase 5c, ADR-042):** o código de uma pasta local, assinado na janela da máquina com a chave de conteúdo
do PC de quem publica. Não tem `pacote` nem `dependencias`; `arquivos` é obrigatório e é exatamente a lista dos
arquivos da pasta (sem `.git`, `.venv`/`venv`, caches, `node_modules`, `*.pyc`, `.env`, `desktop.ini` e `Thumbs.db`).
O Portal serve o envelope em `GET /agent-gateway/attempts/{id}/pasta/manifesto`; o Agent confere a cadeia e a janela
confere, na pasta da máquina, cada arquivo contra a lista antes de rodar a `entrada` (só Python). Arquivo a mais, a
menos ou mudado: não roda.

#### Entrada (como rodar a automação)

O Agent só aprende a rodar uma automação pela `entrada`, que vai **assinada** no manifesto: o Portal nunca
manda caminho, script ou linha de comando (regra S3 do plano, `docs/agent/plano.md`). Um Portal invadido
não consegue mudar o que roda sem uma assinatura nova da chave de conteúdo. O Agent não lê o
`automation.yaml` do pacote; o Portal tira a entrada dele (`entrypoint` e `execution.mode`) ao montar o
manifesto.

| Campo | O quê |
|---|---|
| `modo` | `tela` (ocupa a máquina sozinha, ADR-019), `navegador` ou `segundo_plano` |
| `tipo` | `powershell-script`, `executable`, `python-module` ou `python-function` |
| `caminho` | Só e obrigatório em `powershell-script` e `executable`: o script ou o `.exe`, com as regras de `arquivos[].caminho`, e **precisa ser um dos `arquivos[].caminho`** |
| `modulo` | Só e obrigatório em `python-module` e `python-function`: identificadores com ponto (`automacao.etapas`), até 200 caracteres |
| `funcao` | Só e obrigatório em `python-function`: um identificador, até 100 caracteres |
| `argumentos` | Opcional: até 32 textos, cada um até 512 caracteres, sem caracteres de controle (U+0000 a U+001F e DEL). Vão um a um, na ordem; nunca uma linha montada |

`additionalProperties: false`: campo fora da tabela é `MANIFESTO_INVALIDO`. `browser-playwright` e `externa`
não têm entrada: a primeira ainda não roda pelo Agent (o Portal recusa preparar a assinatura), a segunda é
do modo direto e não tem pacote.

### Declaração de chaves

`{"declaracao": {"formato": "biason-chaves/1", "emitida_em", "valida_ate", "sequencia", "chaves":
[{"key_id", "papel", "chave_publica"}]}, "assinatura": {"key_id" (da raiz), "alg": "ES256",
"assinatura"}}`. A raiz assina o JCS de `declaracao`. A declaração vigente vai ao Agent em
`GET /agent-gateway/confianca/declaracao`.

### Pedido de declaração

O Portal (Configurações → Publicação → Preparar declaração) lê as chaves públicas do Key Vault e baixa
`pedido-de-declaracao.json`: `formato` (`biason-pedido-de-chaves/1`), `gerado_em`, `sequencia` (a da
declaração nova), `validade_dias` (1 a 366) e `chaves [{key_id, papel, chave_publica, descricao?}]`. A
ferramenta da raiz recalcula cada key_id, mostra papel e key_id, pede confirmação e a senha e grava
`declaracao.json` com `emitida_em` = agora e `valida_ate` = agora + `validade_dias`. A `descricao` só
aparece para a pessoa (sem caracteres de controle nem de direção de texto) e não vai para a declaração.
Sem o Key Vault, quem faz o pedido é `tools/publicacao/publicacao.py pedido`, com as chaves públicas
deste PC (exige as duas: `agent` e `conteudo`).

### Pedido de assinatura (assinar no PC)

O Portal (Automações › Técnico › Assinar e publicar, sem Key Vault) baixa `pedido-de-assinatura.json`:
`formato` (`biason-pedido-de-assinatura/1`), `pedido` (o id no Portal), `versao_id`, `automacao` (o nome,
só para a pessoa), `gerado_em`, `valido_ate` (24 h), `hash_do_manifesto` e `manifesto` (tipo `automacao`,
com a entrada). `tools/publicacao/publicacao.py assinar-automacao` confere o pedido com o schema, as regras
que o schema não expressa (abaixo) e o hash, mostra o que vai assinar, pede SIM e a senha da chave de
conteúdo e grava o envelope (`manifesto-assinado`). Só o `manifesto` é assinado.

### No Portal e no Agent

- **Publicar** (Automações › Técnico › Assinar e publicar): o Portal monta o manifesto do pacote guardado
  (tipo `automacao`, a chave da automação, a versão, `versao_minima` `0.0.0` enquanto não houver como subir
  o piso, o commit quando é SHA do Git, o pacote, cada arquivo do ZIP e a entrada) e mostra o hash. Com o
  Key Vault, depois do login Microsoft da conta de publicação, pede a assinatura do digest ao Key Vault
  (`POST {cofre}/keys/{chave}/{versão}/sign`, `api-version=7.4`, `ES256`), confere com a chave **declarada**
  e só então grava o envelope. Sem ele, recebe o envelope assinado no PC
  (`POST /publicacao/versoes/{id}/assinatura`), confere a cadeia inteira, exige que o manifesto seja o de
  um pedido aberto daquela versão e que o pacote guardado bata, e grava igual.
- **Declaração:** o upload (Configurações › Publicação) é conferido contra `raiz/raiz.pem` e exige
  sequência maior que a vigente (a mesma declaração de novo não muda nada).
- **Agent:** `GET /api/v1/agent-gateway/attempts/{id}/package/manifesto` (envelope) e
  `GET /api/v1/agent-gateway/confianca/declaracao` (declaração vigente); o pacote só sai com a cadeia
  válida no Portal (`contracts/enrollment/v1/README.md`).

## Verificação

A ordem faz parte do contrato: com mais de um problema, vale o código do primeiro passo que falha.

| Passo | Recusa |
|---|---|
| 1. Raiz pinada existe e é P-256 | `RAIZ_INVALIDA` |
| 2. Declaração na forma do contrato (abaixo) | `MANIFESTO_INVALIDO` |
| 3. `assinatura.key_id` é o da raiz e a assinatura confere | `RAIZ_INVALIDA` |
| 4. `agora <= valida_ate` | `DECLARACAO_VENCIDA` |
| 5. `sequencia >=` maior sequência já vista | `DECLARACAO_ANTIGA` |
| 6. Envelope e manifesto na forma do contrato | `MANIFESTO_INVALIDO` |
| 7. Alguma assinatura é de chave declarada | `CHAVE_DESCONHECIDA` |
| 8. Alguma dessas é do papel que o tipo exige | `PAPEL_ERRADO` |
| 9. Alguma dessas confere com o JCS do manifesto | `ASSINATURA_INVALIDA` |
| 10. `versao >= versao_minima` e `versao >=` piso de quem verifica | `ABAIXO_DO_PISO` |
| 11. Tamanho do pacote (lendo no máximo tamanho + 1 bytes) | `TAMANHO_DIFERENTE` |
| 12. SHA-256 do pacote, antes de abrir | `HASH_DIFERENTE` |
| 13. Se há `arquivos`: o ZIP tem exatamente esses arquivos (nome repetido, a mais, faltando ou ZIP que não abre: `HASH_DIFERENTE`); cada um com o tamanho (`TAMANHO_DIFERENTE`) e o SHA-256 (`HASH_DIFERENTE`) declarados | idem |

Regras de forma que o schema não expressa (implementar também):

- declaração: `valida_ate` depois de `emitida_em` e no máximo 366 dias depois; cada `key_id` é o
  calculado da `chave_publica`; `chave_publica` é P-256; key_id únicos;
- envelope: key_id das assinaturas únicos; manifesto: caminhos únicos e nomes de wheel únicos;
- manifesto: `entrada.caminho`, quando há, é um dos `arquivos[].caminho` (sem `arquivos`, não há caminho
  que valha);
- tudo: o perfil de JSON acima (sem casa decimal, sem chave repetida).

A sequência igual à já vista é aceita. O piso local é do Agent (a maior `versao_minima` já aceita para
aquela chave); o Portal verifica sem piso. Quem guarda a maior sequência vista é quem verifica.

## Códigos de recusa

Fonte única em `codigos-de-recusa.json`: `MANIFESTO_INVALIDO`, `RAIZ_INVALIDA`, `DECLARACAO_VENCIDA`,
`DECLARACAO_ANTIGA`, `CHAVE_DESCONHECIDA`, `PAPEL_ERRADO`, `ASSINATURA_INVALIDA`, `ABAIXO_DO_PISO`,
`TAMANHO_DIFERENTE`, `HASH_DIFERENTE`.

## Raiz

- A pública fica em `raiz/raiz.pem` (vai para o Git; na Fase 3, embutida no Agent). Enquanto não
  existir, o Portal mostra "raiz não criada" e não publica, e toda verificação recusa com
  `RAIZ_INVALIDA`.
- A privada nunca entra no repositório: fica cifrada com senha (16 caracteres ou mais) no pendrive.
  Ferramenta e instruções em `tools/raiz/README.md`.

## Vetores de teste

`test-vectors.json`, gerado com chaves P-256 reais (as privadas não foram guardadas). Cada caso traz
tudo o que precisa; nada depende de outro arquivo.

- `jcs.vetores`: `{descricao, entrada (texto JSON), canonico, sha256_hex}`; `jcs.recusados`:
  `{descricao, entrada, codigo}`.
- `key_id.vetores`: `{descricao, chave_publica, spki_der_sha256_hex, key_id}` (inclui a mesma chave
  com CRLF).
- `assinatura`: `chave_publica`, `documento`, `documento_jcs`, `digest_sha256_hex`, `digest_base64url`,
  `documento_alterado` e `vetores [{descricao, assinatura, valida}]` (nenhuma vale para o documento
  alterado).
- `versoes.vetores`: `{a, b, comparacao}` (-1, 0, 1); `versoes.invalidas`: textos que não são SemVer.
- `declaracao.casos`: `{nome, descricao, agora, sequencia_vista, raiz (PEM ou null), declaracao,
  resultado ("aceita" | "recusa"), codigo?, conferencia?}`.
- `cadeia.casos`: `{nome, descricao, agora, sequencia_vista, piso (ou null), raiz (PEM ou null),
  declaracao, envelope | envelope_texto, pacote_base64 (base64 padrão), resultado, codigo?,
  conferencia?}`. `envelope_texto` aparece quando o caso só existe no texto (número `N.0`, chave
  repetida). `conferencia` traz valores intermediários (`manifesto_jcs`, `digest_sha256_hex`,
  `digest_base64url`, `assinado_por`).

Ataques cobertos: sem assinatura, chave errada, arquivo trocado, ZIP truncado, tamanho maior, abaixo do
piso, abaixo da versão mínima, chave fora da declaração, chave revogada, papel errado (nos dois
sentidos), declaração vencida, sequência menor, assinatura de outra versão, assinatura em DER, manifesto
alterado depois de assinado, arquivo interno diferente, declaração de outra raiz, raiz ausente, número
com casa decimal e chave JSON repetida. Da entrada (assinados por chave válida, recusados pela forma):
automação sem entrada, `entrada.caminho` fora dos arquivos e Agent com entrada; `valido-powershell` é uma
entrada com caminho e argumentos que vale.

Os casos da `cadeia` foram gerados de novo em 30/11/2026 (Fase 5, a entrada), com chaves novas, os mesmos
pacotes e o mesmo sentido de cada caso; as outras seções não mudaram.

## Implementações

| Onde | O quê |
|---|---|
| `backend/modules/shared/infrastructure/confianca.py` | Portal e simulador: JCS, key_id, verificação da cadeia, montagem do manifesto, do envelope e do pedido |
| `tools/raiz/raiz.py` | Ferramenta da raiz (só `cryptography`): JCS e conferência próprios, testados contra os mesmos vetores |
| `agent/` (Biason.Agent.Confianca) | Agent .NET: os mesmos vetores; `Manifesto.Entrada` traz a entrada lida |
| `tools/publicacao/publicacao.py` | Assinar no PC (chaves `agent` e `conteudo`): versões do Agent e, pelo pedido de assinatura, de automação |

Testes do Portal: `backend/tests/contracts/test_release.py` (vetores), `test_confianca.py` (montagem e
leitura), `test_ferramenta_raiz.py` (ferramenta da raiz) e `test_publicacao_de_automacao.py` (assinar
automação no PC).
