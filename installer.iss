; Installateur PDUtil (Inno Setup 6)
; Compilé par build.ps1 :  ISCC /DMyAppVersion=1.2.3 installer.iss

#define MyAppName "PDUtil"
#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif
#define MyAppExe "PDUtil.exe"

[Setup]
AppId={{2BD72E89-F3A4-4E92-951F-541F8DDACD0D}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppVerName={#MyAppName} {#MyAppVersion}
AppPublisher=Nohamg34
AppPublisherURL=https://github.com/Nohamg34/PDUTIL
AppUpdatesURL=https://github.com/Nohamg34/PDUTIL/releases
; Installation pour tous les utilisateurs dans C:\Program Files\PDUtil (droits administrateur requis)
PrivilegesRequired=admin
DefaultDirName={commonpf64}\{#MyAppName}
DisableProgramGroupPage=yes
DisableDirPage=auto
UsePreviousAppDir=yes
OutputDir=dist
OutputBaseFilename=PDUtil-Setup-{#MyAppVersion}
SetupIconFile=assets\pdutil.ico
UninstallDisplayIcon={app}\{#MyAppExe}
UninstallDisplayName={#MyAppName}
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
CloseApplications=force
RestartApplications=no
ChangesAssociations=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "french"; MessagesFile: "compiler:Languages\French.isl"

[Tasks]
Name: "desktopicon"; Description: "Créer un raccourci sur le Bureau"; GroupDescription: "Raccourcis :"
Name: "pdfassoc"; Description: "Ajouter PDUtil au menu « Ouvrir avec » des fichiers PDF"; GroupDescription: "Intégration :"

[InstallDelete]
; évite de garder d'anciennes bibliothèques lors d'une mise à jour
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\PDUtil\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Registry]
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf"; ValueType: string; ValueData: "Document PDF (PDUtil)"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf\DefaultIcon"; ValueType: string; ValueData: "{app}\{#MyAppExe},0"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf\shell\open\command"; ValueType: string; ValueData: """{app}\{#MyAppExe}"" ""%1"""; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "PDUtil.pdf"; ValueData: ""; Flags: uninsdeletevalue; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Flags: uninsdeletekey; Tasks: pdfassoc

[Run]
Filename: "{app}\{#MyAppExe}"; Description: "Lancer PDUtil"; Flags: nowait postinstall skipifsilent runasoriginaluser
; après une mise à jour automatique (installateur lancé avec /update=1) on relance l'appli
Filename: "{app}\{#MyAppExe}"; Flags: nowait runasoriginaluser; Check: IsAutoUpdate

[Code]
function IsAutoUpdate: Boolean;
begin
  Result := ExpandConstant('{param:update|0}') = '1';
end;
