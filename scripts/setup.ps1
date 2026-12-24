# One-click local setup & optional launch script for ScoreOS (Windows PowerShell)
param(
    [switch]$Start,
    [switch]$WithOfflineEmbeddings
)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "==> ScoreOS Local Setup" -ForegroundColor Cyan

# 1. Check Python & Node
$pyCmd = Get-Command python -ErrorAction SilentlyContinue
if (-not $pyCmd) { $pyCmd = Get-Command py -ErrorAction SilentlyContinue }
if (-not $pyCmd) {
    Write-Error "Python 3.11+ is required. Install it from https://www.python.org/downloads/ and re-run."
}
if (-not (Get-Command node -ErrorAction SilentlyContinue)) {
    Write-Error "Node.js 22.22+ (or 24+) is required. Install it from https://nodejs.org/ and re-run."
}

# 2. Backend virtual environment
$VenvDir = Join-Path $RepoRoot "backend\.venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Host "==> Creating Python virtual environment..."
    & $pyCmd.Source -m venv $VenvDir
}
Write-Host "==> Installing backend dependencies..."
& $VenvPy -m pip install --upgrade pip --quiet
& $VenvPy -m pip install -r (Join-Path $RepoRoot "backend\requirements.txt")

if ($WithOfflineEmbeddings) {
    Write-Host "==> Installing optional offline embeddings (fastembed)..."
    & $VenvPy -m pip install "fastembed>=0.6.0"
}

# 3. Frontend dependencies & production build (enables single-server mode)
Write-Host "==> Installing frontend dependencies..."
npm --prefix (Join-Path $RepoRoot "frontend") install
Write-Host "==> Building frontend..."
npm --prefix (Join-Path $RepoRoot "frontend") run build

# 4. Copy .env.example if .env doesn't exist
$EnvFile = Join-Path $RepoRoot ".env"
$EnvExample = Join-Path $RepoRoot ".env.example"
if ((-not (Test-Path $EnvFile)) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "==> Created .env from .env.example"
}

Write-Host "`nSetup complete!" -ForegroundColor Green
Write-Host "Start ScoreOS anytime with:"
Write-Host "  backend\.venv\Scripts\uvicorn.exe app.main:app --app-dir backend --host 127.0.0.1 --port 8000"
Write-Host "Then open http://127.0.0.1:8000 in your browser.`n"

if ($Start) {
    Start-Process "http://127.0.0.1:8000"
    & $VenvPy -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
}
