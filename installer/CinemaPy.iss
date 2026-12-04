; Inno Setup script for building the CinemaPy Windows Release Installer
; Prerequisites: run `pyinstaller CinemaPy.spec --noconfirm` first so dist\CinemaPy
; contains CinemaPy.exe and bundled _internal\ffmpeg.exe (+ _internal\ffprobe.exe).

#define MyAppName "CinemaPy"
#define MyAppVersion "2.0.0"
#define MyAppExeName "CinemaPy.exe"
#define MyDistDir "..\dist\CinemaPy"

[Setup]
AppId={{8D6B5E8B-1E48-4C46-9F6A-3B8D17B14A02}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
DefaultDirName={autopf}\{#MyAppName}
DefaultGroupName={#MyAppName}
AllowNoIcons=yes
LicenseFile=..\LICENSE
OutputDir=output
OutputBaseFilename=CinemaPy-Setup-{#MyAppVersion}
SetupIconFile=..\assets\icons\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
; Includes CinemaPy.exe and _internal\ (which bundles ffmpeg.exe / ffprobe.exe automatically)
Source: "{#MyDistDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent
