# Construit PDUtil : exécutables (PyInstaller) puis installateur (Inno Setup).
# Résultat : dist\PDUtil-Setup-<version>.exe
$ErrorActionPreference = "Continue"  # les outils écrivent sur stderr ; on teste $LASTEXITCODE
Set-Location $PSScriptRoot

$py = if (Test-Path ".venv\Scripts\python.exe") { ".venv\Scripts\python.exe" } else { "python" }
$version = (& $py -c "import pdutil; print(pdutil.__version__)").Trim()
Write-Host "== PDUtil $version ==" -ForegroundColor Cyan

if (-not (Test-Path "assets\pdutil.ico")) { & $py tools\make_icon.py }

Write-Host "-- PyInstaller" -ForegroundColor Cyan
& $py -m PyInstaller --noconfirm --clean pdutil.spec
if ($LASTEXITCODE -ne 0) { throw "PyInstaller a échoué" }

$iscc = @(
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "Inno Setup 6 introuvable (winget install JRSoftware.InnoSetup)" }

Write-Host "-- Inno Setup" -ForegroundColor Cyan
& $iscc /Q "/DMyAppVersion=$version" installer.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup a échoué" }

Write-Host "OK : dist\PDUtil-Setup-$version.exe" -ForegroundColor Green
