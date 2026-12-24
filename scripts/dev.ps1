# Launches ScoreOS backend and frontend in separate terminal windows
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Start-Process powershell -ArgumentList "-NoExit", "-File", (Join-Path $PSScriptRoot "start-backend.ps1")
Start-Process powershell -ArgumentList "-NoExit", "-File", (Join-Path $PSScriptRoot "start-frontend.ps1")
Write-Host "ScoreOS starting: Frontend -> http://localhost:5173 | Backend -> http://127.0.0.1:8000/docs"
