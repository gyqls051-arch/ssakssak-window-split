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
end;

// 새 설치가 Inno 제거 로그를 새로 만들기 전에 옛 제거기(uninsNNN.exe/.dat)를 지운다.
// 옛 [Files] 기록이 새 제거기에 승계되어 바뀐 파일을 지우는 것을 막는다. 지우지 못하면 설치를 멈춘다.
function RemoveLegacyUninstallArtifacts(const AppDir: String): String;
var
  R: TFindRec;
  Low, Full: String;
begin
  Result := '';
  if not FindFirst(AddBackslash(AppDir) + 'unins*.*', R) then
    Exit;
  try
    repeat
      if (R.Name <> '.') and (R.Name <> '..') then
      begin
        Low := LowerCase(R.Name);
        if (Length(Low) = 12) and (Copy(Low, 1, 5) = 'unins') and (Low[9] = '.')
          and (Low[6] >= '0') and (Low[6] <= '9') and (Low[7] >= '0') and (Low[7] <= '9')
          and (Low[8] >= '0') and (Low[8] <= '9')
          and ((Copy(Low, 10, 3) = 'exe') or (Copy(Low, 10, 3) = 'dat')) then
        begin
          Full := AddBackslash(AppDir) + R.Name;
          if PathChainHasReparse(Full) then
          begin
            Result := '이전 제거 프로그램 파일에 링크가 있어 설치를 멈췄습니다. 지원 안내를 확인해 주세요.';
            Exit;
          end;
          if ((R.Attributes and FILE_ATTRIBUTE_DIRECTORY) = 0) and FileExists(Full) then
          begin
            DeleteFile(Full);
            if FileExists(Full) then
            begin
              Result := '이전 제거 프로그램을 정리하지 못해 설치를 멈췄습니다. 실행 중인 제거 프로그램이나 백신을 확인해 주세요.';
              Exit;
            end;
          end;
        end;
      end;
    until not FindNext(R);
  finally
    FindClose(R);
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
