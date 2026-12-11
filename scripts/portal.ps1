#Requires -Version 5.1
<#
.SYNOPSIS
    Sobe e derruba o Portal de Automacoes nativamente no Windows
    (docs/visao-geral.md, "Como rodar").

.DESCRIPTION
    Processos gerenciados: PostgreSQL dedicado, API (uvicorn), worker e beat
    (Celery) e frontend (Next.js standalone). O Redis roda como servico do
    Windows e nao e iniciado/parado aqui.

    Dados, logs e PIDs ficam fora do repositorio, em PORTAL_DATA_DIR
    (padrao: %LOCALAPPDATA%\PortalAutomacoes).

.EXAMPLE
    .\scripts\portal.ps1 setup           # instala dependencias, .env, banco e build
    .\scripts\portal.ps1 start
    .\scripts\portal.ps1 status
    .\scripts\portal.ps1 stop
    .\scripts\portal.ps1 open-firewall   # libera 3000/8000 para a rede local
#>

param(
    [Parameter(Position = 0)]
    [ValidateSet('setup', 'start', 'stop', 'restart', 'status', 'open-firewall')]
    [string]$Command = 'status'
)

$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
$backendDir = Join-Path $repoRoot 'backend'
$frontendDir = Join-Path $repoRoot 'frontend'
$envFile = Join-Path $backendDir '.env'
$python = Join-Path $backendDir '.venv\Scripts\python.exe'

$dataDir = if ($env:PORTAL_DATA_DIR) { $env:PORTAL_DATA_DIR } else { Join-Path $env:LOCALAPPDATA 'PortalAutomacoes' }
$pgData = Join-Path $dataDir 'postgres'
$packagesDir = Join-Path $dataDir 'packages'
$logDir = Join-Path $dataDir 'logs'
$runDir = Join-Path $dataDir 'run'

$apiPort = 8000
$frontendPort = 3000
$managedPgPort = 5433
$tlsCiphers = 'ECDHE+AESGCM:ECDHE+CHACHA20:!aNULL:!eNULL:!MD5:!DSS'
$httpsScript = Join-Path $PSScriptRoot 'https-do-portal.cjs'
$defaultHttpsPort = 8443

function Write-Step([string]$Message) {
    Write-Host ">> $Message" -ForegroundColor Cyan
}

function New-Secret([int]$Bytes = 32) {
    $buffer = New-Object byte[] $Bytes
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($buffer)
    return ([BitConverter]::ToString($buffer) -replace '-', '').ToLowerInvariant()
}

function Read-EnvFile {
    $values = @{}
    foreach ($line in Get-Content -LiteralPath $envFile -Encoding UTF8) {
        if ($line -match '^\s*([A-Za-z_][A-Za-z0-9_]*)=(.*)$') { $values[$Matches[1]] = $Matches[2].Trim() }
    }
    return $values
}

function Get-LanAddress {
    $route = Get-NetRoute -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
        Sort-Object { $_.RouteMetric + (Get-NetIPInterface -InterfaceIndex $_.InterfaceIndex -AddressFamily IPv4).InterfaceMetric } |
        Select-Object -First 1
    if ($route) {
        $address = Get-NetIPAddress -InterfaceIndex $route.InterfaceIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | Select-Object -First 1
        if ($address) { return $address.IPAddress }
    }
    return 'localhost'
}

function Test-TcpPort([int]$Port) {
    $client = New-Object Net.Sockets.TcpClient
    try {
        $connect = $client.BeginConnect('127.0.0.1', $Port, $null, $null)
        return ($connect.AsyncWaitHandle.WaitOne(1000) -and $client.Connected)
    } catch {
        return $false
    } finally {
        $client.Close()
    }
}

function Test-Http([string]$Url) {
    try {
        $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5
        return ($response.StatusCode -lt 500)
    } catch {
        return $false
    }
}

function Wait-Until([scriptblock]$Condition, [string]$Description, [int]$TimeoutSeconds = 60) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    while ((Get-Date) -lt $deadline) {
        if (& $Condition) { return }
        Start-Sleep -Milliseconds 500
    }
    throw "Timeout aguardando $Description. Veja os logs em $logDir."
}

