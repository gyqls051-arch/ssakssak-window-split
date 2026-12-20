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

[InstallDelete]
; n13: 업데이트 설치 시 이전 버전 _internal 잔여 DLL 정리
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "dist\SsakKimchiWindowSplit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "FREEWARE_LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSES\*"; DestDir: "{app}\LICENSES"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; 앱 제거 시 사용자가 등록한 Windows 자동 실행 항목도 함께 정리
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "{#MyRunValue}"; Flags: dontcreatekey uninsdeletevalue

[Icons]
; Comment 는 바로가기 설명이다. '창분할'(붙여 쓴 말)로 검색해도 찾히게 이 낱말을 넣었다. 바로가기는 하나만 둔다.
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; AppUserModelID: "{#MyAppUserModelID}"; Comment: "창분할 · 화면 분할 · 작업공간 전환"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; AppUserModelID: "{#MyAppUserModelID}"; Comment: "창분할 · 화면 분할 · 작업공간 전환"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{#MyAppName} 지금 실행"; Flags: nowait postinstall skipifsilent
