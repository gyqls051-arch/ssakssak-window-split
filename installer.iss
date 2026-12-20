; Inno Setup script for 싹싹창분할 (SsakKimchi Window Split) — onedir 배포본
;
; 시험용 빌드(ISCC /DTRIAL=1, scripts/build_setup.py 의 기본값)는 AppId·이름·설치 폴더·실행 잠금·자동 실행 값·바로가기가 전부 다르다.
; 이 PC 에서 시험 설치를 돌릴 때 실제로 쓰는 설치본의 바로가기·앱 목록 등록·자동 실행을 건드리지 않게 하려는 장치다
; (2026-12-19 같은 AppId 의 시험 설치·제거가 시작 메뉴 바로가기와 앱 목록 등록을 지운 사고, docs/INSTALL-TESTING.md).
; 공개용 AppId 는 이 파일의 #else 쪽에만 있어야 하고, 시험용으로 바꿔 쓰면 안 된다(tests/test_installer_guard.py).
#ifdef TRIAL
  #define MyAppName "싹싹창분할 (시험용)"
  #define MyAppIdValue "{{5C2D8E47-1B3A-4F60-9D7E-0A6B3C8F2E15}"
  #define MyAppDirName "WindowSplit-Trial"
  #define MyAppMutex "Local\SsakKimchi_WindowSplit_Trial_SingleInstance_v1"
  #define MyOutputName "SsakKimchiWindowSplit-TRIAL-Setup"
  #define MyRunValue "SsakKimchiWindowSplitTrial"
  #define MyAppUserModelID "SsakKimchi.WindowSplit.Trial"
#else
  #define MyAppName "싹싹창분할"
  #define MyAppIdValue "{{8F54A3E1-9F67-4B8D-A90E-7D6C4A19E3B2}"
  #define MyAppDirName "WindowSplit"
  #define MyAppMutex "Local\SsakKimchi_WindowSplit_SingleInstance_v1"
  #define MyOutputName "SsakKimchiWindowSplit-Setup"
  #define MyRunValue "SsakKimchiWindowSplit"
  ; app/__init__.py 의 APP_USER_MODEL_ID 와 같은 값
  #define MyAppUserModelID "SsakKimchi.WindowSplit"
#endif
#define MyAppEnName "SsakKimchi Window Split"
#define MyAppVersion "1.1.0"
#define MyAppPublisher "싹싹김치"
#define MyAppURL "https://www.ssakkimchi.com"
#define MyAppExeName "SsakKimchiWindowSplit.exe"

