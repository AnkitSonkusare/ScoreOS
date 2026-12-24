# Starts the ScoreOS FastAPI backend locally on 127.0.0.1:8000
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location (Join-Path $RepoRoot "backend")
& .\.venv\Scripts\uvicorn.exe app.main:app --host 127.0.0.1 --port 8000
