$ErrorActionPreference = 'Stop'

$job = Get-Content -LiteralPath $env:PORTAL_JOB_ARQUIVO -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $job.itens) {
    throw 'Nenhum item de teste foi recebido.'
}

foreach ($item in $job.itens) {
    Write-Output "Item recebido: $($item.chave) - $($item.rotulo)"
}
