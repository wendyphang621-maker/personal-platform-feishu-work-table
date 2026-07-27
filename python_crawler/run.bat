@echo off
chcp 65001 >nul 2>nul
setlocal enabledelayedexpansion
title WorkBuddy Info Crawler v3.0
cd /d "%~dp0"

echo ============================================================
echo   WorkBuddy Info Crawler v3.0
echo   ============================================================
echo.

set "PYTHON_PATH=E:\AI\python\python.exe"

if not exist "%PYTHON_PATH%" (
    where python >nul 2>nul
    if errorlevel 1 (
        echo [ERROR] Python not found, please install Python 3.8+
        echo Download: https://www.python.org/downloads/
        pause
        exit /b 1
    )
    set "PYTHON_PATH=python"
)

echo Python path: %PYTHON_PATH%
echo.

if not exist "config.ini" (
    echo [WARN] config.ini not found
    echo   Please edit config.ini to add RSS feeds and URLs
    echo.
)

echo Starting crawler...
echo.
"%PYTHON_PATH%" news_crawler.py

pause