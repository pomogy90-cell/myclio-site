[Setup]
AppId=KlioDesktopTest53
AppName=Klio - Управление салоном
AppVersion=5.3.0
DefaultDirName={localappdata}\Programs\KlioDesktop
DefaultGroupName=КЛИО
OutputDir={#OutputDir}
OutputBaseFilename=KlioDesktop-5.3-Setup
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
UninstallDisplayIcon={app}\KlioDesktop.exe
[Languages]
Name: "russian"; MessagesFile: "compiler:Languages\Russian.isl"
[Tasks]
Name: desktopicon; Description: "Создать ярлык на рабочем столе"
[Files]
Source: "{#PackageDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
[Icons]
Name: "{group}\КЛИО"; Filename: "{app}\KlioDesktop.exe"; IconFilename: "{app}\site\favicon.ico"
Name: "{userdesktop}\КЛИО"; Filename: "{app}\KlioDesktop.exe"; IconFilename: "{app}\site\favicon.ico"; Tasks: desktopicon
[Run]
Filename: "{app}\KlioDesktop.exe"; Description: "Запустить КЛИО"; Flags: nowait postinstall skipifsilent
