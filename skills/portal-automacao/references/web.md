# Automação web (sites)

O mesmo modelo num site: lote, etapas, parar, cancelar, Portal e e-mail vêm do SDK, iguais ao desktop. Muda o módulo
do sistema (`<site>.py`), os prints e a forma de encerrar o que travou. Peças de sites já mapeados (eCAC, DET) ficam na
biason-packs: importe de lá antes de escrever.

`execution.mode: navegador` (divide a máquina com outras automações até o limite dela) ou `tela`, se o site só
funciona com a janela visível e ninguém pode usar a máquina.

Confira na documentação atual do Playwright os detalhes de API citados aqui antes de usar. Versões mudam.

## Ferramenta: Playwright para Python

- **Usa o Chrome ou o Edge já instalados** (`channel="chrome"` ou `"msedge"`), sem baixar navegador. Isso ajuda em
  máquinas travadas pela TI.
- **Espera automática** por elemento visível e habilitado, com tempo limite.
- **`playwright codegen <url>`** grava os cliques e sugere seletores. Use para mapear a tela, não como código final.
- **API síncrona**, na thread do lote.
- `playwright` vai para `dependencies` do `pyproject.toml`.

## Do desktop para a web

| Desktop | Web |
|---|---|
| encerrar e abrir o programa no `preparar` | abrir um navegador **próprio da automação** (contexto ou perfil dedicado). Nunca feche o Chrome do usuário |
| login na janela | login no site; a senha vem de `a.segredo("site")`, nunca de log, print ou código |
| `trocar_empresa` + `empresa_ativa` | trocar perfil/CNPJ (ex.: eCAC "Alterar perfil de acesso") e **conferir o CNPJ mostrado na página** antes de cada item |
| `barra_carregada` | esperar um elemento que só existe com a página pronta, não `networkidle` nem tempo fixo |
| avisos conhecidos | modais e banners conhecidos (manutenção, termo de uso) numa lista na configuração; desconhecido não se fecha às cegas |
| `arquivo_estavel` | `page.expect_download()` → `download.save_as(destino)` → conferir tamanho e conteúdo → `a.arquivo(destino)` |
| PrintWindow | `page.screenshot()` (bytes) mascarando campos sensíveis (`mask=`) → `a.passo("...", imagem=bytes)` |
| programa travado → reiniciar | sessão expirada (voltou para o login) ou página presa → `ErroTemporario`; o `a.tentar` fecha o contexto, abre, loga e volta ao item |

## Seletores

- **Prefira o que a pessoa vê:** `get_by_role("button", name="Consultar")`, `get_by_label`, `get_by_text`. XPath e
  classes CSS geradas quebram a cada atualização do site.
- Guarde-os na configuração do projeto, como no desktop.

## Cancelar na web

A API síncrona do Playwright fica presa à thread que a criou: não chame `browser.close()` de outra thread. Duas defesas:

1. **Esperas em passos curtos:** em vez de um `wait_for_selector` de 5 minutos, um laço com tempo limite de 1 s e
   `a.dormir(0.5)` entre as tentativas (o `a.dormir` para no cancelamento).
2. **Encerrar o processo do navegador** (pelo PID do navegador que a automação abriu, com `psutil`) num
   `@a.ao_cancelar`. A chamada presa falha e a execução termina.

## Certificado digital (eCAC, DET, sistemas do governo)

- **A1 (arquivo .pfx):** o Playwright aceita certificado de cliente por arquivo na criação do contexto
  (`client_certificates`). A senha do .pfx vem de `a.segredo(...)`.
- **A3 (token ou cartão), ou certificado instalado no Windows:** o navegador pede para escolher o certificado. A
  política do Chrome/Edge `AutoSelectCertificateForUrls` (configurada pela TI) escolhe sozinha para os sites listados.
  Com perfil dedicado (`launch_persistent_context`), a escolha não depende do perfil do usuário.
- **Gov.br:** o login pode pedir confirmação no celular ou captcha.

## Captcha e confirmação humana

**Não contorne captcha nem verificação humana.** É trabalho de uma pessoa. Com alguém por perto, espere por ela
(SDK 0.17.0, ADR-094):

```python
with a.aguardar_pessoa("CAPTCHA no gov.br", orientacao="Na janela do Chrome dessa máquina, resolva o desafio.",
                       prazo_s=600, imagem=pagina.screenshot()) as espera:
    while captcha_visivel(pagina):
        espera.conferir()   # passou do prazo: PessoaNaoResolveu, e a execução termina com o motivo
        a.dormir(1)
```

- O Portal mostra a espera em **Pendências** na hora, com o print, a máquina e o tempo que falta, e avisa quem
  acompanha a automação (sino e, com o envio ligado, e-mail com o print).
- Conte o prazo pelo login inteiro, não por desafio: se o desafio expira e o site mostra outro, a mesma espera continua.
- Se ninguém precisa estar por perto (ex.: rodada noturna), prefira `a.atencao("O site pediu captcha: entre e
  confirme")` e saia do item (`return`): o item termina com atenção, o lote segue e a pessoa continua depois.

Se o captcha aparecer sempre, o desenho precisa mudar (sessão mantida, outro acesso, API oficial). Discuta com o
usuário.

## Headless ou com janela

- **Sites do governo** costumam bloquear ou se comportar diferente em headless. Comece com a janela visível.
- **Headless** permite rodar com a máquina em uso (modo `navegador` ou `segundo_plano`), mas valide que o site aceita.

## Instabilidade de site

- **Site fora do ar ou lento não é erro do item:** `ErroTemporario` e `a.tentar(..., vezes=3, espera_s=10)`. Se
  persistir, o item fica com erro e o lote segue.
- **Manutenção anunciada:** `ErroFatal("site em manutenção")` para o lote inteiro.
- **Limite de acessos:** `a.dormir(intervalo)` entre itens, com o intervalo na configuração.

## Validação no real

Igual ao desktop: `portal-automacoes testar --rodar --job tests/job_teste.json` e `docs/etapas.md` com a data em que o
site foi visto (sites mudam sem aviso, e a data ajuda a saber se um seletor quebrado é mudança do site).
