# 싹싹김치 창분할 (SsakKimchi Window Split)

**번호 하나로 여러 앱 창을 제자리에 놓는 Windows 작업공간 전환 앱**  
100% 무료 · 로그인 없음 · 완전 로컬 실행

---

## 핵심 가치

영상편집자·개발자·바이브코더가 1·2·3대 이상의 모니터에서 작업할 때, 예를 들어:
- **1번 편집 모드:** Premiere Pro 좌/우 분리 창 + 프로젝트 탐색기
- **2번 개발 모드:** 왼쪽 Claude Code + 오른쪽 Codex / IDE
- **3번 문서 모드:** 노션 + 브라우저 리서치 창

패드 버튼이나 전역 단축키(`Ctrl+Alt+1`~`9`) 한 번으로 작업공간 전체를 즉시 맞바꾸고, 다시 `1번`을 누르면 원래 편집 창들이 바로 앞으로 복귀합니다.

---

## 벤치마킹 및 싹싹김치 재해석

- **가상 덱 인터랙션 (Elgato Stream Deck 계열 참고):** 3×3 번호 칸, 작업공간 이름·아이콘·색 표시, 빈 칸을 누르면 바로 저장, 한 줄 모양 전환.
- **자석 스냅 오버레이 (PowerToys FancyZones 계열 참고):** `Shift + 창 드래그` 시 반투명 분할 존 오버레이 및 2/3/4분할·70/30·상하 50/50·사용자 커스텀 템플릿.
- **모니터 시각화 & 비율 복원 (DisplayFusion / Rectangle / Magnet 계열 참고):** 1·2·3대+ 모니터 비례 미리보기 캔버스, `rcWork` 정규화 비율(`0.0~1.0`) 저장 및 DWM 투명 테두리 보정.
- 모든 디자인 토큰·아이콘·글·코드는 싹싹김치가 따로 만들었습니다. 글꼴은 앱에 넣은 Pretendard(OFL 1.1)를 씁니다.

---

## 주요 기능

1. **늘 떠 있는 패드 (작업공간 1~9)**
   - 창 크기에 맞춰 3×3 ↔ 한 줄 ↔ 아이콘 하나로 바뀜(64×64~640×640), 패드 기능은 오른쪽 클릭 메뉴에 모음
   - **항상 위 미니 패드 고정** / **팝업 핫키(`Ctrl+Alt+Space`) 호출 후 클릭·Esc 자동 숨김** 2가지 모드
   - Win32 `RegisterHotKey` 기반 전역 단축키(`Ctrl+Alt+1`~`9`, 커스텀 가능, 비우면 사용 안 함, 종료 시 100% 해제)
   - 모니터 분리 시 화면 밖 패드 자동 복귀 및 트레이 "패드 위치 초기화" 지원
2. **멀티모니터 & Per-Monitor DPI V2 & 정규화 비율 저장**
   - `EnumDisplayMonitors` + `GetMonitorInfoW`로 작업표시줄을 제외한 `rcWork` 기준 정규화 비율(`0.0~1.0`) 저장
   - `1모니터` / `2모니터` / `3모니터` 구성별 프로필 분리 저장 및 연결 해제 모니터 주 모니터 안전 폴백·클램프
   - 혼합 배율(100% ↔ 150%) 이동 후 실제 창 크기를 확인해 1회 자동 재보정
