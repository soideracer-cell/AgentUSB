@echo off
setlocal
set "HUB_ROOT=%~dp0"
if "%HUB_ROOT:~-1%"=="\" set "HUB_ROOT=%HUB_ROOT:~0,-1%"

if exist "%HUB_ROOT%\.runtimes\bin\uv.exe" (
    set "PATH=%HUB_ROOT%\.runtimes\bin;%PATH%"
)

where python >nul 2>nul
if %errorlevel%==0 (
    python "%HUB_ROOT%\hub.py" %*
    exit /b %errorlevel%
)

if exist "%HUB_ROOT%\.runtimes\bin\uv.exe" (
    "%HUB_ROOT%\.runtimes\bin\uv.exe" run --no-project python "%HUB_ROOT%\hub.py" %*
    exit /b %errorlevel%
)

echo [AgentUSB] Error: Neither system python nor .runtimes\bin\uv.exe was found. 1>&2
exit /b 1
