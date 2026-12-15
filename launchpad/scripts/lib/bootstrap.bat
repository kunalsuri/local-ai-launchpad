@echo off
rem local-ai-launchpad bootstrap (Windows). `call` it; it sets LP_PY to the project's own Python and returns 0, or says
rem what is missing and returns 1. It never uses a Python found on the system: the interpreter is the one uv installs
rem under <project>\.python, and the packages in launchpad\requirements.txt go into <project>\.venv.
rem Every start checks three things and fixes only what is missing:
rem   1. uv is on PATH (the one tool that must come from outside the project)
rem   2. .venv exists and was built from the project's own Python 3.14 (launchpad\scripts\lib\venv_check.py)
rem   3. requirements.txt is installed in it, every package at one version and checked against its hash (--require-hashes;
rem      uv pip install is a quick no-op when it already is). requirements.txt is made from requirements.in with uv pip compile.
rem Steps 2 and 3 run under a lock, the folder <project>\.venv.lock (mkdir is atomic): two starts at once in one project
rem would otherwise run `uv venv --clear` under each other, and one would install into a .venv the other had just
rem deleted. A start that finds the lock taken says so, waits a second at a time and then looks again: the other start
rem has usually built it. After about ten minutes (the first setup downloads Python) it stops and says how to remove the
rem folder by hand; unlike bootstrap.sh it cannot tell a crashed start from a slow one, so it never removes it itself.
rem cmd.exe runs a planted uv.exe from the current folder before searching PATH; this turns that off.
set "NoDefaultCurrentDirectoryInExePath=1"
for %%I in ("%~dp0..\..\..") do set "LP_ROOT=%%~fI"
set "LP_PY=%LP_ROOT%\.venv\Scripts\python.exe"
set "UV_PYTHON_INSTALL_DIR=%LP_ROOT%\.python"
set "UV_MANAGED_PYTHON=1"
set "UV_PYTHON="
set "VIRTUAL_ENV="

where $PATH:uv >nul 2>nul || goto :nouv

:lock
set "LP_LOCK=%LP_ROOT%\.venv.lock"
if not defined LP_LOCK_MAX set "LP_LOCK_MAX=600"
set "LP_LOCK_TRIES=0"
:trylock
mkdir "%LP_LOCK%" >nul 2>nul && goto :locked
if "%LP_LOCK_TRIES%"=="0" echo   Waiting for another start in %LP_ROOT% to finish setting up the project's Python ^(the first one downloads it^) ...
set /a LP_LOCK_TRIES+=1
if %LP_LOCK_TRIES% geq %LP_LOCK_MAX% goto :lockstuck
ping -n 2 127.0.0.1 >nul 2>nul
goto :trylock

:locked
if exist "%LP_PY%" "%LP_PY%" "%~dp0venv_check.py" "%LP_ROOT%" >nul 2>nul && goto :packages
echo   Setting up the project's own Python 3.14 in %LP_ROOT% ^(the first start needs the network^) ...
call uv python install --no-bin --no-registry 3.14 || goto :fail
call uv venv --clear --managed-python --python 3.14 "%LP_ROOT%\.venv" || goto :fail

:packages
call uv pip install --python "%LP_PY%" --quiet --require-hashes -r "%LP_ROOT%\launchpad\requirements.txt" || goto :fail
for /f "tokens=2" %%V in ('"%LP_PY%" --version') do echo   Python %%V ^(project .venv^), requirements.txt installed
rmdir /s /q "%LP_LOCK%" >nul 2>nul
exit /b 0

:nouv
echo uv is needed to set up this project's own Python 3.14 and its packages, and it was not found.
echo Install it with:  winget install --id astral-sh.uv   ^(or https://docs.astral.sh/uv/getting-started/installation/^)
echo Then open a NEW terminal and start this again.
exit /b 1

:lockstuck
echo Another start has held %LP_LOCK% for a long time. If no other start is running, remove the folder %LP_LOCK% and start again. Nothing was started.
exit /b 1

:fail
rmdir /s /q "%LP_LOCK%" >nul 2>nul
echo Setup of the project's Python failed ^(see the lines above^). Nothing was started.
exit /b 1
