@echo off
setlocal
REM Abre Chrome REAL com depuracao na porta 9222 (perfil do projeto).
REM Nao usa o Chrome da barra; perfil separado em data\chrome_debug_attach.

set "PORT=9222"
set "ROOT=%~dp0"
set "PROFILE=%ROOT%data\chrome_debug_attach"

if not exist "%PROFILE%" mkdir "%PROFILE%"

set "CHROME="
if exist "%ProgramFiles%\Google\Chrome\Application\chrome.exe" set "CHROME=%ProgramFiles%\Google\Chrome\Application\chrome.exe"
if not defined CHROME if exist "%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe" set "CHROME=%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"
if not defined CHROME if exist "%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe" set "CHROME=%LOCALAPPDATA%\Google\Chrome\Application\chrome.exe"

if not defined CHROME (
  echo Nao achei chrome.exe.
  exit /b 1
)

echo Abrindo Chrome real em 127.0.0.1:%PORT% ...
start "" "%CHROME%" --remote-debugging-port=%PORT% --remote-allow-origins=* --user-data-dir="%PROFILE%" --no-first-run --no-default-browser-check --disable-popup-blocking --start-maximized
echo Pronto. Agora rode: python main.py
endlocal
