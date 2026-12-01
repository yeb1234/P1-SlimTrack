@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "WEB_URL=http://127.0.0.1:12301"
set "API_URL=http://127.0.0.1:12401"

title SlimTrack - start frontend + backend

echo ========================================
echo   SlimTrack one-click start
echo   Frontend: %WEB_URL%/
echo   Backend:  %API_URL%/health
echo ========================================
echo.

where docker >nul 2>nul
if errorlevel 1 (
  echo [ERROR] docker command not found. Install and start Docker Desktop first.
  pause
  exit /b 1
)

docker info >nul 2>&1
if errorlevel 1 (
  echo [1/4] Docker is not running. Starting Docker Desktop...
  if exist "%ProgramFiles%\Docker\Docker\Docker Desktop.exe" (
    start "" "%ProgramFiles%\Docker\Docker\Docker Desktop.exe"
  ) else (
    echo [ERROR] Docker Desktop.exe was not found. Start Docker manually.
    pause
    exit /b 1
  )

  powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$end=(Get-Date).AddMinutes(2); do { docker info *> $null; if ($LASTEXITCODE -eq 0) { exit 0 }; Start-Sleep -Seconds 2 } while ((Get-Date) -lt $end); exit 1"
  if errorlevel 1 (
    echo [ERROR] Docker Desktop was not ready within 2 minutes.
    pause
    exit /b 1
  )
) else (
  echo [1/4] Docker is ready.
)

echo.
echo [2/4] Building and starting frontend, backend and dependencies...
docker compose up -d --build
if errorlevel 1 (
  echo [ERROR] docker compose failed. Recent logs:
  docker compose ps
  docker compose logs --tail=80 slimtrack-mcp slimtrack-web
  pause
  exit /b 1
)

echo.
echo [3/4] Waiting for backend /ready and frontend home...
powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$end=(Get-Date).AddMinutes(3); while ((Get-Date) -lt $end) { try { $a=Invoke-WebRequest -UseBasicParsing '%API_URL%/ready' -TimeoutSec 3; $w=Invoke-WebRequest -UseBasicParsing '%WEB_URL%/' -TimeoutSec 3; if ($a.StatusCode -eq 200 -and $w.StatusCode -eq 200) { exit 0 } } catch {}; Start-Sleep -Seconds 2 }; exit 1"
if errorlevel 1 (
  echo [ERROR] Frontend and backend were not both ready within 3 minutes.
  docker compose ps
  docker compose logs --tail=80 slimtrack-mcp slimtrack-web
  pause
  exit /b 1
)

echo.
echo [4/4] Ready. Opening browser...
start "" "%WEB_URL%/"
docker compose ps
echo.
echo Done. Stop later with: docker compose down
pause
exit /b 0
