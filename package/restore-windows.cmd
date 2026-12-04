@echo off
chcp 65001 >nul
cd /d "%~dp0"
"%~dp0core-installer.exe" --restore --pause %*
exit /b %errorlevel%
