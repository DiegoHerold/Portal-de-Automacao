#Requires -Version 5.1
<#
.SYNOPSIS
    Configura a assinatura (uma vez): a raiz no pendrive, as chaves deste PC e a declaração assinada pela raiz.

.DESCRIPTION
    Junta os passos de tools/raiz/README.md e tools/publicacao/README.md. Cada passo pula se já estiver feito, e nada
    é sobrescrito. Pede três senhas (16 caracteres ou mais, não aparecem): a da raiz, a da chave agent e a da chave
    conteudo (a do botão "Assinar esta pasta" da janela). Guarde as três num cofre de senhas, separadas do pendrive.

      1. raiz.py criar        -> <pendrive>\raiz-privada.pem (cifrada) e <pendrive>\raiz.pem
      2. copia raiz.pem       -> contracts\release\v1\raiz\raiz.pem (faça o commit)
      3. publicacao.py criar-chave --papel agent e --papel conteudo -> %USERPROFILE%\Portal Biason - chaves\
      4. publicacao.py pedido -> o pedido de declaração com as duas chaves públicas
      5. raiz.py assinar      -> declaracao.json (confira os key_id e digite SIM)

    Depois: envie o declaracao.json no Portal (Configurações > Publicação > Enviar declaração assinada) e monte o
    instalador de novo (ele leva a raiz para as máquinas).

.EXAMPLE
    .\tools\raiz\configurar-assinatura.ps1              (a raiz numa pasta deste PC, cifrada com a senha)
    .\tools\raiz\configurar-assinatura.ps1 -Pasta E:\   (a raiz num pendrive, fora do PC)
#>
param(
    # Onde fica a raiz (cifrada com a senha). Padrão: uma pasta deste PC; um pendrive (E:\) a deixa fora do PC.
    [Alias('Pendrive')][string]$Pasta = (Join-Path $env:USERPROFILE 'Portal Biason - raiz'),
    [int]$Sequencia = 1
)

$ErrorActionPreference = 'Stop'
$raizDoRepo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$python = Join-Path $raizDoRepo 'backend\.venv\Scripts\python.exe'
if (-not (Test-Path $python)) { $python = 'python' }
$ferramentaDaRaiz = Join-Path $raizDoRepo 'tools\raiz\raiz.py'
$publicacao = Join-Path $raizDoRepo 'tools\publicacao\publicacao.py'
$chaves = Join-Path $env:USERPROFILE 'Portal Biason - chaves'
$raizNoRepo = Join-Path $raizDoRepo 'contracts\release\v1\raiz\raiz.pem'

function Rodar([string[]]$Argumentos) {
    & $python @Argumentos
    if ($LASTEXITCODE -ne 0) { throw "falhou: python $($Argumentos -join ' ')" }
}

New-Item -ItemType Directory -Force $Pasta | Out-Null
$privadaDaRaiz = Join-Path $Pasta 'raiz-privada.pem'
$publicaDaRaiz = Join-Path $Pasta 'raiz.pem'

Write-Host "1/5 A raiz (cifrada com a senha) em $Pasta" -ForegroundColor Cyan
if (Test-Path $privadaDaRaiz) { Write-Host '   já existe: pulando' } else { Rodar @($ferramentaDaRaiz, 'criar', '--pasta', $Pasta) }

Write-Host '2/5 A raiz pública no repositório' -ForegroundColor Cyan
New-Item -ItemType Directory -Force (Split-Path -Parent $raizNoRepo) | Out-Null
if (Test-Path $raizNoRepo) {
    if ((Get-FileHash $raizNoRepo).Hash -ne (Get-FileHash $publicaDaRaiz).Hash) { throw "$raizNoRepo existe e é de outra raiz: nada foi trocado." }
    Write-Host '   já está: pulando'
} else {
    Copy-Item $publicaDaRaiz $raizNoRepo
    Write-Host "   copiada para $raizNoRepo (faça o commit)"
}

Write-Host '3/5 As chaves deste PC (agent e conteudo)' -ForegroundColor Cyan
foreach ($papel in 'agent', 'conteudo') {
    if (Test-Path (Join-Path $chaves "chave-$papel-privada.pem")) { Write-Host "   chave $papel já existe: pulando" }
    else { Write-Host "   chave $papel (a senha da conteudo é a do botão Assinar)"; Rodar @($publicacao, 'criar-chave', '--papel', $papel) }
}

Write-Host '4/5 O pedido de declaração' -ForegroundColor Cyan
$trabalho = Join-Path $env:TEMP "declaracao-portal-biason-$(Get-Date -Format yyyyMMddHHmmss)"
New-Item -ItemType Directory -Force $trabalho | Out-Null
$pedido = Join-Path $trabalho 'pedido-de-declaracao.json'
Rodar @($publicacao, 'pedido', '--sequencia', "$Sequencia", '--saida', $pedido)

Write-Host '5/5 A raiz assina a declaração (confira os key_id e digite SIM)' -ForegroundColor Cyan
Push-Location $trabalho
try { Rodar @($ferramentaDaRaiz, 'assinar', '--pedido', $pedido, '--raiz', $privadaDaRaiz, '--raiz-publica', $publicaDaRaiz) }
finally { Pop-Location }

$declaracao = Join-Path $trabalho 'declaracao.json'
Write-Host ''
Write-Host "Pronto. Envie $declaracao no Portal:" -ForegroundColor Green
Write-Host '   Configurações > Publicação > Enviar declaração assinada'
Write-Host "Depois: monte o instalador de novo (ele leva a raiz) e guarde uma cópia de $Pasta fora deste PC" -ForegroundColor Yellow
Write-Host '(pendrive, rede ou cofre): sem cópia, se este PC morrer, todas as máquinas precisam ser reinstaladas.'
