$ErrorActionPreference = 'Stop'

$destino = $env:AUTOMATION_ARTIFACTS_PATH
Set-Content -LiteralPath (Join-Path $destino 'resultado.txt') -Value 'Relatorio ficticio do teste do Agent.' -Encoding UTF8

$linhas = @(
    [pscustomobject]@{ codigo = 'T001'; status = 'concluido' }
    [pscustomobject]@{ codigo = 'T002'; status = 'concluido' }
)
$linhas | Export-Csv -LiteralPath (Join-Path $destino 'itens.csv') -NoTypeInformation -Encoding UTF8
Write-Output 'Arquivos gerados: resultado.txt e itens.csv.'
