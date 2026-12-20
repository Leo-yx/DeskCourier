@echo off
setlocal DisableDelayedExpansion
if not defined DC_ACTION exit /b 2
set "DC_PY=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
if exist "%DC_PY%" (
  "%DC_PY%" -I -S -B "%~dp0setup.py" %DC_ACTION% %*
) else (
  where.exe py.exe >nul 2>nul
  if errorlevel 1 (
    python.exe -I -S -B "%~dp0setup.py" %DC_ACTION% %*
  ) else (
    py.exe -3 -I -S -B "%~dp0setup.py" %DC_ACTION% %*
  )
)
set "DC_RESULT=%errorlevel%"
if "%~1"=="" pause
exit /b %DC_RESULT%
