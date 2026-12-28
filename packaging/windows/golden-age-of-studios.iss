; Requires the PyInstaller executable in dist/Golden-Age-of-Studios.exe
#define AppName "Golden Age of Studios"
#define AppExe "Golden-Age-of-Studios.exe"
#define AppVersion GetEnv("GAS_VERSION")

[Setup]
AppId={{6A41F8E9-3AF2-4A74-A9A1-5F4A77C62B10}
AppName={#AppName}
AppVersion={#AppVersion}
DefaultDirName={autopf}\Golden Age Interactive\{#AppName}
DefaultGroupName={#AppName}
OutputDir=..\..\dist
OutputBaseFilename=Golden-Age-of-Studios-Setup
SetupIconFile=..\..\assets\golden-age-of-studios.ico
Compression=lzma
SolidCompression=yes

[Files]
Source:"..\..\dist\{#AppExe}"; DestDir:"{app}"; Flags:ignoreversion
Source:"..\..\assets\golden-age-of-studios.ico"; DestDir:"{app}"

[Icons]
Name:"{group}\{#AppName}"; Filename:"{app}\{#AppExe}"
Name:"{commondesktop}\{#AppName}"; Filename:"{app}\{#AppExe}"; Tasks:desktopicon

[Tasks]
Name:"desktopicon"; Description:"Create a desktop shortcut"; GroupDescription:"Shortcuts:"
