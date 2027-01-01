@echo off
setlocal
rem cmd.exe runs a planted py.exe or python.exe from the current folder before searching PATH; this turns that off.
set "NoDefaultCurrentDirectoryInExePath=1"
rem local-ai-launchpad: the one launcher for Windows. Double-click it, or give it a word:
rem   launchpad.bat            open the setup page in your browser (localhost only): llama.cpp, models, chat
rem   launchpad.bat serve      pick a model and an interface in the terminal, then serve it
rem   launchpad.bat setup      the terminal wizard (what the setup page does, in the terminal)
rem   launchpad.bat radar      New models: what is new on Hugging Face, rated for this computer
rem   launchpad.bat detect     list the local AI tools found on this computer
rem   launchpad.bat app        install, start and list external apps such as Open WebUI
rem It runs on the project's own Python (.venv, built from the Python uv installs under .python), never one from the
rem system: the bootstrap checks it on every start and sets up only what is missing (launchpad\scripts\lib\bootstrap.bat).
rem Every argument goes to Python whole (%*): cmd splits %2 .. %9 again at = , ; and has no %10. dispatch.py picks the
rem tool from the first word, as launchpad.sh does.
rem Keep setup diagnostics out of machine-readable command output.
call "%~dp0launchpad\scripts\lib\bootstrap.bat" 1>&2 || ( pause 1>&2 & exit /b 1 )
"%LP_PY%" "%~dp0launchpad\scripts\lib\dispatch.py" %*
set "rc=%errorlevel%"
if not "%rc%"=="0" pause 1>&2
exit /b %rc%
