"""앱 안 업데이트에서 '이 앱만의 값'. 다른 앱으로 옮길 때는 이 파일 하나만 새로 쓰고 app/publisher_update.py 는 그대로 쓴다.

여기에는 이름·저장소·파일 이름·공개키만 둔다. 확인·내려받기·설치·되돌리기 규칙은 전부 publisher_update.py 에 있다.
공개키는 개인키에서 나온 값이라 숨길 필요가 없다. 개인키는 저장소에도 GitHub 비밀값에도 두지 않고 오너 PC 에만 있다
(채우는 절차: docs/AUTOMATIC-UPDATES.md).
"""
from __future__ import annotations

from app import APP_VERSION, GITHUB_OWNER, GITHUB_REPO, TRIAL  # noqa: F401  (저장소·버전·시험판 표시는 app/__init__.py 한 곳에만 둔다)

PRODUCT = "SsakKimchiWindowSplit"  # 서명한 목록 안의 제품 이름. 다른 앱 목록은 이 앱이 받아들이지 않는다
REPOSITORY = f"{GITHUB_OWNER}/{GITHUB_REPO}"
ASSET_NAME = "SsakKimchiWindowSplit-Setup.exe"  # 릴리스에 올리는 설치 파일 이름(고정)
EXE_NAME = "SsakKimchiWindowSplit.exe"  # 설치 폴더 안의 앱 실행 파일 이름
CHANNEL_URL = f"https://raw.githubusercontent.com/{REPOSITORY}/main/updates/stable.json"
# 64자리 16진수 Ed25519 공개키. 비어 있으면 앱 안 업데이트 꺼짐(다운로드 페이지 열기로만 동작).
PUBLIC_KEY = ""
