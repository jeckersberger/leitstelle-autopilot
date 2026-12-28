; Setup of the application, called by build.py. Installs for the current user, no administrator needed.
#define Name "Leitstelle Autopilot"

[Setup]
AppId={{6B0E2B0B-6F3C-4B55-9E0D-3B6E6F0C8A51}
AppName={#Name}
AppVersion={#Version}
AppVerName={#Name} {#Version}
DefaultDirName={localappdata}\Programs\{#Name}
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=yes
OutputDir=..\dist
OutputBaseFilename=Leitstelle-Autopilot-Setup-{#Version}
SetupIconFile=..\missionchief\web\bot.ico
UninstallDisplayIcon={app}\Leitstelle.exe
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=force
RestartApplications=no

[Languages]
Name: "de"; MessagesFile: "compiler:Languages\German.isl"

[Tasks]
Name: "desktopicon"; Description: "Symbol auf dem Desktop anlegen"

[InstallDelete]
; files of the previous version that the new one no longer has
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\Leitstelle\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{autoprograms}\{#Name}"; Filename: "{app}\Leitstelle.exe"
Name: "{autodesktop}\{#Name}"; Filename: "{app}\Leitstelle.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\Leitstelle.exe"; Description: "{#Name} jetzt starten"; Flags: nowait postinstall skipifsilent
; after an update from the dashboard the setup runs silently and starts the bot again
Filename: "{app}\Leitstelle.exe"; Flags: nowait skipifnotsilent

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /T /IM Leitstelle.exe"; Flags: runhidden; RunOnceId: "StopBot"

[Code]
{ settings, login and statistics stay unless the player wants them gone }
procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if (Step = usPostUninstall) and DirExists(ExpandConstant('{localappdata}\{#Name}')) then
    if SuppressibleMsgBox('Sollen auch deine Zugangsdaten und Einstellungen gelöscht werden?',
                          mbConfirmation, MB_YESNO or MB_DEFBUTTON2, IDNO) = IDYES then
      DelTree(ExpandConstant('{localappdata}\{#Name}'), True, True, True);
end;
