param(
    [switch]$SkipPortableBuild,
    [string]$ReleaseRoot = (Join-Path $PSScriptRoot "..\release")
)

$ErrorActionPreference = "Stop"

# ============================================================
# Project root
# ============================================================

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$ReleaseRoot = [System.IO.Path]::GetFullPath($ReleaseRoot)
Set-Location $ProjectRoot

$VersionSource = Get-Content -LiteralPath (Join-Path $ProjectRoot "src\app_version.py") -Raw
$VersionMatch = [regex]::Match($VersionSource, 'APP_VERSION = "([0-9]+(?:\.[0-9]+){2,3})"')
if (-not $VersionMatch.Success) {
    throw "Khong doc duoc APP_VERSION tu src/app_version.py."
}
$AppVersion = $VersionMatch.Groups[1].Value

Write-Host "Project root: $ProjectRoot"

# ============================================================
# Build portable package first
# ============================================================

if (-not $SkipPortableBuild) {

    Write-Host ""
    Write-Host "========================================"
    Write-Host "Building portable package..."
    Write-Host "========================================"
    Write-Host ""

    & (Join-Path $ProjectRoot "tools\build_portable.ps1") -ReleaseRoot $ReleaseRoot

    if ($LASTEXITCODE -ne 0) {
        throw "Build portable that bai."
    }
}

# ============================================================
# Portable release marker
# ============================================================

$PortableMarker = Join-Path $ReleaseRoot "latest.txt"

if (-not (Test-Path $PortableMarker)) {
    throw "Khong tim thay marker portable: $PortableMarker. Hay chay .\tools\build_portable.ps1 truoc."
}

$PortableDir = (Get-Content -Path $PortableMarker -Raw).Trim()

if (-not (Test-Path $PortableDir)) {
    throw "Khong tim thay thu muc portable: $PortableDir"
}

$PortableExe = Join-Path $PortableDir "AutoNextPage.exe"

if (-not (Test-Path $PortableExe)) {
    throw "Khong tim thay AutoNextPage.exe trong portable package: $PortableExe"
}

Write-Host ""
Write-Host "Portable package:"
Write-Host $PortableDir

# ============================================================
# Installer output
# ============================================================

$InstallerOutDir = Join-Path $ReleaseRoot "installer"

if (-not (Test-Path $InstallerOutDir)) {
    [void][System.IO.Directory]::CreateDirectory($InstallerOutDir)
}

Write-Host ""
Write-Host "Installer output:"
Write-Host $InstallerOutDir

# ============================================================
# Find Inno Setup compiler
# ============================================================

$IsccCommand = Get-Command "iscc.exe" -ErrorAction SilentlyContinue

$Iscc = $null

if ($IsccCommand) {
    $Iscc = $IsccCommand.Source
}

if (-not $Iscc) {

    $Candidates = @(
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 5\ISCC.exe",
        "$env:ProgramFiles\Inno Setup 5\ISCC.exe"
    )

    foreach ($Candidate in $Candidates) {

        if ($Candidate -and (Test-Path $Candidate)) {
            $Iscc = $Candidate
            break
        }
    }
}

if (-not $Iscc) {
    throw "Khong tim thay ISCC.exe. Hay them Inno Setup vao PATH hoac kiem tra thu muc cai dat."
}

Write-Host ""
Write-Host "Inno Setup:"
Write-Host $Iscc

# ============================================================
# Compile installer
# ============================================================

Write-Host ""
Write-Host "========================================"
Write-Host "Building installer..."
Write-Host "========================================"
Write-Host ""

& $Iscc `
    "/DMyAppVersion=$AppVersion" `
    "/DPortableDir=$PortableDir" `
    "/DInstallerOutDir=$InstallerOutDir" `
    ".\packaging\AutoNextPage.iss"

if ($LASTEXITCODE -ne 0) {
    throw "Compile installer that bai. Hay xem log phia tren."
}

# ============================================================
# Check installer
# ============================================================

$InstallerExe = Join-Path $InstallerOutDir "AutoNextPageSetup-$AppVersion.exe"

if (-not (Test-Path $InstallerExe)) {
    throw "Khong tim thay installer sau khi build: $InstallerExe"
}

# ============================================================
# Finished
# ============================================================

Write-Host ""
Write-Host "========================================"
Write-Host "Installer build ready!"
Write-Host "========================================"
Write-Host ""

Write-Host "Portable:"
Write-Host $PortableDir

Write-Host ""
Write-Host "Installer:"
Write-Host $InstallerExe

Write-Host ""
Write-Host "========================================"
