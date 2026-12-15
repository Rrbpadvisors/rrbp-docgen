; RRBP DocGen installer (Inno Setup 6) - RRBP Advisors | www.rrbp.in
#define AppName "RRBP DocGen"
#define AppVersion "1.0.0"

[Setup]
AppId={{8C1E7A52-3F2B-4B6E-9B7A-5D2E1C0A9F31}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher=RRBP Advisors
AppPublisherURL=https://www.rrbp.in
AppSupportURL=https://www.rrbp.in
DefaultDirName={autopf}\RRBP DocGen
DefaultGroupName=RRBP DocGen
OutputDir=dist
OutputBaseFilename=RRBP_DocGen_Setup
SetupIconFile=assets\app.ico
UninstallDisplayIcon={app}\RRBP DocGen.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesInstallIn64BitMode=x64compatible

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; GroupDescription: "Shortcuts:"

[Files]
Source: "dist\RRBP DocGen\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\RRBP DocGen"; Filename: "{app}\RRBP DocGen.exe"
Name: "{group}\RRBP Advisors website"; Filename: "https://www.rrbp.in"
Name: "{group}\Uninstall RRBP DocGen"; Filename: "{uninstallexe}"
Name: "{autodesktop}\RRBP DocGen"; Filename: "{app}\RRBP DocGen.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\RRBP DocGen.exe"; Description: "Start RRBP DocGen"; Flags: nowait postinstall skipifsilent

; Your data (database, templates, letterheads) lives in %APPDATA%\RRBP DocGen and is kept on uninstall.
