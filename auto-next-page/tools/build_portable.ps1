param(
    [switch]$SkipChromiumInstall
)

$ErrorActionPreference = "Stop"

# ============================================================
# Project root
# ============================================================

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"

if (-not (Test-Path $Python)) {
    $Python = "python"
}

Write-Host "Project root: $ProjectRoot"
Write-Host "Python:       $Python"

# ============================================================
# Check PyInstaller
# ============================================================

& $Python -c "import PyInstaller; print(PyInstaller.__version__)" | Out-Null

if ($LASTEXITCODE -ne 0) {
    throw "Chua cai PyInstaller trong moi truong Python dang dung. Chay: python -m pip install -r requirements.txt"
}

# ============================================================
# Build directories
# ============================================================

$BuildWorkDir = Join-Path $ProjectRoot "build"
$BuildDistDir = Join-Path $ProjectRoot "dist"

# Release root is INSIDE project
$PortableRoot = Join-Path $ProjectRoot "release"

# Timestamp for this build
$PortableStamp = Get-Date -Format "yyyyMMdd-HHmmss"

# Final portable folder
$PortableDir = Join-Path $PortableRoot "AutoNextPage-$PortableStamp"

# Marker pointing to the latest portable build
$PortableMarker = Join-Path $PortableRoot "latest.txt"

# ============================================================
# Create directories
# ============================================================

[void][System.IO.Directory]::CreateDirectory($BuildWorkDir)
[void][System.IO.Directory]::CreateDirectory($BuildDistDir)
[void][System.IO.Directory]::CreateDirectory($PortableRoot)
[void][System.IO.Directory]::CreateDirectory($PortableDir)

Write-Host ""
Write-Host "========================================"
Write-Host "Build information"
Write-Host "========================================"
Write-Host "Build folder:    $BuildWorkDir"
Write-Host "Dist folder:     $BuildDistDir"
Write-Host "Release folder:  $PortableDir"
Write-Host ""

# ============================================================
# PyInstaller build
# ============================================================

Write-Host "========================================"
Write-Host "Building AutoNextPage..."
Write-Host "========================================"
Write-Host ""

& $Python -m PyInstaller `
    .\packaging\AutoNextPage.spec `
    --clean `
    --noconfirm `
    --distpath $BuildDistDir `
    --workpath $BuildWorkDir

if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build that bai. Hay xem log phia tren."
}

# ============================================================
# Check EXE
# ============================================================

$BuiltExe = Join-Path $BuildDistDir "AutoNextPage.exe"

if (-not (Test-Path $BuiltExe)) {
    throw "Khong tim thay file exe sau khi build: $BuiltExe"
}

# ============================================================
# Copy EXE to timestamped portable folder
# ============================================================

Copy-Item `
    -Path $BuiltExe `
    -Destination $PortableDir `
    -Force

$PortableExe = Join-Path $PortableDir "AutoNextPage.exe"

if (-not (Test-Path $PortableExe)) {
    throw "Khong tao duoc file portable: $PortableExe"
}

# ============================================================
# Install Playwright Chromium
# ============================================================

if (-not $SkipChromiumInstall) {

    Write-Host ""
    Write-Host "========================================"
    Write-Host "Installing Playwright Chromium..."
    Write-Host "========================================"
    Write-Host ""

    # Chromium will be installed directly inside
    # the timestamped portable folder.
    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PortableDir "ms-playwright"

    Write-Host "PLAYWRIGHT_BROWSERS_PATH:"
    Write-Host $env:PLAYWRIGHT_BROWSERS_PATH
    Write-Host ""

    & $Python -m playwright install chromium

    if ($LASTEXITCODE -ne 0) {
        throw "Playwright install chromium that bai. Hay xem log phia tren."
    }
}

Set-Content `
    -Path $PortableMarker `
    -Value $PortableDir `
    -Encoding UTF8
    
# ============================================================
# Finished
# ============================================================

Write-Host ""
Write-Host "========================================"
Write-Host "Portable build ready!"
Write-Host "========================================"
Write-Host ""

Write-Host "Release directory:"
Write-Host $PortableDir

Write-Host ""
Write-Host "Executable:"
Write-Host $PortableExe

Write-Host ""
Write-Host "========================================"
