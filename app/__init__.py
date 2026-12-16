"""싹싹김치 창분할 (SsakKimchi Window Split) — 패키지 메타데이터."""

from __future__ import annotations

APP_NAME = "싹싹김치 창분할"
APP_EN_NAME = "SsakKimchi Window Split"
APP_VERSION = "1.0.0"

# GitHub Releases 배포 리포지토리
GITHUB_OWNER = "gyqls051-arch"
GITHUB_REPO = "ssakssak-window-split"
RELEASES_URL = f"https://github.com/{GITHUB_OWNER}/{GITHUB_REPO}/releases"
LATEST_RELEASE_URL = f"{RELEASES_URL}/latest"
VERSION_INFO_URL = (
    f"https://raw.githubusercontent.com/{GITHUB_OWNER}/{GITHUB_REPO}/main/version.json"
)

# OFFCUT 원격 프로모 JSON (싹싹김치 공홈 공용)
PROMO_URL = "https://www.ssakkimchi.com/promo.json"
DEFAULT_OFFCUT_URL = "https://www.offcut.dev/"
HOMEPAGE_URL = "https://www.ssakkimchi.com/"

# 사용자 세션별 단일 인스턴스 잠금 (다른 Windows 사용자 세션과 충돌하지 않도록 Local\ 사용)
MUTEX_NAME = "Local\\SsakKimchi_WindowSplit_SingleInstance_v1"
IPC_SERVER_NAME = "SSAKKIMCHI_WINDOWSPLIT_IPC_v1"
APP_USER_MODEL_ID = "SsakKimchi.WindowSplit"  # installer.iss 의 바로 가기와 같은 값
