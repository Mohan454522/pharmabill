@echo off
setlocal
rem ==================================================================
rem  PharmaBill Control Panel - the one place to run PharmaBill.
rem  Double-click it and press 1 (or just Enter).
rem  "Start" always runs the newest code: if an older version is still
rem  running after an update, it is stopped first. Database updates
rem  are applied automatically.
rem  From a Command Prompt you can also type:
rem    Start-PharmaBill start | stop | status | open | test
rem ==================================================================
rem Always work in this folder, so a shortcut never makes a new empty database.
cd /d "%~dp0"
set "VENV_PY=%~dp0.venv\Scripts\python.exe"
if not exist "%VENV_PY%" (
    echo Python is not set up in this folder: %VENV_PY% is missing.
    echo See docs\setup-windows.md, step 1.
    pause
    exit /b 1
)

if "%~1"=="" goto menu
if /I "%~1"=="start" goto cmd_start
if /I "%~1"=="restart" goto cmd_start
if /I "%~1"=="stop" goto cmd_stop
if /I "%~1"=="status" goto cmd_status
if /I "%~1"=="open" goto cmd_open
if /I "%~1"=="test" goto cmd_test
echo Unknown command "%~1". Use: start, stop, status, open or test.
exit /b 1

:cmd_start
"%VENV_PY%" -m app.core.ctl start --open
exit /b %ERRORLEVEL%
:cmd_stop
"%VENV_PY%" -m app.core.ctl stop
exit /b %ERRORLEVEL%
:cmd_status
"%VENV_PY%" -m app.core.ctl status
exit /b %ERRORLEVEL%
:cmd_open
start "" "http://localhost:8090"
exit /b 0
:cmd_test
"%VENV_PY%" -m pytest
exit /b %ERRORLEVEL%

:menu
cls
echo ============================================================
echo   PharmaBill Control Panel
echo ============================================================
"%VENV_PY%" -m app.core.ctl status
echo ------------------------------------------------------------
echo   [1] Start PharmaBill  (also after an update: replaces an old version)
echo   [2] Stop PharmaBill
echo   [3] Status and Wi-Fi address
echo   [4] Open PharmaBill in the browser
echo   [5] Run tests
echo   [0] Exit
echo ============================================================
set "choice=1"
set /p "choice=Choose [1-5, 0], Enter = 1: "

if "%choice%"=="1" goto opt_start
if "%choice%"=="2" goto opt_stop
if "%choice%"=="3" goto opt_status
if "%choice%"=="4" goto opt_open
if "%choice%"=="5" goto opt_test
if "%choice%"=="0" exit /b 0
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

:opt_status
echo.
"%VENV_PY%" -m app.core.ctl status
echo.
pause
goto menu

:opt_open
start "" "http://localhost:8090"
goto menu

:opt_test
echo.
"%VENV_PY%" -m pytest
echo.
pause
goto menu
