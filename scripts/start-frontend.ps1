# Starts the ScoreOS Vite frontend locally on http://localhost:5173
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
$FrontendDir = Join-Path $RepoRoot "frontend"
if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "ERROR: frontend\node_modules not found." -ForegroundColor Red
    Write-Host "Run .\scripts\setup.bat (or npm --prefix frontend install) first." -ForegroundColor Yellow
    exit 1
}
npm --prefix $FrontendDir run dev
