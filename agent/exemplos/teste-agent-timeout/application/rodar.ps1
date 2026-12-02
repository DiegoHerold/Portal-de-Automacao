$ErrorActionPreference = 'Stop'

Write-Output 'Inicio do teste de tempo limite de 15 segundos.'
Start-Sleep -Seconds 60
Write-Output 'O script terminou sem ser interrompido pelo tempo limite.'
