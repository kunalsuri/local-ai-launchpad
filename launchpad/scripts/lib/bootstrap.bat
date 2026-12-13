@echo off
rem local-ai-launchpad bootstrap (Windows). `call` it; it sets LP_PY to the project's own Python and returns 0, or says
rem what is missing and returns 1. It never uses a Python found on the system: the interpreter is the one uv installs
rem under <project>\.python, and the packages in launchpad\requirements.txt go into <project>\.venv.
rem Every start checks three things and fixes only what is missing:
rem   1. uv is on PATH (the one tool that must come from outside the project)
rem   2. .venv exists and was built from the project's own Python 3.14 (launchpad\scripts\lib\venv_check.py)
rem   3. requirements.txt is installed in it, every package at one version and checked against its hash (--require-hashes;
rem      uv pip install is a quick no-op when it already is). requirements.txt is made from requirements.in with uv pip compile.
rem cmd.exe runs a planted uv.exe from the current folder before searching PATH; this turns that off.
set "NoDefaultCurrentDirectoryInExePath=1"
for %%I in ("%~dp0..\..\..") do set "LP_ROOT=%%~fI"
set "LP_PY=%LP_ROOT%\.venv\Scripts\python.exe"
set "UV_PYTHON_INSTALL_DIR=%LP_ROOT%\.python"
set "UV_MANAGED_PYTHON=1"
set "UV_PYTHON="
set "VIRTUAL_ENV="

where $PATH:uv >nul 2>nul || goto :nouv

if exist "%LP_PY%" "%LP_PY%" "%~dp0venv_check.py" "%LP_ROOT%" >nul 2>nul && goto :packages
echo   Setting up the project's own Python 3.14 in %LP_ROOT% ^(the first start needs the network^) ...
call uv python install --no-bin --no-registry 3.14 || goto :fail
call uv venv --clear --managed-python --python 3.14 "%LP_ROOT%\.venv" || goto :fail

:packages
call uv pip install --python "%LP_PY%" --quiet --require-hashes -r "%LP_ROOT%\launchpad\requirements.txt" || goto :fail
for /f "tokens=2" %%V in ('"%LP_PY%" --version') do echo   Python %%V ^(project .venv^), requirements.txt installed
exit /b 0

:nouv
echo uv is needed to set up this project's own Python 3.14 and its packages, and it was not found.
echo Install it with:  winget install --id astral-sh.uv   ^(or https://docs.astral.sh/uv/getting-started/installation/^)
echo Then open a NEW terminal and start this again.
exit /b 1

:fail
echo Setup of the project's Python failed ^(see the lines above^). Nothing was started.
exit /b 1
