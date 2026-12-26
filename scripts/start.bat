@echo off
title ScoreOS
powershell -ExecutionPolicy Bypass -NoProfile -Command "Start-Process powershell -WindowStyle Hidden -ArgumentList '-NoProfile','-Command','for ($i=0; $i -lt 45; $i++) { try { $r = Invoke-WebRequest -Uri http://127.0.0.1:8000/api/v1/health -UseBasicParsing -TimeoutSec 2; if ($r.StatusCode -eq 200) { Start-Process http://127.0.0.1:8000; exit 0 } } catch {}; Start-Sleep -Seconds 1 }'"
powershell -ExecutionPolicy Bypass -File "%~dp0start-backend.ps1"
pause
