<#
.SYNOPSIS
  Monta o instalador do Portal Biason (o Agent): publica o vigia, o núcleo e o ícone, gera o PortalBiason.msi e o
  PortalBiasonSetup.exe. As peças usam o .NET 10 instalado no Windows (poucos MB); o Setup instala o .NET se faltar.

.DESCRIPTION
  Tudo sai em agent\artefatos\<versão>\ (fora do Git). A versão vem só de agent\Directory.Build.props.

  -PortalCa       a CA interna que assina o certificado do Portal. Padrão: agent\installer\confianca\portal-ca.pem
                  (a Biason Intranet Root CA, a mesma do nginx do .81). O Agent só confia nela para falar com o
                  Portal (S4). Outra só para teste.
  -PortalUrl      o endereço padrão do Portal dentro do PortalBiasonSetup.exe (o MSI não leva endereço).
  -Certificado    impressão digital (thumbprint) do certificado de assinatura de código da CA interna, no
                  repositório do usuário (Cert:\CurrentUser\My). Sem ele, os arquivos saem sem assinatura
                  Authenticode (servem para teste; o Sophos e o SmartScreen podem barrar).
  -ParaOProjeto   também copia o PortalBiasonSetup.exe para agent\instalador\, com o instalador.json (versão,
                  SHA-256, tamanho, Portal). É dali que o Portal oferece o download, em Máquinas e em Agents.
                  Recusa montagem de teste (Portal em localhost) e instalador sem a raiz de confiança.
  -Raiz           a raiz de confiança pública (padrão: contracts\release\v1\raiz\raiz.pem). Vai no instalador
                  (confianca\raiz.pem): o Agent confere cada versão nova com ela. Sem ela, o Agent instalado não
                  aceita versão nova nenhuma.
  -Publicar       Fase 4: também assina o núcleo desta versão com a chave do Agent deste PC (pede a senha) e grava
                  agent\versoes\<versão>\ (nucleo.zip + manifesto-assinado.json). Faça o commit dessa pasta: o Portal
                  confere e manda primeiro às máquinas do anel piloto e, 24 h depois, a todas. Versão já publicada não
                  muda: suba a versão em Directory.Build.props.
  -VersaoMinima   o piso que vai no manifesto (padrão 0.0.0): nenhuma máquina aceita versão abaixo dele depois de
                  aceitar esta.
  -Chave          a chave privada cifrada do Agent (padrão: %USERPROFILE%\Portal Biason - chaves\chave-agent-privada.pem).

.EXAMPLE
  .\agent\build\montar.ps1 -ParaOProjeto
  .\agent\build\montar.ps1 -Publicar                       (versão nova para as máquinas se atualizarem sozinhas)
  .\agent\build\montar.ps1 -Certificado 0123ABCD... -ParaOProjeto -Publicar
  .\agent\build\montar.ps1 -PortalCa C:\teste\ca.pem -PortalUrl https://localhost:8443     (montagem de teste)
#>
param(
    [string]$PortalCa = (Join-Path (Split-Path -Parent $PSScriptRoot) 'installer\confianca\portal-ca.pem'),
    [string]$PortalUrl = 'https://portaldeautomacoes.intranet.biason.net',
    [string]$Certificado = '',
    [switch]$ParaOProjeto,
    [string]$Raiz = (Join-Path (Split-Path -Parent (Split-Path -Parent $PSScriptRoot)) 'contracts\release\v1\raiz\raiz.pem'),
    [switch]$Publicar,
    [string]$VersaoMinima = '0.0.0',
    [string]$Chave = ''
)

$ErrorActionPreference = 'Stop'
$agent = Split-Path -Parent $PSScriptRoot

function Invoke-Comando {
    param([string]$Arquivo, [string[]]$Argumentos)
    & $Arquivo @Argumentos
    if ($LASTEXITCODE -ne 0) { throw "$Arquivo $($Argumentos -join ' ') falhou ($LASTEXITCODE)" }
}

function Get-CertificadoDeAssinatura {
    if (-not $Certificado) { return $null }
    $cert = Get-ChildItem Cert:\CurrentUser\My | Where-Object { $_.Thumbprint -eq $Certificado.ToUpperInvariant() -and $_.HasPrivateKey }
    if (-not $cert) { throw "certificado $Certificado não encontrado (com chave privada) em Cert:\CurrentUser\My" }
    return $cert
}