function Invoke-Native([string]$Exe, [string[]]$Arguments, [string]$WorkingDirectory = $repoRoot) {
    Push-Location $WorkingDirectory
    try {
        & $Exe @Arguments
        if ($LASTEXITCODE -ne 0) { throw "$Exe $($Arguments -join ' ') falhou (exit $LASTEXITCODE)." }
    } finally {
        Pop-Location
    }
}

# -- PostgreSQL dedicado --------------------------------------------------

function Get-PgBin {
    $pgCtl = Get-Command pg_ctl.exe -ErrorAction SilentlyContinue
    if ($pgCtl) { return Split-Path -Parent $pgCtl.Source }
    # So pastas de versao (18, 17...): ha outras ali, como psqlODBC, que nao sao numero.
    $installed = Get-ChildItem 'C:\Program Files\PostgreSQL' -Directory -ErrorAction SilentlyContinue |
        Where-Object { $_.Name -match '^\d+$' } | Sort-Object { [int]$_.Name } -Descending | Select-Object -First 1
    if ($installed) { return Join-Path $installed.FullName 'bin' }
    throw 'PostgreSQL nao encontrado. Instale com: winget install PostgreSQL.PostgreSQL.18'
}

function Test-ManagedPostgres {
    return (Read-EnvFile)['PORTAL_MANAGED_POSTGRES'] -eq 'true'
}

# Porta do PostgreSQL dedicado: a do backend\.env (a API conecta nela), senao a padrao.
function Get-ManagedPgPort {
    if (Test-Path $envFile) {
        $port = (Read-EnvFile)['POSTGRES_PORT']
        if ($port) { return [int]$port }
    }
    return $managedPgPort
}

function Test-PostgresPronto {
    # A porta abre antes de o banco aceitar conexoes (ex.: recuperando depois de um desligamento
    # brusco). pg_isready so devolve 0 quando ele aceita.
    & (Join-Path (Get-PgBin) 'pg_isready.exe') -h 127.0.0.1 -p (Get-ManagedPgPort) -q 2>$null | Out-Null
    return $LASTEXITCODE -eq 0
}

# O banco do Portal esta rodando? (pg_ctl status: 0 rodando, 3 parado; confere o postmaster.pid e o processo.)
function Test-ManagedPostgresRodando {
    # Com ErrorActionPreference Stop, o PowerShell 5.1 transforma a saida de erro do pg_ctl em excecao.
    $anterior = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try { & (Join-Path (Get-PgBin) 'pg_ctl.exe') status -D $pgData *> $null } catch { } finally { $ErrorActionPreference = $anterior }
    return $LASTEXITCODE -eq 0
}

# O processo principal do banco morreu (PC desligado sem parar o Portal, terminal que abriu o Portal fechado) e um
# filho dele ficou vivo segurando a porta: sem isto o stop falha ("No such process") e o start acha a porta ocupada.
# So encerra filhos do postgres.exe cujo pai e o PID do postmaster.pid deste banco e que ja nao existe.
function Stop-PostgresOrfaos {
    $pidFile = Join-Path $pgData 'postmaster.pid'
    if (-not (Test-Path $pidFile)) { return }
    $linha = Get-Content $pidFile -TotalCount 1
    if ($linha -notmatch '^\d+$') { return }
    $principal = [int]$linha
    if (Get-Process -Id $principal -ErrorAction SilentlyContinue) { return }
    $orfaos = @(Get-CimInstance Win32_Process -Filter "Name='postgres.exe' AND ParentProcessId=$principal" |
        Where-Object { $_.CommandLine -like '*--forkchild*' })
    if ($orfaos.Count -eq 0) { return }
    Write-Step "Encerrando $($orfaos.Count) processo(s) do PostgreSQL que ficaram sem o principal (PID $principal)"
    foreach ($orfao in $orfaos) { Stop-Process -Id $orfao.ProcessId -Force -ErrorAction SilentlyContinue }
    Wait-Until { -not (Test-TcpPort (Get-ManagedPgPort)) } 'a porta do PostgreSQL liberar' 15
}

