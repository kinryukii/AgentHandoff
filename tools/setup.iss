#ifndef AppVersion
  #error Pass the version from pyproject.toml through tools/build.ps1.
#endif
#ifndef BundleDir
  #error Specify the freshly tested PyInstaller folder.
#endif

[Setup]
AppId={{D23337D3-C570-42C5-A455-F46BCB19DF12}
AppName=AgentHandoff
AppVersion={#AppVersion}
VersionInfoVersion={#AppVersion}.0
DefaultDirName={localappdata}\Programs\AgentHandoff
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
DisableProgramGroupPage=yes
SetupIconFile=..\assets\app.ico
UninstallDisplayIcon={app}\AgentHandoff.exe
OutputBaseFilename=AgentHandoff-{#AppVersion}-setup-x64
Compression=lzma2/normal
SolidCompression=yes
WizardStyle=modern

[Languages]
Name: "en"; MessagesFile: "compiler:Default.isl"
#if FileExists(CompilerPath + "\Languages\Japanese.isl")
Name: "ja"; MessagesFile: "compiler:Languages\Japanese.isl"
#endif
#if FileExists(CompilerPath + "\Languages\ChineseSimplified.isl")
Name: "zh"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"
#endif

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; Flags: unchecked

[Files]
Source: "{#BundleDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\AgentHandoff"; Filename: "{app}\AgentHandoff.exe"
Name: "{userdesktop}\AgentHandoff"; Filename: "{app}\AgentHandoff.exe"; Tasks: desktopicon
