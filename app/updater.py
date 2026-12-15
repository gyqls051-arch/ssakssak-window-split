"""싹싹김치 공통 업데이트 체크 (공용/ssak_update.py 패턴 준수, 미서명 환경 안전 안내)."""

from __future__ import annotations

import json
import threading
import urllib.request
from dataclasses import dataclass
from typing import Callable
from urllib.parse import urlparse

from app import GITHUB_OWNER, RELEASES_URL, VERSION_INFO_URL

CHECK_TIMEOUT = 4.0
MAX_BYTES = 10_000


def parse_version(v: str) -> tuple[int, ...]:
    parts: list[int] = []
    for tok in str(v).strip().lstrip("vV").split("."):
        num = ""
        for ch in tok:
            if ch.isdigit():
                num += ch
            else:
                break
        parts.append(int(num) if num else 0)
    return tuple(parts) or (0,)


def compare_versions(a: str, b: str) -> int:
    """a > b -> 1, a == b -> 0, a < b -> -1."""
    ta, tb = parse_version(a), parse_version(b)
    n = max(len(ta), len(tb))
    ta += (0,) * (n - len(ta))
    tb += (0,) * (n - len(tb))
    return (ta > tb) - (ta < tb)


def is_allowed_release_url(url: object) -> bool:
    """허용된 GitHub Releases HTTPS URL인지 엄격 검증한다."""
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        p = urlparse(url)
        return (
            p.scheme == "https"
            and p.hostname == "github.com"
            and not p.username
            and not p.password
            and p.port in (None, 443)
            and p.path.startswith(f"/{GITHUB_OWNER}/")
            and ("/releases/" in p.path or p.path.endswith("/releases"))
            and not p.query
            and not p.fragment
            and "%" not in p.path
            and ".." not in p.path
        )
    except ValueError:
        return False


def is_allowed_version_url(url: object) -> bool:
    """원격 version.json 메타데이터 URL 화이트리스트 검증."""
    if not isinstance(url, str) or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        p = urlparse(url)
        return (
            p.scheme == "https"
            and p.hostname == "raw.githubusercontent.com"
            and not p.username
            and not p.password
            and p.port in (None, 443)
            and p.path.startswith(f"/{GITHUB_OWNER}/")
            and p.path.endswith("/version.json")
            and not p.query
            and not p.fragment
            and "%" not in p.path
            and ".." not in p.path
        )
    except ValueError:
        return False


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("업데이트 메타데이터 리다이렉트가 차단되었습니다.")


@dataclass
class UpdateDecision:
    """업데이트 확인 판정 결과."""

    kind: str  # killswitch | force_update | new_version | uptodate | error
    message: str = ""
    latest: str = ""
    download_url: str = RELEASES_URL
    release_notes: str = ""


def fetch_version_json(url: str = VERSION_INFO_URL, timeout: float = CHECK_TIMEOUT) -> dict:
    if not is_allowed_version_url(url):
        raise ValueError("신뢰할 수 없는 업데이트 메타데이터 URL입니다.")
    req = urllib.request.Request(url, headers={"User-Agent": "ssakssak-update-check"})
    with urllib.request.build_opener(_NoRedirect()).open(req, timeout=timeout) as resp:
        raw = resp.read(MAX_BYTES + 1)
    if len(raw) > MAX_BYTES:
        raise ValueError("version.json 응답 크기가 제한을 초과했습니다.")
    data = json.loads(raw.decode("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("version.json 형식이 올바르지 않습니다.")
    return data


def decide_update(current: str, data: dict) -> UpdateDecision:
    dl = data.get("download_url")
    safe_url = dl if is_allowed_release_url(dl) else RELEASES_URL
    notes = str(data.get("release_notes") or "")

    if data.get("killswitch"):
        return UpdateDecision(
            kind="killswitch",
            message=str(
                data.get("killswitch_message")
                or "중요한 문제가 발견되어 이 버전은 사용이 중지되었습니다. 최신 버전을 내려받아 주세요."
            ),
            download_url=safe_url,
            release_notes=notes,
        )

    latest = str(data.get("latest_version") or "")
    min_supported = str(data.get("min_supported_version") or "0")
    if compare_versions(current, min_supported) < 0:
        return UpdateDecision(
            kind="force_update",
            message="이 버전은 지원이 종료되었습니다. 공식 GitHub 릴리스에서 새 버전을 내려받아 설치해 주세요.",
            latest=latest,
            download_url=safe_url,
            release_notes=notes,
        )

    if latest and compare_versions(latest, current) > 0:
        return UpdateDecision(
            kind="new_version",
            message=f"새 버전 v{latest}이 출시되었습니다. 공식 GitHub 릴리스 페이지에서 안전하게 내려받을 수 있습니다.",
            latest=latest,
            download_url=safe_url,
            release_notes=notes,
        )

    return UpdateDecision(
        kind="uptodate",
        message=f"현재 최신 버전(v{current})을 사용 중입니다.",
        latest=latest or current,
        download_url=safe_url,
    )


def check_for_update_async(
    current: str,
    on_result: Callable[[UpdateDecision], None],
    info_url: str = VERSION_INFO_URL,
    timeout: float = CHECK_TIMEOUT,
) -> threading.Thread:
    """백그라운드 스레드에서 비동기 버전 체크 (오프라인/실패 시 조용히 error 반환)."""

    def _run() -> None:
        try:
            data = fetch_version_json(info_url, timeout=timeout)
            decision = decide_update(current, data)
        except Exception as exc:
            decision = UpdateDecision(
                kind="error",
                message="오프라인 상태이거나 업데이트 서버에 연결할 수 없습니다.",
                download_url=RELEASES_URL,
                release_notes=str(exc),
            )
        try:
            on_result(decision)
        except Exception:
            pass

    t = threading.Thread(target=_run, name="ssak-window-split-update", daemon=True)
    t.start()
    return t
