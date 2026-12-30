@echo off
title Build TailorFlow Desktop App (.exe)
echo ============================================
echo   Building TailorFlow.exe Desktop App...
echo ============================================
where python >nul 2>&1
if %errorlevel%==0 (
  set PY=python
) else (
  set PY=python3
)

echo [1/2] Installing PyInstaller & pywebview...
%PY% -m pip install --upgrade pyinstaller pywebview

echo [2/2] Compiling TailorFlow.exe ...
%PY% -m PyInstaller --noconfirm --onefile --windowed --name TailorFlow --add-data "static;static" desktop_app.py

echo.
echo Done! Your standalone Windows Desktop App is ready at:
echo   dist\TailorFlow.exe
echo.
pause
