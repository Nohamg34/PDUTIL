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
Name: "pdfassoc"; Description: "Associer les fichiers PDF à PDUtil (lecteur rapide au double-clic + « Modifier avec PDUtil » au clic droit)"; GroupDescription: "Intégration :"
Name: "pdfdefault"; Description: "Choisir PDUtil comme lecteur PDF par défaut (Windows demandera de confirmer)"; GroupDescription: "Intégration :"; Flags: unchecked

[InstallDelete]
; évite de garder d'anciennes bibliothèques lors d'une mise à jour
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\PDUtil\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExe}"; Tasks: desktopicon

[Registry]
; type de fichier PDUtil : double-clic = lecteur rapide, verbe « Modifier » = éditeur complet
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf"; ValueType: string; ValueData: "Document PDF"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf\DefaultIcon"; ValueType: string; ValueData: "{app}\{#MyAppExe},0"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf\shell"; ValueType: string; ValueData: "open"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf\shell\open"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "PDUtil"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf\shell\open\command"; ValueType: string; ValueData: """{app}\{#MyAppExe}"" --view ""%1"""; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf\shell\edit"; ValueType: string; ValueData: "Modifier avec PDUtil"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\PDUtil.pdf\shell\edit\command"; ValueType: string; ValueData: """{app}\{#MyAppExe}"" --edit ""%1"""; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\.pdf\OpenWithProgids"; ValueType: string; ValueName: "PDUtil.pdf"; ValueData: ""; Flags: uninsdeletevalue; Tasks: pdfassoc
; « Modifier avec PDUtil » au clic droit de tous les PDF, même si un autre lecteur est par défaut
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\PDUtil.edit"; ValueType: string; ValueName: "MUIVerb"; ValueData: "Modifier avec PDUtil"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\PDUtil.edit"; ValueType: string; ValueName: "Icon"; ValueData: "{app}\{#MyAppExe},0"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\SystemFileAssociations\.pdf\shell\PDUtil.edit\command"; ValueType: string; ValueData: """{app}\{#MyAppExe}"" --edit ""%1"""; Tasks: pdfassoc
; « Ouvrir avec » et Paramètres > Applications par défaut
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExe}"; ValueType: string; ValueName: "FriendlyAppName"; ValueData: "PDUtil"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExe}\SupportedTypes"; ValueType: string; ValueName: ".pdf"; ValueData: ""; Tasks: pdfassoc
Root: HKA; Subkey: "Software\Classes\Applications\{#MyAppExe}\shell\open\command"; ValueType: string; ValueData: """{app}\{#MyAppExe}"" --view ""%1"""; Tasks: pdfassoc
Root: HKA; Subkey: "Software\PDUtil\Capabilities"; ValueType: string; ValueName: "ApplicationName"; ValueData: "PDUtil"; Flags: uninsdeletekey; Tasks: pdfassoc
Root: HKA; Subkey: "Software\PDUtil\Capabilities"; ValueType: string; ValueName: "ApplicationDescription"; ValueData: "Lire, annoter et modifier des PDF"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\PDUtil\Capabilities\FileAssociations"; ValueType: string; ValueName: ".pdf"; ValueData: "PDUtil.pdf"; Tasks: pdfassoc
Root: HKA; Subkey: "Software\RegisteredApplications"; ValueType: string; ValueName: "PDUtil"; ValueData: "Software\PDUtil\Capabilities"; Flags: uninsdeletevalue; Tasks: pdfassoc

[Run]
Filename: "{app}\{#MyAppExe}"; Parameters: "--set-default"; Flags: nowait runasoriginaluser skipifsilent; Tasks: pdfdefault
Filename: "{app}\{#MyAppExe}"; Description: "Lancer PDUtil"; Flags: nowait postinstall skipifsilent runasoriginaluser
; après une mise à jour automatique (installateur lancé avec /update=1) on relance l'appli
Filename: "{app}\{#MyAppExe}"; Flags: nowait runasoriginaluser; Check: IsAutoUpdate

[Code]
function IsAutoUpdate: Boolean;
begin
  Result := ExpandConstant('{param:update|0}') = '1';
end;
