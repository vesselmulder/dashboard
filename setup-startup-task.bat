@echo off
setlocal

set "ROOT_DIR=%~dp0"
set "START_SCRIPT=%ROOT_DIR%start-local-app.bat"
set "TASK_NAME=Dashboard Local"

schtasks /query /tn "%TASK_NAME%" >nul 2>&1
if %errorlevel%==0 (
  schtasks /delete /tn "%TASK_NAME%" /f >nul
)

schtasks /create /tn "%TASK_NAME%" /sc onlogon /rl LIMITED /tr "\"%START_SCRIPT%\" start" /f
if errorlevel 1 (
  echo [ERRO] Nao foi possivel criar a tarefa de inicializacao.
  echo Execute este script como usuario com permissao para criar tarefas.
  exit /b 1
)

echo [MEGAMU] Tarefa criada com sucesso.
echo A cada login, o app inicia e abre em http://127.0.0.1:8000/dashboard
endlocal
