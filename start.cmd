@echo off
setlocal
cd /d "%~dp0" || exit /b 1

uv --version >nul 2>&1
if errorlevel 1 (
    echo uv is required. Install uv and run this script again. 1>&2
    exit /b 1
)

if not exist ".venv" (
    echo Creating the Python 3.12 virtual environment...
    uv venv --python 3.12 .venv
    if errorlevel 1 exit /b 1
)
set "VIRTUAL_ENV=%CD%\.venv"
set "PATH=%VIRTUAL_ENV%\Scripts;%PATH%"
set "VENV_PYTHON=%VIRTUAL_ENV%\Scripts\python.exe"
if not exist "%VENV_PYTHON%" (
    echo The existing .venv has no Windows Python interpreter. Check the environment. 1>&2
    exit /b 1
)
"%VENV_PYTHON%" -c "import sys; sys.exit(0 if sys.version_info[:2] == (3, 12) else 'Expected Python 3.12 in .venv.')" || exit /b 1

echo Installing and checking backend dependencies...
uv pip install --python "%VENV_PYTHON%" -r requirements.txt -c requirements.lock || exit /b 1
uv pip check --python "%VENV_PYTHON%" || exit /b 1
"%VENV_PYTHON%" -m server.main --build-dashboard
exit /b %errorlevel%
