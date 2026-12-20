// 창분할 소유권·전환 백업 (Inno Setup 6 / ISPP).
// 빌드가 실제로 배포하는 파일 목록(.ssak-package-files.txt)의 경로와 예상 SHA-256을 기준으로
// 설치 직후 현재 파일의 해시가 그대로인 것만 소유로 기록한다. 설치 폴더를 훑어 추정하지 않는다.
// 제거는 해시가 일치하는 소유 파일만 지우며, 목록이 없거나 읽지 못하면 모든 파일을 보존한다.

const
  SSAK_MANIFEST_NAME = '.ssak-owned-files.txt';
  SSAK_PACKAGE_LIST_NAME = '.ssak-package-files.txt';
  SSAK_OWNED_HEADER_V1 = '# ssak-owned-v1';
  SSAK_OWNED_HEADER_V2 = '# ssak-owned-v2-utf8';
  SSAK_PACKAGE_HEADER = '# ssak-package-v1-utf8';
  SSAK_INSTALL_MARKER_NAME = 'install-complete.txt';

function BackupBaseDir: String;
begin
#ifdef TestBackupDir
  Result := '{#TestBackupDir}';
#else
  Result := AddBackslash(ExpandConstant('{localappdata}')) + 'SsakKimchi\InstallBackup';
#endif
end;

function CopyBackupTree(const Src, Dst: String): Boolean;
var
  R: TFindRec;
  S, D: String;
