"""완전히 끝낼 때 한 번 뜨는 OFFCUT 안내. 그림과 글, 링크는 모두 앱 안에 있고 인터넷에서 받지 않는다."""

from __future__ import annotations

from datetime import date

from app.models import PROMO_MODE_OFF, AppConfig

PROMO_BADGE = "추천 도구 · AD"
PROMO_URL = "https://www.offcut.dev/"
PROMO_IMAGE = "popup_exit.png"  # app/assets
PROMO_BUTTON = "OFFCUT 살펴보기"
# 그림 파일을 읽지 못할 때 대신 보이는 글
PROMO_TITLE = "OFFCUT STUDIO"
PROMO_DESC = "프리미어 프로 컷편집 가속기 — 긴 영상, 컷만 쏙쏙 뽑아드립니다."


def today_iso() -> str:
    return date.today().isoformat()


def should_show_promo(config: AppConfig, trigger: str, today: str | None = None) -> bool:
    """현재 트리거('on_exit')에서 OFFCUT 팝업을 띄워야 하는지 판정."""
    if config.promo_mode == PROMO_MODE_OFF or config.promo_mode != trigger:
        return False
    return config.promo_snooze_date != (today or today_iso())
