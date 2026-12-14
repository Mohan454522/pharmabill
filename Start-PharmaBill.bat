@echo off
setlocal
cd /d "%~dp0"
set VENV_PY=%~dp0.venv\Scripts\python.exe

if not "%1"=="" (
    call "%~dp0run.bat" %*
    exit /b %ERRORLEVEL%
)

if not exist "%VENV_PY%" (
    echo Virtual environment not found at %VENV_PY%
    pause
    exit /b 1
)

:menu
cls
echo ============================================================
echo   PharmaBill Control Panel
echo ============================================================
"%VENV_PY%" -m app.core.ctl status
echo ------------------------------------------------------------
echo   [1] Start PharmaBill (background + open browser)
echo   [2] Stop PharmaBill
echo   [3] Restart PharmaBill (stop + migrate + start)
echo   [4] Refresh Status ^& Wi-Fi URL
echo   [5] Open PharmaBill in Browser (http://localhost:8090)
echo   [6] Update Database (migrate)
echo   [7] Run Tests (test)
echo   [8] Check OCR Accuracy (sample)
echo   [9] Check OCR Accuracy (tests\golden)
echo   [A] Pre-fill sample\expected.csv (prefill)
echo   [B] Learn YAML Rules from Confirmed Corrections (learn)
echo   [0] Exit
echo ============================================================
set "choice="
set /p "choice=Choose an option [0-9, A, B]: "

if /I "%choice%"=="1" goto opt_start
if /I "%choice%"=="2" goto opt_stop
if /I "%choice%"=="3" goto opt_restart
if /I "%choice%"=="4" goto opt_status
if /I "%choice%"=="5" goto opt_open
if /I "%choice%"=="6" goto opt_migrate
if /I "%choice%"=="7" goto opt_test
if /I "%choice%"=="8" goto opt_eval_sample
if /I "%choice%"=="9" goto opt_eval_golden
if /I "%choice%"=="A" goto opt_prefill
if /I "%choice%"=="B" goto opt_learn
if /I "%choice%"=="0" exit /b 0
echo Invalid choice.
pause
goto menu

:opt_start
echo.
"%VENV_PY%" -m app.core.ctl start --open
echo.
pause
goto menu

:opt_stop
echo.
"%VENV_PY%" -m app.core.ctl stop
echo.
pause
goto menu

:opt_restart
echo.
"%VENV_PY%" -m app.core.ctl restart
echo.
pause
goto menu

:opt_status
echo.
"%VENV_PY%" -m app.core.ctl status
echo.
pause
goto menu

:opt_open
start "" "http://localhost:8090"
goto menu

:opt_migrate
echo.
call "%~dp0run.bat" migrate
echo.
pause
goto menu

:opt_test
echo.
call "%~dp0run.bat" test
echo.
pause
goto menu

:opt_eval_sample
echo.
call "%~dp0run.bat" eval-ocr sample
echo.
pause
goto menu

:opt_eval_golden
echo.
call "%~dp0run.bat" eval-ocr tests\golden
echo.
pause
goto menu

:opt_prefill
echo.
call "%~dp0run.bat" prefill sample
echo.
pause
goto menu

:opt_learn
echo.
call "%~dp0run.bat" learn --write-rules
echo.
pause
goto menu
