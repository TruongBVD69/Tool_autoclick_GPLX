param(
    [switch]$SkipPortableBuild
)

$ErrorActionPreference = "Stop"

$ProjectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
Set-Location $ProjectRoot

if (-not $SkipPortableBuild) {
    & (Join-Path $ProjectRoot "tools\build_portable.ps1")
    if ($LASTEXITCODE -ne 0) {
        throw "Build portable that bai."
    }
}

$PortableMarker = Join-Path $env:TEMP "AutoNextPage-release-latest.txt"
if (-not (Test-Path $PortableMarker)) {
    throw "Khong tim thay marker portable: $PortableMarker. Hay chay .\tools\build_portable.ps1 truoc."
}

$PortableDir = (Get-Content -Path $PortableMarker -Raw).Trim()
if (-not (Test-Path $PortableDir)) {
    throw "Khong tim thay thu muc portable: $PortableDir"
}

$InstallerOutDir = Join-Path $env:TEMP "AutoNextPage-installer-output"
[void][System.IO.Directory]::CreateDirectory($InstallerOutDir)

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

& $Iscc "/DPortableDir=$PortableDir" "/DInstallerOutDir=$InstallerOutDir" ".\packaging\AutoNextPage.iss"
if ($LASTEXITCODE -ne 0) {
    throw "Compile installer that bai. Hay xem log phia tren."
}

$InstallerExe = Join-Path $InstallerOutDir "AutoNextPageSetup.exe"
Write-Host "Installer ready: $InstallerExe"