begin
  Result := False;
  if not ForceDirectories(Dst) then
    Exit;
  if FindFirst(AddBackslash(Src) + '*', R) then
  begin
    try
      repeat
        if (R.Name <> '.') and (R.Name <> '..') then
        begin
          if (R.Attributes and FILE_ATTRIBUTE_REPARSE_POINT) <> 0 then
            Exit;
          S := AddBackslash(Src) + R.Name;
          D := AddBackslash(Dst) + R.Name;
          if (R.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
          begin
            if not CopyBackupTree(S, D) then
              Exit;
          end
          else if not FileCopy(S, D, False) then
            Exit;
        end;
      until not FindNext(R);
    finally
      FindClose(R);
    end;
  end;
  Result := True;
end;

function PrepareTransitionBackup(const AppDir: String): String;
var
  Base, Stamp, Candidate, Info: String;
  I: Integer;
begin
  Result := '';
  SsakBackupDir := '';
  if (not DirExists(AppDir)) or (not DirHasEntries(AppDir)) then
    Exit;
  Base := BackupBaseDir;
  if PathChainHasReparse(Base) then
  begin
    Result := '백업 경로에 링크(정션)가 있어 기존 파일을 안전하게 보관할 수 없습니다. 지원 안내를 확인해 주세요.';
    Exit;
  end;
  if not ForceDirectories(Base) then
  begin
    Result := '기존 파일을 백업할 폴더를 만들지 못해 설치를 멈췄습니다. 설치 폴더의 파일을 먼저 다른 위치에 복사해 주세요.';
    Exit;
  end;
  if PathChainHasReparse(Base) then
  begin
    Result := '백업 경로에 링크(정션)가 있어 기존 파일을 안전하게 보관할 수 없습니다. 지원 안내를 확인해 주세요.';
    Exit;
  end;
  Stamp := GetDateTimeString('yyyymmddhhnnss', '-', '_');
  Candidate := AddBackslash(Base) + 'inno-' + Stamp;
  I := 1;
  while DirExists(Candidate) do
  begin
    Inc(I);
    Candidate := AddBackslash(Base) + 'inno-' + Stamp + '-' + IntToStr(I);
  end;
  if not CopyBackupTree(AppDir, AddBackslash(Candidate) + 'files') then
  begin
    Result := '기존 파일을 백업하지 못해 설치를 멈췄습니다. 설치 폴더의 파일을 먼저 다른 위치에 복사해 주세요.';
    Exit;
  end;
  Info := '이 폴더는 설치 전 기존 설치 폴더의 파일을 그대로 복사한 백업입니다.' + #13#10 +
    '설치가 실패하거나 원래 파일이 필요하면 files 폴더의 내용을 설치 폴더로 되돌려 놓으세요.' + #13#10 +
    '백업 안의 옛 제거 프로그램은 실행하지 마세요.' + #13#10 +
    '원래 설치 폴더: ' + AppDir + #13#10;
  SaveStringToFile(AddBackslash(Candidate) + 'README.txt', Info, False);
  Log('SsakBackupDir=' + Candidate);
  SsakBackupDir := Candidate;
  SsakBackupRootDir := AppDir;
end;

function IsUninstallerFile(const Rel: String): Boolean; forward;
function IsSafeRelativePath(const Rel: String): Boolean; forward;
function IsHexHash(const Hash: String): Boolean; forward;
function IsReservedControlPath(const Rel: String): Boolean; forward;

procedure AddRollbackConflict(const Message: String); forward;

function IsLegacyUninstallName(const Name: String): Boolean;
var
  Low: String;
  I: Integer;
begin
  Low := LowerCase(Name);
  Result := (Length(Low) = 12) and (Copy(Low, 1, 5) = 'unins') and (Low[9] = '.')
    and ((Copy(Low, 10, 3) = 'exe') or (Copy(Low, 10, 3) = 'dat'));
  if Result then
    for I := 6 to 8 do
      if (Low[I] < '0') or (Low[I] > '9') then
        Result := False;
end;

function ExtractCommandExe(const Command: String): String;
var
  S: String;
  I: Integer;
begin
  Result := '';
  S := Trim(Command);
  if S = '' then
    Exit;
  if S[1] = '"' then
  begin
    for I := 2 to Length(S) do
      if S[I] = '"' then
      begin
        Result := Copy(S, 2, I - 2);
        Exit;
      end;
  end
  else
  begin
    for I := 1 to Length(S) do
      if S[I] = ' ' then
      begin
        Result := Copy(S, 1, I - 1);
        Exit;
      end;
    Result := S;
  end;
end;

function ContainsAnsi(const Data, Needle: AnsiString): Boolean;
var
  I, J, N: Integer;
  Match: Boolean;
begin
  Result := False;
  N := Length(Needle);
  if (N = 0) or (Length(Data) < N) then
    Exit;
  for I := 1 to Length(Data) - N + 1 do
    if Data[I] = Needle[1] then
    begin
      Match := True;
      for J := 2 to N do
        if Data[I + J - 1] <> Needle[J] then
        begin
          Match := False;
          Break;
        end;
      if Match then
      begin
        Result := True;
        Exit;
      end;
    end;
end;

function ContainsWideAsciiInTail(const Data: AnsiString; const Text: String; TailBytes: Integer): Boolean;
var
  I, J, Start, N: Integer;
  Match: Boolean;
begin
  Result := False;
  N := Length(Text);
  if (N = 0) or (Length(Data) < N * 2) then
    Exit;
  Start := Length(Data) - TailBytes + 1;
  if Start < 1 then
    Start := 1;
  for I := Start to Length(Data) - N * 2 + 1 do
    if Ord(Data[I]) = Ord(Text[1]) then
    begin
      Match := True;
      for J := 1 to N do
      begin
        if (Ord(Data[I + (J - 1) * 2]) <> Ord(Text[J]))
          or (Ord(Data[I + (J - 1) * 2 + 1]) <> 0) then
        begin
          Match := False;
          Break;
        end;
      end;
      if Match then
      begin
        Result := True;
        Exit;
      end;
    end;
end;

function IsOurInnoDat(const DatPath: String): Boolean;
var
  DatData: AnsiString;
begin
  Result := False;
  if (not FileExists(DatPath)) or PathChainHasReparse(DatPath) then
    Exit;
  if not LoadStringFromFile(DatPath, DatData) then
    Exit;
  if Copy(DatData, 1, 24) <> 'Inno Setup Uninstall Log' then
    Exit;
  if not ContainsAnsi(DatData, ExpandConstant('{#MyAppIdValue}')) then
    Exit;
  Result := True;
end;

function IsInnoUninstallerExe(const ExePath: String): Boolean;
var
  ExeData: AnsiString;
begin
  Result := False;
  if (not FileExists(ExePath)) or PathChainHasReparse(ExePath) then
    Exit;
  if not LoadStringFromFile(ExePath, ExeData) then
    Exit;
  if Copy(ExeData, 1, 2) <> 'MZ' then
    Exit;
  if not ContainsWideAsciiInTail(ExeData, 'Setup/Uninstall', 700000) then
    Exit;
  Result := True;
end;


procedure SnapshotUninstallRegistration;
var
  Key, Name, SVal: String;
  Names: TArrayOfString;
  I, DVal: DWord;
begin
  Key := UninstallRegistryKey;
  SsakRegKeyExisted := RegKeyExists(HKEY_CURRENT_USER, Key);
  SsakRegCount := 0;
  SsakRegPreservedCount := 0;
  SetArrayLength(SsakRegNames, 0);
  SetArrayLength(SsakRegValues, 0);
  SetArrayLength(SsakRegKinds, 0);
  SetArrayLength(SsakRegPreserved, 0);
  if not SsakRegKeyExisted then
    Exit;
  if not RegGetValueNames(HKEY_CURRENT_USER, Key, Names) then
    Exit;
  for I := 0 to GetArrayLength(Names) - 1 do
  begin
    Name := Names[I];
    if RegQueryStringValue(HKEY_CURRENT_USER, Key, Name, SVal) then
    begin
      SetArrayLength(SsakRegNames, SsakRegCount + 1);
      SetArrayLength(SsakRegValues, SsakRegCount + 1);
      SetArrayLength(SsakRegKinds, SsakRegCount + 1);
      SsakRegNames[SsakRegCount] := Name;
      SsakRegValues[SsakRegCount] := SVal;
      SsakRegKinds[SsakRegCount] := 's';
      SsakRegCount := SsakRegCount + 1;
    end
    else if RegQueryDWordValue(HKEY_CURRENT_USER, Key, Name, DVal) then
    begin
      SetArrayLength(SsakRegNames, SsakRegCount + 1);
      SetArrayLength(SsakRegValues, SsakRegCount + 1);
      SetArrayLength(SsakRegKinds, SsakRegCount + 1);
      SsakRegNames[SsakRegCount] := Name;
      SsakRegValues[SsakRegCount] := IntToStr(DVal);
      SsakRegKinds[SsakRegCount] := 'd';
      SsakRegCount := SsakRegCount + 1;
    end
    else
    begin
      SetArrayLength(SsakRegPreserved, SsakRegPreservedCount + 1);
      SsakRegPreserved[SsakRegPreservedCount] := Name;
      SsakRegPreservedCount := SsakRegPreservedCount + 1;
    end;
  end;
end;

function IsManagedUninstallValue(const Name: String): Boolean;
var
  Low: String;
begin
  Low := LowerCase(Name);
  Result := (Copy(Low, 1, 12) = 'inno setup: ')
    or (Low = 'uninstallstring') or (Low = 'quietuninstallstring')
    or (Low = 'displayname') or (Low = 'displayicon') or (Low = 'displayversion')
    or (Low = 'publisher') or (Low = 'installdate') or (Low = 'estimatedsize')
    or (Low = 'nomodify') or (Low = 'norepair') or (Low = 'uninstalldisplayname')
    or (Low = 'installlocation') or (Low = 'comments') or (Low = 'contact')
    or (Low = 'urlinfoabout') or (Low = 'urlupdateinfo') or (Low = 'helplink')
    or (Low = 'versionmajor') or (Low = 'versionminor') or (Low = 'appversion');
end;

procedure RestoreUninstallRegistration;
var
  Key, Name: String;
  Names: TArrayOfString;
  I, J, DVal: Integer;
  Found: Boolean;
begin
  Key := UninstallRegistryKey;
  if not SsakRegKeyExisted then
  begin
    if RegKeyExists(HKEY_CURRENT_USER, Key) then
      RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER, Key);
    Exit;
  end;
  if RegGetValueNames(HKEY_CURRENT_USER, Key, Names) then
  begin
    for I := 0 to GetArrayLength(Names) - 1 do
    begin
      Found := False;
      for J := 0 to SsakRegCount - 1 do
        if CompareText(Names[I], SsakRegNames[J]) = 0 then
        begin
          Found := True;
          Break;
        end;
      if not Found and IsManagedUninstallValue(Names[I]) then
      begin
        Found := False;
        for J := 0 to SsakRegPreservedCount - 1 do
          if CompareText(Names[I], SsakRegPreserved[J]) = 0 then
          begin
            Found := True;
            Break;
          end;
        if not Found then
          RegDeleteValue(HKEY_CURRENT_USER, Key, Names[I]);
      end;
    end;
  end;
  for I := 0 to SsakRegCount - 1 do
  begin
    if SsakRegKinds[I] = 'd' then
    begin
      DVal := StrToIntDef(SsakRegValues[I], 0);
      if not RegWriteDWordValue(HKEY_CURRENT_USER, Key, SsakRegNames[I], DVal) then
        AddRollbackConflict('Registry restore failed for value: ' + SsakRegNames[I]);
    end
    else if not RegWriteStringValue(HKEY_CURRENT_USER, Key, SsakRegNames[I], SsakRegValues[I]) then
      AddRollbackConflict('Registry restore failed for value: ' + SsakRegNames[I]);
  end;
