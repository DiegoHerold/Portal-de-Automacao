# Testar o envio do Portal para o Agent

Os exemplos rodam em segundo plano no Windows com dados fictícios. Cada pacote tem `automation.yaml` na raiz e o script em `application/rodar.ps1`. O Portal preserva a pasta `application/` ao reempacotar o ZIP.

| Pacote | Como testar | Resultado esperado |
| --- | --- | --- |
| `teste-agent-ok` | Execute na máquina escolhida. | Concluída. O log tem as mensagens de início e fim. |
| `teste-agent-falha` | Execute e abra o detalhe da execução. | Falha com a mensagem `Falha planejada para testar o registro de erros no Portal.` |
| `teste-agent-entradas` | Tente enviar sem mensagem. Depois informe `Teste fictício`, quantidade `3` e formato `maiusculas`. | O Portal pede a mensagem no primeiro envio. No segundo, o log mostra a mensagem em maiúsculas e a quantidade. |
| `teste-agent-artefatos` | Execute, abra a aba **Arquivos** da automação e baixe os resultados. | Aparecem `resultado.txt` e `itens.csv`. O CSV tem duas linhas de dados fictícios. |
| `teste-agent-itens` | Cadastre dois itens ativos, por exemplo `T001` e `T002`, na aba de itens da automação. No primeiro teste, selecione só `T001`. No segundo, selecione os dois. | Os logs dos pedidos mostram apenas os itens selecionados, distribuídos nos jobs da execução. |
| `teste-agent-logs` | Acompanhe o log da execução enquanto ela roda. | Cinco mensagens de saída com intervalo de dois segundos e uma linha no stderr. A execução conclui. |
| `teste-agent-cancelamento` | Aguarde a mensagem de início definida no script e clique em **Parar**. Sem intervenção, o script dura dois minutos. | Execução cancelada e as mensagens periódicas param. |
| `teste-agent-timeout` | Deixe rodar sem clicar em **Parar** e mantenha o limite de 15 segundos. | O Agent encerra a execução por tempo limite antes de o script completar sua espera de 60 segundos. |

1. No Portal, em **Máquinas**, confira se o Agent da máquina está aprovado e conectado. A conta de execução precisa estar com uma sessão do Windows iniciada.
2. Em **Runtimes**, confira se a versão `5.1.0` do runtime `powershell` está publicada. A migração de preparo antecipado cadastra esse runtime se ele ainda não existe. Os scripts usam o Windows PowerShell da máquina.
3. Na raiz do repositório, gere um ZIP por automação em `dist/automacoes-exemplo/`:

   ```powershell
   $saida = New-Item -ItemType Directory -Path .\dist\automacoes-exemplo -Force
   Get-ChildItem .\agent\exemplos -Directory -Filter 'teste-agent-*' | ForEach-Object {
       $arquivos = Join-Path $_.FullName '*'
       $zip = Join-Path $saida.FullName ($_.Name + '.zip')
       Compress-Archive -Path $arquivos -DestinationPath $zip -Force
   }
   ```

4. Para cada ZIP, vá a **Automações → Nova automação → Enviar pacote ZIP** e crie o cadastro com uma categoria de teste. Abra a aba **Técnico**, valide a versão se necessário e use **Assinar e publicar**. Para configurar a assinatura local, siga o [guia de publicação](../../tools/publicacao/README.md).
5. Com a assinatura Microsoft ativa, você pode selecionar as máquinas antes de assinar. Para um pacote já assinado, use **Enviar e acompanhar**. Aguarde o estado **Pronta** na máquina. Aí clique em **Executar**, selecione a **Máquina de destino** e confirme. O pedido aparece na **Fila** vinculado à máquina.
6. Abra a execução em **Painel** ou **Histórico** e compare o resultado com a tabela.
