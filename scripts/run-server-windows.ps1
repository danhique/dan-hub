# Dan Hub — instala dependências e inicia o servidor no Windows.
# Uso (PowerShell, na pasta do projeto):  powershell -ExecutionPolicy Bypass -File scripts\run-server-windows.ps1
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location "$root\server"

if (-not (Test-Path ".venv")) {
    Write-Host "Criando ambiente virtual..." -ForegroundColor Cyan
    py -3 -m venv .venv
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip | Out-Null
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt

if (-not (Test-Path "danhub\static\index.html")) {
    Write-Host "Interface não compilada. Compilando (requer Node.js 18+)..." -ForegroundColor Yellow
    Push-Location "$root\web"; npm install; npm run build; Pop-Location
}

# Libera a porta 8443 apenas para redes Privadas (não Públicas)
$rule = Get-NetFirewallRule -DisplayName "Dan Hub (LAN)" -ErrorAction SilentlyContinue
if (-not $rule) {
    try {
        New-NetFirewallRule -DisplayName "Dan Hub (LAN)" -Direction Inbound -Protocol TCP -LocalPort 8443 `
            -Action Allow -Profile Private -RemoteAddress LocalSubnet | Out-Null
        Write-Host "Regra de firewall criada (rede Privada, sub-rede local)." -ForegroundColor Green
    } catch {
        Write-Host "Rode como Administrador uma vez para criar a regra de firewall." -ForegroundColor Yellow
    }
}

& .\.venv\Scripts\python.exe -m danhub
