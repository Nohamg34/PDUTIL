# Publie une nouvelle version :
#   .\release.ps1 1.1.0 "Ce qui change"
# Met à jour le numéro de version, commit, crée le tag v1.1.0 et pousse sur GitHub.
# Le workflow GitHub Actions construit alors l'installateur et crée la Release ;
# les PDUtil installés la proposeront automatiquement au prochain démarrage.
param(
    [Parameter(Mandatory = $true)][string]$Version,
    [string]$Message = ""
)
$ErrorActionPreference = "Continue"  # les outils écrivent sur stderr ; on teste $LASTEXITCODE
Set-Location $PSScriptRoot

if ($Version -notmatch '^\d+\.\d+\.\d+$') { throw "Version attendue au format X.Y.Z" }
if (git status --porcelain) { Write-Host "Des fichiers modifiés seront inclus dans le commit de version." -ForegroundColor Yellow }

$init = "pdutil\__init__.py"
(Get-Content $init -Raw -Encoding UTF8) -replace '__version__ = "[^"]+"', "__version__ = `"$Version`"" |
    Set-Content $init -Encoding UTF8 -NoNewline

$msg = if ($Message) { "Version $Version : $Message" } else { "Version $Version" }
function Invoke-Git { git @args; if ($LASTEXITCODE -ne 0) { throw "git $args a échoué" } }
Invoke-Git add -A
Invoke-Git commit -m $msg
Invoke-Git tag -a "v$Version" -m $msg
Invoke-Git push origin HEAD
Invoke-Git push origin "v$Version"
Write-Host "Tag v$Version poussé : GitHub Actions construit et publie la release." -ForegroundColor Green
