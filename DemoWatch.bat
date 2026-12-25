@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\pythonw.exe" (
  echo First run: installing dependencies...
  python -m venv .venv || goto :fail
)
.venv\Scripts\python.exe -c "import importlib.util as u,sys; sys.exit(not all(map(u.find_spec, ('zstandard','demoparser2','PIL','lz4','imageio_ffmpeg','pyaudiowpatch'))))"
if errorlevel 1 (
  .venv\Scripts\python.exe -m pip install --disable-pip-version-check -r requirements.txt || goto :fail
)
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b 0
:fail
echo Setup failed. Python 3.11 or newer is required.
pause
exit /b 1