3. **켜짐/꺼짐 실행 정책 (전역 기본값 + 앱별 개별 토글)**
   - `켜진 것만 배치하기` vs `꺼진 것도 자동 실행하기`
   - `subprocess.Popen([...], shell=False)` 엄수, 절대 경로 `.exe` 검증(UNC/`\\?\` 차단), WindowsApps/UWP 앱 AUMID(`shell:AppsFolder\<AUMID>`) 지원, 비동기 대기 + 진행률/취소(Esc) 다이얼로그
   - 응답 없는 창(`IsHungAppWindow`) 안전 건너뛰기, `ShowWindowAsync` / `SWP_ASYNCWINDOWPOS` 비동기 제어
   - `DwmGetWindowAttribute(DWMWA_EXTENDED_FRAME_BOUNDS)` 투명 테두리 보정 + 최소화/최대화 복원 + z-order 보존
   - `전환 시 다른 앱 창 최소화하기` 옵션 (자체 창·작업표시줄·바탕화면·매칭된 앱의 소유 대화상자 제외, 배치 성공 0개 시 건너뜀)
4. **원클릭 캡처 · 다중 창 구분 · 1회 자동 배치 규칙**
   - 현재 열린 창 미리보기 + 체크박스로 작업공간 1~9에 한 번에 저장(최소화 창은 `rcNormalPosition` 복원 좌표로 캡처)
   - 같은 앱 여러 창은 세션 HWND+PID 힌트 + 전체 창 기준 `order_index` + `class_name` + 제목 힌트/패턴으로 정확 구분
   - `실험적: 분리 패널(툴윈도우) 포함` 토글 제공
   - 특정 앱 실행 시 1회만 자동 배치(기존 창/숨겼다 복귀한 창/대화상자 제외, 전환 중 일시 정지)
5. **마그네틱(자석) 스냅 (`Shift + 창 드래그`)**
   - 5종 기본 템플릿 + 사용자 커스텀 분할, Per-Monitor DPI 물리 좌표 정렬, `Esc` 취소, DWM 보정으로 빈틈없는 스냅
6. **시스템 트레이 · 단일 인스턴스 · 5대 필수 상태창**
   - Windows `Local\` Named Mutex + `QLocalServer` 단일 인스턴스 보장
   - 확인창 / 원인+해결법+재시도+접히는 상세 실패창 / 진행률·취소 로딩창 / 온보딩 빈 상태 / 완료 토스트

---

## 실행 · 테스트 · 빌드

```powershell
# 실행
python main.py

# 단위 테스트 (실제 바탕화면 창을 건드리지 않는 Mock/순수 로직 테스트)
$env:QT_QPA_PLATFORM="offscreen"
$env:PYTHONDONTWRITEBYTECODE="1"
python -m pytest -o cache_dir=$env:TEMP/pytest_window_split

# PyInstaller onedir 패키징 (LGPL-3.0 준수)
pyinstaller --noconfirm build.spec
```

---

## 설정 저장 위치 및 보안 원칙

- 설정 파일: `%APPDATA%\SsakKimchi\WindowSplit\config.json` (일시적 잠금 시 재시도 및 덮어쓰기 방지, 실제 JSON 손상 시 `.bak` 백업 성공 후에만 복구, 작업공간 번호가 겹치거나 범위를 벗어나면 원본을 백업한 뒤 빈 번호로 옮겨 살리고 알림)
- 외부 실행: `shell=False`, 절대 로컬 경로 `.exe` 검증(UNC/`\\?\` 차단), 관리자 권한 실행 시 자동 실행 차단, 자식 프로세스 Qt 환경 격리
- 외부 링크: `https://` 프로토콜 및 허용 호스트 검증
- 업데이트 안내: 공식 GitHub Releases(`https://github.com/gyqls051-arch/ssakssak-window-split/releases`) 비동기 확인

## 알려진 제한 사항

- **관리자 권한(UAC 상승) 프로그램:** Windows UIPI 보안 정책상 일반 권한으로 실행된 앱은 관리자 권한 창을 이동/최소화할 수 없습니다. 또한 보안상 본 앱을 관리자 권한으로 실행한 상태에서는 외부 프로그램 자동 실행이 차단됩니다.
- **두 모니터에 걸쳐 있는 창:** 창 영역은 교차 면적이 가장 큰 단일 모니터의 작업 영역(`0.0~1.0`) 기준으로 정규화되므로, 두 모니터에 걸쳐 넓게 펼쳐 둔 창은 한 모니터 범위 안으로 맞춰져 저장됩니다.
- **Microsoft Store(WindowsApps) / UWP 앱:** `GetApplicationUserModelId`와 `ApplicationFrameHost` 자식 `CoreWindow`를 통해 앱 식별 및 `shell:AppsFolder\<AUMID>` 실행을 지원하지만, 일부 특수 패키지나 업데이트로 클래스명이 바뀐 앱은 수동 실행 후 배치해야 할 수 있습니다.
- **분리 패널(툴윈도우):** Premiere Pro 등의 분리 패널은 앱 자체 작업공간 복원과 겹칠 수 있어 "실험적" 토글로 제공합니다.
- **같은 앱의 다중 창(브라우저 등):** 같은 앱의 창이 하나뿐이면 제목이 달라져도 그 창을 옮깁니다. 여러 개인데 제목이 하나도 맞지 않으면 아무 창이나 고르지 않고 건너뛴 뒤, 무엇을 건너뛰었는지 알려 줍니다.

## 라이선스

본 소프트웨어는 [FREEWARE_LICENSE.txt](FREEWARE_LICENSE.txt) 조건에 따라 무료로 제공됩니다. 제3자 오픈소스 고지 및 라이선스 전문은 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) 및 `LICENSES/` 폴더를 참고하세요.
