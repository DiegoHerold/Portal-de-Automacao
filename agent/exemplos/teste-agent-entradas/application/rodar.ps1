$ErrorActionPreference = 'Stop'

$job = Get-Content -LiteralPath $env:PORTAL_JOB_ARQUIVO -Raw -Encoding UTF8 | ConvertFrom-Json
$mensagem = [string]$job.parametros.mensagem
if ([string]::IsNullOrWhiteSpace($mensagem)) {
    throw 'Preencha a mensagem de teste.'
}

if ($job.parametros.formato -eq 'maiusculas') {
    $mensagem = $mensagem.ToUpperInvariant()
}

Write-Output "Mensagem: $mensagem"
Write-Output "Quantidade: $($job.parametros.quantidade)"
