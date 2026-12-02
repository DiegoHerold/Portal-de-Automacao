$ErrorActionPreference = 'Stop'

Write-Output 'Inicio do teste de logs.'
for ($passo = 1; $passo -le 5; $passo++) {
    Start-Sleep -Seconds 2
    Write-Output "Mensagem $passo de 5."
}
[Console]::Error.WriteLine('Linha de teste escrita no stderr.')
Write-Output 'Fim do teste de logs.'
