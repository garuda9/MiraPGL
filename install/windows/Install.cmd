@echo off
python -I "%~dp0install.py"
if errorlevel 1 pause
