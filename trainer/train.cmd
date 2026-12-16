@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
uv --version >nul 2>&1 || (echo Please install uv first. & exit /b 1)
if not exist "trainer\.venv\Scripts\python.exe" (
  uv venv --python 3.12 trainer\.venv || exit /b 1
)
"trainer\.venv\Scripts\python.exe" -B -m trainer.src.cli %*
exit /b %errorlevel%
