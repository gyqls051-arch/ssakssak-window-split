# 앱 안 업데이트 (싹싹창분할)

설치판 사용자가 "새 버전이 나왔어요" 창에서 **지금 업데이트**를 누르면 앱이 새 설치 파일을 받아 확인하고, 설치한 뒤 저절로 다시 켠다.
싹싹다운로더 v1.12.0 의 `publisher_update.py` 방식(Ed25519 서명 매니페스트)을 옮긴 것이다. 코드 서명 인증서는 쓰지 않는다.

## 믿는 것 / 확인하는 것
- 앱 안에 박힌 공개키(`app/publisher_update.py` 의 `PUBLIC_KEY`)로 서명한 `updates/stable.json` 만 믿는다. 비어 있으면 이 기능이 꺼지고 앱은 다운로드 페이지만 연다.
- 매니페스트: 제품 이름 · 버전 · 발급/만료(최대 8일) · 크기 · SHA256 · 소스 커밋. **주소는 담지 않는다.** 받는 주소는 코드가 `…/releases/download/v<버전>/SsakKimchiWindowSplit-Setup.exe` 로 만든다(공식 GitHub 와 그 파일 서버로 가는 넘김만 허용).
- 새 버전이 현재보다 높아야 하고, 이미 본 서명 버전보다 낮은 매니페스트는 거부한다(되돌리기 거부). 자동 설치가 한 번 실패한 버전은 다시 시도하지 않는다.
- 받은 파일은 크기 · SHA256 · 실행 파일 머리(MZ) · 고정 파일 이름을 확인하고, 설치 직전 **쓰기 잠금을 잡은 채** 서명과 파일을 한 번 더 확인한 뒤 같은 파일을 실행한다.
- 설치판(옆에 `unins000.exe/.dat` 가 있는 exe)에서만 켜진다. 무설치판(ZIP)·개발 실행·시험용 빌드는 페이지 열기.

## 설치 순서(앱 쪽)
1. 확인 → 받기(진행률·취소) → 확인 끝 → 사용자가 **설치하고 다시 켜기**.
2. 앱이 설치 폴더 전체를 `…\updates\publisher\verified-*\previous\` 에 복사한다(되돌리기용. 공간이 모자라면 여기서 멈추고 앱은 그대로).
3. 그 복사본의 exe 를 도우미(`--apply-publisher-update`)로 띄우고 준비 신호를 받은 뒤 앱이 설정을 저장하고 끝난다.
4. 도우미: 앱 종료 대기 → 서명·파일 재확인 → `Setup /SILENT /DIR=<기존 폴더>` → 새 exe 의 `--self-test` 로 버전 확인 → 새 앱 시작.
   실패하면 복사본으로 설치 폴더를 되돌리고 이전 버전을 다시 켠다. 결과는 다음 시작 때 한 번 알린다.
- 작업공간 · 설정 · 패드 위치는 `%APPDATA%\SsakKimchi\WindowSplit` 에 있어 설치가 건드리지 않는다.

## 서명 열쇠 만들기 (한 번만, 무료)
열쇠는 **창분할 전용**이다(다운로더 열쇠와 섞지 않는다). 개인키는 GitHub 비밀값 `SSAK_SPLIT_UPDATE_KEY` 로만 두고, 화면 · 파일 · 로그에 남기지 않는다.
```powershell
gh auth login                       # 이미 되어 있으면 생략
python scripts/publisher_sign.py keygen --repo gyqls051-arch/ssakssak-window-split `
    --patch app/publisher_update.py `
    --backup "$env:LOCALAPPDATA\SsakKimchi\ops\split-update-key.dpapi"
```
- 개인키 → 표준입력으로 `gh secret set` 에 바로 들어간다. 공개키 64자리는 `app/publisher_update.py` 의 `PUBLIC_KEY` 에 채워지고 화면에도 나온다.
- `--backup` 은 같은 Windows 계정에서만 풀리는(DPAPI) 복구본이다. 잃어버리면 새 열쇠를 만들고 새 공개키가 든 버전을 **직접 설치**로 한 번 나눠 줘야 한다.
- 그다음: 공개키가 든 버전을 평소처럼 릴리스 → GitHub Actions `Update channel` 을 한 번 실행(릴리스를 공개하면 저절로 돈다, 이후 매일 03:17 UTC 재서명).
- 열쇠가 새어 나갔다면: 비밀값을 지우고(`gh secret delete`) 새 열쇠를 만든다. 새 공개키가 든 버전은 사용자가 직접 설치해야 한다.

## 릴리스할 때
평소와 같다(태그 푸시 → release.yml → 초안 → 본문 다듬고 공개). 공개하면 `Update channel` 워크플로가 공개된 가장 새 릴리스의 `SsakKimchiWindowSplit-Setup.exe` 를 받아 `SHA256SUMS.txt` 와 맞는지 보고, 크기·SHA256 을 서명해 `updates/stable.json` 을 main 에 올린다. 서명이 올라오기 전에 "지금 업데이트"를 누르면 "새 버전 파일을 아직 준비하는 중이에요" 로 안내하고 페이지 열기를 보여 준다.

한계: 서명은 "이 저장소 관리자가 승인한 파일"을 뜻한다. Windows 의 "게시자 확인 불가" 경고와 처음 내려받는 파일에 대한 SmartScreen 은 그대로다(인증서가 없으므로).
