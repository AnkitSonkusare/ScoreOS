# Starts the ScoreOS Vite frontend locally on http://localhost:5173
$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $PSScriptRoot
npm --prefix (Join-Path $RepoRoot "frontend") run dev
