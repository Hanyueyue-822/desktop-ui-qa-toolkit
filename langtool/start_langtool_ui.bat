@echo off
setlocal

set "SCRIPT_DIR=%~dp0"
set "PYTHON_EXE=%SCRIPT_DIR%.venv\Scripts\python.exe"
set "PYTHONPATH=%SCRIPT_DIR%"

if not exist "%PYTHON_EXE%" (
    echo Python runtime not found: "%PYTHON_EXE%"
    echo Create or restore the local virtual environment before launching LangTool OCR QA.
    pause
    exit /b 1
)

"%PYTHON_EXE%" "%SCRIPT_DIR%langtool_app.py"
exit /b %ERRORLEVEL%
