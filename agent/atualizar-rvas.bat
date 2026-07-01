@echo off
REM Atualiza os RVAs IL2CPP do build atual do MEGAMU e publica no backend.
REM Duplo clique: instala deps, garante o Il2CppDumper, gera os RVAs e publica.
REM Args extras sao repassados (ex.: atualizar-rvas.bat --dry-run).

powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0atualizar-rvas.ps1" %*

echo.
pause
