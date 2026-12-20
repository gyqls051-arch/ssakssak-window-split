// 창분할 설치 경로 안전 검사 (Inno Setup 6 / ISPP).
// 설치 폴더가 시스템 폴더이거나 링크(정션)·심볼릭 링크를 포함하면 설치하지 않는다.
// 이 앱이 먼저 설치한 폴더가 아니면서 비어 있지 않으면 사용자 파일을 보존하기 위해 설치하지 않는다.

function GetFileAttributesW(lpFileName: String): DWORD; external 'GetFileAttributesW@kernel32.dll stdcall';
const
  SSAK_INVALID_ATTR = $FFFFFFFF;

function PathChainHasReparse(const Path: String): Boolean;
var
  Cur, Parent: String;
  Attr: DWORD;
begin
  Result := False;
  Cur := RemoveBackslashUnlessRoot(Trim(Path));
  while Cur <> '' do
  begin
    if DirExists(Cur) or FileExists(Cur) then
    begin
      Attr := GetFileAttributesW(Cur);
      if Attr = SSAK_INVALID_ATTR then
      begin
        Result := True;
        Exit;
      end;
      if (Attr and FILE_ATTRIBUTE_REPARSE_POINT) <> 0 then
      begin
        Result := True;
        Exit;
      end;
    end;
    Parent := ExtractFileDir(Cur);
    if (Parent = Cur) or (Parent = '') then
      Break;
    Cur := Parent;
  end;
end;

function TreeHasReparse(const Dir: String): Boolean;
var
  R: TFindRec;
  Child: String;
begin
  Result := False;
  if not FindFirst(AddBackslash(Dir) + '*', R) then
    Exit;
  try
    repeat
      if (R.Name <> '.') and (R.Name <> '..') then
      begin
        if (R.Attributes and FILE_ATTRIBUTE_REPARSE_POINT) <> 0 then
        begin
          Result := True;
          Exit;
        end;
        if (R.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
        begin
          Child := AddBackslash(Dir) + R.Name;
          if TreeHasReparse(Child) then
          begin
            Result := True;
            Exit;
          end;
        end;
      end;
    until not FindNext(R);
  finally
    FindClose(R);
  end;
end;

function NormalizedDir(const Dir: String): String;
begin
  Result := RemoveBackslashUnlessRoot(Trim(Dir));
end;

function IsSystemDir(const Dir: String): Boolean;
var
  D: String;
begin
  D := NormalizedDir(Dir);
  Result := (D = '') or (Length(D) <= 3)
    or PathSame(D, NormalizedDir(ExpandConstant('{win}')))
    or PathSame(D, NormalizedDir(ExpandConstant('{sys}')))
    or PathSame(D, NormalizedDir(ExpandConstant('{syswow64}')))
    or PathSame(D, NormalizedDir(ExpandConstant('{autopf}')))
    or PathSame(D, NormalizedDir(ExpandConstant('{localappdata}')))
    or PathSame(D, NormalizedDir(ExpandConstant('{commonappdata}')))
    or PathSame(D, NormalizedDir(ExpandConstant('{userdocs}')))
    or PathSame(D, NormalizedDir(ExpandConstant('{userdesktop}')));
end;

function DirHasEntries(const Dir: String): Boolean;
var
  FindRec: TFindRec;
begin
  Result := False;
  if FindFirst(AddBackslash(Dir) + '*', FindRec) then
  begin
    repeat
      if (FindRec.Name <> '.') and (FindRec.Name <> '..') then
        Result := True;
    until Result or (not FindNext(FindRec));
    FindClose(FindRec);
  end;
end;

function UninstallRegistryKey: String;
begin
  Result := 'Software\Microsoft\Windows\CurrentVersion\Uninstall\' + ExpandConstant('{#MyAppIdValue}_is1');
end;

function InstalledByUs(const Dir: String): Boolean;
var
  Key, Value: String;
begin
  Result := False;
  Key := UninstallRegistryKey;
  if RegQueryStringValue(HKEY_CURRENT_USER, Key, 'InstallLocation', Value) then
    Result := (Value <> '') and PathSame(NormalizedDir(Value), NormalizedDir(Dir));
  if (not Result) and RegQueryStringValue(HKEY_CURRENT_USER, Key, 'UninstallString', Value) then
    Result := (Value <> '') and PathSame(NormalizedDir(ExtractFileDir(RemoveQuotes(Value))), NormalizedDir(Dir));
end;

function CheckInstallDir(const Dir: String): String;
begin
  Result := '';
  if IsSystemDir(Dir) then
  begin
    Result := '이 폴더에는 설치할 수 없습니다. 새 폴더를 선택해 주세요.';
    Exit;
  end;
  if PathChainHasReparse(Dir) then
  begin
    Result := '설치 경로에 링크(정션)가 포함되어 있어 안전하게 설치할 수 없습니다. 다른 폴더를 선택해 주세요.';
    Exit;
  end;
  if DirExists(Dir) and TreeHasReparse(Dir) then
  begin
    Result := '설치 폴더 안에 링크(정션)가 있어 안전하게 설치할 수 없습니다. 링크를 분리한 뒤 다시 시도해 주세요.';
    Exit;
  end;
  if DirExists(Dir) and DirHasEntries(Dir) and (not InstalledByUs(Dir)) then
    Result := '선택한 폴더에 다른 파일이 있습니다. 기존 파일을 덮어쓰지 않도록 새 폴더를 선택해 주세요.';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Problem: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    Problem := CheckInstallDir(WizardForm.DirEdit.Text);
    if Problem <> '' then
    begin
      SuppressibleMsgBox(Problem, mbError, MB_OK, IDOK);
      Result := False;
    end;
  end;
end;

function PrepareTransitionBackup(const AppDir: String): String; forward;
function VerifyLegacyUninstallerAfterBackup(const AppDir: String): String; forward;
procedure SnapshotUninstallRegistration; forward;

function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  AppDir, Problem, HookScript: String;
  ResultCode: Integer;
begin
  Result := '';
  AppDir := ExpandConstant('{app}');
  Problem := CheckInstallDir(AppDir);
  if Problem <> '' then
  begin
    Result := Problem;
    Exit;
  end;
  SnapshotUninstallRegistration;
  Result := PrepareTransitionBackup(AppDir);
  if Result = '' then
  begin
#ifdef SSAK_TEST_AFTER_BACKUP_HOOK
    HookScript := GetEnv('SSAK_TEST_AFTER_BACKUP_SCRIPT');
    if HookScript <> '' then
    begin
      if (not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), '-NoProfile -ExecutionPolicy Bypass -File "' + HookScript + '"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
      begin
        Result := '테스트 훅 실행에 실패해 설치를 멈췄습니다.';
        Exit;
      end;
      Log('SSAK_TEST_AFTER_BACKUP_HOOK_DONE');
    end;
#endif
    Result := VerifyLegacyUninstallerAfterBackup(AppDir);
  end;
end;
