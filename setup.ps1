# ============================================================
#  Zora AI Assistant — Full Windows Setup Script
#  Run once from PowerShell: .\setup.ps1
# ============================================================

$ErrorActionPreference = "Stop"
$ScriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $ScriptDir

Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  Zora AI Assistant — Setup" -ForegroundColor Cyan
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""

# ── 1. Check Python ──────────────────────────────────────────────────────────
Write-Host "[1/7] Checking Python..." -ForegroundColor Yellow
try {
    $pyver = python --version 2>&1
    Write-Host "      Found: $pyver" -ForegroundColor Green
} catch {
    Write-Host "[ERROR] Python not found. Install from https://python.org" -ForegroundColor Red
    exit 1
}

# ── 2. Install / check uv ────────────────────────────────────────────────────
Write-Host "[2/7] Checking uv package manager..." -ForegroundColor Yellow
$uvExists = Get-Command uv -ErrorAction SilentlyContinue
if (-not $uvExists) {
    Write-Host "      Installing uv..." -ForegroundColor Yellow
    irm https://astral.sh/uv/install.ps1 | iex
    # Reload PATH
    $env:PATH = [System.Environment]::GetEnvironmentVariable("PATH","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("PATH","User")
}
Write-Host "      uv ready" -ForegroundColor Green

# ── 3. Create venv + install core deps ──────────────────────────────────────
Write-Host "[3/7] Installing core dependencies..." -ForegroundColor Yellow
uv pip install --system -r requirements.txt --break-system-packages 2>&1 | Where-Object { $_ -match "Installing|Installed|error" }
Write-Host "      Core deps installed" -ForegroundColor Green

# ── 4. Install Phase 1 deps ──────────────────────────────────────────────────
Write-Host "[4/7] Installing Phase 1 dependencies (PC control, browser, docs)..." -ForegroundColor Yellow
uv pip install --system pyautogui mss pytesseract Pillow playwright PyMuPDF python-docx pandas openpyxl --break-system-packages 2>&1 | Where-Object { $_ -match "Installing|Installed|error" }
Write-Host "      Installing Playwright Chromium browser..." -ForegroundColor Yellow
playwright install chromium
Write-Host "      Phase 1 deps installed" -ForegroundColor Green

# ── 5. Create .env if missing ────────────────────────────────────────────────
Write-Host "[5/7] Setting up .env..." -ForegroundColor Yellow
if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "      Created .env from template" -ForegroundColor Green
    Write-Host ""
    Write-Host "  *** IMPORTANT: Edit .env and set your GROQ_API_KEY ***" -ForegroundColor Red
    Write-Host "  Get your key at: https://console.groq.com/keys" -ForegroundColor Yellow
    Write-Host ""
    notepad .env
} else {
    Write-Host "      .env already exists" -ForegroundColor Green
}

# ── 6. Create workspace dir ──────────────────────────────────────────────────
Write-Host "[6/7] Creating workspace directory..." -ForegroundColor Yellow
$workspacePath = "D:\zora\workspace"
if (-not (Test-Path $workspacePath)) {
    New-Item -ItemType Directory -Path $workspacePath -Force | Out-Null
}
Write-Host "      Workspace: $workspacePath" -ForegroundColor Green

# ── 7. Tesseract reminder ────────────────────────────────────────────────────
Write-Host "[7/7] Tesseract OCR (for screen reading + Tamil support)..." -ForegroundColor Yellow
$tesseractPath = "C:\Program Files\Tesseract-OCR\tesseract.exe"
if (Test-Path $tesseractPath) {
    Write-Host "      Tesseract found at: $tesseractPath" -ForegroundColor Green
} else {
    Write-Host "      Tesseract NOT found. Install from:" -ForegroundColor Yellow
    Write-Host "      https://github.com/UB-Mannheim/tesseract/wiki" -ForegroundColor Cyan
    Write-Host "      (Optional — needed only for get_screen_text and image_describe tools)" -ForegroundColor Gray
}

# ── Done ─────────────────────────────────────────────────────────────────────
Write-Host ""
Write-Host "============================================" -ForegroundColor Cyan
Write-Host "  Setup complete!" -ForegroundColor Green
Write-Host "============================================" -ForegroundColor Cyan
Write-Host ""
Write-Host "  To start Zora:" -ForegroundColor White
Write-Host "    Double-click start.bat" -ForegroundColor Yellow
Write-Host "  OR" -ForegroundColor White
Write-Host "    uv run python main.py terminal" -ForegroundColor Yellow
Write-Host ""
Write-Host "  Make sure GROQ_API_KEY is set in .env" -ForegroundColor Cyan
Write-Host ""
