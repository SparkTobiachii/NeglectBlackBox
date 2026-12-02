; Inno Setup script for Nebula (named VRCN up to host 1.3.4; built by .github/workflows/vrcn.yml of ztvx/NeglectBlackBox on a Windows runner).
; Per-user install into {localappdata}\Nebula (no admin rights), autostart through the Run key "Nebula", silent self-update with /VERYSILENT.
; Upgrade from VRCN (host 2.0.0): the SAME AppId, so Windows keeps one entry under Apps and the old entry becomes "Nebula". [Code] ends VRCN.exe and
; Nebula.exe (taskkill, waits until they are gone), installs into {localappdata}\Nebula (UsePreviousAppDir=no: never into the old folder), then deletes
; the old program folder {localappdata}\VRCN (exe, _internal, old uninstaller, pkg\ - the host fetches the package again from the bot; what is still
; locked, e.g. updates\VRCN-Setup.exe this installer was started from, is removed by Nebula itself: paths.cleanup_old_program), the Run value "VRCN" and
; the old shortcuts. The data folder %APPDATA%\VRCN is NOT touched: Nebula copies it to %APPDATA%\Nebula on its first start (paths.migrate_from_vrcn)
; and keeps it as a backup.
; Migration from the Black Box reader: [Code] ends NeglectBlackBox.exe, runs its uninstaller silently when it is installed, removes its Run key and
; the desktop shortcut "VRChat (Black Box).url". Its data folder (%APPDATA%\NeglectBlackBox, device.json) stays: Nebula copies device.json on its first start.
; Compile:  iscc /DAppVersion=2.0.0 client\vrcn\installer.iss   (expects dist\Nebula\ from pyinstaller client\vrcn\vrcn.spec)

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
; the AppId of VRCN - never change it (an upgrade, not a second program)
AppId={{B7E4A1D2-5C3F-4E8A-9B61-2D7F0C4E9A13}
AppName=Nebula
AppVersion={#AppVersion}
AppVerName=Nebula {#AppVersion}
AppPublisher=Neglect
DefaultDirName={localappdata}\Nebula
UsePreviousAppDir=no
DisableProgramGroupPage=yes
DisableDirPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=Nebula-Setup
Compression=lzma2
SolidCompression=yes
CloseApplications=yes
RestartApplications=no
UninstallDisplayName=Nebula
UninstallDisplayIcon={app}\Nebula.exe
SetupIconFile=vrcn_host\assets\logo.ico
WizardStyle=modern
WizardImageFile=vrcn_host\assets\wizard.bmp
WizardSmallImageFile=vrcn_host\assets\wizard_small.bmp
WizardImageBackColor=$040305
ShowLanguageDialog=no

[Messages]
WelcomeLabel1=Nebula
WelcomeLabel2=The Neglect companion program for VRChat (staff only).%n%nIt installs per user, starts with Windows and lives in the tray. On the first start your browser opens once for the Discord login; the DEV owner then approves this PC. The Neglect features arrive after that approval and leave the PC again when it is withdrawn.%n%nNebula is the new name of VRCN: an installed VRCN or Neglect Black Box reader is replaced, its approval and data are taken over.
FinishedHeadingLabel=Nebula is installed
FinishedLabel=Nebula starts with Windows. Ctrl+Shift+N or the tray icon shows the window.

[Files]
Source: "..\..\dist\Nebula\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{userprograms}\Nebula"; Filename: "{app}\Nebula.exe"; Parameters: "show"
; the desktop shortcut on the first Nebula install only (a later silent self-update must not bring back one the user deleted)
Name: "{userdesktop}\Nebula"; Filename: "{app}\Nebula.exe"; Parameters: "show"; Check: FirstNebulaInstall

[InstallDelete]
; the shortcuts of VRCN (host <= 1.3.4)
Type: files; Name: "{userprograms}\VRCN.lnk"
Type: files; Name: "{userdesktop}\VRCN.lnk"

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "Nebula"; ValueData: """{app}\Nebula.exe"" run"; Flags: uninsdeletevalue
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "VRCN"; Flags: deletevalue dontcreatekey
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "NeglectBlackBox"; Flags: deletevalue dontcreatekey

[Run]
; a normal installation opens the window; a silent one (the self-update) only starts the program again, into the tray
Filename: "{app}\Nebula.exe"; Parameters: "show"; Description: "Start Nebula"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Nebula.exe"; Parameters: "run"; Flags: nowait runhidden; Check: StartAfterSilentInstall

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM Nebula.exe"; Flags: runhidden; RunOnceId: "StopNebula"

[UninstallDelete]
Type: filesandordirs; Name: "{localappdata}\Nebula\pkg"
Type: filesandordirs; Name: "{localappdata}\Nebula\updates"

[Code]
var
  FirstNebula: Boolean;

function InitializeSetup(): Boolean;
begin
  { remembered before any file is copied: is this the first Nebula on this PC (fresh, or the upgrade from VRCN)? }
  FirstNebula := not FileExists(ExpandConstant('{localappdata}\Nebula\Nebula.exe'));
  Result := True;
end;

function FirstNebulaInstall(): Boolean;
begin
  Result := FirstNebula;
end;

function StartAfterSilentInstall(): Boolean;
begin
  { a silent install (self-update) starts the program again; /NOSTART=1 (the build self-test on a GitHub runner) does not, so no runner registers as a device }
  Result := WizardSilent and (ExpandConstant('{param:NOSTART|0}') <> '1');
end;

const
  ReaderUninstallKey = 'Software\Microsoft\Windows\CurrentVersion\Uninstall\{6F1E2C54-9B0A-4D63-8A59-3E6C1B7A94D2}_is1';
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

function ProcessRunning(const ExeName: String): Boolean;
var
  Code: Integer;
begin
  { tasklist prints the name only when such a process runs; find answers 0 when it found it }
  Result := Exec(ExpandConstant('{cmd}'), '/C tasklist /FI "IMAGENAME eq ' + ExeName + '" /NH | find /I "' + ExeName + '" >NUL', '', SW_HIDE,
    ewWaitUntilTerminated, Code) and (Code = 0);
end;

procedure EndProgram(const ExeName: String);
var
  Code, I: Integer;
begin
  { the updater of the old host starts this installer and ends itself; it may still be on its way out: kill and wait up to ~10 s }
  for I := 1 to 20 do
  begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /IM ' + ExeName, '', SW_HIDE, ewWaitUntilTerminated, Code);
    if not ProcessRunning(ExeName) then Exit;
    Sleep(500);
  end;
  Log('Could not end ' + ExeName);
end;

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
  RegDeleteValue(HKCU, RunKey, 'NeglectBlackBox');
  Shortcut := ExpandConstant('{userdesktop}\VRChat (Black Box).url');
  if FileExists(Shortcut) then DeleteFile(Shortcut);
  Shortcut := GetEnv('USERPROFILE') + '\OneDrive\Desktop\VRChat (Black Box).url';
  if FileExists(Shortcut) then DeleteFile(Shortcut);
  DeleteFile(ExpandConstant('{userprograms}\Neglect Black Box.lnk'));
  DeleteFile(ExpandConstant('{userprograms}\VRChat (Black Box).lnk'));
end;

procedure RemoveOldVrcn();
var
  OldDir: String;
  I: Integer;
begin
  // VRCN (host <= 1.3.4) lived in the VRCN folder under localappdata. Its data (%APPDATA%\VRCN) is NOT touched here.
  RegDeleteValue(HKCU, RunKey, 'VRCN');
  DeleteFile(ExpandConstant('{userprograms}\VRCN.lnk'));
  DeleteFile(ExpandConstant('{userdesktop}\VRCN.lnk'));
  DeleteFile(GetEnv('USERPROFILE') + '\OneDrive\Desktop\VRCN.lnk');
  OldDir := ExpandConstant('{localappdata}\VRCN');
  if (not DirExists(OldDir)) or (CompareText(RemoveBackslashUnlessRoot(OldDir), RemoveBackslashUnlessRoot(ExpandConstant('{app}'))) = 0) then Exit;
  for I := 1 to 5 do
  begin
    { deletes what it can; the installer file this setup runs from (updates\VRCN-Setup.exe) stays locked until it ends - Nebula removes the rest }
    DelTree(OldDir, True, True, True);
    if not FileExists(OldDir + '\VRCN.exe') then Break;
    EndProgram('VRCN.exe');
    Sleep(1000);
  end;
  if DirExists(OldDir) then Log('Old VRCN folder partly left (removed by Nebula at its start): ' + OldDir)
  else Log('Old VRCN folder removed: ' + OldDir);
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  { a running Nebula / VRCN holds its "only one copy" mutex and its files: end both before anything is replaced }
  EndProgram('Nebula.exe');
  EndProgram('VRCN.exe');
  RemoveBlackBoxReader();
  Result := '';
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  { only after Nebula's files are in place: a failed install never leaves the PC without a program }
  if CurStep = ssPostInstall then RemoveOldVrcn();
end;
