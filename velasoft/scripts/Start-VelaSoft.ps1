param([switch]$SkipInstall)
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
if (-not (Test-Path -LiteralPath '.env')) {
    Copy-Item -LiteralPath '.env.example' -Destination '.env'
}
if (-not (Test-Path -LiteralPath '.venv/Scripts/python.exe')) {
    python -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear el entorno Python.' }
}
$pythonPath = Join-Path $projectRoot '.venv/Scripts/python.exe'
if (-not $SkipInstall) {
    & $pythonPath -m pip install -r backend/requirements.txt
    if ($LASTEXITCODE -ne 0) { throw 'Falló la instalación Python.' }
    Push-Location frontend
    try {
        npm.cmd ci
        if ($LASTEXITCODE -ne 0) { throw 'Falló la instalación npm.' }
    } finally { Pop-Location }
}
Push-Location backend
try {
    & $pythonPath manage.py migrate --noinput
    if ($LASTEXITCODE -ne 0) { throw 'Fallaron las migraciones.' }
    $hasUsers = & $pythonPath manage.py shell -c 'from django.contrib.auth import get_user_model; print(get_user_model().objects.exists())'
    if (-not ($hasUsers -match '^True$')) {
        Write-Host 'Crear cuenta del CEO para este VelaSoft local.'
        $env:VELASOFT_ADMIN_USER = Read-Host 'Usuario (ej. ceo)'
        $securePassword = Read-Host 'Contraseña (12 caracteres o más)' -AsSecureString
        $passwordPointer = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($securePassword)
        try {
            $env:VELASOFT_ADMIN_PASSWORD = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($passwordPointer)
            & $pythonPath manage.py bootstrap
            if ($LASTEXITCODE -ne 0) { throw 'No se pudo crear la cuenta.' }
        } finally {
            [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($passwordPointer)
            Remove-Item Env:VELASOFT_ADMIN_PASSWORD -ErrorAction SilentlyContinue
        }
    }
} finally { Pop-Location }
$env:VELASOFT_PYTHON = $pythonPath
$env:VELASOFT_ROOT = $projectRoot
# Separate hidden helpers. No visible console windows are spawned.
$logPath = Join-Path $projectRoot 'data/logs'
New-Item -ItemType Directory -Path $logPath -Force | Out-Null
$backendProcess = Start-Process -FilePath $pythonPath -ArgumentList @('manage.py','runserver','127.0.0.1:8010','--noreload') -WorkingDirectory (Join-Path $projectRoot 'backend') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logPath 'api.out.log') -RedirectStandardError (Join-Path $logPath 'api.err.log') -PassThru
$workerProcess = Start-Process -FilePath $pythonPath -ArgumentList @('manage.py','worker') -WorkingDirectory (Join-Path $projectRoot 'backend') -WindowStyle Hidden -RedirectStandardOutput (Join-Path $logPath 'worker.out.log') -RedirectStandardError (Join-Path $logPath 'worker.err.log') -PassThru
Write-Host 'VelaSoft: http://127.0.0.1:5175. Ctrl+C cierra los servicios de esta sesión.'
Push-Location frontend
try {
    npm.cmd run dev
} finally {
    Pop-Location
    foreach ($helperProcess in @($backendProcess, $workerProcess)) {
        Stop-Process -Id $helperProcess.Id -ErrorAction SilentlyContinue
    }
    Remove-Item Env:VELASOFT_PYTHON -ErrorAction SilentlyContinue
    Remove-Item Env:VELASOFT_ROOT -ErrorAction SilentlyContinue
}

