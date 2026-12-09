# Instala as skills deste repositório no Claude Code desta máquina (~\.claude\skills).
#
#   powershell -ExecutionPolicy Bypass -File skills\instalar.ps1
#
# Copia cada pasta de skills\ (com SKILL.md) por cima da instalada. A skill antiga "nova-automacao", substituída pela
# "portal-automacao", sai da pasta de skills e fica guardada em ~\.claude\skills-antigas (nada é apagado).

$ErrorActionPreference = "Stop"
$origem = $PSScriptRoot
$destino = Join-Path $HOME ".claude\skills"
$antigas = Join-Path $HOME ".claude\skills-antigas"
New-Item -ItemType Directory -Force $destino | Out-Null

foreach ($pasta in Get-ChildItem $origem -Directory) {
    if (-not (Test-Path (Join-Path $pasta.FullName "SKILL.md"))) { continue }
    $alvo = Join-Path $destino $pasta.Name
    if (Test-Path $alvo) { Remove-Item -Recurse -Force $alvo }
    Copy-Item -Recurse $pasta.FullName $alvo
    Write-Host "Instalada: $($pasta.Name) -> $alvo"
}

$velha = Join-Path $destino "nova-automacao"
if (Test-Path $velha) {
    New-Item -ItemType Directory -Force $antigas | Out-Null
    $guardada = Join-Path $antigas ("nova-automacao-" + (Get-Date -Format "yyyyMMdd-HHmmss"))
    Move-Item $velha $guardada
    Write-Host "A skill antiga nova-automacao foi substituída pela portal-automacao e guardada em $guardada"
}