function Start-ManagedPostgres {
    if (-not (Test-ManagedPostgres)) { return }
    if (-not (Test-ManagedPostgresRodando)) { Stop-PostgresOrfaos }
    $port = Get-ManagedPgPort
    if (Test-TcpPort $port) {
        # Porta aberta sem o banco do Portal rodando: e outro programa (ex.: outro PostgreSQL).
        # Sem esta checagem a API conectaria nele e as migrations falhariam na senha.
        if (-not (Test-Path (Join-Path $pgData 'postmaster.pid'))) {
            throw "A porta $port ja esta em uso por outro programa (veja: Get-NetTCPConnection -LocalPort $port -State Listen). Escolha uma porta livre para o banco do Portal, por exemplo 5434, em POSTGRES_PORT no backend\.env e rode de novo."
        }
    } else {
        Write-Step "Iniciando PostgreSQL dedicado (porta $port)"
        # Sem -w: com -w o pg_ctl herda os handles do terminal e pode nao retornar.
        Start-Process -FilePath (Join-Path (Get-PgBin) 'pg_ctl.exe') -WindowStyle Hidden `
            -ArgumentList @('start', '-D', "`"$pgData`"", '-o', "`"-p $port`"", '-l', "`"$(Join-Path $logDir 'postgres.log')`"") | Out-Null
        Wait-Until { Test-TcpPort $port } 'o PostgreSQL' 30
    }
    # Mesmo com a porta aberta, espera aceitar conexoes antes das migrations.
    Wait-Until { Test-PostgresPronto } 'o PostgreSQL aceitar conexoes (recuperacao)' 120
}

function Stop-ManagedPostgres {
    if (-not (Test-ManagedPostgres)) { return }
    if (-not (Test-ManagedPostgresRodando)) {
        # Ja parado (ou o principal morreu): nada para o pg_ctl parar; so sobram os filhos orfaos, se houver.
        Stop-PostgresOrfaos
        return
    }
    if (-not (Test-TcpPort (Get-ManagedPgPort))) { return }
    Write-Step 'Parando PostgreSQL dedicado'
    Invoke-Native (Join-Path (Get-PgBin) 'pg_ctl.exe') @('stop', '-D', $pgData, '-m', 'fast', '-w')
}

function Initialize-ManagedPostgres {
    if (-not (Test-ManagedPostgres) -or (Test-Path (Join-Path $pgData 'PG_VERSION'))) { return }

    Write-Step "Criando cluster PostgreSQL dedicado em $pgData (porta $(Get-ManagedPgPort))"
    $config = Read-EnvFile
    $bin = Get-PgBin
    $passwordFile = Join-Path $runDir 'pgpass.tmp'
    [IO.File]::WriteAllText($passwordFile, $config['POSTGRES_PASSWORD'], (New-Object Text.UTF8Encoding $false))
    try {
        Invoke-Native (Join-Path $bin 'initdb.exe') @(
            '-D', $pgData, '-U', $config['POSTGRES_USER'], '-A', 'scram-sha-256',
            "--pwfile=$passwordFile", '-E', 'UTF8', '--locale=C')
    } finally {
        Remove-Item -LiteralPath $passwordFile -Force -ErrorAction SilentlyContinue
    }
    Add-Content -LiteralPath (Join-Path $pgData 'postgresql.conf') -Value "`nport = $(Get-ManagedPgPort)`nlisten_addresses = '127.0.0.1'"

    Start-ManagedPostgres
    $env:PGPASSWORD = $config['POSTGRES_PASSWORD']
    try {
        Invoke-Native (Join-Path $bin 'createdb.exe') @(
            '-h', '127.0.0.1', '-p', "$(Get-ManagedPgPort)", '-U', $config['POSTGRES_USER'], $config['POSTGRES_DB'])
    } finally {
        Remove-Item Env:\PGPASSWORD -ErrorAction SilentlyContinue
    }
}

# -- TLS ------------------------------------------------------------------

# Certificado emitido pela CA da empresa (cadeia completa em PEM) e a chave.
# Com os dois no backend\.env a API sobe so em HTTPS (TLS 1.2 ou superior).
function Get-TlsSettings {
    if (-not (Test-Path $envFile)) { return $null }
    $values = Read-EnvFile
    $cert = $values['PORTAL_TLS_CERT']
    $key = $values['PORTAL_TLS_KEY']
    if (-not $cert -and -not $key) { return $null }
    if (-not $cert -or -not $key) { throw 'Defina PORTAL_TLS_CERT e PORTAL_TLS_KEY juntos no backend\.env.' }
    foreach ($file in @($cert, $key)) {
        if (-not (Test-Path -LiteralPath $file)) { throw "Arquivo TLS nao encontrado: $file" }
    }
    $publicUrl = $values['BACKEND_PUBLIC_URL']
    if (-not $publicUrl -or -not $publicUrl.StartsWith('https://')) {
        throw 'Com TLS, BACKEND_PUBLIC_URL precisa ser https:// com o nome que esta no certificado.'
    }
    return @{ Cert = $cert; Key = $key; PublicUrl = $publicUrl.TrimEnd('/') }
}

# HTTPS do Portal (ADR-067): a porta que os Agents e o SDK usam, com o certificado da CA interna da Biason.
# O servico 'https' (scripts\https-do-portal.cjs) termina o TLS e repassa para a API local; a API segue em HTTP
# para o frontend. Nao combina com PORTAL_TLS_CERT (a API ja em HTTPS).
function Get-HttpsSettings {
    if (-not (Test-Path $envFile)) { return $null }
    $values = Read-EnvFile
    $cert = $values['PORTAL_HTTPS_CERT']
    $key = $values['PORTAL_HTTPS_KEY']
    if (-not $cert -and -not $key) { return $null }
    if (-not $cert -or -not $key) { throw 'Defina PORTAL_HTTPS_CERT e PORTAL_HTTPS_KEY juntos no backend\.env.' }
    if ($values['PORTAL_TLS_CERT']) { throw 'Use PORTAL_HTTPS_CERT/KEY (HTTPS do Portal) ou PORTAL_TLS_CERT/KEY (a API em HTTPS), nao os dois.' }
    $port = if ($values['PORTAL_HTTPS_PORT']) { [int]$values['PORTAL_HTTPS_PORT'] } else { $defaultHttpsPort }
    return @{ Cert = $cert; Key = $key; Port = $port }
}

# Confere o certificado antes de subir (chave do par, validade, nomes); devolve o resumo ou para com a causa.
function Assert-HttpsCertificate([hashtable]$Https) {
    $anterior = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $saida = & node $httpsScript --conferir --cert $Https.Cert --chave $Https.Key 2>&1
    } finally { $ErrorActionPreference = $anterior }
    # No PowerShell 5.1 cada linha do stderr vira ErrorRecord: "$_" devolve so o texto da linha.
    $texto = (@($saida) | ForEach-Object { "$_" }) -join "`n"
    if ($LASTEXITCODE -ne 0) { throw "HTTPS do Portal: $($texto.Trim())" }
    return $texto | ConvertFrom-Json
}

# Com TLS, o health check usa o nome do certificado: a validacao nunca e desligada.
function Get-ApiHealthUrl {
    $tls = Get-TlsSettings
    if ($tls) { return "$($tls.PublicUrl)/health" }
    return "http://127.0.0.1:$apiPort/health"
}

# -- Setup ----------------------------------------------------------------

function Initialize-EnvFile {
    if (Test-Path $envFile) {
        Write-Step 'backend\.env ja existe; mantendo'
        return
    }
    Write-Step 'Gerando backend\.env'
    $lan = Get-LanAddress
    $overrides = @{
        'SECRET_KEY'                = New-Secret
        'POSTGRES_PASSWORD'         = New-Secret 24
        'POSTGRES_PORT'             = "$managedPgPort"
        'LOCAL_STORAGE_PATH'        = $packagesDir
        'BACKEND_PUBLIC_URL'        = "http://${lan}:$apiPort"
    }
    $lines = foreach ($line in Get-Content -LiteralPath (Join-Path $backendDir '.env.example') -Encoding UTF8) {
        if ($line -match '^([A-Z_0-9]+)=' -and $overrides.ContainsKey($Matches[1])) {
            "$($Matches[1])=$($overrides[$Matches[1]])"
        } else {
            $line
        }
    }
    $text = (@($lines) + @('', '# Cluster dedicado criado e iniciado por scripts/portal.ps1.', 'PORTAL_MANAGED_POSTGRES=true', '')) -join "`n"
    # Sem BOM: um BOM viraria parte do nome da primeira variavel.
    [IO.File]::WriteAllText($envFile, $text, (New-Object Text.UTF8Encoding $false))
}

function Install-BackendDependencies {
    if (-not (Test-Path $python)) {
        Write-Step 'Criando virtualenv do backend (Python 3.12)'
        Invoke-Native 'py' @('-3.12', '-m', 'venv', (Join-Path $backendDir '.venv'))
    }
    Write-Step 'Instalando dependencias do backend'
    Invoke-Native $python @('-m', 'pip', 'install', '--quiet', '--disable-pip-version-check', '-r', 'requirements\dev.txt') $backendDir
}

function Build-Frontend {
    Write-Step 'Instalando dependencias do frontend'
    Invoke-Native 'npm.cmd' @('ci', '--include=dev', '--no-audit', '--no-fund') $frontendDir
    Write-Step 'Gerando build do frontend'
    Invoke-Native 'npm.cmd' @('run', 'build') $frontendDir

    # output: "standalone" nao copia _next/static nem public/ sozinho; sem isso
    # todo chunk JS/CSS responde 404 e a pagina quebra com ChunkLoadError.
    $standalone = Join-Path $frontendDir '.next\standalone'
    $staticTarget = Join-Path $standalone '.next\static'
    if (Test-Path $staticTarget) { Remove-Item -LiteralPath $staticTarget -Recurse -Force }
    Copy-Item -LiteralPath (Join-Path $frontendDir '.next\static') -Destination $staticTarget -Recurse
    $public = Join-Path $frontendDir 'public'
    if (Test-Path $public) { Copy-Item -LiteralPath $public -Destination $standalone -Recurse -Force }
}

function Invoke-Setup {
    foreach ($directory in @($dataDir, $packagesDir, $logDir, $runDir)) {
        New-Item -ItemType Directory -Force -Path $directory | Out-Null
    }
    Install-BackendDependencies
    Initialize-EnvFile
    Initialize-ManagedPostgres
    Build-Frontend
    Write-Step 'Setup concluido. Suba o portal com: .\scripts\portal.ps1 start'
}

# -- Processos ------------------------------------------------------------

function Get-ProcessDefinitions {
    $schedule = Join-Path $runDir 'celerybeat-schedule'
    # --ws-max-size: quadro do WebSocket do Agent ate 1 MiB (contracts/protocol/v1/limits.json); acima, 1009.
    $apiArguments = "-m uvicorn main:app --host 0.0.0.0 --port $apiPort --ws-max-size 1048576"
    $tls = Get-TlsSettings
    # O padrao do uvicorn (--ssl-ciphers TLSv1) so oferece cifras CBC com SHA-1: um cliente
    # TLS 1.2 moderno nao negocia. Aqui so AEAD com troca de chave efemera.
    if ($tls) { $apiArguments += " --ssl-certfile `"$($tls.Cert)`" --ssl-keyfile `"$($tls.Key)`" --ssl-ciphers `"$tlsCiphers`"" }
    # nginx em outra maquina: a API so aceita o IP real (X-Forwarded-For) vindo dela.
    $proxyIps = if (Test-Path $envFile) { (Read-EnvFile)['PORTAL_PROXY_IPS'] } else { $null }
    if ($proxyIps) { $apiArguments += " --forwarded-allow-ips `"127.0.0.1,$proxyIps`"" }
    return @(
        @{ Name = 'api'; File = $python; Directory = $backendDir
           Arguments = $apiArguments }
        # prefork nao funciona no Windows; threads mantem tarefas concorrentes.
        @{ Name = 'worker'; File = $python; Directory = $backendDir
           Arguments = '-m celery -A workers.celery_app.celery_app worker --loglevel=info --pool=threads --concurrency=4 -Q critical,high,normal,low' }
        # Sem o beat, Schedules sao apenas cadastro e nada dispara sozinho.
        @{ Name = 'beat'; File = $python; Directory = $backendDir
           Arguments = "-m celery -A workers.celery_app.celery_app beat --loglevel=info --schedule=`"$schedule`"" }
        @{ Name = 'frontend'; File = 'node'; Directory = (Join-Path $frontendDir '.next\standalone')
           Arguments = 'server.js' }
    ) + @(Get-HttpsDefinition)
}

function Get-HttpsDefinition {
    $https = Get-HttpsSettings
    if (-not $https) { return @() }
    return @(@{ Name = 'https'; File = 'node'; Directory = $repoRoot
        Arguments = "`"$httpsScript`" --cert `"$($https.Cert)`" --chave `"$($https.Key)`" --porta $($https.Port) --destino 127.0.0.1:$apiPort" })
}

function Get-ManagedProcess([string]$Name) {
    $pidFile = Join-Path $runDir "$Name.pid"
    if (-not (Test-Path $pidFile)) { return $null }
    $process = Get-Process -Id ([int](Get-Content -LiteralPath $pidFile)) -ErrorAction SilentlyContinue
    # O Windows reutiliza PIDs: so confia se ainda for python/node.
    if ($process -and $process.ProcessName -in @('python', 'node')) { return $process }
    Remove-Item -LiteralPath $pidFile -Force
    return $null
}

function Start-ManagedProcess([hashtable]$Definition) {
    $name = $Definition.Name
    if (Get-ManagedProcess $name) {
        Write-Step "$name ja esta rodando"
        return
    }
    Write-Step "Iniciando $name"
    $process = Start-Process -FilePath $Definition.File -ArgumentList $Definition.Arguments `
        -WorkingDirectory $Definition.Directory -WindowStyle Hidden -PassThru `
        -RedirectStandardOutput (Join-Path $logDir "$name.out.log") `
        -RedirectStandardError (Join-Path $logDir "$name.err.log")
    Set-Content -LiteralPath (Join-Path $runDir "$name.pid") -Value $process.Id -Encoding Ascii
}

function Stop-ManagedProcess([string]$Name) {
    $process = Get-ManagedProcess $Name
    if ($process) {
        Write-Step "Parando $Name"
        & taskkill.exe /PID $process.Id /T /F | Out-Null
    }
    Remove-Item -LiteralPath (Join-Path $runDir "$Name.pid") -Force -ErrorAction SilentlyContinue
}

function Assert-Installed {
    if (-not (Test-Path $python) -or -not (Test-Path $envFile) -or
        -not (Test-Path (Join-Path $frontendDir '.next\standalone\server.js'))) {
        throw 'Portal ainda nao instalado. Rode primeiro: .\scripts\portal.ps1 setup'
    }
}

function Assert-Redis {
    if (Test-TcpPort 6379) { return }
    $service = Get-Service -Name Redis -ErrorAction SilentlyContinue
    if ($service) {
        Write-Step 'Iniciando servico Redis'
        Start-Service -Name Redis
        Wait-Until { Test-TcpPort 6379 } 'o Redis' 15
        return
    }
    throw 'Redis nao encontrado na porta 6379. Instale com: winget install Redis.Redis'
}

function Invoke-Start {
    Assert-Installed
    foreach ($directory in @($logDir, $runDir)) { New-Item -ItemType Directory -Force -Path $directory | Out-Null }

    Start-ManagedPostgres
    Assert-Redis

    Write-Step 'Aplicando migrations'
    $env:PYTHONPATH = $backendDir
    Invoke-Native $python @('-m', 'alembic', 'upgrade', 'head') $backendDir

    $env:PYTHONUNBUFFERED = '1'
    $env:NODE_ENV = 'production'
    $env:HOSTNAME = '0.0.0.0'
    $env:PORT = "$frontendPort"
    $https = Get-HttpsSettings
    $certificado = if ($https) { Assert-HttpsCertificate $https } else { $null }
    foreach ($definition in Get-ProcessDefinitions) { Start-ManagedProcess $definition }

    $apiHealth = Get-ApiHealthUrl
    Wait-Until { Test-Http $apiHealth } 'a API' 60
    Wait-Until { Test-Http "http://127.0.0.1:$frontendPort/" } 'o frontend' 60
    if ($https) { Wait-Until { Test-TcpPort $https.Port } 'o HTTPS do Portal' 30 }

    $lan = Get-LanAddress
    Write-Host ''
    Write-Host "Portal no ar: http://localhost:$frontendPort (rede local: http://${lan}:$frontendPort)" -ForegroundColor Green
    if ($https) {
        $nome = ($certificado.nomes | Select-Object -First 1) -replace '^(DNS|IP Address):', ''
        Write-Host "HTTPS para os Agents e o SDK: https://${nome}:$($https.Port) (certificado ate $($certificado.valido_ate), $($certificado.dias_restantes) dias)" -ForegroundColor Green
    } elseif (Get-TlsSettings) {
        Write-Host "API em HTTPS: $((Get-TlsSettings).PublicUrl)" -ForegroundColor Green
    } else {
        Write-Host 'ATENCAO: API em HTTP, sem TLS. O modo direto do SDK recusa http://. Defina PORTAL_HTTPS_CERT e PORTAL_HTTPS_KEY no backend\.env.' -ForegroundColor Yellow
    }
    Write-Host "Logs: $logDir"
}

function Invoke-Stop {
    # 'https' sempre: tirar PORTAL_HTTPS_CERT do .env com ele no ar nao pode deixa-lo rodando.
    $names = @(Get-ProcessDefinitions | ForEach-Object { $_.Name }) + @('https') | Select-Object -Unique
    foreach ($name in $names) { Stop-ManagedProcess $name }
    Stop-ManagedPostgres
}

function Show-Status {
    $database = if (Test-Path $envFile) { [int](Read-EnvFile)['POSTGRES_PORT'] } else { $managedPgPort }
    $checks = [ordered]@{
        'postgres' = Test-TcpPort $database
        'redis'    = Test-TcpPort 6379
        'api'      = Test-Http (Get-ApiHealthUrl)
        'worker'   = [bool](Get-ManagedProcess 'worker')
        'beat'     = [bool](Get-ManagedProcess 'beat')
        'frontend' = Test-Http "http://127.0.0.1:$frontendPort/"
    }
    $https = Get-HttpsSettings
    if ($https) { $checks['https'] = [bool](Get-ManagedProcess 'https') -and (Test-TcpPort $https.Port) }
    foreach ($check in $checks.GetEnumerator()) {
        $state = if ($check.Value) { 'UP' } else { 'DOWN' }
        Write-Host ('{0,-10}{1}' -f $check.Key, $state)
    }
    return (@($checks.Values) -notcontains $false)
}

function Open-Firewall {
    $ruleName = 'Portal de Automacoes (rede local)'
    $ports = @($frontendPort, $apiPort)
    $https = Get-HttpsSettings
    if ($https) { $ports += $https.Port }
    $rule = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue
    if ($rule) {
        # A regra antiga nao tinha a porta do HTTPS: acerta as portas em vez de parar.
        $rule | Get-NetFirewallPortFilter | Set-NetFirewallPortFilter -LocalPort $ports
        Write-Step "Regra de firewall ja existia; portas $($ports -join ', ')"
        return
    }
    New-NetFirewallRule -DisplayName $ruleName -Direction Inbound -Action Allow -Protocol TCP `
        -LocalPort $ports -RemoteAddress LocalSubnet -Profile Private, Domain | Out-Null
    Write-Step "Portas $($ports -join ', ') liberadas para a subrede local"
}

switch ($Command) {
    'setup'         { Invoke-Setup }
    'start'         { Invoke-Start }
    'stop'          { Invoke-Stop }
    'restart'       { Invoke-Stop; Invoke-Start }
    'open-firewall' { Open-Firewall }
    'status'        { if (-not (Show-Status)) { exit 1 } }
}
