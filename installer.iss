; Inno Setup script for 싹싹창분할 (SsakKimchi Window Split) — onedir 배포본
#define MyAppName "싹싹창분할"
#define MyAppEnName "SsakKimchi Window Split"
#define MyAppVersion "1.0.0"
#define MyAppPublisher "싹싹김치"
#define MyAppURL "https://www.ssakkimchi.com"
#define MyAppExeName "SsakKimchiWindowSplit.exe"
; app/__init__.py 의 APP_USER_MODEL_ID 와 같은 값
#define MyAppUserModelID "SsakKimchi.WindowSplit"

[Setup]
AppId={{8F54A3E1-9F67-4B8D-A90E-7D6C4A19E3B2}
AppName={#MyAppName}
AppVersion={#MyAppVersion}
AppPublisher={#MyAppPublisher}
AppPublisherURL={#MyAppURL}
AppSupportURL=https://github.com/gyqls051-arch/ssakssak-window-split/releases
AppMutex=Local\SsakKimchi_WindowSplit_SingleInstance_v1
DefaultDirName={localappdata}\SsakKimchi\WindowSplit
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
OutputBaseFilename=SsakKimchiWindowSplit-Setup
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible

[Languages]
Name: "korean"; MessagesFile: "compiler:Languages\Korean.isl"

[Tasks]
Name: "desktopicon"; Description: "바탕 화면에 바로 가기 만들기"; GroupDescription: "추가 아이콘:"

[InstallDelete]
; n13: 업데이트 설치 시 이전 버전 _internal 잔여 DLL 정리
Type: filesandordirs; Name: "{app}\_internal"
; 구버전(싹싹김치 창분할)에서 올릴 때 이전 이름 바로가기가 중복으로 남지 않게 정리
Type: files; Name: "{autoprograms}\싹싹김치 창분할.lnk"
Type: files; Name: "{autodesktop}\싹싹김치 창분할.lnk"

[Files]
Source: "dist\SsakKimchiWindowSplit\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "FREEWARE_LICENSE.txt"; DestDir: "{app}"; Flags: ignoreversion
Source: "THIRD_PARTY_NOTICES.md"; DestDir: "{app}"; Flags: ignoreversion
Source: "LICENSES\*"; DestDir: "{app}\LICENSES"; Flags: ignoreversion recursesubdirs createallsubdirs

[Registry]
; 앱 제거 시 사용자가 등록한 Windows 자동 실행 항목도 함께 정리
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueName: "SsakKimchiWindowSplit"; Flags: dontcreatekey uninsdeletevalue

[Icons]
Name: "{autoprograms}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; AppUserModelID: "{#MyAppUserModelID}"
Name: "{autodesktop}\{#MyAppName}"; Filename: "{app}\{#MyAppExeName}"; AppUserModelID: "{#MyAppUserModelID}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#MyAppExeName}"; Description: "{#MyAppName} 지금 실행"; Flags: nowait postinstall skipifsilent
