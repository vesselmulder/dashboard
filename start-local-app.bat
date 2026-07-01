@echo off
setlocal

set "ROOT_DIR=%~dp0"
set "BACKEND_DIR=%ROOT_DIR%backend"
set "FRONTEND_DIR=%ROOT_DIR%frontend"
set "APP_URL=http://127.0.0.1:8000/dashboard"
set "ACTION=%~1"

if /I "%ACTION%"=="start" goto do_start
if /I "%ACTION%"=="stop" goto do_stop
if /I "%ACTION%"=="status" goto do_status
if /I "%ACTION%"=="toggle" goto do_toggle
if "%ACTION%"=="" goto do_toggle

echo Uso: start-local-app.bat [start^|stop^|status^|toggle]
exit /b 1

:find_running
set "FOUND_PID="
for /f %%P in ('powershell -NoProfile -Command "$p = Get-CimInstance Win32_Process | Where-Object { $_.Name -eq \"python.exe\" -and $_.CommandLine -like \"*uvicorn app.main:app*--host 127.0.0.1*--port 8000*\" }; if ($p) { $p.ProcessId }"') do (
  set "FOUND_PID=%%P"
)
exit /b 0

:do_status
call :find_running
if defined FOUND_PID (
  echo [MEGAMU] Rodando PID %FOUND_PID% em http://127.0.0.1:8000
  exit /b 0
) else (
  echo [MEGAMU] Parado.
  exit /b 0
)

:do_toggle
call :find_running
if defined FOUND_PID (
  goto do_stop
) else (
  goto do_start
)

:do_start
call :find_running
if defined FOUND_PID (
  echo [MEGAMU] Ja esta rodando PID %FOUND_PID%.
  start "" "%APP_URL%"
  exit /b 0
)

echo [MEGAMU] Preparando frontend build...
pushd "%FRONTEND_DIR%"
if not exist "node_modules" (
  call npm.cmd install
  if errorlevel 1 (
    echo [ERRO] Falha no npm install.
    popd
    exit /b 1
  )
)
call npm.cmd run build
if errorlevel 1 (
  echo [ERRO] Falha no build do frontend.
  popd
  exit /b 1
)
popd

echo [MEGAMU] Iniciando backend local em http://127.0.0.1:8000 ...
pushd "%BACKEND_DIR%"
if not exist ".venv\Scripts\python.exe" (
  echo [ERRO] Ambiente Python nao encontrado em backend\.venv.
  echo Crie com: python -m venv .venv ^&^& .venv\Scripts\python.exe -m pip install -r requirements.txt
  popd
  exit /b 1
)

start "Dashboard" cmd /c ".venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000"
popd

timeout /t 2 >nul
start "" "%APP_URL%"

echo [MEGAMU] Pronto. Dashboard aberto no navegador.
endlocal
exit /b 0

:do_stop
call :find_running
if not defined FOUND_PID (
  echo [MEGAMU] Ja esta parado.
  exit /b 0
)

echo [MEGAMU] Encerrando processo(s) do app...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.Name -eq 'python.exe' -and $_.CommandLine -like '*uvicorn app.main:app*--host 127.0.0.1*--port 8000*' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"

call :find_running
if defined FOUND_PID (
  echo [ERRO] Nao foi possivel encerrar o app.
  exit /b 1
)

echo [MEGAMU] App encerrado com sucesso.
exit /b 0
