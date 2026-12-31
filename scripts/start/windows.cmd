@echo off
rem Starts Nodoscope. Nothing has to be installed before: double-click this file.
rem
rem The first time, it gets three things from the internet: uv, a free program that installs Python programs
rem (https://docs.astral.sh/uv), then Python, and then Nodoscope with its libraries. Everything goes into one folder,
rem and nothing else on this computer changes:
rem
rem     %LOCALAPPDATA%\nodoscope
rem
rem To remove Nodoscope, delete that folder. It also has the results that you haven't saved, and copies of the images that
rem you dropped on the page. Your own files stay where they are.
setlocal EnableExtensions DisableDelayedExpansion
title Nodoscope

set "VERSION=@VERSION@"
set "PYTHON=@PYTHON@"
set "TOOL_VERSION=@UV@"
set "TOOL_ADDRESS=@UV_WINDOWS@"
set "TOOL_HASH=@UV_WINDOWS_HASH@"

rem What Windows itself brings. Never start a program by its bare name: Windows would look into this folder first.
set "BIN=%SystemRoot%\System32"
set "HERE=%~dp0"
set "PLACE=%NODOSCOPE_HOME%"
if not defined PLACE set "PLACE=%LOCALAPPDATA%\nodoscope"
set "PLACE=%PLACE%\program"
set "OURS=%PLACE%\%VERSION%"
if exist "%OURS%\ready.txt" goto start

if not exist "%HERE%files\@APP@" goto alone
if not exist "%HERE%files\@LIBRARIES@" goto alone
if not exist "%BIN%\curl.exe" goto old
if not exist "%BIN%\tar.exe" goto old
md "%PLACE%" 2>nul
cd /d "%PLACE%" 2>nul || goto no_place

echo.
echo   Welcome to Nodoscope.
echo.
echo   The first start takes some minutes, because about @DOWNLOAD_WINDOWS@ MB are downloaded. After that, it takes seconds.
echo   Nodoscope needs 1 GB of disk space, in this folder:
echo.
echo       "%PLACE%"
echo.

set "TOOL=%PLACE%\uv-%TOOL_VERSION%.exe"
if exist "%TOOL%" goto install
echo   1 of 3: uv, a free program that installs Python programs
"%BIN%\curl.exe" --fail --location --silent --show-error --retry 3 --output uv.part "%TOOL_ADDRESS%"
rem PowerShell knows the proxy that is set in Windows. curl doesn't.
if errorlevel 1 "%BIN%\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -NonInteractive -Command "$ProgressPreference = 'SilentlyContinue'; Invoke-WebRequest -UseBasicParsing '%TOOL_ADDRESS%' -OutFile uv.part"
"%BIN%\certutil.exe" -hashfile uv.part SHA256 | "%BIN%\findstr.exe" /i "%TOOL_HASH%" >nul || goto failed
if exist new rd /s /q new
md new
"%BIN%\tar.exe" -xf uv.part -C new --strip-components 2 "uv-%TOOL_VERSION%.data/scripts/uv.exe" || goto failed
move /y new\uv.exe "%TOOL%" >nul || goto failed
rd /s /q new
del uv.part

:install
set "UV_CACHE_DIR=%PLACE%\downloads"
set "UV_PYTHON_INSTALL_DIR=%PLACE%\python"
set "UV_PYTHON_INSTALL_BIN=0"
set "UV_PYTHON_INSTALL_REGISTRY=0"
set "UV_SYSTEM_CERTS=1"
echo   2 of 3: Python
"%TOOL%" python install %PYTHON% || goto failed
"%TOOL%" venv --quiet --clear --no-project --managed-python --python %PYTHON% "%OURS%" || goto failed
echo   3 of 3: Nodoscope and its libraries
rem Only files with the checksums in this list are installed. They are those that Nodoscope was tested with.
"%TOOL%" pip install --python "%OURS%" --no-deps --require-hashes -r "%HERE%files\@LIBRARIES@" || goto failed
"%TOOL%" pip install --python "%OURS%" --quiet --no-deps "%HERE%files\@APP@" "%HERE%files\@SDK@" || goto failed
@MODELS_WINDOWS@
>"%OURS%\ready.txt" echo %VERSION%
cls

:start
cd /d "%USERPROFILE%"
"%OURS%\Scripts\python.exe" -I -m nodoscope %*
if errorlevel 1 goto wait
exit /b 0

:alone
echo.
echo   This file needs the folder "files", which came with it.
echo.
echo   If you have opened the zip file and double-clicked inside of it: close this window. Then right-click the zip file,
echo   choose "Extract All...", and start Nodoscope from the new folder.
goto wait

:old
echo.
echo   Nodoscope needs Windows 10 or 11, with its updates.
goto wait

:no_place
echo.
echo   This folder can't be used:  "%PLACE%"
goto wait

:failed
echo.
echo   That didn't work. The lines above say why.
echo.
echo   Is this computer connected to the internet? Start this file again, and it goes on where it stopped.
echo   Some institutes allow only some addresses. Nodoscope needs these for its first start:
echo   pypi.org, files.pythonhosted.org, github.com, release-assets.githubusercontent.com, releases.astral.sh

:wait
echo.
pause
exit /b 1