function Set-Assinatura {
    param($Cert, [string[]]$Arquivos)
    if (-not $Cert) { return }
    foreach ($arquivo in $Arquivos) {
        $r = Set-AuthenticodeSignature -FilePath $arquivo -Certificate $Cert -HashAlgorithm SHA256
        if ($r.Status -ne 'Valid') { throw "assinatura de $arquivo falhou: $($r.StatusMessage)" }
    }
}

$props = [xml](Get-Content -Raw (Join-Path $agent 'Directory.Build.props'))
$versao = ($props.Project.PropertyGroup | Where-Object { $_.Version } | Select-Object -First 1).Version
if (-not $versao) { throw 'versão não encontrada em Directory.Build.props' }
if (-not (Test-Path $PortalCa)) { throw "CA do Portal não encontrada: $PortalCa" }
if ((Get-Content -Raw $PortalCa) -notmatch '-----BEGIN CERTIFICATE-----') { throw "$PortalCa não é um certificado PEM" }
if ($PortalUrl -notmatch '^https://') { throw 'PortalUrl precisa ser https://' }
if ($ParaOProjeto -and ([uri]$PortalUrl).Host -in @('localhost', '127.0.0.1', '::1')) {
    throw 'montagem de teste (Portal em localhost) não vai para o projeto: tire o -ParaOProjeto'
}
$temRaiz = Test-Path $Raiz
if ($temRaiz -and (Get-Content -Raw $Raiz) -notmatch '-----BEGIN PUBLIC KEY-----') { throw "$Raiz não é uma chave pública PEM" }
if (-not $temRaiz -and $ParaOProjeto) {
    throw "sem a raiz de confiança ($Raiz) o Agent não se atualiza: crie a raiz (tools\raiz\README.md) antes de pôr o instalador no projeto"
}
$repositorio = Split-Path -Parent $agent
if ($Publicar) {
    $destinoDaVersao = Join-Path $agent "versoes\$versao"
    if (Test-Path (Join-Path $destinoDaVersao 'manifesto-assinado.json')) {
        throw "a versão $versao já foi publicada em agent\versoes\$versao (versão publicada não muda): suba a versão em Directory.Build.props"
    }
    $python = Join-Path $repositorio 'backend\.venv\Scripts\python.exe'
    if (-not (Test-Path $python)) { $python = 'python' }
}

$saida = Join-Path $agent "artefatos\$versao"
$publicado = Join-Path $saida 'publicado'
if (Test-Path $saida) { Remove-Item -Recurse -Force $saida }
New-Item -ItemType Directory -Force $publicado | Out-Null
$cert = Get-CertificadoDeAssinatura
Write-Host "Biason Agent $versao -> $saida"

# Cada peça numa pasta, usando o .NET 10 instalado no Windows; o SQLite nativo fica ao lado do núcleo.
$comum = @('-c', 'Release', '-r', 'win-x64', '--self-contained', 'false', '-p:DebugType=none', '-nologo', '-warnaserror')
Invoke-Comando dotnet (@('publish', (Join-Path $agent 'src\Biason.Agent.Core\Biason.Agent.Core.csproj'), '-o', (Join-Path $publicado 'nucleo')) + $comum)
Invoke-Comando dotnet (@('publish', (Join-Path $agent 'src\Biason.Agent.Service\Biason.Agent.Service.csproj'), '-o', (Join-Path $publicado 'vigia')) + $comum)
Invoke-Comando dotnet (@('publish', (Join-Path $agent 'src\Biason.Agent.Bandeja\Biason.Agent.Bandeja.csproj'), '-o', (Join-Path $publicado 'icone')) + $comum)
Invoke-Comando node @((Join-Path $repositorio 'frontend\scripts\compilar-console.cjs'), (Join-Path $publicado 'icone\console'))
# Fase 5 (ADR-037): o host de sessão, que sobe no logon de quem usa o computador e lança as automações na conta dela.
Invoke-Comando dotnet (@('publish', (Join-Path $agent 'src\Biason.Agent.Session\Biason.Agent.Session.csproj'), '-o', (Join-Path $publicado 'sessao')) + $comum)
# Os executáveis que o Produto.wxs instala com nome (o resto de cada pasta entra junto).
foreach ($exe in 'nucleo\PortalBiason.Nucleo.exe', 'vigia\PortalBiason.Servico.exe', 'icone\PortalBiason.Icone.exe', 'sessao\PortalBiason.Sessao.exe') {
    if (-not (Test-Path (Join-Path $publicado $exe))) { throw "faltou $exe na publicação" }
}
Set-Content -Path (Join-Path $publicado 'versao-atual.txt') -Value $versao -NoNewline -Encoding ascii
Copy-Item $PortalCa (Join-Path $publicado 'portal-ca.pem')
if ($temRaiz) {
    Copy-Item $Raiz (Join-Path $publicado 'raiz.pem')
} else {
    Write-Warning "Sem a raiz de confiança ($Raiz): este instalador não aceita versão nova nenhuma (só para teste)."
}
Set-Assinatura $cert (Get-ChildItem -Recurse -Include *.exe, *.dll (Join-Path $publicado '*') | ForEach-Object FullName)

