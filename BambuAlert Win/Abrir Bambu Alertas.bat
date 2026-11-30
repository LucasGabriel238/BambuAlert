@echo off
setlocal
cd /d "%~dp0"
for %%V in (315 314 313) do (
    call :try "%LOCALAPPDATA%\BambuAlertas\Python%%V\python.exe"
    if not errorlevel 1 exit /b 0
    if errorlevel 2 goto setup_failed
    call :try "%LOCALAPPDATA%\Programs\Python\Python%%V\python.exe"
    if not errorlevel 1 exit /b 0
    if errorlevel 2 goto setup_failed
    call :try "%ProgramFiles%\Python%%V\python.exe"
    if not errorlevel 1 exit /b 0
    if errorlevel 2 goto setup_failed
)
for %%L in ("%SystemRoot%\py.exe" "%LOCALAPPDATA%\Programs\Python\Launcher\py.exe" "%LOCALAPPDATA%\Microsoft\WindowsApps\py.exe") do (
    if exist "%%~L" (
        for %%V in (3.15 3.14 3.13) do (
            "%%~L" -%%V -I -B "%~dp0secure_launch.py" --check >nul 2>&1
            if not errorlevel 1 (
                "%%~L" -%%V -I -B "%~dp0secure_launch.py"
                if errorlevel 1 goto setup_failed
                exit /b 0
            )
        )
    )
)
echo Instale uma versao atualizada do Python com Tk em python.org.
echo Minimos aceitos: 3.13.18, 3.14.10 ou 3.15.1 nas respectivas series.
pause
exit /b 1

:try
if not exist "%~1" exit /b 1
"%~1" -I -B "%~dp0secure_launch.py" --check >nul 2>&1
if errorlevel 1 exit /b 1
"%~1" -I -B "%~dp0secure_launch.py"
if errorlevel 1 exit /b 2
exit /b 0

:setup_failed
echo Nao foi possivel preparar ou iniciar o Bambu Alertas.
pause
exit /b 1
