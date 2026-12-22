; Inno Setup script for Ojas Desktop Installer (OjasSetup.exe)
; Compile with Inno Setup 6: ISCC.exe installer\ojas_setup.iss

[Setup]
AppName=Ojas
AppVersion=0.1.0
AppPublisher=Ojas
DefaultDirName={autopf}\Ojas
DefaultGroupName=Ojas
OutputDir=..\dist\installer
OutputBaseFilename=OjasSetup
Compression=lzma2/fast
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "..\dist\Ojas\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Ojas"; Filename: "{app}\Ojas.exe"
Name: "{autodesktop}\Ojas"; Filename: "{app}\Ojas.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Ojas.exe"; Description: "{cm:LaunchProgram,Ojas}"; Flags: nowait postinstall skipifsilent
