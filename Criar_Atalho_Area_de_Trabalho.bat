@echo off
setlocal
set "APP_DIR=%~dp0"
set "TARGET=%~dp0Iniciar_Verificador.bat"
set "ICON=%~dp0verificador.ico"
set "LOCAL_LNK=%~dp0Verificador de Amostras.lnk"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$WshShell = New-Object -ComObject WScript.Shell; " ^
  "$Desktop = [Environment]::GetFolderPath('Desktop'); " ^
  "$Paths = @($env:LOCAL_LNK, (Join-Path $Desktop 'Verificador de Amostras.lnk')); " ^
  "foreach ($p in $Paths) { " ^
  "  $Shortcut = $WshShell.CreateShortcut($p); " ^
  "  $Shortcut.TargetPath = $env:TARGET; " ^
  "  $Shortcut.WorkingDirectory = $env:APP_DIR; " ^
  "  $Shortcut.IconLocation = ($env:ICON + ',0'); " ^
  "  $Shortcut.WindowStyle = 7; " ^
  "  $Shortcut.Description = 'Verificador e Contador de Amostras Espectrais'; " ^
  "  $Shortcut.Save() " ^
  "}"

if %errorlevel%==0 (
    echo Atalho "Verificador de Amostras" criado com o icone na pasta e na Area de Trabalho!
) else (
    echo Nao foi possivel criar o atalho automaticamente.
)
pause
