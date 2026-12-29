@echo off
setlocal
set "PY=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo O ambiente do Clipper ainda nao foi criado. Veja docs\SETUP.md.
  exit /b 1
)
"%PY%" -m app.cli %*
