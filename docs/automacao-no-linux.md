# Ligar uma automação numa máquina Linux

Guia para quem prepara a máquina. Serve para **qualquer automação** que fale com o Portal pelo SDK
(`portal_automacoes`), em Python ou não. Cada automação segue os mesmos passos; só muda o nome.

> **Situação hoje (26/11/2026).** Tudo aqui funciona com o que já existe, **menos o passo 6**: o SDK
> ainda guarda a chave da máquina só com o DPAPI do Windows e, no Linux, o `inscrever` para com
> "a credencial da instância usa o DPAPI do Windows". Quando o SDK ganhar o cofre do Linux (previsto
> para a Fase 2 de "incluir automação pelo Portal"), este guia vale inteiro, sem mudar nada.

## Como funciona

```
  Servidor .81 (Portal)                       Máquina Linux das automações
 ┌───────────────────────┐                  ┌────────────────────────────────────────┐
 │ fila, cadastro, telas │ ◄──── HTTPS ──── │ systemd                                 │
 │                       │  (a máquina      │  ├─ portal-automacao@ecac-caixa-postal  │
 │                       │   pergunta)      │  └─ portal-automacao@nfse-download      │
 └───────────────────────┘                  └────────────────────────────────────────┘
```

- **O systemd cuida das automações**: liga cada uma quando o computador liga (sem ninguém entrar na
  máquina), religa se cair e guarda o log.
- **A automação não abre porta.** Ela pergunta ao Portal se há trabalho e manda o andamento por HTTPS.
- **O Portal decide o que roda.** Todas as automações da máquina ficam ligadas, esperando.
- Roda no Linux: **segundo plano** (arquivos, banco, APIs) e **navegador** sem tela. Programa de
  janela (Domínio e afins) só em máquina Windows.

## O padrão

| O quê | Onde |
|---|---|
| Usuário que roda tudo | `automacoes` (do sistema, sem login, nunca root) |
| Uma pasta por automação | `/opt/automacoes/<nome>/` |
| Como iniciar a automação | `/opt/automacoes/<nome>/iniciar` (script executável) |
| Variáveis da automação | `/opt/automacoes/<nome>/ambiente` (opcional) |
| Ficha da automação | `/opt/automacoes/<nome>/automacao.json` |
| Chave da máquina | `/opt/automacoes/PortalAutomacoes/instancias/<nome>.json` (só o usuário `automacoes` lê) |
| Serviço | `portal-automacao@<nome>` (um modelo só para todas) |
| Log | `journalctl -u portal-automacao@<nome>` |
| Portas locais, se precisar | faixa `18000–18999`, só `127.0.0.1`, anotadas em `/opt/automacoes/portas.txt` |

`<nome>` é a chave da automação no Portal, a mesma do comando que o Portal mostra (ex.:
`ecac-caixa-postal`): minúsculas, sem acento e sem espaço.

Os comandos abaixo são para Debian/Ubuntu. Em outra distribuição, troque o `apt` pelo gerenciador dela.

---

## Uma vez por máquina

### 1. Usuário e pasta

```bash
sudo useradd --system --create-home --home-dir /opt/automacoes --shell /usr/sbin/nologin automacoes
sudo chmod 750 /opt/automacoes
sudo -u automacoes touch /opt/automacoes/portas.txt
```

### 2. Python

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git
python3 --version    # 3.10 ou mais nova
```

### 3. Confiar no certificado do Portal

O Portal da intranet usa certificado assinado pela CA interna da Biason. A máquina precisa confiar
nela; senão, a conexão falha com `CERTIFICATE_VERIFY_FAILED`. Copie o certificado da CA (o mesmo
`rootCA` do servidor .81, só a parte pública, `.crt`) e instale:

```bash
sudo cp biason-root-ca.crt /usr/local/share/ca-certificates/biason-root-ca.crt
sudo update-ca-certificates
curl -sS https://portaldeautomacoes.intranet.biason.net/api/v1/health    # deve responder sem erro
```

Nunca use `-k` nem desligue a verificação: sem certificado validado, não liga.

### 4. O serviço (modelo para todas as automações)

Crie `/etc/systemd/system/portal-automacao@.service`. O `%i` vira o nome de cada automação:

```ini
[Unit]
Description=Automação %i (Portal de Automações)
Wants=network-online.target
After=network-online.target
# Religa para sempre (sem desistir depois de algumas quedas seguidas).
StartLimitIntervalSec=0

