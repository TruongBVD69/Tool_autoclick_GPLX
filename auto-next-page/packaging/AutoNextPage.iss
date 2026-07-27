#define MyAppName "Auto Next Page"
#define MyAppVersion "1.0.0"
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
DefaultDirName={autopf}\Auto Next Page
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
OutputDir={#InstallerOutDir}
OutputBaseFilename=AutoNextPageSetup
Compression=lzma
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "Tao bieu tuong ngoai Desktop"; GroupDescription: "Bieu tuong:"; Flags: unchecked

[Files]
Source: "{#PortableDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{group}\Go cai dat {#MyAppName}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "Chay {#MyAppName}"; Flags: nowait postinstall skipifsilent
