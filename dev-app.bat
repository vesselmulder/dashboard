@echo off
setlocal

set "ROOT_DIR=%~dp0"

powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%ROOT_DIR%dev-app.ps1" %*
exit /b %errorlevel%