end;

procedure DisableUninstallRegistration;
var
  Key, Name: String;
  Names: TArrayOfString;
  I, J, DVal: Integer;
  Found: Boolean;
begin
  Key := UninstallRegistryKey;
  // 실행 가능한 제거 등록은 지우되, 폴더 식별용 InstallLocation 등 비실행 값은 스냅샷에서 복원해
  // 충돌 해소 뒤 같은 폴더로 재시도할 수 있게 한다.
  if RegGetValueNames(HKEY_CURRENT_USER, Key, Names) then
  begin
    for I := 0 to GetArrayLength(Names) - 1 do
    begin
      Name := Names[I];
      Found := False;
      for J := 0 to SsakRegCount - 1 do
        if CompareText(Name, SsakRegNames[J]) = 0 then
        begin
          Found := True;
          Break;
        end;
      if not Found and IsManagedUninstallValue(Name) then
      begin
        Found := False;
        for J := 0 to SsakRegPreservedCount - 1 do
          if CompareText(Name, SsakRegPreserved[J]) = 0 then
          begin
            Found := True;
            Break;
          end;
        if not Found then
          RegDeleteValue(HKEY_CURRENT_USER, Key, Name);
      end;
    end;
  end;
  for I := 0 to SsakRegCount - 1 do
  begin
    if (CompareText(SsakRegNames[I], 'UninstallString') <> 0)
      and (CompareText(SsakRegNames[I], 'QuietUninstallString') <> 0) then
    begin
      if SsakRegKinds[I] = 'd' then
      begin
        DVal := StrToIntDef(SsakRegValues[I], 0);
        if not RegWriteDWordValue(HKEY_CURRENT_USER, Key, SsakRegNames[I], DVal) then
          AddRollbackConflict('Registry restore failed for value: ' + SsakRegNames[I]);
      end
      else if not RegWriteStringValue(HKEY_CURRENT_USER, Key, SsakRegNames[I], SsakRegValues[I]) then
        AddRollbackConflict('Registry restore failed for value: ' + SsakRegNames[I]);
    end;
  end;
  if RegKeyExists(HKEY_CURRENT_USER, Key) then
  begin
    RegDeleteValue(HKEY_CURRENT_USER, Key, 'UninstallString');
    RegDeleteValue(HKEY_CURRENT_USER, Key, 'QuietUninstallString');
  end;
end;

procedure AddRollbackConflict(const Message: String);
begin
  SsakRollbackConflicts := SsakRollbackConflicts + 1;
  SsakRollbackConflictLines := SsakRollbackConflictLines + Message + #13#10;
  Log('Rollback conflict: ' + Message);
end;

function RollbackPackageHash(const Rel: String): String;
var
  I: Integer;
  Line: String;
