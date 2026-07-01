@echo off
REM Gera Dashboard.exe (app de JANELA: tela de login -> abas). E o binario que o
REM usuario final baixa pelo site. Subcomandos (agent/run/inspect/creds) sao
REM despachados por run_agent.py e usados internamente pela GUI. Console desabilitado.

echo Instalando dependencias...
python -m pip install -r requirements.txt

echo.
echo Gerando Dashboard.exe (GUI)...
REM --uac-admin: embute manifesto requireAdministrator. O jogo/launcher MEGAMU
REM pode rodar elevado; um Dashboard nao-elevado nao consegue abrir (CreateProcess
REM -> WinError 5 "Acesso negado"), ler memoria nem enviar input para ele (UIPI).
REM Com admin o Dashboard controla o jogo elevado E nao-elevado (1 prompt UAC ao abrir).
python -m PyInstaller --clean --noconfirm ^
  --onefile ^
  --windowed ^
  --uac-admin ^
  --noupx ^
  --name Dashboard ^
  --version-file=version_info.txt ^
  --icon=icon.ico ^
  --add-data "logo.png;." ^
  --add-data "icon.ico;." ^
  --collect-submodules src.relogbot ^
  --collect-data customtkinter ^
  --collect-submodules pystray ^
  --hidden-import=PIL.Image ^
  --hidden-import=PIL.ImageGrab ^
  --hidden-import=PIL.ImageDraw ^
  --exclude-module=pandas ^
  --exclude-module=pytest ^
  --exclude-module=sqlalchemy ^
  --exclude-module=psycopg2 ^
  --exclude-module=openpyxl ^
  --exclude-module=lxml ^
  run_agent.py

if not "%MEGAMU_CODE_SIGNING_PFX%"=="" (
  echo.
  echo Assinando Dashboard.exe...
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0sign-agent.ps1" -ExecutablePath "dist\Dashboard.exe"
) else (
  echo.
  echo Assinatura ignorada. Defina MEGAMU_CODE_SIGNING_PFX para assinar o executavel.
)

echo.
echo Build concluido! Executavel em: dist\Dashboard.exe
echo O usuario baixa pelo site (aba Download) e so executa: abre na tela de login.
echo Dados locais do agente ficam em: %%LOCALAPPDATA%%\Dashboard
pause
