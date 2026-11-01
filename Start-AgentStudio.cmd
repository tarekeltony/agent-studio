@echo off
rem Agent Studio launcher: starts the local service on http://127.0.0.1:8765 and opens the browser.
cd /d "%~dp0"
"C:\Python314\python.exe" run_studio.py %*
