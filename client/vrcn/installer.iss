; Inno Setup script for VRCN (built by .github/workflows/vrcn.yml of ztvx/NeglectBlackBox on a Windows runner).
; Per-user install into {localappdata}\VRCN (no admin rights), autostart through the Run key "VRCN", silent self-update with /VERYSILENT.
; Migration from the Black Box reader: [Code] ends NeglectBlackBox.exe, runs its uninstaller silently when it is installed, removes its Run key and
; the desktop shortcut "VRChat (Black Box).url". Its data folder (%APPDATA%\NeglectBlackBox, device.json) stays: VRCN copies device.json on its first start.
; Compile:  iscc /DAppVersion=1.0.0 client\vrcn\installer.iss   (expects dist\VRCN\ from pyinstaller client\vrcn\vrcn.spec)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{B7E4A1D2-5C3F-4E8A-9B61-2D7F0C4E9A13}
AppName=VRCN
AppVersion={#AppVersion}
AppVerName=VRCN {#AppVersion}
AppPublisher=Neglect
DefaultDirName={localappdata}\VRCN
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=VRCN-Setup
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
UninstallDisplayName=VRCN
UninstallDisplayIcon={app}\VRCN.exe
SetupIconFile=vrcn_host\assets\logo.ico
WizardStyle=modern
WizardImageFile=vrcn_host\assets\wizard.bmp
WizardSmallImageFile=vrcn_host\assets\wizard_small.bmp
WizardImageBackColor=$040305
ShowLanguageDialog=no

[Messages]
WelcomeLabel1=VRCN
WelcomeLabel2=The Neglect companion program for VRChat (staff only).%n%nIt installs per user, starts with Windows and lives in the tray. On the first start your browser opens once for the Discord login; the DEV owner then approves this PC. The Neglect features arrive after that approval and leave the PC again when it is withdrawn.%n%nIf the Neglect Black Box reader is installed, it is replaced: its approval is taken over.
FinishedHeadingLabel=VRCN is installed
FinishedLabel=VRCN starts with Windows. Ctrl+Shift+N or the tray icon shows the window.

[Files]
Source: "..\..\dist\VRCN\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\VRCN"; Filename: "{app}\VRCN.exe"; Parameters: "show"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "VRCN"; ValueData: """{app}\VRCN.exe"" run"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "NeglectBlackBox"; Flags: deletevalue dontcreatekey

[Run]
; a normal installation opens the window; a silent one (the self-update) only starts the program again, into the tray
Filename: "{app}\VRCN.exe"; Parameters: "show"; Description: "Start VRCN"; Flags: nowait postinstall skipifsilent
Filename: "{app}\VRCN.exe"; Parameters: "run"; Flags: nowait runhidden; Check: StartAfterSilentInstall

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM VRCN.exe"; Flags: runhidden; RunOnceId: "StopVRCN"

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\VRCN\pkg"
Type: filesandordirs; Name: "{localappdata}\VRCN\updates"

[Code]
function StartAfterSilentInstall(): Boolean;
begin
  { a silent install (self-update) starts the program again; /NOSTART=1 (the build self-test on a GitHub runner) does not, so no runner registers as a device }
  Result := WizardSilent and (ExpandConstant('{param:NOSTART|0}') <> '1');
end;

const
  ReaderUninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F1E2C54-9B0A-4D63-8A59-3E6C1B7A94D2}_is1';

procedure RemoveBlackBoxReader();
var
  Code: Integer;
  Uninstaller: String;
  Shortcut: String;
begin
  { the reader holds its own single-instance mutex and the log file: end it first }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM NeglectBlackBox.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  if RegQueryStringValue(HKCU, ReaderUninstallKey, 'UninstallString', Uninstaller) then
  begin
    Uninstaller := RemoveQuotes(Uninstaller);
    if FileExists(Uninstaller) then
    begin
      Log('Removing the Black Box reader: ' + Uninstaller);
      Exec(Uninstaller, '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART', '', SW_HIDE, ewWaitUntilTerminated, Code);
    end;
  end;
  RegDeleteValue(HKCU, 'Software\Microsoft\Windows\CurrentVersion\Run', 'NeglectBlackBox');
  Shortcut := ExpandConstant('{userdesktop}\VRChat (Black Box).url');
  if FileExists(Shortcut) then DeleteFile(Shortcut);
  Shortcut := GetEnv('USERPROFILE') + '\OneDrive\Desktop\VRChat (Black Box).url';
  if FileExists(Shortcut) then DeleteFile(Shortcut);
  DeleteFile(ExpandConstant('{userprograms}\Neglect Black Box.lnk'));
  DeleteFile(ExpandConstant('{userprograms}\VRChat (Black Box).lnk'));
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  Code: Integer;
begin
  { a running VRCN holds the "only one copy" mutex and its files: end it before they are replaced }
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM VRCN.exe', '', SW_HIDE, ewWaitUntilTerminated, Code);
  RemoveBlackBoxReader();
  Result := '';
end;
