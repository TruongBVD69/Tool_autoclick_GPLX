#define MyAppName "Auto Next Page"
#ifndef MyAppVersion
  #error MyAppVersion must be supplied by tools/build_installer.ps1
#endif
#define MyAppPublisher "Auto Next Page"
#define MyAppExeName "AutoNextPage.exe"

#ifndef PortableDir
#define PortableDir "..\dist\release\AutoNextPage-latest"
#endif

#ifndef InstallerOutDir
#define InstallerOutDir "..\dist\installer-output"
#endif

[Setup]
AppId={{8D599DD5-8467-4D05-ACD9-7C1D0C8885E6}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
SetupIconFile=..\assets\AutoNextPage.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
DefaultDirName={autopf}\Auto Next Page
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir={#InstallerOutDir}
OutputBaseFilename=AutoNextPageSetup-{#MyAppVersion}
Compression=lzma2/fast
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64os

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Tạo biểu tượng ngoài Desktop"; GroupDescription: "Biểu tượng:"; Flags: unchecked

[Files]
Source: "{#PortableDir}\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\assets\AutoNextPage.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "restart_after_ota.ps1"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#PortableDir}\ms-playwright\*"; DestDir: "{app}\ms-playwright"; Excludes: ".links\*"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\AutoNextPage.ico"
Name: "{group}\Go cai dat {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; IconFilename: "{app}\AutoNextPage.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Chạy {#MyAppName}"; Flags: nowait postinstall skipifsilent
Filename: "{sys}\WindowsPowerShell\v1.0\powershell.exe"; Parameters: "-NoProfile -NonInteractive -ExecutionPolicy Bypass -File ""{app}\restart_after_ota.ps1"" -AppPath ""{app}\{#MyAppExeName}"" -InstallerPath ""{srcexe}"""; Flags: runhidden runasoriginaluser; Check: IsOtaUpdate

[Code]
function IsOtaUpdate: Boolean;
begin
  Result := ExpandConstant('{param:OTAUPDATE|0}') = '1';
end;
