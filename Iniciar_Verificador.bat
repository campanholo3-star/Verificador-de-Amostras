@echo off
setlocal
cd /d "%~dp0"

where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0app.py"
    exit /b 0
)

where pyw >nul 2>&1
if %errorlevel%==0 (
    start "" pyw -3 "%~dp0app.py"
    exit /b 0
)

where python >nul 2>&1
if %errorlevel%==0 (
    start "" python "%~dp0app.py"
    exit /b 0
)

where py >nul 2>&1
if %errorlevel%==0 (
    start "" py -3 "%~dp0app.py"
    exit /b 0
)

echo.
echo [ERRO] Python 3 nao foi encontrado neste computador.
echo Instale o Python 3 (https://www.python.org/downloads/) marcando "Add Python to PATH".
echo.
pause
exit /b 1
