"""싹싹김치 공통 업데이트 모듈(ssak_update.py v1.2.0)의 창분할 호환 어댑터.

실제 버전 비교·URL 검증·알림 보류/건너뛰기 로직은 리포 루트의 ``ssak_update.py``
사본에 두고, 기존 ``app.updater`` import 경로와 이름은 여기서 유지한다.
"""

from __future__ import annotations

from typing import Callable

from app import GITHUB_REPO, LATEST_RELEASE_URL, RELEASES_URL, VERSION_INFO_URL
from ssak_update import (  # noqa: F401  — 호환 re-export
    CHECK_TIMEOUT,
    MAX_BYTES,
    SNOOZE_DAYS,
    UpdateAlertPrefs,
    UpdateDecision,
    _INFO_PATH,
    _NoRedirect,
    _is_safe_http_url,
    _repo_from_url,
    check_for_update,
    clear_alert_suppression,
    compare_versions,
    decide,
    format_update_notice,
    load_alert_prefs,
    manual_release_url,
    parse_version,
    save_alert_prefs,
    set_auto_check_enabled,
    should_auto_check,
    should_show_update_alert,
    skip_update_version,
    snooze_update_alerts,
)


def is_allowed_release_url(url: object) -> bool:
    """허용된 공식 GitHub Releases URL인지 검증한다 (하위호환: /releases 루트 포함)."""
    if url == RELEASES_URL:
        return True
    return _is_safe_http_url(url)


def is_allowed_version_url(url: object) -> bool:
    """원격 version.json 메타데이터 URL 화이트리스트 검증."""
    return bool(_repo_from_url(url, "raw.githubusercontent.com", _INFO_PATH))


def _with_safe_fallbacks(decision: UpdateDecision) -> UpdateDecision:
    """공유 모듈 판정에 창분할의 안전한 기본 릴리스 URL을 보강한다."""
    if not decision.manual_url:
        decision.manual_url = LATEST_RELEASE_URL
    if not decision.download_url:
        decision.download_url = decision.manual_url
    return decision


def decide_update(current: str, data: dict) -> UpdateDecision:
    """기존 ``decide_update`` 이름을 유지하는 공유 모듈 판정 래퍼."""
    return _with_safe_fallbacks(decide(current, data, repo=GITHUB_REPO))


def fetch_version_json(url: str = VERSION_INFO_URL, timeout: float = CHECK_TIMEOUT) -> dict:
    from ssak_update import fetch_version_json as _fetch

    return _fetch(url, timeout=timeout)


def decision_from_dict(data: dict) -> UpdateDecision:
    """공유 모듈 ``check_for_update`` 콜백 dict를 UpdateDecision 객체로 변환한다."""
    return _with_safe_fallbacks(
        UpdateDecision(
            kind=str(data.get("kind") or "error"),
            message=str(data.get("message") or ""),
            latest=str(data.get("latest") or data.get("latest_version") or ""),
            download_url=str(data.get("download_url") or ""),
            release_notes=str(data.get("release_notes") or ""),
            release_tag=str(data.get("release_tag") or ""),
            sha256=str(data.get("sha256") or ""),
            reason=str(data.get("reason") or ""),
            manual_url=str(data.get("manual_url") or ""),
            required=bool(data.get("required", False)),
        )
    )


def check_for_update_async(
    current: str,
    on_result: Callable[[UpdateDecision], None],
    info_url: str = VERSION_INFO_URL,
    timeout: float = CHECK_TIMEOUT,
    *,
    prefs: UpdateAlertPrefs | dict | None = None,
    manual: bool = False,
):
    """기존 비동기 API 하위호환 래퍼 (결과를 UpdateDecision으로 변환)."""

    def _wrapped(result: dict) -> None:
        on_result(decision_from_dict(result))

    return check_for_update(
        current,
        info_url,
        _wrapped,
        timeout=timeout,
        prefs=prefs,
        manual=manual,
    )
