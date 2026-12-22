# The model comes from OLLAMA_MODEL in .env.
# Session-scoped profile; never edits the user's .env or credentials.
param([string[]]$JarvisArgs = @("--chat"))
$ErrorActionPreference = "Stop"
$projectPath = Split-Path -Parent $PSScriptRoot
$profileSettings = @{
    LLM_PROVIDER = "ollama"; OLLAMA_ENABLED = "true"
    OLLAMA_ALLOW_EXTERNAL_FALLBACK = "false"; LEARNING_ENABLED = "true"; HEADROOM_ENABLED = "false"
}
$previousSettings = @{}
foreach ($settingName in $profileSettings.Keys) {
    $previousSettings[$settingName] = [Environment]::GetEnvironmentVariable($settingName, "Process")
    [Environment]::SetEnvironmentVariable($settingName, $profileSettings[$settingName], "Process")
}
Push-Location $projectPath
try { & "$projectPath/.venv/Scripts/python.exe" "$projectPath/main.py" @JarvisArgs }
finally {
    Pop-Location
    foreach ($settingName in $previousSettings.Keys) {
        [Environment]::SetEnvironmentVariable($settingName, $previousSettings[$settingName], "Process")
    }
}
