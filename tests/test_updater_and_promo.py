"""업데이트 체크(화이트리스트/리다이렉트 차단/m20) 및 OFFCUT 프로모(B3 배지 고정/m12 리다이렉트·호스트 제한) 테스트."""

from __future__ import annotations

import pytest

from app import DEFAULT_OFFCUT_URL, RELEASES_URL
from app.models import PROMO_MODE_OFF, PROMO_MODE_ON_EXIT, PROMO_MODE_ON_START, AppConfig
from app.promo import (
    FIXED_PROMO_BADGE,
    _NoRedirect as PromoNoRedirect,
    is_allowed_promo_feed_url,
    is_allowed_promo_target_url,
    parse_promo_json,
    should_show_promo,
)
from app.updater import (
    _NoRedirect as UpdaterNoRedirect,
    compare_versions,
    decide_update,
    is_allowed_release_url,
    is_allowed_version_url,
)


def test_version_comparison_and_decisions() -> None:
    assert compare_versions("1.0.1", "1.0.0") == 1
    assert compare_versions("1.10.0", "1.2.0") == 1
    assert compare_versions("v1.0.0", "1.0.0") == 0
    assert compare_versions("0.9.9", "1.0.0") == -1

    d_new = decide_update(
        "1.0.0",
        {
            "latest_version": "1.1.0",
            "min_supported_version": "1.0.0",
            "killswitch": False,
            "download_url": "https://github.com/gyqls051-arch/ssakssak-window-split/releases/latest",
            "release_notes": "자석 스냅 개선",
        },
    )
    assert d_new.kind == "new_version"
    assert d_new.latest == "1.1.0"

    d_kill = decide_update("1.0.0", {"killswitch": True, "killswitch_message": "긴급 점검"})
    assert d_kill.kind == "killswitch"
    assert d_kill.download_url == RELEASES_URL

    d_force = decide_update("0.9.0", {"latest_version": "1.0.0", "min_supported_version": "1.0.0"})
    assert d_force.kind == "force_update"

    d_ok = decide_update("1.0.0", {"latest_version": "1.0.0", "min_supported_version": "1.0.0"})
    assert d_ok.kind == "uptodate"


def test_update_url_allowlists_and_m20_strict_releases_path() -> None:
    assert is_allowed_version_url(
        "https://raw.githubusercontent.com/gyqls051-arch/ssakssak-window-split/main/version.json"
    )
    assert not is_allowed_version_url("https://evil.example.com/version.json")
    assert not is_allowed_version_url("http://raw.githubusercontent.com/gyqls051-arch/ssakssak-window-split/main/version.json")
    assert not is_allowed_version_url(
        "https://raw.githubusercontent.com/gyqls051-arch/ssakssak-window-split/../other/version.json"
    )

    assert is_allowed_release_url("https://github.com/gyqls051-arch/ssakssak-window-split/releases/latest")
    assert is_allowed_release_url("https://github.com/gyqls051-arch/ssakssak-window-split/releases")
    # m20: /releases-fake 같은 느슨한 접두사 통과 차단
    assert not is_allowed_release_url("https://github.com/gyqls051-arch/ssakssak-window-split/releases-fake")
    assert not is_allowed_release_url("https://github.com/other-owner/repo/releases/latest")
    assert not is_allowed_release_url("https://github.com/gyqls051-arch/ssakssak-window-split/releases?x=1")


def test_m19_and_m12_redirect_blocking() -> None:
    """M19(10) & m12: 업데이트와 프로모 모두 HTTP 리다이렉트를 차단한다."""
    with pytest.raises(ValueError):
        UpdaterNoRedirect().redirect_request(None, None, 302, "Found", {}, "https://evil.example/version.json")
    with pytest.raises(ValueError):
        PromoNoRedirect().redirect_request(None, None, 302, "Found", {}, "http://www.ssakkimchi.com/promo.json")


def test_b3_and_m12_promo_ignores_remote_subtitle_and_restricts_host() -> None:
    """B3 & m12: 원격 subtitle('싹싹김치의 자매 브랜드')을 무시하고 '추천 도구 · AD' 고정 + offcut.dev 호스트만 허용."""
    info = parse_promo_json(
        {
            "banner": {
                "enabled": True,
                "title": "OFFCUT STUDIO",
                "subtitle": "싹싹김치의 자매 브랜드",
                "url": "https://evil.example.com/phish",
                "desc": "컷편집 가속기",
            }
        }
    )
    assert info.enabled is True
    assert info.subtitle == FIXED_PROMO_BADGE == "추천 도구 · AD"
    assert "자매" not in info.subtitle
    assert info.url == DEFAULT_OFFCUT_URL

    valid_offcut = parse_promo_json(
        {
            "banner": {
                "enabled": True,
                "url": "https://offcut.dev/download",
            }
        }
    )
    assert valid_offcut.url == "https://offcut.dev/download"
    assert is_allowed_promo_feed_url("https://www.ssakkimchi.com/promo.json") is True
    assert is_allowed_promo_feed_url("https://evil.example/promo.json") is False
    assert is_allowed_promo_target_url("https://www.offcut.dev/") is True
    assert is_allowed_promo_target_url("https://not-offcut.dev/") is False

    disabled = parse_promo_json({"banner": {"enabled": False}})
    assert disabled.enabled is False

    cfg = AppConfig(promo_mode=PROMO_MODE_ON_EXIT, promo_snooze_date="")
    assert should_show_promo(cfg, PROMO_MODE_ON_EXIT, today="2026-12-16") is True
    assert should_show_promo(cfg, PROMO_MODE_ON_START, today="2026-12-16") is False

    cfg.promo_snooze_date = "2026-12-16"
    assert should_show_promo(cfg, PROMO_MODE_ON_EXIT, today="2026-12-16") is False
    assert should_show_promo(cfg, PROMO_MODE_ON_EXIT, today="2026-12-17") is True

    cfg.promo_mode = PROMO_MODE_OFF
    assert should_show_promo(cfg, PROMO_MODE_ON_EXIT, today="2026-12-17") is False
