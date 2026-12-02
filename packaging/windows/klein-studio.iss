; Klein Studio installer.
; Build with packaging/windows/build.ps1. The payload directory is the
; staged embedded runtime, not a development checkout.

#define MyAppName "Klein Studio"
#define MyAppVersion "1.0.0a3"
#define MyAppPublisher "at1deer"
#define Payload "payload"

[Setup]
AppId={{8C4E2A71-6B1D-4F0A-9C3E-5D7A1B2E4F60}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
DefaultDirName={autopf}\Klein Studio
DefaultGroupName=Klein Studio
DisableProgramGroupPage=yes
OutputDir=output
OutputBaseFilename=KleinStudio-1.0.0a3-setup
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
PrivilegesRequired=lowest
UninstallDisplayIcon={app}\runtime\pythonw.exe
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"; Flags: unchecked

[Dirs]
Name: "{localappdata}\Klein\projects"; Flags: uninsneveruninstall

[Files]
Source: "{#Payload}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\Klein Studio"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-m klein.studio.launch --projects ""{localappdata}\Klein\projects"""; WorkingDir: "{app}\runtime"
Name: "{group}\Klein CLI"; Filename: "{app}\runtime\python.exe"; Parameters: "-m klein.platform.cli --help"; WorkingDir: "{app}\runtime"
Name: "{autodesktop}\Klein Studio"; Filename: "{app}\runtime\pythonw.exe"; Parameters: "-m klein.studio.launch --projects ""{localappdata}\Klein\projects"""; WorkingDir: "{app}\runtime"; Tasks: desktopicon

[Run]
Filename: "{app}\runtime\pythonw.exe"; Parameters: "-m klein.studio.launch --projects ""{localappdata}\Klein\projects"""; WorkingDir: "{app}\runtime"; Description: "Open Klein Studio"; Flags: nowait postinstall skipifsilent
