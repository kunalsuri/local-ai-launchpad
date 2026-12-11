@echo off
setlocal
rem cmd.exe runs a planted py.exe or python.exe from the current folder before searching PATH; this turns that off.
set "NoDefaultCurrentDirectoryInExePath=1"
rem local-ai-launchpad: the one launcher for Windows (D-09). Double-click it, or give it a word:
rem   launchpad.bat            open the setup page in your browser (localhost only): llama.cpp, models, chat
rem   launchpad.bat serve      pick a model and an interface in the terminal, then serve it
rem   launchpad.bat setup      the terminal wizard (what the setup page does, in the terminal)
rem   launchpad.bat radar      Model Radar: what is new on Hugging Face, and its history
rem   launchpad.bat detect     list the local AI tools found on this computer
rem   launchpad.bat app        install, start and list external apps such as Open WebUI (D-12)
rem It runs on the project's own Python (.venv, built from the Python uv installs under .python), never one from the
rem system: the bootstrap checks it on every start and sets up only what is missing (launchpad\scripts\lib\bootstrap.bat).
rem (cmd's shift does not change %*, so the arguments after the word are passed as %2 to %9.)
call "%~dp0launchpad\scripts\lib\bootstrap.bat" || ( pause & exit /b 1 )
if /i "%~1"=="serve" goto :serve
if /i "%~1"=="setup" goto :setup
if /i "%~1"=="radar" goto :radar
if /i "%~1"=="detect" goto :detect
if /i "%~1"=="app" goto :app
"%LP_PY%" "%~dp0launchpad\utils\model_setup.py" --ui %*
goto :done
:serve
"%LP_PY%" "%~dp0launchpad\utils\serve.py" %2 %3 %4 %5 %6 %7 %8 %9
goto :done
:setup
"%LP_PY%" "%~dp0launchpad\utils\model_setup.py" %2 %3 %4 %5 %6 %7 %8 %9
goto :done
:radar
"%LP_PY%" "%~dp0launchpad\utils\hf_radar.py" %2 %3 %4 %5 %6 %7 %8 %9
goto :done
:detect
"%LP_PY%" "%~dp0launchpad\utils\detect_tools.py" %2 %3 %4 %5 %6 %7 %8 %9
goto :done
:app
"%LP_PY%" "%~dp0launchpad\utils\external_apps.py" %2 %3 %4 %5 %6 %7 %8 %9
:done
set "rc=%errorlevel%"
if not "%rc%"=="0" pause
exit /b %rc%
