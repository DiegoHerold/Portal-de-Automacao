$ErrorActionPreference = 'Stop'

Write-Output 'Execucao pronta para parar pelo Portal.'
for ($intervalo = 1; $intervalo -le 24; $intervalo++) {
    Start-Sleep -Seconds 5
    Write-Output "Ainda executando: $($intervalo * 5) segundos."
}
Write-Output 'Execucao chegou ao fim sem receber Parar.'
