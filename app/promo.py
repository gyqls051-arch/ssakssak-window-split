"""OFFCUT 가벼운 1회 팝업 프로모션 (원격 promo.json 비동기 조회·캐시, 리다이렉트 차단, 오프라인 안전 폴백)."""

from __future__ import annotations

import json
import re
import threading
import urllib.request
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Callable
from urllib.parse import urlparse

from app import DEFAULT_OFFCUT_URL, PROMO_URL
from app.models import PROMO_MODE_OFF, AppConfig
from app.storage import default_config_dir, is_safe_https_url

PROMO_TIMEOUT = 3.5
MAX_PROMO_BYTES = 32_768

# 브랜드 격리 원칙: 원격 subtitle 값과 무관하게 배지를 고정 문구로 표시한다.
FIXED_PROMO_BADGE = "추천 도구 · AD"

ALLOWED_PROMO_FEED_HOSTS = frozenset({"ssakkimchi.com", "www.ssakkimchi.com"})
ALLOWED_PROMO_TARGET_HOSTS = frozenset({"offcut.dev", "www.offcut.dev"})
PROMO_START_IMAGE = "popup_start.png"
PROMO_EXIT_IMAGE = "popup_exit.png"

_OWNERSHIP = re.compile(
    r"자매|형제|계열|패밀리|자회사|모회사|본사|운영사|같은\s*(?:회사|팀|개발|제작)|만든\s*(?:곳|팀|회사)"
    r"|sister|sibling|family|parent\s+company|subsidiary|affiliate",
    re.IGNORECASE,
)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("프로모션 조회 리다이렉트가 차단되었습니다.")


def is_allowed_promo_feed_url(url: object) -> bool:
    if not is_safe_https_url(url):
        return False
    p = urlparse(str(url).strip())
    return p.hostname in ALLOWED_PROMO_FEED_HOSTS and p.port in (None, 443)


def is_allowed_promo_target_url(url: object) -> bool:
    if not is_safe_https_url(url):
        return False
    p = urlparse(str(url).strip())
    return p.hostname in ALLOWED_PROMO_TARGET_HOSTS and p.port in (None, 443)


@dataclass(frozen=True)
class PromoInfo:
    """OFFCUT 프로모션 팝업 표시 데이터."""

    enabled: bool = True
    title: str = "OFFCUT STUDIO"
    subtitle: str = FIXED_PROMO_BADGE
    desc: str = "프리미어 프로 컷편집 가속기 — 긴 영상, 컷만 쏙쏙 뽑아드립니다."
    button: str = "OFFCUT 살펴보기"
    url: str = DEFAULT_OFFCUT_URL
    accent: str = "#e85d2c"


def default_promo() -> PromoInfo:
    return PromoInfo()


def today_iso() -> str:
    return date.today().isoformat()


def should_show_promo(config: AppConfig, trigger: str, today: str | None = None) -> bool:
    """현재 트리거('on_exit' | 'on_start')에서 OFFCUT 팝업을 띄워야 하는지 판정."""
    if config.promo_mode == PROMO_MODE_OFF:
        return False
    if config.promo_mode != trigger:
        return False
    today_str = today or today_iso()
    if config.promo_snooze_date == today_str:
        return False
    return True


def _remote_text(value: object, default: str, limit: int) -> str:
    if not isinstance(value, str) or not value.strip():
        return default
    text = value.strip()[:limit]
    if _OWNERSHIP.search(text):
        return default
    return text


def parse_promo_json(data: object) -> PromoInfo:
    """원격 promo.json 딕셔너리를 검증하여 안전한 PromoInfo로 변환한다.

    원격 `subtitle`은 무시하고 항상 `추천 도구 · AD`로 고정하며,
    소유·자매 관계를 드러내는 원격 문구는 내장 기본값으로 되돌린다.
    클릭 대상 URL은 원격 값과 무관하게 https://www.offcut.dev/ 하나로 고정한다.
    """
    if not isinstance(data, dict):
        return default_promo()
    banner = data.get("banner")
    if not isinstance(banner, dict):
        return default_promo()
    if banner.get("enabled") is False:
        return PromoInfo(enabled=False)

    accent = str(banner.get("accent") or "#e85d2c").strip()
    if not (accent.startswith("#") and len(accent) in (4, 7)):
        accent = "#e85d2c"

    return PromoInfo(
        enabled=True,
        title=_remote_text(banner.get("title"), "OFFCUT STUDIO", 60),
        subtitle=FIXED_PROMO_BADGE,
        desc=_remote_text(
            banner.get("desc"),
            "프리미어 프로 컷편집 가속기 — 긴 영상, 컷만 쏙쏙 뽑아드립니다.",
            220,
        ),
        button=_remote_text(banner.get("button"), "보러가기", 32),
        url=DEFAULT_OFFCUT_URL,
        accent=accent,
    )


def promo_cache_path() -> Path:
    return default_config_dir() / "promo_cache.json"


def load_cached_promo(cache_path: Path | None = None) -> PromoInfo:
    path = cache_path or promo_cache_path()
    if not path.exists():
        return default_promo()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return parse_promo_json(data)
    except Exception:
        return default_promo()


def fetch_promo_json(url: str = PROMO_URL, timeout: float = PROMO_TIMEOUT) -> dict:
    """리다이렉트를 차단한 안전한 opener로 원격 promo.json을 가져온다."""
    if not is_allowed_promo_feed_url(url):
        raise ValueError("신뢰할 수 없는 프로모션 URL입니다.")
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "SsakKimchi-WindowSplit/1.0"},
    )
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
        raw = resp.read(MAX_PROMO_BYTES + 1)
    if len(raw) > MAX_PROMO_BYTES:
        raise ValueError("promo.json 응답 크기가 제한을 초과했습니다.")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("promo.json 형식이 올바르지 않습니다.")
    return data


def fetch_promo_async(
    on_loaded: Callable[[PromoInfo], None] | None = None,
    url: str = PROMO_URL,
    cache_path: Path | None = None,
) -> threading.Thread:
    """백그라운드 스레드에서 원격 promo.json을 가져와 캐시한다 (오프라인 시 조용히 기본값 유지)."""

    def _worker() -> None:
        info = load_cached_promo(cache_path)
        try:
            data = fetch_promo_json(url, timeout=PROMO_TIMEOUT)
            info = parse_promo_json(data)
            target = cache_path or promo_cache_path()
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(
                json.dumps(data, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass
        if on_loaded:
            try:
                on_loaded(info)
            except Exception:
                pass

    t = threading.Thread(target=_worker, name="ssak-promo-fetch", daemon=True)
    t.start()
    return t
