@echo off
rem Einzelplatz-Start fuer Windows. Doppelklick genuegt.
cd /d "%~dp0\.."
where uv >nul 2>nul || (echo Bitte zuerst 'uv' installieren: https://docs.astral.sh/uv/getting-started/installation/ & pause & exit /b 1)
if not exist .venv (
  echo Richte das Tool ein ^(einmalig^) ...
  uv venv --python 3.12 .venv || goto :error
  uv pip install --python .venv\Scripts\python.exe --require-hashes -r requirements.txt || goto :error
  uv pip install --python .venv\Scripts\python.exe --no-deps . || goto :error
)
if not exist .env (
  powershell -NoProfile -Command "(Get-Content .env.example) -replace '^KIB_COOKIE_SECURE=true','KIB_COOKIE_SECURE=false' -replace '^KIB_BASE_URL=.*','KIB_BASE_URL=\"http://127.0.0.1:8000\"' | Set-Content .env"
)
if not exist data\kibriefing.sqlite3 .venv\Scripts\kibriefing.exe init
rem Beim ersten Start oeffnet sich der Einrichtungsassistent (Einmal-Link), danach die Redaktion.
start "" /b powershell -NoProfile -Command "Start-Sleep 3; $u='http://127.0.0.1:8000/admin'; if (Test-Path data\setup-url.txt) { $u = Get-Content data\setup-url.txt -TotalCount 1 }; Start-Process $u"
.venv\Scripts\kibriefing.exe run --host 127.0.0.1 --port 8000
exit /b 0
:error
echo Einrichtung fehlgeschlagen.
pause
exit /b 1
