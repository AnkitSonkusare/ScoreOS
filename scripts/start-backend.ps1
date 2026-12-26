# Starts the ScoreOS FastAPI backend locally on 127.0.0.1:8000
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$VenvPy = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Host "ERROR: Virtual environment not found at $VenvPy." -ForegroundColor Red
    Write-Host "Run .\scripts\setup.bat (or powershell -ExecutionPolicy Bypass -File .\scripts\setup.ps1) first." -ForegroundColor Yellow
    exit 1
}
Set-Location (Join-Path $RepoRoot "backend")
& $VenvPy -m uvicorn app.main:app --host 127.0.0.1 --port 8000
