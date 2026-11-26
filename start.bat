@echo off
title Zora AI Assistant
cd /d "%~dp0"

REM ── Check uv is available ────────────────────────────────────────────────────
where uv >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] uv not found.
    echo Install it with: powershell -c "irm https://astral.sh/uv/install.ps1 | iex"
    pause
    exit /b 1
)

REM ── Check .env exists ────────────────────────────────────────────────────────
if not exist ".env" (
    echo [ERROR] .env file not found.
    echo Copy .env.example to .env and set your GROQ_API_KEY
    echo.
    echo   copy .env.example .env
    echo   notepad .env
    pause
    exit /b 1
)

REM ── Check GROQ_API_KEY is set ─────────────────────────────────────────────────
findstr /i "GROQ_API_KEY=gsk_your_key_here" .env >nul 2>&1
if %errorlevel% equ 0 (
    echo [ERROR] You must replace GROQ_API_KEY in .env with your real key.
    echo Get your key at: https://console.groq.com/keys
    echo.
    notepad .env
    pause
    exit /b 1
)

REM ── Launch Zora ───────────────────────────────────────────────────────────────
echo Starting Zora...
uv run python main.py terminal

pause