if ($Publicar) {
    # Fase 4: o núcleo assinado com a chave do Agent deste PC (a senha é pedida aqui; nada vai para o Portal sem assinatura).
    $commit = (& git -C $repositorio rev-parse HEAD).Trim()
    $argumentos = @((Join-Path $repositorio 'tools\publicacao\publicacao.py'), 'assinar-versao', '--pasta', (Join-Path $publicado 'nucleo'),
        '--versao', $versao, '--versao-minima', $VersaoMinima, '--saida', $destinoDaVersao)
    if ($commit -match '^[0-9a-f]{40}$') { $argumentos += @('--commit', $commit) }
    if ($Chave) { $argumentos += @('--chave', $Chave) }
    Invoke-Comando $python $argumentos
    Write-Host "Publicada: agent\versoes\$versao (faça o commit; o Portal manda primeiro ao anel piloto)"
}

# --no-incremental: o wixproj não acompanha os arquivos publicados e reaproveitaria o MSI velho do obj.
Invoke-Comando dotnet @('build', (Join-Path $agent 'installer\Biason.Agent.Msi\Biason.Agent.Msi.wixproj'), '-c', 'Release', '-nologo', '--no-incremental',
    "-p:Publicado=$publicado", "-p:TemRaiz=$(if ($temRaiz) { '1' } else { '0' })", '-o', $saida)
$msi = Join-Path $saida 'PortalBiason.msi'
Set-Assinatura $cert @($msi)

Invoke-Comando dotnet @('build', (Join-Path $agent 'installer\Biason.Agent.Setup\Biason.Agent.Setup.wixproj'), '-c', 'Release', '-nologo', '--no-incremental',
    "-p:Msi=$msi", "-p:PortalUrlPadrao=$PortalUrl", '-o', $saida)
$setup = Join-Path $saida 'PortalBiasonSetup.exe'
if ($cert) {
    # O pacote do WiX se assina em duas partes: o motor de dentro e o arquivo inteiro.
    $wix = Get-ChildItem -Recurse -Filter wix.exe (Join-Path $env:USERPROFILE '.nuget\packages\wixtoolset.sdk\5.0.2') | Select-Object -First 1
    $motor = Join-Path $saida 'motor.exe'
    Invoke-Comando $wix.FullName @('burn', 'detach', $setup, '-engine', $motor)
    Set-Assinatura $cert @($motor)
    Invoke-Comando $wix.FullName @('burn', 'reattach', $setup, '-engine', $motor, '-o', $setup)
    Remove-Item $motor
    Set-Assinatura $cert @($setup)
}

if ($ParaOProjeto) {
    # O que o Portal oferece para baixar (backend/modules/fleet/api/instalador_agent.py confere o SHA-256).
    $projeto = Join-Path $agent 'instalador'
    New-Item -ItemType Directory -Force $projeto | Out-Null
    Remove-Item (Join-Path $projeto 'BiasonAgentSetup.exe') -ErrorAction SilentlyContinue  # nome antigo (até 0.1.1)
    Copy-Item $setup (Join-Path $projeto 'PortalBiasonSetup.exe') -Force
    $copiado = Get-Item (Join-Path $projeto 'PortalBiasonSetup.exe')
    $descricao = [ordered]@{
        versao        = $versao
        sha256        = (Get-FileHash -Algorithm SHA256 $copiado.FullName).Hash.ToLowerInvariant()
        tamanho_bytes = $copiado.Length
        portal_url    = $PortalUrl
        montado_em    = (Get-Date).ToUniversalTime().ToString('yyyy-MM-ddTHH:mm:ssZ')
        assinado      = [bool]$cert
    }
    $json = $descricao | ConvertTo-Json
    [IO.File]::WriteAllText((Join-Path $projeto 'instalador.json'), $json + "`n", (New-Object Text.UTF8Encoding($false)))
    Write-Host "No projeto: agent\instalador\PortalBiasonSetup.exe ($versao) e instalador.json"
}

Get-ChildItem $saida -File | Select-Object Name, @{ n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) } } | Format-Table -AutoSize
if (-not $cert) { Write-Warning 'Sem -Certificado: os arquivos saíram sem assinatura Authenticode.' }
