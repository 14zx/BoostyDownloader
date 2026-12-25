@echo off
chcp 65001 >nul
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
title Boosty Downloader
cd /d "%~dp0"

where py >nul 2>nul
if not errorlevel 1 (
    set "PYTHON=py"
) else (
    where python >nul 2>nul
    if not errorlevel 1 (
        set "PYTHON=python"
    ) else (
        echo [ОШИБКА] Python не найден. Установите Python 3.10+ с python.org
        pause
        exit /b 1
    )
)

if not exist ".venv\Scripts\python.exe" (
    echo Создаю виртуальное окружение...
    %PYTHON% -m venv .venv
    if errorlevel 1 goto error
)

".venv\Scripts\python.exe" launcher.py
if errorlevel 1 goto error
goto end

:error
echo.
echo Не удалось подготовить или запустить приложение.
pause

:end
