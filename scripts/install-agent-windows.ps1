# Dan Hub — instala o agente no Windows e o inicia automaticamente no login.
#
# Uso (PowerShell, na pasta do projeto, SEM precisar de administrador):
#   powershell -ExecutionPolicy Bypass -File scripts\install-agent-windows.ps1 -Hub https://192.168.0.10:8443
#
# O que faz:
#   1. Copia o agente para %LOCALAPPDATA%\DanHub\agent e cria um ambiente virtual.
#   2. Faz o pareamento (você confere a impressão digital e digita o código no Dan Hub).
#   3. Cria uma tarefa agendada "Dan Hub Agent" que roda no SEU login (sem privilégios elevados).
param(
    [Parameter(Mandatory = $true)][string]$Hub,
    [string]$Fingerprint = "",
    [string]$Python = "py"
)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$dest = Join-Path $env:LOCALAPPDATA "DanHub\agent"

Write-Host "Instalando agente em $dest" -ForegroundColor Cyan
New-Item -ItemType Directory -Force -Path $dest | Out-Null
Copy-Item -Recurse -Force "$root\agent\*" $dest
Set-Location $dest

if (-not (Test-Path ".venv\Scripts\python.exe")) { & $Python -m venv .venv }
& .\.venv\Scripts\python.exe -m pip install --upgrade pip | Out-Null
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt

$pairArgs = @("-m", "danhub_agent", "pair", $Hub)
if ($Fingerprint) { $pairArgs += @("--fingerprint", $Fingerprint) }
& .\.venv\Scripts\python.exe @pairArgs
if ($LASTEXITCODE -ne 0) { throw "Pareamento não concluído." }
Write-Host ""
Write-Host "Pareado! Agora o agente vai iniciar sozinho sempre que você entrar no Windows." -ForegroundColor Green

# pythonw = sem janela de console. A janela de consentimento de tela continua aparecendo.
$action = New-ScheduledTaskAction -Execute "$dest\.venv\Scripts\pythonw.exe" -Argument "-m danhub_agent run" -WorkingDirectory $dest
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName "Dan Hub Agent" -Action $action -Trigger $trigger -Settings $settings `
    -Description "Agente Dan Hub (rede doméstica)" -Force | Out-Null
Start-ScheduledTask -TaskName "Dan Hub Agent"

Write-Host ""
Write-Host "Agente instalado e em execução." -ForegroundColor Green
Write-Host "Política local (tela, energia, comandos, pasta): $env:APPDATA\DanHub\agent.toml"
Write-Host "Para remover: Unregister-ScheduledTask -TaskName 'Dan Hub Agent'"
