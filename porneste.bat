@echo off
setlocal
cd /d "%~dp0"

where ffprobe >nul 2>nul && where ffmpeg >nul 2>nul && goto check_subtitles
echo === Instalez FFmpeg ===
winget install --id Gyan.FFmpeg -e
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%i;%PATH%"
where ffprobe >nul 2>nul && where ffmpeg >nul 2>nul && goto check_subtitles
echo FFmpeg inca nu e gasit. Inchide fereastra si ruleaza din nou porneste.bat.
goto fail

:check_subtitles
ffmpeg -hide_banner -filters 2>nul | findstr /r /c:" subtitles " >nul
if errorlevel 1 (
  echo FFmpeg trebuie sa includa filtrul subtitles.
  goto fail
)

:ffmpeg_ok
".venv\Scripts\python.exe" -c "import pip" >nul 2>nul && goto venv_ok
py -3.11 -c "import sys" >nul 2>nul && goto python_ok
echo === Instalez Python 3.11 ===
winget install --id Python.Python.3.11 -e
for /f "usebackq delims=" %%i in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%i;%PATH%"
py -3.11 -c "import sys" >nul 2>nul && goto python_ok
echo Python 3.11 inca nu e gasit. Inchide fereastra si ruleaza din nou porneste.bat.
goto fail

:python_ok
echo === Creez mediul virtual ===
py -3.11 -m venv --clear .venv || goto fail

:venv_ok
echo === Instalez dependentele ===
".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto fail

if not exist "assets\backgrounds" mkdir "assets\backgrounds"
if not exist "assets\fonts" mkdir "assets\fonts"

echo === Pornesc HookLab pe http://127.0.0.1:8000  (Ctrl+C pentru oprire) ===
start "" /b powershell -NoProfile -WindowStyle Hidden -Command "Start-Sleep 6; Start-Process 'http://127.0.0.1:8000/'"
".venv\Scripts\python.exe" -m uvicorn app.server:app --port 8000
if errorlevel 1 goto fail
pause
exit /b 0

:fail
echo.
echo Pornirea a esuat. Verifica mesajele de mai sus.
pause
exit /b 1