[Service]
User=automacoes
Group=automacoes
WorkingDirectory=/opt/automacoes/%i
EnvironmentFile=-/opt/automacoes/%i/ambiente
ExecStart=/opt/automacoes/%i/.venv/bin/portal-automacoes trabalhar --nome %i -- /opt/automacoes/%i/iniciar
Restart=always
RestartSec=10
TimeoutStopSec=60
# Proteções: sem virar root, /tmp próprio, sistema só leitura fora da pasta das automações.
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=full
ReadWritePaths=/opt/automacoes

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
```

Esse arquivo é o mesmo para todas as automações. Não precisa de um por automação.

---

## Para cada automação

### 5. Pasta, código e SDK

```bash
NOME=ecac-caixa-postal                          # a chave da automação no Portal
sudo -u automacoes mkdir -p /opt/automacoes/$NOME
# Coloque o código na pasta (git clone, cópia...). Ex.:
sudo -u automacoes git clone <repositório> /opt/automacoes/$NOME

cd /opt/automacoes/$NOME
sudo -u automacoes python3 -m venv .venv
sudo -u automacoes .venv/bin/pip install -r requirements.txt     # se a automação tiver
sudo -u automacoes .venv/bin/pip install "portal-automacoes-sdk[direto,imagens] @ https://github.com/DiegoHerold/PortalAutoma--o/archive/refs/heads/master.zip#subdirectory=sdk/python"
```

Automação de **navegador** com Playwright: instale o navegador e as bibliotecas do sistema.

```bash
sudo /opt/automacoes/$NOME/.venv/bin/python -m playwright install-deps chromium
sudo -u automacoes /opt/automacoes/$NOME/.venv/bin/python -m playwright install chromium
```

E rode o navegador sem tela (`headless=True`): não há área de trabalho no serviço.

**Como iniciar.** Crie o script `iniciar` com o comando que roda a automação. É aqui que cada uma tem a
sua flexibilidade (Python, outro programa, um binário):

```bash
sudo -u automacoes tee /opt/automacoes/$NOME/iniciar > /dev/null <<'EOF'
#!/bin/sh
exec /opt/automacoes/ecac-caixa-postal/.venv/bin/python -m ecac_caixa_postal
EOF
sudo chmod 750 /opt/automacoes/$NOME/iniciar
```

O `trabalhar` roda esse script uma vez para cada pedido do Portal, já com o pedido e as credenciais do
job nas variáveis de ambiente (o `Automacao.conectar()` do SDK lê sozinho).

**Ficha da automação.** Um `automacao.json` curto, para quem chegar na máquina saber o que é:

```json
{
  "nome": "ecac-caixa-postal",
  "descricao": "Baixa as mensagens da Caixa Postal do eCAC",
  "tipo": "navegador",
  "responsavel": "Fiscal",
  "porta_local": null
}
```

**Variáveis (opcional).** Se a automação precisa de configuração própria, ponha em `ambiente`, uma por
linha (`CHAVE=valor`), com `chmod 600`. Senhas não vão aqui: ficam em Segurança › Segredos no Portal
e a automação pede com `a.segredo("chave")`.

### 6. Ligar ao Portal

1. No Portal: **Automações › Nova automação › Instalada numa máquina**. Escolha a máquina Linux (ou
   cadastre ali mesmo) e o tipo **Usa o navegador** ou **Segundo plano**. O Portal mostra o código.
2. Na máquina, com o código (vale 30 minutos, uma vez só):

```bash
sudo -u automacoes -H /opt/automacoes/$NOME/.venv/bin/portal-automacoes inscrever \
  --portal https://portaldeautomacoes.intranet.biason.net --codigo ABCD-EFGH-JKLM-NPQR --nome $NOME
