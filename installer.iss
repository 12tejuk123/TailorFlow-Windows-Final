[Setup]
AppName=TailorFlow
AppVersion=1.0.0
AppPublisher=TailorFlow
DefaultDirName={autopf}\TailorFlow
DefaultGroupName=TailorFlow
OutputDir=Output
OutputBaseFilename=TailorFlow-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest

[Files]
Source: "dist\TailorFlow.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\TailorFlow"; Filename: "{app}\TailorFlow.exe"
Name: "{autodesktop}\TailorFlow"; Filename: "{app}\TailorFlow.exe"

[Run]
Filename: "{app}\TailorFlow.exe"; Description: "Launch TailorFlow"; Flags: nowait postinstall skipifsilent
