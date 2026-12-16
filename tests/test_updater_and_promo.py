"""업데이트 체크(화이트리스트/리다이렉트 차단/m20) 및 OFFCUT 프로모(B3 배지 고정/m12 리다이렉트·호스트 제한) 테스트."""

from __future__ import annotations

import pytest

from app import DEFAULT_OFFCUT_URL, LATEST_RELEASE_URL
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
from ssak_update import (
    load_alert_prefs,
    save_alert_prefs,
    set_auto_check_enabled,
    should_auto_check,
    should_show_update_alert,
    skip_update_version,
    snooze_update_alerts,
)


def test_version_comparison_and_decisions() -> None:
    assert compare_versions("1.0.1", "1.0.0") == 1
    assert compare_versions("1.10.0", "1.2.0") == 1
    assert compare_versions("v1.0.0", "1.0.0") == 0
    assert compare_versions("0.9.9", "1.0.0") == -1

    # v1.2.0: sha256/release_tag 는 선택 사항 — 없어도 단순 버전 상승이면 new_version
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
    assert d_new.release_tag == "v1.1.0"

    d_kill = decide_update("1.0.0", {"killswitch": True, "killswitch_message": "긴급 점검"})
    assert d_kill.kind == "killswitch"
    assert d_kill.download_url == LATEST_RELEASE_URL

    d_force = decide_update("0.9.0", {"latest_version": "1.0.0", "min_supported_version": "1.0.0"})
    assert d_force.kind == "force_update"
    assert d_force.required is True

    # 릴리스 태그가 버전과 어긋나면 manual_update + tag_mismatch
    d_tag = decide_update(
        "1.0.0",
        {"latest_version": "1.1.0", "min_supported_version": "1.0.0", "release_tag": "v9.9.9"},
    )
    assert d_tag.kind == "manual_update"
    assert d_tag.reason == "tag_mismatch"

    # sha256 이 있지만 64자리 16진수가 아니면 manual_update + hash_mismatch
    d_hash = decide_update(
        "1.0.0",
        {"latest_version": "1.1.0", "min_supported_version": "1.0.0", "sha256": "not-a-hash"},
    )
    assert d_hash.kind == "manual_update"
    assert d_hash.reason == "hash_mismatch"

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
    assert valid_offcut.url == DEFAULT_OFFCUT_URL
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


@pytest.mark.parametrize("key", ["title", "desc", "button"])
@pytest.mark.parametrize("text", ["싹싹김치 패밀리", "같은 팀이 만든 앱", "our sister brand"])
def test_promo_ownership_wording_falls_back_in_every_remote_text_field(key: str, text: str) -> None:
    banner = {"enabled": True, "title": "OFFCUT STUDIO", "desc": "컷편집 가속기", "button": "보러가기"}
    banner[key] = text
    info = parse_promo_json({"banner": banner})
    assert "자매" not in info.title + info.desc + info.button
    assert "같은 팀" not in info.title + info.desc + info.button
    assert "sister" not in (info.title + info.desc + info.button).lower()


def test_update_alert_prefs_auto_snooze_skip_and_save_failure(tmp_path) -> None:
    prefs_path = tmp_path / "update_prefs.json"
    prefs = load_alert_prefs(prefs_path)
    assert prefs.auto_check_enabled is True
    assert should_auto_check(prefs) is True

    def _result(kind: str, latest: str, required: bool = False) -> dict:
        return {"kind": kind, "latest": latest, "required": required}

    prefs = skip_update_version(prefs_path, "1.2.0")
    assert should_show_update_alert(_result("new_version", "1.2.0"), prefs) is False
    assert should_show_update_alert(_result("new_version", "1.3.0"), prefs) is True

    prefs = snooze_update_alerts(prefs_path)
    assert should_show_update_alert(_result("new_version", "1.3.0"), prefs) is False
    assert should_show_update_alert(_result("new_version", "1.3.0"), prefs, manual=True) is True
    assert should_show_update_alert(_result("force_update", "1.3.0"), prefs) is True
    assert should_show_update_alert(_result("killswitch", "1.3.0"), prefs) is True
    assert should_show_update_alert(_result("manual_update", "1.3.0", required=True), prefs) is True
    # uptodate/error 는 자동 확인에서 절대 뜨지 않는다
    assert should_show_update_alert(_result("uptodate", ""), prefs) is False
    assert should_show_update_alert(_result("error", ""), prefs) is False

    prefs = set_auto_check_enabled(prefs_path, False)
    assert should_auto_check(prefs) is False
    assert load_alert_prefs(prefs_path).auto_check_enabled is False

    # 저장 실패(대상이 디렉터리) 시 예외가 발생해 호출부가 실패를 감지할 수 있어야 한다
    blocked = tmp_path / "blocked"
    blocked.mkdir()
    with pytest.raises(OSError):
        save_alert_prefs(blocked, prefs)

    prefs_path.write_text("{broken", encoding="utf-8")
    assert load_alert_prefs(prefs_path).auto_check_enabled is True
