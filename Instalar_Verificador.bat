@echo off
setlocal
set "SRC_DIR=%~dp0"
set "INSTALL_DIR=%LOCALAPPDATA%\VerificadorDeAmostras"
set "EXE_SRC=%SRC_DIR%Verificador de Amostras.exe"
set "ICON_SRC=%SRC_DIR%verificador.ico"

echo ============================================================
echo   Instalador - Verificador e Contador de Amostras
echo ============================================================
echo.

if not exist "%INSTALL_DIR%" (
    mkdir "%INSTALL_DIR%"
)

if exist "%EXE_SRC%" (
    echo Copiando executavel para "%INSTALL_DIR%"...
    copy /Y "%EXE_SRC%" "%INSTALL_DIR%\Verificador de Amostras.exe" >nul
    if errorlevel 1 (
        echo [ERRO] Nao foi possivel copiar o executavel. Feche o programa se estiver aberto e tente novamente.
        pause
        exit /b 1
    )
    if exist "%ICON_SRC%" (
        copy /Y "%ICON_SRC%" "%INSTALL_DIR%\verificador.ico" >nul
    )
    set "TARGET=%INSTALL_DIR%\Verificador de Amostras.exe"
    set "WIN_STYLE=1"
) else (
    echo [AVISO] Executavel nao encontrado. Instalando modo Python portatil...
    xcopy /E /I /Y "%SRC_DIR%sample_monitor" "%INSTALL_DIR%\sample_monitor" >nul
    copy /Y "%SRC_DIR%app.py" "%INSTALL_DIR%\app.py" >nul
    copy /Y "%SRC_DIR%Iniciar_Verificador.bat" "%INSTALL_DIR%\Iniciar_Verificador.bat" >nul
    if exist "%ICON_SRC%" (
        copy /Y "%ICON_SRC%" "%INSTALL_DIR%\verificador.ico" >nul
    )
    set "TARGET=%INSTALL_DIR%\Iniciar_Verificador.bat"
    set "WIN_STYLE=7"
)

set "ICON=%INSTALL_DIR%\verificador.ico"
if not exist "%ICON%" (
    set "ICON=%TARGET%"
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$WshShell = New-Object -ComObject WScript.Shell; " ^
  "$Desktop = [Environment]::GetFolderPath('Desktop'); " ^
  "$StartMenu = [Environment]::GetFolderPath('Programs'); " ^
  "$Links = @((Join-Path $Desktop 'Verificador de Amostras.lnk'), (Join-Path $StartMenu 'Verificador de Amostras.lnk')); " ^
  "foreach ($p in $Links) { " ^
  "  $S = $WshShell.CreateShortcut($p); " ^
  "  $S.TargetPath = $env:TARGET; " ^
  "  $S.WorkingDirectory = $env:INSTALL_DIR; " ^
  "  $S.IconLocation = ($env:ICON + ',0'); " ^
  "  $S.WindowStyle = [int]$env:WIN_STYLE; " ^
  "  $S.Description = 'Verificador e Contador de Amostras Espectrais'; " ^
  "  $S.Save() " ^
  "}"

if %errorlevel%==0 (
    echo.
    echo Instalacao concluida com sucesso!
    echo - Pasta instalada: %INSTALL_DIR%
    echo - Atalhos criados na Area de Trabalho e no Menu Iniciar.
) else (
    echo [AVISO] Arquivos copiados, mas houve falha ao criar atalhos.
)
echo.
pause