begin
  Result := '';
  if not SsakRollbackHasTrusted then
    Exit;
  for I := 1 to GetArrayLength(SsakRollbackTrusted) - 1 do
  begin
    Line := SsakRollbackTrusted[I];
    if (Length(Line) > 65) and (Copy(Line, Length(Line) - 64, 1) = #9) then
      if CompareText(Copy(Line, 1, Length(Line) - 65), Rel) = 0 then
      begin
        Result := LowerCase(Copy(Line, Length(Line) - 63, 64));
        Exit;
      end;
  end;
end;

function ProbeReplaceable(const Path: String): Boolean;
var
  Temp: String;
  N: Integer;
begin
  Result := False;
  Temp := Path + '.ssak-lock-probe';
  N := 1;
  while FileExists(Temp) or DirExists(Temp) do
  begin
    Inc(N);
    Temp := Path + '.ssak-lock-probe' + IntToStr(N);
  end;
  if not RenameFile(Path, Temp) then
    Exit;
  if not RenameFile(Temp, Path) then
  begin
    Log('Lock probe could not restore original name: ' + Temp);
    Exit;
  end;
  Result := True;
end;

function VerifyLegacyUninstallerAfterBackup(const AppDir: String): String;
var
  R: TFindRec;
  Key, Value, ExePath, ExeName, DatName, ExeFull, DatFull, BExe, BDat, LowName, Side: String;
  ExeCount, DatCount, IO: Integer;
  FoundExe, FoundDat: Boolean;
begin
  Result := '';
  ExeCount := 0;
  DatCount := 0;
  FoundExe := False;
  FoundDat := False;
  ExeName := '';
  DatName := '';
  if FindFirst(AddBackslash(AppDir) + 'unins*.*', R) then
  begin
    try
      repeat
        if (R.Name <> '.') and (R.Name <> '..') and ((R.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0)
          and IsLegacyUninstallName(R.Name) then
        begin
          LowName := LowerCase(R.Name);
          if Copy(LowName, 10, 3) = 'exe' then
          begin
            Inc(ExeCount);
            if not FoundExe then begin ExeName := R.Name; FoundExe := True; end;
          end
          else
          begin
            Inc(DatCount);
            if not FoundDat then begin DatName := R.Name; FoundDat := True; end;
          end;
        end;
      until not FindNext(R);
    finally
      FindClose(R);
    end;
  end;
  if (ExeCount = 0) and (DatCount = 0) then
    Exit;

  Key := UninstallRegistryKey;
  Value := '';
  if not RegQueryStringValue(HKEY_CURRENT_USER, Key, 'UninstallString', Value) or (Trim(Value) = '') then
    Value := '';
  if Value = '' then
  begin
    if not RegQueryStringValue(HKEY_CURRENT_USER, Key, 'QuietUninstallString', Value) then
      Value := '';
  end;
  if Trim(Value) <> '' then
  begin
    ExePath := ExtractCommandExe(Value);
    ExeName := ExtractFileName(ExePath);
    if (ExePath = '') or (not IsLegacyUninstallName(ExeName)) or (LowerCase(ExtractFileExt(ExeName)) <> '.exe')
      or (not PathSame(NormalizedDir(ExtractFileDir(ExePath)), NormalizedDir(AppDir))) then
    begin
      Result := '기존 제거 프로그램 등록 경로를 확인하지 못해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
      Exit;
    end;
    DatName := Copy(ExeName, 1, Length(ExeName) - 4) + '.dat';
  end
  else
  begin
    // 등록 값이 없으면(이전 복구 충돌로 비활성된 경우 포함) 폴더에 유효한 쌍이 정확히 하나일 때만 인정한다.
    if (ExeCount <> 1) or (DatCount <> 1) or (ExeName = '')
      or (CompareText(Copy(ExeName, 1, Length(ExeName) - 4) + '.dat', DatName) <> 0) then
    begin
      Result := '기존 제거 프로그램의 소유를 확인하지 못해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
      Exit;
    end;
  end;
  ExeFull := AddBackslash(AppDir) + ExeName;
  DatFull := AddBackslash(AppDir) + DatName;
  if (not FileExists(ExeFull)) or (not FileExists(DatFull)) then
  begin
    Result := '기존 제거 프로그램 쌍이 불완전해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
  if PathChainHasReparse(ExeFull) or PathChainHasReparse(DatFull) or DirExists(ExeFull) or DirExists(DatFull) then
  begin
    Result := '기존 제거 프로그램 경로에 링크/폴더가 있어 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
  if SsakBackupDir = '' then
  begin
    Result := '기존 제거 프로그램 백업을 확인하지 못해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
  BExe := AddBackslash(AddBackslash(SsakBackupDir) + 'files') + ExeName;
  BDat := AddBackslash(AddBackslash(SsakBackupDir) + 'files') + DatName;
  if (not FileExists(BExe)) or (not FileExists(BDat)) then
  begin
    Result := '기존 제거 프로그램 백업이 없어 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
  // EXE가 백업 뒤 바뀌었으면 원본을 보존하고 설치를 멈춘다.
  try
    if GetSHA256OfFile(ExeFull) <> GetSHA256OfFile(BExe) then
    begin
      Result := '기존 제거 프로그램 실행 파일이 백업 뒤 바뀌어 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
      Exit;
    end;
  except
    Result := '기존 제거 프로그램 실행 파일을 읽지 못해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
  // DAT가 백업 뒤 바뀌었거나 사라졌으면 바뀐 DAT는 사이드카로 보존하고 백업 원본을 되돌린다.
  try
    if (not FileExists(DatFull)) or (GetSHA256OfFile(DatFull) <> GetSHA256OfFile(BDat)) then
    begin
      if FileExists(DatFull) then
      begin
        IO := 1;
        Side := DatFull + '.ssak-change-' + GetDateTimeString('yyyymmddhhnnss', '-', '_');
        while FileExists(Side) do
        begin
          Inc(IO);
          Side := DatFull + '.ssak-change-' + GetDateTimeString('yyyymmddhhnnss', '-', '_') + '-' + IntToStr(IO);
        end;
        if not RenameFile(DatFull, Side) then
        begin
          Result := '백업 뒤 바뀐 제거 로그를 보존용 이름으로 옮기지 못해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
          Exit;
        end;
        Log('Uninstaller log changed after backup; preserved as ' + Side);
      end;
      if not FileCopy(BDat, DatFull, False) then
      begin
        Result := '백업 뒤 바뀐 제거 로그 원본을 되돌리지 못해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
        Exit;
      end;
      if (not FileExists(DatFull)) or (GetSHA256OfFile(DatFull) <> GetSHA256OfFile(BDat)) then
      begin
        Result := '제거 로그 복원 확인에 실패해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
        Exit;
      end;
    end;
  except
    Result := '기존 제거 로그를 확인하지 못해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
  if not IsOurInnoDat(DatFull) then
  begin
    Result := '기존 제거 로그가 이 앱의 Inno 기록인지 확인하지 못해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
  if not IsInnoUninstallerExe(ExeFull) then
  begin
    Result := '기존 제거 실행 파일이 Inno 제거기인지 확인하지 못해 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
  // Inno가 제거기를 덮어쓰기 전에 두 파일 모두 교체 가능한지 확인한다. 잠겨 있으면 원본을 그대로 두고 멈춘다.
  if not ProbeReplaceable(DatFull) then
  begin
    Result := '기존 제거 로그가 사용 중이어서 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
  if not ProbeReplaceable(ExeFull) then
  begin
    Result := '기존 제거 프로그램이 사용 중이어서 설치를 멈췄습니다. 기존 파일은 그대로 두었습니다.';
    Exit;
  end;
end;

// 설치 프로그램이 스스로 쓰는 제어 파일과 Inno가 새로 만든 제거기 파일은 사용자 편집본과 구분한다.
function IsInstallerControlFile(const Rel: String): Boolean;
begin
  Result := (CompareText(Rel, SSAK_MANIFEST_NAME) = 0)
    or (CompareText(Rel, SSAK_PACKAGE_LIST_NAME) = 0)
    or (CompareText(Rel, SSAK_INSTALL_MARKER_NAME) = 0);
end;

function IsInstallerUninstallerArtifact(const Path: String): Boolean;
var
  Name, Ext: String;
begin
  Result := False;
  Name := LowerCase(ExtractFileName(Path));
  if Copy(Name, 1, 5) <> 'unins' then
    Exit;
  Ext := ExtractFileExt(Name);
  if Ext = '.dat' then
    Result := IsOurInnoDat(Path)
  else if Ext = '.exe' then
    Result := IsInnoUninstallerExe(Path);
end;

procedure RestoreBackupFilesBestEffort(const Src, Dst, RelDir: String);
var
  R: TFindRec;
  S, D, Rel, CurHash, OldHash, NewHash: String;
begin
  if not FindFirst(AddBackslash(Src) + '*', R) then
    Exit;
  try
    repeat
      if (R.Name <> '.') and (R.Name <> '..') then
      begin
        S := AddBackslash(Src) + R.Name;
        D := AddBackslash(Dst) + R.Name;
        if RelDir = '' then
          Rel := R.Name
        else
          Rel := RelDir + '\' + R.Name;
        if (R.Attributes and FILE_ATTRIBUTE_REPARSE_POINT) <> 0 then
          Continue;
        if (R.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0 then
        begin
          if FileExists(D) then
            AddRollbackConflict('KEPT file where backup folder should be restored: ' + Rel)
          else if DirExists(D) and PathChainHasReparse(D) then
            AddRollbackConflict('KEPT linked folder during backup restore: ' + Rel)
          else
          begin
            ForceDirectories(D);
            RestoreBackupFilesBestEffort(S, D, Rel);
          end;
        end
        else if FileExists(S) then
        begin
          if FileExists(S) and PathChainHasReparse(S) then
            Continue;
          if DirExists(D) or (FileExists(D) and PathChainHasReparse(D)) then
          begin
            AddRollbackConflict('KEPT current directory/link instead of restoring: ' + Rel);
            Continue;
          end;
          if not FileExists(D) then
          begin
            if not FileCopy(S, D, False) then
              AddRollbackConflict('Could not restore backup file: ' + Rel);
          end
          else
          begin
            try
              CurHash := GetSHA256OfFile(D);
              OldHash := GetSHA256OfFile(S);
            except
              AddRollbackConflict('Could not verify current/backup file; kept current: ' + Rel);
              Continue;
            end;
            if CurHash = OldHash then
              Continue;
            // 제어 파일과 새 Inno 제거기 산출물은 실패한 설치가 남긴 것이므로 백업 원본으로 되돌린다.
            if IsInstallerControlFile(Rel) or IsInstallerUninstallerArtifact(D) then
            begin
              if not FileCopy(S, D, False) then
                AddRollbackConflict('Could not restore installer control/uninstaller file (write failed); old copy remains in backup: ' + Rel);
            end
            else
            begin
              NewHash := RollbackPackageHash(Rel);
              if (NewHash <> '') and (CurHash = NewHash) then
              begin
                if not FileCopy(S, D, False) then
                  AddRollbackConflict('Could not restore old file (write failed); old copy remains in backup: ' + Rel);
              end
              else
                AddRollbackConflict('KEPT user-edited/unknown current file; old copy remains in backup: ' + Rel);
            end;
          end;
        end;
      end;
    until not FindNext(R);
  finally
    FindClose(R);
  end;
end;

procedure RemoveNewUninstallerArtifacts(const AppDir, BackupDir: String);
var
  R: TFindRec;
  Full, Rel: String;
begin
  if not FindFirst(AddBackslash(AppDir) + 'unins*.*', R) then
    Exit;
  try
    repeat
      if (R.Name <> '.') and (R.Name <> '..') and ((R.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0)
        and ((R.Attributes and FILE_ATTRIBUTE_REPARSE_POINT) = 0) and IsUninstallerFile(R.Name) then
      begin
        Rel := R.Name;
        if not FileExists(AddBackslash(BackupDir) + Rel) then
        begin
          Full := AddBackslash(AppDir) + Rel;
          if IsInstallerUninstallerArtifact(Full) then
          begin
            if DeleteFile(Full) then
              Log('Removed new uninstaller artifact from failed install: ' + Rel)
            else
              AddRollbackConflict('Could not remove new uninstaller artifact from failed install: ' + Rel);
          end;
        end;
      end;
    until not FindNext(R);
  finally
    FindClose(R);
  end;
end;

procedure RemoveUnbackedControlFile(const AppDir, BackupDir, Name: String);
var
  D: String;
begin
  D := AddBackslash(AppDir) + Name;
  if FileExists(D) and (not DirExists(D)) and (not PathChainHasReparse(D))
    and (not FileExists(AddBackslash(BackupDir) + Name)) then
  begin
    if not DeleteFile(D) then
      AddRollbackConflict('Could not remove new installer control file from failed install: ' + Name);
  end;
end;

procedure RemoveNewInstallerControlFiles(const AppDir, BackupDir: String);
begin
  RemoveUnbackedControlFile(AppDir, BackupDir, SSAK_MANIFEST_NAME);
  RemoveUnbackedControlFile(AppDir, BackupDir, SSAK_PACKAGE_LIST_NAME);
  RemoveUnbackedControlFile(AppDir, BackupDir, SSAK_INSTALL_MARKER_NAME);
end;

procedure RemoveNewPackageFiles(const AppDir: String);
var
  I: Integer;
  Line, Rel, Hash, Dest, BFull: String;
begin
  if not SsakRollbackHasTrusted then
    Exit;
  for I := 1 to GetArrayLength(SsakRollbackTrusted) - 1 do
  begin
    Line := SsakRollbackTrusted[I];
    if (Length(Line) <= 65) or (Copy(Line, Length(Line) - 64, 1) <> #9) then
      Continue;
    Rel := Copy(Line, 1, Length(Line) - 65);
    Hash := LowerCase(Copy(Line, Length(Line) - 63, 64));
    if (not IsSafeRelativePath(Rel)) or IsReservedControlPath(Rel) or (Rel = SSAK_PACKAGE_LIST_NAME) then
      Continue;
    Dest := AddBackslash(AppDir) + Rel;
    BFull := AddBackslash(AddBackslash(SsakBackupDir) + 'files') + Rel;
    if FileExists(BFull) then
      Continue;
    if not FileExists(Dest) then
      Continue;
    if PathChainHasReparse(Dest) then
    begin
      AddRollbackConflict('KEPT linked new package path during rollback: ' + Rel);
      Continue;
    end;
    try
      if LowerCase(GetSHA256OfFile(Dest)) = Hash then
      begin
        if not DeleteFile(Dest) then
          AddRollbackConflict('Could not remove new package file created by failed install: ' + Rel);
      end;
    except
      AddRollbackConflict('Could not check new package file during rollback: ' + Rel);
    end;
  end;
end;

procedure DeinitializeSetup();
var
  RollbackRoot, ConflictPath: String;
begin
  if not SsakInstallFinalized and SsakInstallStarted then
  begin
    RollbackRoot := SsakBackupRootDir;
    SsakRollbackConflicts := 0;
    SsakRollbackConflictLines := '';
    SsakRollbackHasTrusted := False;
    if RollbackRoot <> '' then
    begin
      if LoadStringsFromFile(AddBackslash(RollbackRoot) + SSAK_PACKAGE_LIST_NAME, SsakRollbackTrusted) then
      begin
        if (GetArrayLength(SsakRollbackTrusted) > 0) and (SsakRollbackTrusted[0] = SSAK_PACKAGE_HEADER) then
          SsakRollbackHasTrusted := True;
      end;
    end;
    if (SsakBackupDir <> '') and (RollbackRoot <> '') then
    begin
      RestoreBackupFilesBestEffort(AddBackslash(SsakBackupDir) + 'files', RollbackRoot, '');
      RemoveNewUninstallerArtifacts(RollbackRoot, AddBackslash(SsakBackupDir) + 'files');
      RemoveNewInstallerControlFiles(RollbackRoot, AddBackslash(SsakBackupDir) + 'files');
      RemoveNewPackageFiles(RollbackRoot);
    end;
    if SsakRollbackConflicts = 0 then
      RestoreUninstallRegistration
    else
      DisableUninstallRegistration;
    if SsakRollbackConflicts > 0 then
    begin
      if SsakBackupDir <> '' then
      begin
        ConflictPath := AddBackslash(SsakBackupDir) + 'rollback-conflicts.txt';
        SaveStringToFile(ConflictPath, SsakRollbackConflictLines, False);
      end;
      Log('Inno rollback completed with ' + IntToStr(SsakRollbackConflicts) + ' conflicts; old copies remain in backup');
    end;
  end;
end;
function IsUninstallerFile(const Rel: String): Boolean;
var
  Low: String;
begin
  Low := LowerCase(Rel);
  Result := (ExtractFileDir(Rel) = '') and (Copy(Low, 1, 5) = 'unins')
    and ((ExtractFileExt(Low) = '.exe') or (ExtractFileExt(Low) = '.dat'));
end;

// Inno 6.7 의 Pos 는 비ASCII 문자가 앞에 있으면 위치가 어긋난다. Pos 없이 문자 단위로 검사한다.
function IsSafeRelativePath(const Rel: String): Boolean;
var
  I, SegStart: Integer;
  Seg: String;
  C: Char;
begin
  Result := False;
  if (Rel = '') or (Rel[1] = '\') or (Rel[1] = '/') then
    Exit;
  SegStart := 1;
  for I := 1 to Length(Rel) do
  begin
    C := Rel[I];
    if C = ':' then
      Exit;
    if C = '/' then
      Exit;
    if C = '\' then
    begin
      Seg := Copy(Rel, SegStart, I - SegStart);
      if (Seg = '') or (Seg = '.') or (Seg = '..') then
        Exit;
      SegStart := I + 1;
    end;
  end;
  Seg := Copy(Rel, SegStart, Length(Rel) - SegStart + 1);
  if (Seg = '') or (Seg = '.') or (Seg = '..') then
    Exit;
  Result := True;
end;

function IsHexHash(const Hash: String): Boolean;
var
  I: Integer;
  C: Char;
begin
  Result := Length(Hash) = 64;
  if not Result then
    Exit;
  for I := 1 to 64 do
  begin
    C := Hash[I];
    if not (((C >= '0') and (C <= '9')) or ((C >= 'a') and (C <= 'f'))) then
    begin
      Result := False;
      Exit;
    end;
  end;
end;

function IsReservedControlPath(const Rel: String): Boolean;
begin
  Result := (CompareText(Rel, SSAK_MANIFEST_NAME) = 0)
    or (CompareText(Rel, SSAK_PACKAGE_LIST_NAME) = 0)
    or IsUninstallerFile(Rel);
end;

procedure AddOwnedLine(const Rel, Hash: String);
begin
  SetArrayLength(SsakManifest, SsakManifestCount + 1);
  SsakManifest[SsakManifestCount] := Rel + #9 + Hash;
  SsakManifestCount := SsakManifestCount + 1;
end;

procedure DiscardOwnedManifest(const ManifestPath: String);
begin
  if FileExists(ManifestPath) and (not PathChainHasReparse(ManifestPath)) then
  begin
    if DeleteFile(ManifestPath) then
      Log('Manifest: removed stale ownership list')
    else
      Log('Manifest: could not remove stale ownership list');
  end;
end;

procedure WriteOwnedManifest(const AppDir: String);
var
  ManifestPath, PackagePath, MarkerPath, Line, Rel, Hash, Full, CurrentHash: String;
  Trusted: TArrayOfString;
  I, ValidEntries: Integer;
begin
  ManifestPath := AddBackslash(AppDir) + SSAK_MANIFEST_NAME;
  PackagePath := AddBackslash(AppDir) + SSAK_PACKAGE_LIST_NAME;
  if PathChainHasReparse(AppDir) or TreeHasReparse(AppDir) then
  begin
    Log('Manifest: skipped because of reparse point');
    Exit;
  end;
  SetArrayLength(SsakManifest, 1);
  SsakManifest[0] := SSAK_OWNED_HEADER_V2;
  SsakManifestCount := 1;

  if (not FileExists(PackagePath)) or PathChainHasReparse(PackagePath) then
  begin
    Log('Manifest: trusted package list missing or linked; files kept');
    DiscardOwnedManifest(ManifestPath);
    Exit;
  end;
  if not LoadStringsFromFile(PackagePath, Trusted) then
  begin
    Log('Manifest: trusted package list unreadable; files kept');
    DiscardOwnedManifest(ManifestPath);
    Exit;
  end;
  if (GetArrayLength(Trusted) = 0) or (Trusted[0] <> SSAK_PACKAGE_HEADER) then
  begin
    Log('Manifest: trusted package list header mismatch; files kept');
    DiscardOwnedManifest(ManifestPath);
    Exit;
  end;

  ValidEntries := 0;
  for I := 1 to GetArrayLength(Trusted) - 1 do
  begin
    Line := Trusted[I];
    if Trim(Line) = '' then
      Continue;
    if (Length(Line) <= 65) or (Copy(Line, Length(Line) - 64, 1) <> #9) then
    begin
      Log('Manifest: ignored malformed trusted entry');
      Continue;
    end;
    Rel := Copy(Line, 1, Length(Line) - 65);
    Hash := LowerCase(Copy(Line, Length(Line) - 63, 64));
    if (not IsSafeRelativePath(Rel)) or (not IsHexHash(Hash)) or IsReservedControlPath(Rel) then
    begin
      Log('Manifest: ignored unsafe trusted entry');
      Continue;
    end;
    ValidEntries := ValidEntries + 1;
    Full := AddBackslash(AppDir) + Rel;
    if PathChainHasReparse(Full) then
    begin
      Log('Manifest: kept linked installed path ' + Rel);
      Continue;
    end;
    if not (FileExists(Full) and (not DirExists(Full))) then
    begin
      Log('Manifest: trusted file missing ' + Rel);
      Continue;
    end;
    try
      CurrentHash := LowerCase(GetSHA256OfFile(Full));
    except
      CurrentHash := '';
    end;
    if CurrentHash = Hash then
      AddOwnedLine(Rel, Hash)
    else
      Log('Manifest: kept added/changed/unreadable file ' + Rel);
  end;
  if ValidEntries = 0 then
  begin
    Log('Manifest: trusted package list has no valid entries; files kept');
    DiscardOwnedManifest(ManifestPath);
    Exit;
  end;

  MarkerPath := AddBackslash(AppDir) + SSAK_INSTALL_MARKER_NAME;
  if FileExists(MarkerPath) and (not PathChainHasReparse(MarkerPath)) then
  begin
    try
      CurrentHash := LowerCase(GetSHA256OfFile(MarkerPath));
    except
      CurrentHash := '';
    end;
    if CurrentHash <> '' then
      AddOwnedLine(SSAK_INSTALL_MARKER_NAME, CurrentHash);
  end;

  if SaveStringsToUTF8File(ManifestPath, SsakManifest, False) then
    Log('Manifest: wrote UTF-8 ownership list (' + IntToStr(SsakManifestCount - 1) + ' entries)')
  else
  begin
    Log('Manifest: write failed; files kept');
    DiscardOwnedManifest(ManifestPath);
  end;
end;

procedure RemoveEmptyDirs(const Dir: String);
var
  R: TFindRec;
  HasEntries: Boolean;
begin
  if not FindFirst(AddBackslash(Dir) + '*', R) then
    Exit;
  try
    repeat
      if (R.Name <> '.') and (R.Name <> '..') then
      begin
        if ((R.Attributes and FILE_ATTRIBUTE_REPARSE_POINT) = 0)
          and ((R.Attributes and FILE_ATTRIBUTE_DIRECTORY) <> 0) then
          RemoveEmptyDirs(AddBackslash(Dir) + R.Name);
      end;
    until not FindNext(R);
  finally
    FindClose(R);
  end;
  HasEntries := False;
  if FindFirst(AddBackslash(Dir) + '*', R) then
  begin
    try
      repeat
        if (R.Name <> '.') and (R.Name <> '..') then
          HasEntries := True;
      until HasEntries or (not FindNext(R));
    finally
      FindClose(R);
    end;
  end;
  if not HasEntries then
    RemoveDir(Dir);
end;

procedure RemoveOwnedInstalledFiles(const AppDir: String);
var
  Lines: TArrayOfString;
  I: Integer;
  Line, Rel, Hash, Full, ManifestPath, PackagePath, Header: String;
  Legacy: Boolean;
begin
  ManifestPath := AddBackslash(AppDir) + SSAK_MANIFEST_NAME;
  PackagePath := AddBackslash(AppDir) + SSAK_PACKAGE_LIST_NAME;
  if (not FileExists(ManifestPath)) or PathChainHasReparse(ManifestPath) then
  begin
    Log('Uninstall: ownership list missing; files kept');
    Exit;
  end;
  if not LoadStringsFromFile(ManifestPath, Lines) then
  begin
    Log('Uninstall: manifest unreadable; files kept');
    Exit;
  end;
  if GetArrayLength(Lines) = 0 then
  begin
    Log('Uninstall: manifest empty; files kept');
    Exit;
  end;
  Header := Lines[0];
  Legacy := Header = SSAK_OWNED_HEADER_V1;
  if (not Legacy) and (Header <> SSAK_OWNED_HEADER_V2) then
  begin
    Log('Uninstall: manifest header mismatch; files kept');
    Exit;
  end;
  if Legacy then
    Log('Uninstall: legacy v1 ownership list recognized')
  else
    Log('Uninstall: UTF-8 v2 ownership list recognized');
  for I := 1 to GetArrayLength(Lines) - 1 do
  begin
    Line := Lines[I];
    if Trim(Line) = '' then
      Continue;
    if (Length(Line) <= 65) or (Copy(Line, Length(Line) - 64, 1) <> #9) then
    begin
      Log('Uninstall: bad manifest entry');
      Continue;
    end;
    Rel := Copy(Line, 1, Length(Line) - 65);
    Hash := LowerCase(Copy(Line, Length(Line) - 63, 64));
    if (not IsSafeRelativePath(Rel)) or (not IsHexHash(Hash)) or IsReservedControlPath(Rel) then
    begin
      Log('Uninstall: bad manifest entry');
      Continue;
    end;
    Full := AddBackslash(AppDir) + Rel;
    if PathChainHasReparse(Full) then
    begin
      Log('Uninstall: kept linked path ' + Rel);
      Continue;
    end;
    if FileExists(Full) and (not DirExists(Full)) then
    begin
      try
        if LowerCase(GetSHA256OfFile(Full)) = Hash then
        begin
          if not DeleteFile(Full) then
            Log('Uninstall: failed to delete ' + Rel);
        end
        else
          Log('Uninstall: kept changed file ' + Rel);
      except
        Log('Uninstall: unreadable file kept ' + Rel);
      end;
    end;
  end;
  if not PathChainHasReparse(ManifestPath) then
    DeleteFile(ManifestPath);
  if FileExists(PackagePath) and (not PathChainHasReparse(PackagePath)) then
    DeleteFile(PackagePath);
  if not PathChainHasReparse(AppDir) then
    RemoveEmptyDirs(AppDir);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then
    RemoveOwnedInstalledFiles(ExpandConstant('{app}'));
end;
