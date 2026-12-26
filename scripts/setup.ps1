# One-click local setup & optional launch script for ScoreOS (Windows PowerShell)
param(
    [switch]$Start,
    [switch]$WithOfflineEmbeddings
)
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

Write-Host "==> ScoreOS Local Setup" -ForegroundColor Cyan

# 1. Find a real Python 3.11+ interpreter (prefer 3.12 / 3.13; skip Microsoft Store stub)
function Find-RealPython {
    $candidates = @(
        @{ Exe = "py"; Args = @("-3.12") },
        @{ Exe = "py"; Args = @("-3.13") },
        @{ Exe = "py"; Args = @("-3.11") },
        @{ Exe = "py"; Args = @("-3") },
        @{ Exe = "python"; Args = @() },
        @{ Exe = "python3"; Args = @() }
    )
    foreach ($c in $candidates) {
        $cmd = Get-Command $c.Exe -ErrorAction SilentlyContinue
        if (-not $cmd) { continue }
        if ($cmd.Source -like "*WindowsApps*" -and $c.Exe -ne "py") { continue }
        try {
            $verOut = & $cmd.Source @($c.Args) -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}')" 2>$null
            if ($LASTEXITCODE -eq 0 -and $verOut) {
                $parts = $verOut.Trim().Split('.')
                $maj = [int]$parts[0]; $min = [int]$parts[1]
                if ($maj -eq 3 -and $min -ge 11) {
                    return @{ Exe = $cmd.Source; Args = $c.Args; Version = $verOut.Trim(); Minor = $min }
                }
            }
        } catch {
            continue
        }
    }
    return $null
}

$py = Find-RealPython
if (-not $py) {
    Write-Host "ERROR: Python 3.11-3.13 is required. Install Python 3.12 from https://www.python.org/downloads/ (check 'Add Python to PATH') and re-run." -ForegroundColor Red
    exit 1
}
Write-Host "    Using Python $($py.Version) ($($py.Exe))"
if ($py.Minor -ge 14) {
    Write-Host "    WARNING: Python $($py.Version) detected. Python 3.12 or 3.13 is recommended for prebuilt binary wheels." -ForegroundColor Yellow
}

# 2. Validate Node.js (>= 22.22.2 or 24+)
$nodeCmd = Get-Command node -ErrorAction SilentlyContinue
if (-not $nodeCmd) {
    Write-Host "ERROR: Node.js 22.22+ (or 24 LTS) is required. Install it from https://nodejs.org/ and re-run." -ForegroundColor Red
    exit 1
}
$nodeVer = (& $nodeCmd.Source -p "process.versions.node").Trim()
$nv = $nodeVer.Split('.') | ForEach-Object { [int]$_ }
$nodeOk = ($nv[0] -ge 24) -or ($nv[0] -eq 22 -and ($nv[1] -gt 22 -or ($nv[1] -eq 22 -and $nv[2] -ge 2)))
if (-not $nodeOk) {
    Write-Host "ERROR: Node.js v$nodeVer is too old. Please install Node.js 22.22.2+ or 24 LTS from https://nodejs.org/ and re-run." -ForegroundColor Red
    exit 1
}
Write-Host "    Using Node.js v$nodeVer"

# 3. Backend virtual environment & dependencies
$VenvDir = Join-Path $RepoRoot "backend\.venv"
$VenvPy = Join-Path $VenvDir "Scripts\python.exe"
if (-not (Test-Path $VenvPy)) {
    Write-Host "==> Creating Python virtual environment..."
    & $py.Exe @($py.Args) -m venv $VenvDir
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path $VenvPy)) {
        Write-Host "ERROR: Failed to create virtual environment at $VenvDir." -ForegroundColor Red
        exit 1
    }
}

Write-Host "==> Installing backend dependencies (preferring prebuilt wheels)..."
& $VenvPy -m pip install --upgrade pip --quiet
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Failed to upgrade pip." -ForegroundColor Red
    exit 1
}
& $VenvPy -m pip install --prefer-binary -r (Join-Path $RepoRoot "backend\requirements.txt")
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Failed to install backend dependencies. Check your internet connection or use Python 3.12/3.13." -ForegroundColor Red
    exit 1
}

if ($WithOfflineEmbeddings) {
    Write-Host "==> Installing optional offline embeddings (fastembed)..."
    & $VenvPy -m pip install --prefer-binary "fastembed>=0.6.0"
    if ($LASTEXITCODE -ne 0) {
        Write-Host "WARNING: Optional fastembed installation failed. You can also install it in one click from Settings -> AI Providers." -ForegroundColor Yellow
    }
}

# 4. Frontend dependencies & production build (enables single-server mode)
Write-Host "==> Installing frontend dependencies..."
$FrontendDir = Join-Path $RepoRoot "frontend"
if (Test-Path (Join-Path $FrontendDir "package-lock.json")) {
    npm --prefix $FrontendDir ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) {
        Write-Host "    npm ci failed; retrying with npm install..." -ForegroundColor Yellow
        npm --prefix $FrontendDir install --no-audit --no-fund
    }
} else {
    npm --prefix $FrontendDir install --no-audit --no-fund
}
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Failed to install frontend dependencies." -ForegroundColor Red
    exit 1
}

Write-Host "==> Building frontend..."
npm --prefix $FrontendDir run build
if ($LASTEXITCODE -ne 0) {
    Write-Host "ERROR: Frontend build failed." -ForegroundColor Red
    exit 1
}

# 5. Copy .env.example if .env doesn't exist
$EnvFile = Join-Path $RepoRoot ".env"
$EnvExample = Join-Path $RepoRoot ".env.example"
if ((-not (Test-Path $EnvFile)) -and (Test-Path $EnvExample)) {
    Copy-Item $EnvExample $EnvFile
    Write-Host "==> Created .env from .env.example"
}

Write-Host "`nSetup complete!" -ForegroundColor Green
Write-Host "Start ScoreOS anytime with:"
Write-Host "  backend\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000"
Write-Host "Then open http://127.0.0.1:8000 in your browser.`n"

if ($Start) {
    Write-Host "==> Starting ScoreOS server at http://127.0.0.1:8000 ..." -ForegroundColor Cyan
    # Open browser only after backend responds healthy (prevents ERR_CONNECTION_REFUSED on first run)
    Start-Process powershell -WindowStyle Hidden -ArgumentList @(
        "-NoProfile", "-Command",
        "for (`$i=0; `$i -lt 45; `$i++) { try { `$r = Invoke-WebRequest -Uri 'http://127.0.0.1:8000/api/v1/health' -UseBasicParsing -TimeoutSec 2; if (`$r.StatusCode -eq 200) { Start-Process 'http://127.0.0.1:8000'; exit 0 } } catch {}; Start-Sleep -Seconds 1 }"
    ) | Out-Null
    & $VenvPy -m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000
}
