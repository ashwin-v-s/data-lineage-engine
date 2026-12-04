@echo off
setlocal
title Kairos demo launcher - Airflow + warehouse
set "RUNTIME_DIR=/mnt/e/EDI-Metadata_Lineage/demo-authenticated-ingestion/runtime"
set "DISTRO=Ubuntu"

echo ==========================================
echo   Kairos demo launcher (safe to re-run)
echo ==========================================
echo.

echo [1/4] Starting WSL and the Docker engine...
wsl.exe -d %DISTRO% -u root -e systemctl start docker >nul 2>&1
wsl.exe -d %DISTRO% -u root -e sh -c "for i in $(seq 1 60); do docker info >/dev/null 2>&1 && exit 0; sleep 1; done; exit 1"
if errorlevel 1 (
  echo   ERROR: the Docker engine did not become ready.
  goto :fail
)
echo   Docker engine ready.
echo.

echo [2/4] Starting the demo stack (already-running containers are left alone)...
wsl.exe -d %DISTRO% -e sh -c "cd %RUNTIME_DIR% && docker compose up -d"
if errorlevel 1 goto :fail
echo.

echo [3/4] Waiting for the Airflow web UI (up to 180 seconds)...
wsl.exe -d %DISTRO% -e sh -c "for i in $(seq 1 90); do curl -fsS http://localhost:8080/health >/dev/null 2>&1 && exit 0; sleep 2; done; exit 1"
if errorlevel 1 (
  echo   WARNING: Airflow has not answered yet. Inspect the status below.
) else (
  echo   Airflow is answering.
)
echo.

echo [4/4] Container status:
wsl.exe -d %DISTRO% -e sh -c "cd %RUNTIME_DIR% && docker compose ps"
echo.

if /i "%~1"=="test" (
  echo TEST MODE: skipping browser and keep-alive.
  exit /b 0
)
if /i "%~1"=="nobrowser" goto :hold

echo Opening http://localhost:8080 ...
start "" http://localhost:8080
echo.

:hold
echo ============================================================
echo   KEEP THIS WINDOW OPEN WHILE YOU DEMO.
echo   This window holds the WSL session open, which is what keeps
echo   Docker and Airflow running. If you close it, the containers
echo   stop within a minute and restart the next time WSL is used.
echo   Close it only after the demo is finished.
echo ============================================================
echo.
wsl.exe -d %DISTRO% -e sleep infinity
exit /b 0

:fail
echo.
echo Something went wrong. Read the messages above, or run:
echo   wsl -d %DISTRO% -e sh -c "cd %RUNTIME_DIR% && docker compose logs --tail 50"
echo.
pause
exit /b 1
