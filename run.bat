@echo off
title Robocopy GUI Launcher
echo Checking dependencies...
python -c "import customtkinter" 2>nul
if %errorlevel% neq 0 (
    echo Installing CustomTkinter...
    python -m pip install customtkinter
)
echo Launching Robocopy GUI...
start pythonw main.py