[Setup]
AppId={#MyAppIdValue}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL=https://github.com/gyqls051-arch/ssakssak-window-split/releases
AppMutex={#MyAppMutex}
DefaultDirName={localappdata}\SsakKimchi\{#MyAppDirName}
DefaultGroupName={#MyAppName}
DisableProgramGroupPage=yes
LicenseFile=FREEWARE_LICENSE.txt
SetupIconFile=app\assets\app_icon.ico
UninstallDisplayIcon={app}\{#MyAppExeName}
UninstallDisplayName={#MyAppName}
WizardImageFile=installer_art\inno-side-*.bmp
WizardSmallImageFile=installer_art\inno-small-*.bmp
VersionInfoVersion={#MyAppVersion}
VersionInfoCompany={#MyAppPublisher}
VersionInfoDescription={#MyAppName} 설치
VersionInfoProductName={#MyAppName}
VersionInfoCopyright=© {#MyAppPublisher}
PrivilegesRequired=lowest
OutputDir=dist
OutputBaseFilename={#MyOutputName}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
#ifdef TRIAL
Name: "desktopicon"; Description: "바탕 화면에 바로 가기 만들기"; GroupDescription: "추가 아이콘:"; Flags: unchecked
#else
Name: "desktopicon"; Description: "바탕 화면에 바로 가기 만들기"; GroupDescription: "추가 아이콘:"
#endif

; 옛 _internal 을 설치 전에 지우지 않는다(2026-12-20): 새 파일을 다 놓은 뒤, 새 판 keep-list.txt 에 없는 옛 파일만 [Code] 가 정리한다.
; 도중에 실패해도 옛 파일이 남아 있고, 같은 설치 파일을 다시 실행하면 정상으로 돌아온다. keep-list.txt 는 scripts/make_keep_list.py 가 만든다.
#if !FileExists("dist\SsakKimchiWindowSplit\keep-list.txt")
  #error dist\SsakKimchiWindowSplit\keep-list.txt 가 없습니다. python scripts/make_keep_list.py 를 먼저 돌리세요.
#endif

[Files]
Source: "dist\SsakKimchiWindowSplit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "FREEWARE_LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSES\*"; DestDir: "{app}\LICENSES"; Flags: ignoreversion recursesubdirs createallsubdirs

[UninstallDelete]
Type: files; Name: "{app}\install-complete.txt"

[Registry]
; 앱 제거 시 사용자가 등록한 Windows 자동 실행 항목도 함께 정리
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "{#MyRunValue}"; Flags: dontcreatekey uninsdeletevalue

[Icons]
; Comment 는 바로가기 설명이다. '창분할'(붙여 쓴 말)로 검색해도 찾히게 이 낱말을 넣었다. 바로가기는 하나만 둔다.
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; AppUserModelID: "{#MyAppUserModelID}"; Comment: "창분할 · 화면 분할 · 작업공간 전환"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; AppUserModelID: "{#MyAppUserModelID}"; Comment: "창분할 · 화면 분할 · 작업공간 전환"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{#MyAppName} 지금 실행"; Flags: nowait postinstall skipifsilent
; 앱 안 업데이트(/RELAUNCH=normal|minimized)의 앱 다시 켜기는 [Run] 이 아니라 [Code] 의 RelaunchApp 이 한다:
; Inno 는 [Run] 을 ssPostInstall(옛 파일 정리 · 완료 표시)보다 먼저 하므로, 완료 표시를 쓴 바로 다음에 켜야 새 앱이 표시 없이 켜지는 틈이 없다.

[Code]
{ 앱 안 업데이트로 떠 있는 설치 프로그램은 앱이 아직 끝나지 않았을 수 있다(앱은 설치 프로그램이 뜬 것을 확인한 뒤에 끝난다).
  AppMutex 검사는 조용한 설치에서 곧바로 '취소'로 끝나므로, 그 검사 전에 앱이 끝나기를 최대 60초 기다린다. 직접 설치할 때는 기다리지 않는다. }
function InitializeSetup(): Boolean;
var
  Waited: Integer;
begin
  Result := True;
  if ExpandConstant('{param:RELAUNCH|}') <> '' then
  begin
    Waited := 0;
    while CheckForMutexes('{#MyAppMutex}') and (Waited < 60000) do
    begin
      Sleep(250);
      Waited := Waited + 250;
    end;
  end;
end;

{ 앱 안 업데이트일 때만(/RELAUNCH 가 있을 때) 앱을 다시 켠다. 반드시 완료 표시를 쓴 뒤에 부른다. }
procedure RelaunchApp();
var
  Mode, Args: String;
  ResultCode: Integer;
begin
  Mode := ExpandConstant('{param:RELAUNCH|}');
  if (Mode <> 'normal') and (Mode <> 'minimized') then
    Exit;
  Args := '';
  if Mode = 'minimized' then
    Args := '--minimized';
  Log('RelaunchApp: starting the app (mode ' + Mode + ')');
  Exec(ExpandConstant('{app}\{#MyAppExeName}'), Args, '', SW_SHOWNORMAL, ewNoWait, ResultCode);
end;

{ 새 파일을 다 놓은 뒤, keep-list.txt 에 없는 _internal 안 옛 파일만 지운다. 목록이 없거나 너무 짧으면 아무것도 지우지 않는다. }
procedure SweepStale(const Dir, Prefix: String; Keep: TStringList);
var
  FindRec: TFindRec;
  Name, Rel: String;
begin
  if not FindFirst(Dir + '\*', FindRec) then
    Exit;
  try
    repeat
      if (FindRec.Name = '.') or (FindRec.Name = '..') then
        Continue;
      Name := FindRec.Name;
      Rel := Lowercase(Prefix + Name);
      if FindRec.Attributes and FILE_ATTRIBUTE_DIRECTORY <> 0 then
      begin
        if FindRec.Attributes and FILE_ATTRIBUTE_REPARSE_POINT = 0 then
        begin
          SweepStale(Dir + '\' + Name, Rel + '\', Keep);
          RemoveDir(Dir + '\' + Name);  { 비어 있을 때만 지워진다 }
        end;
      end
      else if Keep.IndexOf(Rel) < 0 then
        DeleteFile(Dir + '\' + Name);
    until not FindNext(FindRec);
  finally
    FindClose(FindRec);
  end;
end;

{ 완료 표시(install-complete.txt, 안의 글자는 버전): 설치를 시작할 때 지우고, 모든 파일을 놓고 옛 파일 정리까지 마친 맨 끝에만 쓴다.
  도중에 멈춘 설치에는 이 표시가 없으므로 앱은 버전 숫자만 맞아도 '업데이트했어요'라고 하지 않고 받은 설치 파일도 지우지 않는다. }
procedure CurStepChanged(CurStep: TSetupStep);
var
  Keep: TStringList;
  ListPath: String;
begin
  if CurStep = ssInstall then
  begin
    DeleteFile(ExpandConstant('{app}\install-complete.txt'));
    Exit;
  end;
  if CurStep <> ssPostInstall then
    Exit;
  ListPath := ExpandConstant('{app}\keep-list.txt');
  if FileExists(ListPath) then
  begin
    Keep := TStringList.Create;
    try
      Keep.Sorted := True;
      Keep.Duplicates := dupIgnore;
      Keep.CaseSensitive := False;
      Keep.LoadFromFile(ListPath);
      if Keep.Count >= 50 then
        SweepStale(ExpandConstant('{app}\_internal'), '', Keep);
    finally
      Keep.Free;
    end;
  end;
  SaveStringToFile(ExpandConstant('{app}\install-complete.txt'), '{#MyAppVersion}', False);
  Log('InstallMarker: install-complete.txt written ({#MyAppVersion})');
  RelaunchApp();
end;
