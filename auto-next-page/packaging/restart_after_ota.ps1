param(
    [Parameter(Mandatory = $true)][string]$AppPath,
    [Parameter(Mandatory = $true)][string]$InstallerPath
)

$ErrorActionPreference = 'Stop'
$startInfo = New-Object System.Diagnostics.ProcessStartInfo
$startInfo.FileName = $AppPath
$startInfo.WorkingDirectory = Split-Path -LiteralPath $AppPath
$startInfo.Arguments = '--ota-cleanup "{0}"' -f $InstallerPath
$startInfo.UseShellExecute = $false
# The outgoing one-file app may have already removed its extraction directory.
$startInfo.EnvironmentVariables['PYINSTALLER_RESET_ENVIRONMENT'] = '1'
$app = [System.Diagnostics.Process]::Start($startInfo)
$app.Dispose()
