@echo off
setlocal
pushd "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m emxm gui
) else (
    py -3 -m emxm gui
)
if errorlevel 1 pause
popd
