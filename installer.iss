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
#define MyAppVersion "1.1.1"
#define MyAppPublisher "싹싹김치"
#define MyAppURL "https://www.ssakkimchi.com"
#define MyAppExeName "SsakKimchiWindowSplit.exe"
[Setup]
AppId={#MyAppIdValue}
; 공식 엔진은 항상 새 번호의 제거 로그를 만든다. 기존 제거기 쌍은 검증된 설치 기록이 있을 때만 우리가 정리한다.
UninstallLogMode=new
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
; 설치 폴더에서 실행 중인 파일을 미리 지우지 않는다. keep-list.txt 는 빌드 결과 점검용이며,
; 이전 파일의 소유권을 증명하지 않아 설치 중 삭제 판단에 쓰지 않는다(사용자 파일 보존).
#if !FileExists("dist\SsakKimchiWindowSplit\.ssak-package-files.txt")
  #error dist\SsakKimchiWindowSplit\.ssak-package-files.txt 가 없습니다. 이 목록이 없으면 제거할 때 앱 파일이 모두 남습니다. python scripts/make_keep_list.py 를 먼저 돌리세요.
#endif
#if !FileExists("dist\SsakKimchiWindowSplit\keep-list.txt")
  #error dist\SsakKimchiWindowSplit\keep-list.txt 가 없습니다. python scripts/make_keep_list.py 를 먼저 돌리세요.
#endif
[Files]
Source: "dist\SsakKimchiWindowSplit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
Source: "FREEWARE_LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion uninsneveruninstall
Source: "LICENSES\*"; DestDir: "{app}\LICENSES"; Flags: ignoreversion recursesubdirs createallsubdirs uninsneveruninstall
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
; Inno 는 [Run] 을 ssPostInstall(완료 표시)보다 먼저 하므로, 완료 표시를 쓴 바로 다음에 켜야 새 앱이 표시 없이 켜지는 틈이 없다.
[Code]
var
  SsakBackupDir: String;
  SsakManifestCount: Integer;
  SsakManifest: TArrayOfString;
  SsakBackupRootDir: String;
  SsakInstallFinalized, SsakInstallStarted, SsakPrepareMutated: Boolean;
  SsakRegKeyExisted: Boolean;
  SsakRegNames, SsakRegValues, SsakRegKinds, SsakRegPreserved: TArrayOfString;
  SsakRegCount, SsakRegPreservedCount: Integer;
  SsakRollbackTrusted: TArrayOfString;
  SsakRollbackHasTrusted: Boolean;
  SsakRollbackConflictLines: String;
  SsakRollbackConflicts: Integer;
  SsakPrepareConflictCount: Integer;
#include "installer_path_guard.iss"
#include "installer_owned_files.iss"
{ 앱 안 업데이트로 떠 있는 설치 프로그램은 앱이 아직 끝나지 않았을 수 있다(앱은 설치 프로그램이 뜬 것을 확인한 뒤에 끝난다).
  AppMutex 검사는 조용한 설치에서 곧바로 '취소'로 끝나므로, 그 검사 전에 앱이 끝나기를 최대 60초 기다린다. 직접 설치할 때는 기다리지 않는다. }
function InitializeSetup(): Boolean;
var
  Waited: Integer;
begin
  Result := True;
  SsakPrepareMutated := False;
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
{ 신뢰 배포 목록으로 설치 직후 해시가 일치하는 파일만 소유로 기록한다. 목록이 없거나 오류면 아무것도 소유로 기록하지 않는다. }
procedure CurStepChanged(CurStep: TSetupStep);
var
  HookScript: String;
  ResultCode: Integer;
begin
  if CurStep = ssInstall then
  begin
    SsakInstallStarted := True;
    DeleteFile(ExpandConstant('{app}\install-complete.txt'));
    Exit;
  end;
  if CurStep <> ssPostInstall then
    Exit;
#ifdef SSAK_TEST_AFTER_BACKUP_HOOK
  HookScript := GetEnv('SSAK_TEST_BEFORE_FINALIZE_SCRIPT');
  if HookScript <> '' then
  begin
    if (not Exec(ExpandConstant('{sys}\WindowsPowerShell\v1.0\powershell.exe'), '-NoProfile -ExecutionPolicy Bypass -File "' + HookScript + '"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode)) or (ResultCode <> 0) then
      RaiseException('QA before-finalize test hook failed');
  end;
  if GetEnv('SSAK_TEST_FAIL_BEFORE_FINALIZE') <> '' then
    RaiseException('QA deliberate failure before finalize');
#endif
  SaveStringToFile(ExpandConstant('{app}\install-complete.txt'), '{#MyAppVersion}', False);
  Log('InstallMarker: install-complete.txt written ({#MyAppVersion})');
  WriteInstallRecord(ExpandConstant('{app}'));
  WriteOwnedManifest(ExpandConstant('{app}'));
  SsakInstallFinalized := True;
  RelaunchApp();
end;
