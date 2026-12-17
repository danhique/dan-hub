# Build completo do app Windows (usado pelo GitHub Actions; também roda localmente).
#   powershell -ExecutionPolicy Bypass -File desktop\build-windows.ps1 -Version 0.2.1 -Repo dono/dan-hub
param([string]$Version = "0.2.0", [string]$Repo = "")
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
function Run($what, [scriptblock]$cmd) {
    Write-Host "==> $what"
    & $cmd
    if ($LASTEXITCODE -and $LASTEXITCODE -ne 0) { throw "$what falhou (código $LASTEXITCODE)" }
}

Push-Location "$root\web"
Run "npm ci" { npm ci --no-audit --no-fund }
Run "npm run build" { npm run build }
Pop-Location

Run "pip install" { python -m pip install --upgrade pip; python -m pip install -r "$root\server\requirements.txt" -r "$root\agent\requirements.txt" pyinstaller pystray pillow }

$build = @{ version = $Version; repo = $Repo } | ConvertTo-Json -Compress
[IO.File]::WriteAllText("$root\server\danhub\_build.json", $build)

Push-Location "$root\desktop"
Run "pyinstaller" { python -m PyInstaller DanHub.spec --noconfirm --clean }
Pop-Location

Write-Host "==> selftest"
$env:DANHUB_DATA = Join-Path ([IO.Path]::GetTempPath()) "danhub-selftest"
$out = Join-Path ([IO.Path]::GetTempPath()) "selftest-out.txt"
$p = Start-Process -FilePath "$root\desktop\dist\DanHub\DanHubCLI.exe" -ArgumentList "--selftest" -PassThru `
     -RedirectStandardOutput $out -RedirectStandardError "$out.err" -NoNewWindow
$null = $p.Handle  # necessário para o PowerShell guardar o código de saída
$finished = $p.WaitForExit(180000)
Get-Content $out -ErrorAction SilentlyContinue | Select-Object -Last 60
Get-Content "$out.err" -ErrorAction SilentlyContinue | Select-Object -Last 60
if (-not $finished) { $p.Kill(); throw "Selftest do executável travou (mais de 3 min)" }
if ($p.ExitCode -ne 0) { throw "Selftest do executável falhou (código $($p.ExitCode))" }
# o executável principal (sem console) também precisa passar no teste
$p2 = Start-Process -FilePath "$root\desktop\dist\DanHub\DanHub.exe" -ArgumentList "--selftest" -PassThru
$null = $p2.Handle
if (-not $p2.WaitForExit(180000)) { $p2.Kill(); throw "Selftest do DanHub.exe travou" }
if ($p2.ExitCode -ne 0) { throw "Selftest do DanHub.exe falhou (código $($p2.ExitCode))" }
Remove-Item Env:\DANHUB_DATA
Write-Host "selftest OK"

$iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
if (-not (Test-Path $iscc)) { Run "instalar Inno Setup" { choco install innosetup -y --no-progress } }
New-Item -ItemType Directory -Force -Path "$root\release\apps" | Out-Null
Run "iscc" { & $iscc "/DAppVersion=$Version" "$root\desktop\installer.iss" }
Write-Host "Instalador: $root\release\DanHub-Setup.exe"
