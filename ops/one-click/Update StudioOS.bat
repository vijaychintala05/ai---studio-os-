@echo off
rem Double-click on a Windows PC to update StudioOS on the NAS. It only connects over SSH and runs ops/update.sh THERE.
rem One-time setup: create the file %USERPROFILE%\studioos-update.conf with three lines (no passwords; use an SSH key):
rem   NAS_HOST=your-nas-name-or-address
rem   NAS_USER=your-nas-login
rem   NAS_DIR=/full/path/to/the/StudioOS/folder/on/the/NAS
setlocal
set "CONF=%USERPROFILE%\studioos-update.conf"
if not exist "%CONF%" (
  echo STOPPED: the settings file %CONF% does not exist. See the top of this file.
  pause
  exit /b 1
)
set "NAS_HOST="
set "NAS_USER="
set "NAS_DIR="
rem only these three names are read; nothing in the file is ever run
for /f "usebackq tokens=1,* delims==" %%A in ("%CONF%") do (
  if /i "%%A"=="NAS_HOST" set "NAS_HOST=%%B"
  if /i "%%A"=="NAS_USER" set "NAS_USER=%%B"
  if /i "%%A"=="NAS_DIR" set "NAS_DIR=%%B"
)
if "%NAS_HOST%"=="" (echo STOPPED: NAS_HOST is missing in %CONF%. & pause & exit /b 1)
if "%NAS_USER%"=="" (echo STOPPED: NAS_USER is missing in %CONF%. & pause & exit /b 1)
if "%NAS_DIR%"=="" (echo STOPPED: NAS_DIR is missing in %CONF%. & pause & exit /b 1)
where ssh >nul 2>nul
if errorlevel 1 (echo STOPPED: ssh was not found. Turn on "OpenSSH Client" in Windows Optional Features. & pause & exit /b 1)
echo Connecting to %NAS_USER%@%NAS_HOST% ...
ssh -t "%NAS_USER%@%NAS_HOST%" "cd '%NAS_DIR%' && ops/update.sh"
set "CODE=%ERRORLEVEL%"
echo.
if "%CODE%"=="0" (echo Finished.) else (echo The update stopped with code %CODE%. Read the messages above. Nothing is half-done: ops/update.sh switches back by itself.)
pause
exit /b %CODE%
