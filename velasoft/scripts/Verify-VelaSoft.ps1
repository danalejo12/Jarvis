$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (-not (Test-Path -LiteralPath $pythonPath)) { $pythonPath = 'python' }
Push-Location (Join-Path $projectRoot 'backend')
try {
    & $pythonPath manage.py check
    if ($LASTEXITCODE -ne 0) { throw 'Django check falló.' }
    & $pythonPath manage.py makemigrations --check --dry-run
    if ($LASTEXITCODE -ne 0) { throw 'Migraciones incompletas.' }
    & $pythonPath manage.py test
    if ($LASTEXITCODE -ne 0) { throw 'Pruebas backend fallaron.' }
} finally { Pop-Location }
Push-Location (Join-Path $projectRoot 'frontend')
try {
    npm.cmd test -- --run
    if ($LASTEXITCODE -ne 0) { throw 'Pruebas frontend fallaron.' }
    npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw 'Build frontend falló.' }
} finally { Pop-Location }
