; The Windows installer (Inno Setup 6), made by desktop/build_windows.ps1.
; It installs for the current user, so no administrator is asked. The user's
; data is in %APPDATA%\ContaAutonomo; neither an update nor the uninstaller
; touches it.

[Setup]
AppId={{6B0E7C39-5D0B-4B57-9B7C-6C2A8E0F47A1}
AppName=ContaAutónomo
AppVersion={#Version}
AppPublisher=ContaAutónomo
AppPublisherURL=https://github.com/mborchuk/ContaAutonomo
DefaultDirName={autopf}\ContaAutonomo
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; What Qt 6 needs: Windows 10 version 1809.
MinVersion=10.0.17763
SourceDir=..
OutputDir=dist\desktop
OutputBaseFilename=ContaAutonomo-windows-x64-setup
SetupIconFile=build\desktop\ContaAutonomo.ico
UninstallDisplayIcon={app}\ContaAutonomo.exe
UninstallDisplayName=ContaAutónomo
WizardStyle=modern
SolidCompression=yes

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
Name: "es"; MessagesFile: "compiler:Languages\Spanish.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[InstallDelete]
; Modules are found by listing their folder, so files of the older version must go.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\desktop\ContaAutonomo\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs

[Icons]
Name: "{autoprograms}\ContaAutónomo"; Filename: "{app}\ContaAutonomo.exe"
Name: "{autodesktop}\ContaAutónomo"; Filename: "{app}\ContaAutonomo.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\ContaAutonomo.exe"; Description: "{cm:LaunchProgram,ContaAutónomo}"; Flags: nowait postinstall skipifsilent
