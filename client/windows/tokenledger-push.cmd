@echo off
setlocal
set "VER=X.Y.Z"
set "CFG=%USERPROFILE%\.config\tokenledger"
set "DIR=%LOCALAPPDATA%\tokenledger"
set "OUT=%TEMP%\tokenledger-push.json"
set "LOG=%DIR%\push.log"
set /p URL=<"%CFG%\url"
if not exist "%DIR%" mkdir "%DIR%"

echo [%DATE% %TIME%] start>> "%LOG%"
"%USERPROFILE%\.bun\bin\bun.exe" x ccusage@%VER% daily --json > "%OUT%" 2>> "%LOG%"
if errorlevel 1 (echo ccusage failed>> "%LOG%" & exit /b 1)

curl.exe -fsS --retry 5 --retry-all-errors --max-time 30 ^
  -H @"%CFG%\auth-header" ^
  -H "Content-Type: application/json" ^
  --data-binary @"%OUT%" "%URL%" >> "%LOG%" 2>&1
set "RC=%ERRORLEVEL%"
echo.>> "%LOG%"
del "%OUT%" 2>nul
exit /b %RC%
