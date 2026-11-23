; Installeur Windows de Glane (Inno Setup 6 : https://jrsoftware.org/isinfo.php)
;
;   python build.py --installer   (ou : iscc /DAppVersion=1.2.0 installer\glane.iss)
;
; - installe Glane pour l'utilisateur, sans droits administrateur, dans
;   %LOCALAPPDATA%\Programs\Glane, avec un raccourci dans le menu Démarrer et une entrée
;   dans Paramètres > Applications pour le désinstaller ;
; - sert aussi aux mises à jour : l'appli télécharge Glane-setup.exe et le lance avec
;   /SILENT /RELAUNCH=1 : aucune question, seulement une fenêtre de progression. Il attend
;   que Glane soit fermé, remplace les fichiers puis relance Glane ;
; - les données de l'utilisateur (%APPDATA%\Glane : réglages, file, Tor, yt-dlp à jour)
;   ne sont jamais touchées, ni par les mises à jour ni par la désinstallation.

#ifndef AppVersion
  #error Passe la version : iscc /DAppVersion=1.2.0 installer\glane.iss (ou python build.py --installer)
#endif
; même nom que APP_MUTEX dans app/single_instance.py : il existe tant que Glane est ouvert
#define AppMutex "Glane-running"

[Setup]
; identifiant de l'appli pour Windows : ne JAMAIS le changer, sinon les mises à jour
; s'installeraient à côté au lieu de remplacer l'ancienne version
AppId={{5A19E35A-9355-47F8-A221-728820F878A7}
AppName=Glane
AppVersion={#AppVersion}
AppPublisher=Chacun glane ce qu'il peut
AppPublisherURL=https://github.com/Chacun-glane-ce-qu-il-peut/Glane
AppSupportURL=https://github.com/Chacun-glane-ce-qu-il-peut/Glane/issues
AppUpdatesURL=https://github.com/Chacun-glane-ce-qu-il-peut/Glane/releases
VersionInfoVersion={#AppVersion}
; pour l'utilisateur seulement : pas de droits admin, et l'appli peut se mettre à jour
PrivilegesRequired=lowest
DefaultDirName={autopf}\Glane
DisableProgramGroupPage=yes
OutputDir=..\dist
OutputBaseFilename=Glane-setup
SetupIconFile=..\assets\icon.ico
UninstallDisplayIcon={app}\Glane.exe
UninstallDisplayName=Glane
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
WizardStyle=modern
ShowLanguageDialog=auto
; Glane (ou un tor.exe resté ouvert) utilise des fichiers à remplacer : on le ferme
CloseApplications=force
CloseApplicationsFilter=*.exe,*.dll,*.pyd
RestartApplications=no

[Languages]
Name: "fr"; MessagesFile: "compiler:Languages\French.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[CustomMessages]
fr.CloseGlane=Glane est ouvert. Ferme-le, puis clique sur Réessayer.
en.CloseGlane=Glane is running. Close it, then click Retry.

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[InstallDelete]
; fichiers de l'ancienne version : certains n'existent plus dans la nouvelle
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\bin"

[Files]
Source: "..\dist\Glane\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{autoprograms}\Glane"; Filename: "{app}\Glane.exe"
Name: "{autodesktop}\Glane"; Filename: "{app}\Glane.exe"; Tasks: desktopicon

[Run]
; installation normale : case « Lancer Glane » sur la dernière page
Filename: "{app}\Glane.exe"; Description: "{cm:LaunchProgram,Glane}"; Flags: nowait postinstall skipifsilent
; mise à jour lancée par l'appli (/RELAUNCH=1) : on relance Glane tout seul
Filename: "{app}\Glane.exe"; Flags: nowait; Check: ShouldRelaunch

[Code]
function ShouldRelaunch: Boolean;
begin
  Result := WizardSilent and (ExpandConstant('{param:RELAUNCH|0}') = '1');
end;

{ Mise à jour lancée par Glane : il se ferme juste après avoir lancé l'installeur.
  On attend qu'il ait fini (60 s au plus) ; au-delà, CloseApplications le ferme. }
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Tries: Integer;
begin
  Result := '';
  if not WizardSilent then
    Exit;
  Tries := 0;
  while CheckForMutexes('{#AppMutex}') and (Tries < 120) do
  begin
    Sleep(500);
    Tries := Tries + 1;
  end;
end;

{ Désinstallation : Glane doit être fermé. }
function InitializeUninstall: Boolean;
begin
  Result := True;
  while CheckForMutexes('{#AppMutex}') do
  begin
    if UninstallSilent or (MsgBox(CustomMessage('CloseGlane'), mbError, MB_RETRYCANCEL) = IDCANCEL) then
    begin
      Result := False;
      Exit;
    end;
  end;
end;