```

Deve responder `Inscrita e já aprovada`. A chave da máquina fica em
`/opt/automacoes/PortalAutomacoes/instancias/$NOME.json`, legível só pelo usuário `automacoes`.

> Hoje este é o passo que falha no Linux (ver o aviso no topo).

### 7. Ligar o serviço

```bash
sudo systemctl enable --now portal-automacao@$NOME
systemctl status portal-automacao@$NOME
```

No Portal, a lista **Acompanhamento** da automação fica verde: máquina inscrita, conectada, se
apresentou. Faça o **primeiro teste** com um item só, pela página da automação.

---

## Portas

O normal é **nenhuma**. Se uma automação precisar de uma porta local (uma tela de apoio, um
simulador), siga a regra:

1. Escolha a próxima livre da faixa `18000–18999` e anote em `/opt/automacoes/portas.txt`
   (`18001 ecac-caixa-postal`).
2. Passe pela variável: no arquivo `ambiente`, `PORTAL_PORTA_LOCAL=18001`. A automação lê de lá; porta
   fixa no código, nunca.
3. Escute só em `127.0.0.1`. Nada de `0.0.0.0`: a máquina não recebe conexão de fora.
4. Confira quem está em cada porta: `sudo ss -ltnp | grep 180`.

## Dia a dia

| Para | Comando |
|---|---|
| Ver todas as automações da máquina | `systemctl list-units 'portal-automacao@*'` |
| Ver se uma está rodando | `systemctl status portal-automacao@<nome>` |
| Ver o log ao vivo | `journalctl -u portal-automacao@<nome> -f` |
| Log de hoje | `journalctl -u portal-automacao@<nome> --since today` |
| Reiniciar | `sudo systemctl restart portal-automacao@<nome>` |
| Parar (até ligar de novo) | `sudo systemctl stop portal-automacao@<nome>` |
| Não ligar mais com o computador | `sudo systemctl disable portal-automacao@<nome>` |

Reiniciar a máquina não precisa de nada: as automações habilitadas sobem sozinhas.

## Atualizar uma automação

```bash
cd /opt/automacoes/<nome>
sudo -u automacoes git pull
sudo -u automacoes .venv/bin/pip install -r requirements.txt
sudo systemctl restart portal-automacao@<nome>
```

Reinicie fora de horário de execução: um job em andamento é interrompido e aparece assim no Portal.

## Tirar uma automação da máquina

1. No Portal: na automação, aba **Técnico**, em **Onde roda**: **Revogar** a instância desta máquina.
2. Na máquina:

```bash
sudo systemctl disable --now portal-automacao@<nome>
sudo rm /opt/automacoes/PortalAutomacoes/instancias/<nome>.json
sudo rm -rf /opt/automacoes/<nome>          # só se não for usar mais
```

3. Libere a porta em `portas.txt`, se ela tinha uma.

## Problemas comuns

| O que aparece | Causa e o que fazer |
|---|---|
| `CERTIFICATE_VERIFY_FAILED` | A máquina não confia na CA interna: refaça o passo 3. |
| `código de inscrição inválido, vencido ou já usado` | O código vale 30 min e uma vez só. Gere outro na aba Técnico da automação (Ligação na máquina). |
| `a credencial da instância usa o DPAPI do Windows` | O SDK ainda não tem o cofre do Linux (aviso no topo). |
| `já existe a credencial ...` | Já foi inscrita. Para inscrever de novo, revogue no Portal e apague o `.json` da chave. |
| Serviço religando sem parar (`activating (auto-restart)`) | Veja o motivo em `journalctl -u portal-automacao@<nome> -n 50`. Em geral: `iniciar` sem permissão de execução, `.venv` faltando ou erro no código. |
| Portal mostra "sem sinal" | Serviço parado ou sem rede: `systemctl status` e `curl` do passo 3. |
| Navegador não abre | Faltou o passo do Playwright ou o `headless=True`. |
| `Address already in use` | Duas automações na mesma porta: confira `portas.txt` e `ss -ltnp`. |

## Resumo para cada automação nova

1. Pasta `/opt/automacoes/<nome>` com o código, `.venv` e o SDK.
2. Script `iniciar` executável e `automacao.json`.
3. Nova automação › Instalada numa máquina, no Portal.
4. `portal-automacoes inscrever` com o código.
5. `systemctl enable --now portal-automacao@<nome>`.
6. Primeiro teste com um item.
