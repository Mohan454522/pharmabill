@echo off
setlocal
rem Always work in this folder, so a shortcut or another folder never makes a new empty database.
cd /d "%~dp0"
set VENV_PY=%~dp0.venv\Scripts\python.exe
if not exist "%VENV_PY%" (
    echo Virtual environment not found at %VENV_PY%
    exit /b 1
)

if "%1"=="" goto run
if /I "%1"=="start" goto ctlstart
if /I "%1"=="stop" goto ctlstop
if /I "%1"=="restart" goto ctlrestart
if /I "%1"=="status" goto ctlstatus
if /I "%1"=="open" goto openbrowser
if /I "%1"=="menu" goto launchmenu
if /I "%1"=="run" goto run
if /I "%1"=="migrate" goto migrate
if /I "%1"=="test" goto test
if /I "%1"=="eval-ocr" goto evalocr
if /I "%1"=="prefill" goto prefill
if /I "%1"=="learn" goto ocrlearn
if /I "%1"=="help" goto usage
if /I "%1"=="-h" goto usage
if /I "%1"=="--help" goto usage

:usage
echo.
echo PharmaBill Commands (run from this folder):
echo   Start-PharmaBill.bat        Open easy clickable menu (start/stop/restart/status/tests)
echo   run.bat start   [port]      Start PharmaBill cleanly in the background (default port 8090)
echo   run.bat stop    [port]      Stop background PharmaBill server
echo   run.bat restart [port]      Stop + apply DB updates + start fresh
echo   run.bat status  [port]      Check whether running, version, PID, and Wi-Fi URL
echo   run.bat open    [port]      Open PharmaBill in your web browser
echo   run.bat run     [port]      Start in foreground terminal window (Ctrl+C stops it)
echo   run.bat migrate             Apply database updates
echo   run.bat test                Run automated tests
echo   run.bat eval-ocr [folder]   Evaluate OCR accuracy (default: tests\golden or pass sample)
echo   run.bat prefill  [folder]   Pre-fill expected.csv from OCR (default: sample)
echo   run.bat learn               Show OCR correction report ^& suggest YAML rules
echo.
exit /b 0

:ctlstart
if "%2"=="" (
    "%VENV_PY%" -m app.core.ctl start %3 %4
) else (
    "%VENV_PY%" -m app.core.ctl start --port %2 %3 %4
)
exit /b %ERRORLEVEL%

:ctlstop
if "%2"=="" (
    "%VENV_PY%" -m app.core.ctl stop
) else (
    "%VENV_PY%" -m app.core.ctl stop --port %2
)
exit /b %ERRORLEVEL%

:ctlrestart
if "%2"=="" (
    "%VENV_PY%" -m app.core.ctl restart
) else (
    "%VENV_PY%" -m app.core.ctl restart --port %2
)
exit /b %ERRORLEVEL%

:ctlstatus
if "%2"=="" (
    "%VENV_PY%" -m app.core.ctl status
) else (
    "%VENV_PY%" -m app.core.ctl status --port %2
)
exit /b %ERRORLEVEL%

:openbrowser
set PORT=%2
if "%PORT%"=="" set PORT=8090
start "" "http://localhost:%PORT%"
exit /b 0

:launchmenu
call "%~dp0Start-PharmaBill.bat"
exit /b %ERRORLEVEL%

:run
set PORT=%2
if "%PORT%"=="" set PORT=8090
set PHARMABILL_PORT=%PORT%
"%VENV_PY%" -m uvicorn app.main:app --host 0.0.0.0 --port %PORT%
exit /b %ERRORLEVEL%

:migrate
"%VENV_PY%" -m alembic upgrade head
exit /b %ERRORLEVEL%

:test
"%VENV_PY%" -m pytest
exit /b %ERRORLEVEL%

:evalocr
set FOLDER=%2
if "%FOLDER%"=="" set FOLDER=tests\golden
"%VENV_PY%" -m app.ocr.eval --folder "%FOLDER%"
exit /b %ERRORLEVEL%

:prefill
set FOLDER=%2
if "%FOLDER%"=="" set FOLDER=sample
"%VENV_PY%" -m app.ocr.prefill --folder "%FOLDER%"
exit /b %ERRORLEVEL%

:ocrlearn
"%VENV_PY%" -m app.ocr.learn %2 %3 %4
exit /b %ERRORLEVEL%
