@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo Gerando o executavel do Verificador de Amostras...
python -m PyInstaller --noconfirm --onefile --windowed --name "Verificador de Amostras" --icon verificador.ico --add-data "verificador.ico;." --exclude-module numpy --exclude-module pandas --exclude-module matplotlib --exclude-module scipy --exclude-module cv2 --exclude-module sklearn --exclude-module seaborn --exclude-module streamlit --exclude-module pyarrow --exclude-module lxml --exclude-module altair --exclude-module pydeck --exclude-module yt_dlp --exclude-module tornado --exclude-module openpyxl app.py
if errorlevel 1 goto erro
copy /Y "dist\Verificador de Amostras.exe" "Verificador de Amostras.exe" >nul
if errorlevel 1 goto erro
echo.
echo Pronto! Arquivo gerado:
dir "Verificador de Amostras.exe" | find ".exe"
if not "%1"=="nopause" pause
exit /b 0
:erro
echo.
echo ERRO ao gerar o executavel. Confira se o Python e o PyInstaller estao instalados (pip install pyinstaller).
if not "%1"=="nopause" pause
exit /b 1
