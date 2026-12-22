; Installeur Windows OpenPCB (Inno Setup 6)
#define AppVersion GetEnv("OPENPCB_VERSION")
#if AppVersion == ""
  #define AppVersion "0.1.0"
#endif

[Setup]
AppId={{6B0C2F7E-3B4D-4C8E-9E61-0F1D4A7C9B21}
AppName=OpenPCB
AppVersion={#AppVersion}
AppPublisher=OpenPCB
DefaultDirName={autopf}\OpenPCB
DefaultGroupName=OpenPCB
OutputDir=..\dist
OutputBaseFilename=OpenPCB-{#AppVersion}-setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequiredOverridesAllowed=dialog
UninstallDisplayIcon={app}\OpenPCB.exe

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\OpenPCB\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\OpenPCB"; Filename: "{app}\OpenPCB.exe"
Name: "{group}\Désinstaller OpenPCB"; Filename: "{uninstallexe}"
Name: "{autodesktop}\OpenPCB"; Filename: "{app}\OpenPCB.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\OpenPCB.exe"; Description: "Lancer OpenPCB"; Flags: nowait postinstall skipifsilent
