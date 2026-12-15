@echo off
rem Old name, kept so existing shortcuts and habits still work.
rem Everything is in Start-PharmaBill.bat (the PharmaBill Control Panel).
rem "run.bat restart" = "run.bat start": Start always replaces an older running version.
call "%~dp0Start-PharmaBill.bat" %*
exit /b %ERRORLEVEL%
