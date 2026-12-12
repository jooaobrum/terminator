@echo off
rem terminator - runs terminator.ps1 even when PowerShell blocks downloaded scripts.
rem   terminator.cmd install    once, then type `terminator` in a new PowerShell window
powershell -NoLogo -ExecutionPolicy Bypass -File "%~dp0terminator.ps1" %*
exit /b %ERRORLEVEL%
