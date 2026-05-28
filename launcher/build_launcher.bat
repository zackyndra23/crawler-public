@echo off
setlocal EnableExtensions EnableDelayedExpansion

cd /d "%~dp0\.."

if not exist "runtime" mkdir runtime

set LOG=runtime\build_launcher_%DATE:~-4%%DATE:~3,2%%DATE:~0,2%_%TIME:~0,2%%TIME:~3,2%%TIME:~6,2%.log
set LOG=%LOG: =0%

echo [INFO] Build started at %DATE% %TIME% > "%LOG%"
echo [INFO] Root: %CD% >> "%LOG%"

REM --- pick python: .venv first, otherwise python on PATH
set PYEXE=%CD%\.venv\Scripts\python.exe
if exist "%PYEXE%" (
  echo [INFO] Using venv python: "%PYEXE%" >> "%LOG%"
) else (
  set PYEXE=python
  echo [INFO] Using python from PATH >> "%LOG%"
)

echo [INFO] Python version: >> "%LOG%"
"%PYEXE%" --version >> "%LOG%" 2>&1
if errorlevel 1 (
  echo [ERROR] Python can't run. See log: %LOG%
  type "%LOG%"
  pause
  exit /b 1
)

echo [INFO] Pip version: >> "%LOG%"
"%PYEXE%" -m pip --version >> "%LOG%" 2>&1

echo [INFO] Installing runtime requirements... >> "%LOG%"
"%PYEXE%" -m pip install -r requirements.txt >> "%LOG%" 2>&1
if errorlevel 1 (
  echo [ERROR] pip install -r requirements.txt failed. See log: %LOG%
  type "%LOG%"
  pause
  exit /b 1
)

echo [INFO] Installing build requirements (pyinstaller)... >> "%LOG%"
"%PYEXE%" -m pip install pyinstaller >> "%LOG%" 2>&1
if errorlevel 1 (
  echo [ERROR] pip install pyinstaller failed. See log: %LOG%
  type "%LOG%"
  pause
  exit /b 1
)

set ICON_SWITCH=
set ICON_SOURCE=
if defined LAUNCHER_ICON (
  set ICON_SOURCE=%LAUNCHER_ICON%
) else if exist "assets\app.ico" (
  set ICON_SOURCE=assets\app.ico
)
if defined ICON_SOURCE (
  if exist "%ICON_SOURCE%" (
    set ICON_SWITCH=--icon "%ICON_SOURCE%"
    echo [INFO] Using icon: "%ICON_SOURCE%" >> "%LOG%"
  ) else (
    echo [WARN] Icon not found: "%ICON_SOURCE%". Continuing without custom icon. >> "%LOG%"
  )
)

echo [INFO] Building 3 launcher exe... >> "%LOG%"

for %%S in (1 2 3) do (
  echo [INFO] --- Building Crawler_0%%S.exe --- >> "%LOG%"
  "%PYEXE%" -m PyInstaller --onefile --name "Crawler_0%%S" --distpath dist --workpath build --specpath build !ICON_SWITCH! launcher\launcher.py >> "%LOG%" 2>&1

  if errorlevel 1 (
    echo [ERROR] PyInstaller failed on slot %%S. See log: %LOG%
    type "%LOG%"
    pause
    exit /b 1
  )
)

echo [OK] Built: dist\Crawler_01.exe >> "%LOG%"
echo [OK] Built: dist\Crawler_02.exe >> "%LOG%"
echo [OK] Built: dist\Crawler_03.exe >> "%LOG%"

echo.
echo [OK] Built:
echo   dist\Crawler_01.exe
echo   dist\Crawler_02.exe
echo   dist\Crawler_03.exe
echo [INFO] Log saved: %LOG%
pause
