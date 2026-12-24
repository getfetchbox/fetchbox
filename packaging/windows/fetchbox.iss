; Inno Setup script for the Windows installer (Inno Setup 6).
;   iscc /DAppVersion=1.2.3 /FFetchbox-Windows-10-11-v1.2.3-Setup packaging\windows\fetchbox.iss
; Needs dist\Fetchbox.exe, dist\README.txt, dist\LICENSE.txt, dist\THIRD-PARTY-NOTICES.txt
; and build\icons\fetchbox.ico (packaging\build-windows.ps1 plus the release workflow).
;
; Installs for the current user only: no administrator prompt, into
; %LOCALAPPDATA%\Programs\Fetchbox. Your data (%LOCALAPPDATA%\Fetchbox) is separate and
; kept unless you say otherwise when uninstalling; so are the downloads folder and
; Fetchbox's recycle folders, each asked about on its own (default: keep). Your library
; folders are never deleted.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#define Root SourcePath + "..\.."

[Setup]
; Never change the AppId: Windows uses it to recognise upgrades of the same app.
AppId={{0E7AF37C-2293-4532-9903-F126BBDBAF33}
AppName=Fetchbox
AppVersion={#AppVersion}
AppVerName=Fetchbox {#AppVersion}
AppPublisher=Fetchbox
AppPublisherURL=https://github.com/getfetchbox/fetchbox
AppSupportURL=https://github.com/getfetchbox/fetchbox/issues
VersionInfoVersion={#AppVersion}
PrivilegesRequired=lowest
DefaultDirName={autopf}\Fetchbox
DisableProgramGroupPage=yes
DisableDirPage=auto
LicenseFile={#Root}\dist\LICENSE.txt
SetupIconFile={#Root}\build\icons\fetchbox.ico
UninstallDisplayIcon={app}\Fetchbox.exe
UninstallDisplayName=Fetchbox
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
OutputDir={#Root}
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; A running Fetchbox holds Fetchbox.exe open: close it (Restart Manager) to upgrade.
CloseApplications=yes
RestartApplications=no

[Tasks]
Name: startup; Description: "Start Fetchbox when I sign in to Windows"
Name: desktopicon; Description: "Create a desktop shortcut"; Flags: unchecked

[Files]
Source: "{#Root}\dist\Fetchbox.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Root}\dist\README.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Root}\dist\LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#Root}\dist\THIRD-PARTY-NOTICES.txt"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{autoprograms}\Fetchbox"; Filename: "{app}\Fetchbox.exe"
Name: "{autodesktop}\Fetchbox"; Filename: "{app}\Fetchbox.exe"; Tasks: desktopicon

[Registry]
; The same entry the tray's "Start at login" toggle writes and reads.
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; \
  ValueName: "Fetchbox"; ValueData: """{app}\Fetchbox.exe"""; Tasks: startup; \
  Flags: uninsdeletevalue

[Run]
Filename: "{app}\Fetchbox.exe"; Description: "Start Fetchbox now"; \
  Flags: nowait postinstall skipifsilent
; An update from the tray runs silently with /RELAUNCH=1: start Fetchbox again after.
Filename: "{app}\Fetchbox.exe"; Flags: nowait; Check: Relaunch

[Code]
const
  RunKey = 'Software\Microsoft\Windows\CurrentVersion\Run';

var
  { What "Fetchbox.exe uninstall --where" says, read before its files go. }
  WhereRead: Boolean;
  DownloadsDir, DownloadsFiles, DownloadsSize, LibraryInside, RecycleDirs, TorrentsDir: String;

{ The wizard's checkbox lists (the tasks, the Finished page's "Start Fetchbox now")
  leave room for a 13 px box at any display scale, but Windows draws the box larger
  above 125% (20 px at 150%, 26 px at 200%), so its left part was cut off. Each list's
  Offset is widened by the difference, which moves the box (and its words) into view. }
type
  TPartSize = record
    cx, cy: Longint;
  end;

function OpenThemeData(Wnd: Longint; Classes: String): Longint;
  external 'OpenThemeData@uxtheme.dll stdcall';
function CloseThemeData(Theme: Longint): Longint;
  external 'CloseThemeData@uxtheme.dll stdcall';
function GetThemePartSize(Theme, DC: Longint; Part, State: Integer; Rect: Longint;
  Kind: Integer; var Size: TPartSize): Longint;
  external 'GetThemePartSize@uxtheme.dll stdcall';
function GetDC(Wnd: Longint): Longint;
  external 'GetDC@user32.dll stdcall';
function ReleaseDC(Wnd, DC: Longint): Integer;
  external 'ReleaseDC@user32.dll stdcall';

procedure FitCheckBoxes(List: TNewCheckListBox);
var
  Theme, DC: Longint;
  Size: TPartSize;
begin
  Theme := OpenThemeData(List.Handle, 'Button');
  if Theme = 0 then
    Exit;
  DC := GetDC(List.Handle);
  try
    { BP_CHECKBOX, CBS_UNCHECKEDNORMAL, TS_DRAW: the size it's drawn at }
    if (GetThemePartSize(Theme, DC, 3, 1, 0, 2, Size) = 0) and (Size.cx > 13) then
      List.Offset := List.Offset + Size.cx - 13;
  finally
    ReleaseDC(List.Handle, DC);
    CloseThemeData(Theme);
  end;
end;

procedure InitializeWizard();
begin
  FitCheckBoxes(WizardForm.TasksList);
  FitCheckBoxes(WizardForm.RunList);
end;

{ Every Fetchbox.exe ended, and gone: taskkill again until it finds none (exit code
  128), up to 15 seconds. A fixed wait could leave Fetchbox.exe still locked on a busy
  computer (a killed process takes time to let go of its file). }
procedure EndFetchbox();
var
  Code, Tries: Integer;
begin
  for Tries := 1 to 30 do
  begin
    Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM Fetchbox.exe', '', SW_HIDE,
      ewWaitUntilTerminated, Code);
    if Code = 128 then
      Exit;
    Sleep(500);
  end;
end;

function Relaunch: Boolean;
begin
  Result := ExpandConstant('{param:RELAUNCH|0}') = '1';
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  { An update from the tray: whatever is left of the old Fetchbox must not hold
    Fetchbox.exe open (the tray has asked the server to stop and is quitting). }
  if Relaunch then
    EndFetchbox();
  Result := '';
end;

function WhereValue(Lines: TArrayOfString; Key: String): String;
var
  I: Integer;
begin
  Result := '';
  for I := 0 to GetArrayLength(Lines) - 1 do
    if Pos(Key + '=', Lines[I]) = 1 then
    begin
      Result := Copy(Lines[I], Length(Key) + 2, MaxInt);
      Exit;
    end;
end;

{ The downloads folder (it may be set in config.toml) and the recycle folders (in the
  library database): Fetchbox itself says, into a file (it has no console). Nothing is
  asked about if it can't. }
procedure ReadWhere();
var
  Where: String;
  Lines: TArrayOfString;
  Code: Integer;
begin
  WhereRead := False;
  Where := ExpandConstant('{tmp}\fetchbox-where.txt');
  if not Exec(ExpandConstant('{app}\Fetchbox.exe'), 'uninstall --where "' + Where + '"', '',
              SW_HIDE, ewWaitUntilTerminated, Code) or (Code <> 0) then
    Exit;
  if not LoadStringsFromFile(Where, Lines) then
    Exit;
  if WhereValue(Lines, 'downloads_exists') = '1' then
    DownloadsDir := WhereValue(Lines, 'downloads');
  DownloadsFiles := WhereValue(Lines, 'downloads_files');
  DownloadsSize := WhereValue(Lines, 'downloads_size');
  LibraryInside := WhereValue(Lines, 'library_inside');
  RecycleDirs := WhereValue(Lines, 'recycle');
  TorrentsDir := WhereValue(Lines, 'torrents');
  WhereRead := True;
end;

{ Each folder of a ';' list, deleted. }
procedure DelEach(List: String);
var
  P: Integer;
  Item: String;
begin
  while List <> '' do
  begin
    P := Pos(';', List);
    if P = 0 then
    begin
      Item := List;
      List := '';
    end
    else
    begin
      Item := Copy(List, 1, P - 1);
      Delete(List, 1, P);
    end;
    if (Item <> '') and DirExists(Item) then
      DelTree(Item, True, True, True);
  end;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
var
  Data, Warn: String;
begin
  if CurUninstallStep = usUninstall then
  begin
    { Stop Fetchbox (the tray and the server it started) so its files can go. }
    EndFetchbox();
    { Where its downloads and recycle folders are, while Fetchbox.exe is still here. }
    if not UninstallSilent() then
      ReadWhere();
    { The tray's toggle may have added the login entry without the installer. }
    RegDeleteValue(HKCU, RunKey, 'Fetchbox');
  end;
  if CurUninstallStep = usPostUninstall then
  begin
    Data := ExpandConstant('{localappdata}\Fetchbox');
    if DirExists(Data) and not UninstallSilent() then
      if MsgBox('Also delete your Fetchbox settings and library database?' + #13#10#13#10 +
                Data + #13#10#13#10 +
                'Your movies, shows and downloads are not affected either way. ' +
                'Keep this if you might install Fetchbox again.',
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(Data, True, True, True);
    if WhereRead and (DownloadsDir <> '') and DirExists(DownloadsDir) then
    begin
      Warn := '';
      if LibraryInside <> '' then
        Warn := #13#10#13#10 + 'Your library is in there (' + LibraryInside + '): ' +
                'deleting this folder deletes your movies and shows.';
      if MsgBox('Also delete your downloads folder?' + #13#10#13#10 +
                DownloadsDir + #13#10 + DownloadsFiles + ' files, ' + DownloadsSize + Warn,
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(DownloadsDir, True, True, True);
    end;
    if WhereRead and (TorrentsDir <> '') and DirExists(TorrentsDir) then
      if MsgBox('Also delete your download folder (moved in Settings > Downloads)?' + #13#10#13#10 +
                TorrentsDir,
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelTree(TorrentsDir, True, True, True);
    if WhereRead and (RecycleDirs <> '') then
      if MsgBox('Also delete Fetchbox''s recycle folders (files it deleted, kept for a ' +
                'while) in your library folders?' + #13#10#13#10 + RecycleDirs,
                mbConfirmation, MB_YESNO or MB_DEFBUTTON2) = IDYES then
        DelEach(RecycleDirs);
  end;
end;
