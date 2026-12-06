# VibeStudio installer for Windows 11 (PowerShell 5.1+)
# Usage: ./scripts/install-windows.ps1 [-AddToPath]
param(
    [switch]$AddToPath
)
$ErrorActionPreference = "Stop"

Write-Host "=== VibeStudio installer ===" -ForegroundColor Cyan

# 1. Python check
$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
    Write-Host "Python not found. Installing via winget..." -ForegroundColor Yellow
    winget install -e --id Python.Python.3.12
    $env:PATH = [Environment]::GetEnvironmentVariable("PATH", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("PATH", "User")
} else {
    Write-Host "Found Python: $($py.Source)"
}

# 2. FFmpeg check (optional; imageio-ffmpeg fallback exists)
$ff = Get-Command ffmpeg -ErrorAction SilentlyContinue
if (-not $ff) {
    Write-Host "ffmpeg not on PATH." -ForegroundColor Yellow
    try {
        winget install -e --id Gyan.FFmpeg
        Write-Host "FFmpeg installed via winget. Restart the terminal to refresh PATH." -ForegroundColor Green
    } catch {
        Write-Host "Could not run winget; VibeStudio will use its bundled FFmpeg (imageio-ffmpeg)." -ForegroundColor Yellow
    }
} else {
    Write-Host "Found ffmpeg: $($ff.Source)"
}

# 3. Virtual environment + dependencies
$repo = Split-Path -Parent $PSScriptRoot
Set-Location $repo
if (-not (Test-Path ".venv")) {
    python -m venv .venv
}
$pip = ".\.venv\Scripts\python.exe" -replace "\.\\", ""
& ".venv\Scripts\python.exe" -m pip install --upgrade pip
& ".venv\Scripts\python.exe" -m pip install -e ".[dev]"
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

# 4. vibe shim on PATH (repo root)
$vibeCmd = Join-Path $repo "vibe.cmd"
@'
@echo off
"%~dp0.venv\Scripts\python.exe" -m vibestudio.cli.main %*
'@ | Set-Content -Path $vibeCmd -Encoding ASCII

if ($AddToPath) {
    $userPath = [Environment]::GetEnvironmentVariable("PATH", "User")
    if ($userPath -notlike "*$repo*") {
        [Environment]::SetEnvironmentVariable("PATH", "$userPath;$repo", "User")
        Write-Host "Added $repo to user PATH (restart terminal)." -ForegroundColor Green
    }
}

# 5. Doctor
Write-Host "`nRunning vibe doctor..." -ForegroundColor Cyan
& ".venv\Scripts\python.exe" -m vibestudio.cli.main doctor
Write-Host "`nDone. Use: $vibeCmd <command>  (or 'vibe' after adding to PATH)" -ForegroundColor Green
