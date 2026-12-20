"""싹싹창분할 (SsakKimchi Window Split) — 패키지 메타데이터."""

from __future__ import annotations

try:  # 시험용 빌드(scripts/build_setup.py)만 만드는 파일. 공개용에는 없다.
    from app._flavor import FLAVOR
except ImportError:
    FLAVOR = "release"
TRIAL = FLAVOR == "trial"

APP_NAME = "싹싹창분할" + (" (시험용)" if TRIAL else "")
APP_EN_NAME = "SsakKimchi Window Split"
APP_VERSION = "1.1.1"

# GitHub Releases 배포 리포지토리
GITHUB_OWNER = "gyqls051-arch"
GITHUB_REPO = "ssakssak-window-split"
RELEASES_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"
LATEST_RELEASE_URL = f"{RELEASES_URL}/latest"
VERSION_INFO_URL = (
    f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/main/version.json"
)

HOMEPAGE_URL = "https://www.ssakkimchi.com/"

# 사용자 세션별 단일 인스턴스 잠금 (다른 Windows 사용자 세션과 충돌하지 않도록 Local\ 사용)
MUTEX_NAME = "Local\\SsakKimchi_WindowSplit_" + ("Trial_" if TRIAL else "") + "SingleInstance_v1"
IPC_SERVER_NAME = "SSAKKIMCHI_WINDOWSPLIT_" + ("TRIAL_" if TRIAL else "") + "IPC_v1"
APP_USER_MODEL_ID = "SsakKimchi.WindowSplit" + (".Trial" if TRIAL else "")  # installer.iss 의 바로 가기와 같은 값

# 설정 폴더(%APPDATA%\\SsakKimchi\\<이름>)와 시작 프로그램 값 이름. 시험용은 실제 설치본과 섞이지 않게 따로 쓴다.
CONFIG_FOLDER_NAME = "WindowSplit-Trial" if TRIAL else "WindowSplit"
AUTOSTART_VALUE_NAME = "SsakKimchiWindowSplitTrial" if TRIAL else "SsakKimchiWindowSplit"
