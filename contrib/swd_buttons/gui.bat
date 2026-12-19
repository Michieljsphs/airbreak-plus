@echo off
rem Opens the SWD button window (Windows Python with tkinter).
start "" pyw -3 "%~dp0gui.py" 2>nul || start "" pythonw "%~dp0gui.py"
