@echo off
chcp 65001 >nul
title Boosty Downloader
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
    set "PYTHON=py"
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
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

echo Проверяю зависимости...
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto error

echo Запускаю Boosty Downloader...
".venv\Scripts\python.exe" app\server.py
if errorlevel 1 goto error
goto end

:error
echo.
echo Не удалось подготовить или запустить приложение.
pause

:end
