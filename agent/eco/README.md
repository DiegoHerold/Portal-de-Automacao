# Eco: a automação de certificação do Portal Biason

Prova que uma máquina executa direito, sem mexer em nada fora da pasta de trabalho dela. Passa por etapas, itens,
progresso, log, passo com print, arquivo entregue, segredo, e-mail pelo Portal e "parar depois do item". Cada parte só
roda quando o parâmetro dela vem no pedido:

| Parâmetro | O que faz |
|---|---|
| (itens do pedido) | Um passo com print por item; sem itens, um item `eco` |
| `segredo` | Pede o segredo com essa chave (ligado à automação na aba Técnico) e escreve o valor no log de propósito: no Portal tem de aparecer `***` |
| `email_para` | Manda um e-mail pelo Portal (o domínio precisa estar na lista de E-mails) |
| `espera_s` | Segundos parado em cada item, para testar parar e cancelar |

**Auto-teste das versões do Agent:** com o eco publicado e assinado com a chave `biason.eco` (a do
`automation.yaml`), cada máquina que entra em observação com uma versão nova do Portal Biason recebe o eco preso a
ela (origem `auto_teste`). Se ele falhar, o vigia volta para a versão anterior e o Portal pausa a versão; sem o eco
publicado, a observação segue só pela conexão e pelo tempo.

Também serve de modelo para o pacote de qualquer automação Python do Portal Biason: `automation.yaml`, o código, o
`.python-version` com o Python publicado, `requirements.txt` com hashes e as wheels (ADR-035).

## Publicar

1. Publique o Python que ela vai usar (`tools/publicacao/README.md`, "O Python das automações").
2. Monte o pacote com essa versão:

   ```
   backend\.venv\Scripts\python.exe agent\eco\montar.py --python 3.13.9 --saida eco-1.0.0.zip
   ```

   Baixa do PyPI só wheels prontas para Windows x64 e esse Python (nada é compilado). Sem internet: `--wheels PASTA`.
3. No Portal: Automações › Nova automação com o ZIP, e Assinar e publicar.

Teste de ponta a ponta: `backend/tests/db/test_agent_execucao_dotnet.py` (os testes `eco`).
