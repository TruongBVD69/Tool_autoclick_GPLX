param(
    [switch]$SkipChromiumInstall
)

$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

$Python = Join-Path $ProjectRoot ".venv\Scripts\python.exe"
if (-not (Test-Path $Python)) {
    $Python = "python"
}

& $Python -c "import PyInstaller; print(PyInstaller.__version__)" | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "Chua cai PyInstaller trong moi truong Python dang dung. Chay: python -m pip install -r requirements.txt"
}

$BuildWorkDir = Join-Path $env:TEMP "AutoNextPage-pyinstaller-build"
$BuildDistDir = Join-Path $env:TEMP "AutoNextPage-pyinstaller-dist"
$PortableStamp = Get-Date -Format "yyyyMMdd-HHmmss"
$PortableRoot = Join-Path $env:TEMP "AutoNextPage-release"
$PortableDir = Join-Path $PortableRoot "AutoNextPage-$PortableStamp"
$PortableMarker = Join-Path $env:TEMP "AutoNextPage-release-latest.txt"

[void][System.IO.Directory]::CreateDirectory($BuildWorkDir)
[void][System.IO.Directory]::CreateDirectory($BuildDistDir)
[void][System.IO.Directory]::CreateDirectory($PortableRoot)
[void][System.IO.Directory]::CreateDirectory($PortableDir)

& $Python -m PyInstaller .\packaging\AutoNextPage.spec --clean --noconfirm --distpath $BuildDistDir --workpath $BuildWorkDir
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build that bai. Hay xem log phia tren."
}

$BuiltExe = Join-Path $BuildDistDir "AutoNextPage.exe"
if (-not (Test-Path $BuiltExe)) {
    throw "Khong tim thay file exe sau khi build: $BuiltExe"
}

Copy-Item -Path $BuiltExe -Destination $PortableDir -Force
$PortableExe = Join-Path $PortableDir "AutoNextPage.exe"
if (-not (Test-Path $PortableExe)) {
    throw "Khong tao duoc file portable: $PortableExe"
}

Set-Content -Path $PortableMarker -Value $PortableDir -Encoding UTF8

if (-not $SkipChromiumInstall) {
    $env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $PortableDir "ms-playwright"
    & $Python -m playwright install chromium
    if ($LASTEXITCODE -ne 0) {
        throw "Playwright install chromium that bai. Hay xem log phia tren."
    }
}

Write-Host "Portable build ready: $PortableDir"
Write-Host "Run: $PortableExe"
Write-Host "Latest release marker: $PortableMarker"
