# One supervisor owns the local model server and integrated Telegram process.
$ErrorActionPreference = "Stop"
$projectPath = Split-Path -Parent $PSScriptRoot
Push-Location $projectPath
try {
    & "$projectPath/.venv/Scripts/python.exe" -m app.core.local_service_supervisor
    if ($LASTEXITCODE -ne 0) { throw "El supervisor terminó con código $LASTEXITCODE." }
}
finally { Pop-Location }
