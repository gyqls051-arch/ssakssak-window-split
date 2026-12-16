"""다중 창 매칭 엔진 및 전환 시 다른 창 최소화 안전 필터."""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from app.models import AutoPlaceRule, LiveWindow, WindowRule

# 절대 최소화하거나 캡처 대상에 넣지 않는 Windows 시스템 셸 클래스
PROTECTED_SYSTEM_CLASSES: frozenset[str] = frozenset(
    {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Progman",
        "WorkerW",
        "NotifyIconOverflowWindow",
        "TopLevelWindowForOverflowXamlIsland",
        "Windows.UI.Core.CoreWindow",
        "ApplicationManager_DesktopShellWindow",
        "DV2ControlHost",
        "MultitaskingViewFrame",
        "ForegroundStaging",
        "EdgeUiInputTopWndClass",
        "Xaml_WindowedPopupClass",
    }
)


def is_protected_window(win: LiveWindow, own_pid: int) -> bool:
    """싹싹김치 창분할 자체 창 또는 작업표시줄·바탕화면 등 시스템 핵심 창인지 확인한다."""
    if win.pid == own_pid:
        return True
    if win.class_name in PROTECTED_SYSTEM_CLASSES:
        return True
    return False


def assign_order_indices(windows: list[LiveWindow]) -> list[LiveWindow]:
    """같은 실행 파일(exe_name 또는 AUMID)을 가진 여러 창에 좌->우, 상->하 기준 order_index를 부여한다.

    최소화 창도 capture_rect(복원 좌표) 기준으로 정렬해 -32000 좌표 왜곡을 막는다.
    """
    by_app: dict[str, list[LiveWindow]] = {}
    for w in windows:
        key = (w.aumid or w.exe_name).lower()
        by_app.setdefault(key, []).append(w)

    for group in by_app.values():
        group.sort(
            key=lambda w: (
                w.monitor_index,
                w.capture_rect.left,
                w.capture_rect.top,
                w.hwnd,
            )
        )
        for idx, win in enumerate(group):
            win.order_index = idx
    return windows


def _app_identity_matches(rule: WindowRule, win: LiveWindow) -> bool:
    """규칙과 실제 창이 같은 앱(AUMID 또는 exe_name)인지 판별한다."""
    if rule.aumid and win.aumid:
        return rule.aumid.lower() == win.aumid.lower()
    if rule.exe_name and win.exe_name:
        return rule.exe_name.lower() == win.exe_name.lower()
    return False


# ── 제목에서 문서를 구분하는 부분 ─────────────────────────────

_SEPARATOR = re.compile(r"\s+[-–—|·]\s+")
_COUNTER = re.compile(r"^\(\d+\+?\)\s*")  # "(3) 받은편지함"
_STATE = r"읽기 전용|호환 모드|제한된 보기|보호된 보기|복구됨|응답 없음|관리자|read-only|compatibility mode|protected view|recovered|not responding|administrator"
_STATE_MARK = re.compile(rf"\s*[\[(](?:{_STATE})[\])]", re.IGNORECASE)
_STATE_ONLY = re.compile(rf"^(?:{_STATE})$", re.IGNORECASE)
_OLD_HINT_LIMIT = 80  # 예전 판은 제목을 80자까지만 저장했다


def _title_parts(title: str) -> tuple[str, ...]:
    """제목을 ' - ' 로 나눈 조각. 수정 표시(*, ●)와 '읽기 전용' 같은 상태 글은 뺀다."""
    text = _STATE_MARK.sub("", _COUNTER.sub("", title.strip().strip("*●• ")))
    parts = (part.strip("*●• ").casefold() for part in _SEPARATOR.split(text))
    return tuple(part for part in parts if part and not _STATE_ONLY.match(part))


def _document_part(parts: tuple[str, ...], common: set[str], names: tuple[str, ...]) -> str:
    """프로그램 이름과 모든 창에 똑같이 있는 조각을 뺀 첫 조각. 없으면 빈 글."""
    own = [
        part for part in parts
        if not any(part.startswith(name) and re.fullmatch(r"[\s\d.]*", part[len(name):]) for name in names)
    ]
    return next((part for part in own if part not in common), own[0] if own else "")


def _windows_matching_title(
    rule: WindowRule, windows: dict[int, LiveWindow], app_titles: list[str]
) -> tuple[list[int], list[int]]:
    """(제목이 똑같은 창, 문서 부분만 같은 창)."""
    hint = rule.title_hint.strip()
    if not hint:
        return [], []
    wanted = _title_parts(hint)
    live = {idx: _title_parts(win.title) for idx, win in windows.items()}
    same = [idx for idx, parts in live.items() if parts and parts == wanted]
    if len(hint) == _OLD_HINT_LIMIT:
        same += [i for i, w in windows.items() if i not in same and w.title.strip().startswith(hint)]
    every = {wanted} | {_title_parts(title) for title in app_titles}
    every.discard(())
    common = set.intersection(*map(set, every)) if len(every) > 1 else set()
    names = tuple(n for n in (rule.exe_name.rsplit(".", 1)[0].strip().casefold(), rule.app_label.strip().casefold()) if n)
    doc = _document_part(wanted, common, names)
    alike = [idx for idx, parts in live.items() if doc and _document_part(parts, common, names) == doc]
    return same, alike


@dataclass
class MatchResult:
    """규칙과 창을 짝지은 결과."""

    matched: list[tuple[WindowRule, LiveWindow]] = field(default_factory=list)
    unmatched: list[WindowRule] = field(default_factory=list)  # 열려 있는 창이 없음
    # 앱의 창은 있지만 어느 창인지 알 수 없어 고르지 않은 규칙과 그 후보 창
    ambiguous: list[tuple[WindowRule, list[LiveWindow]]] = field(default_factory=list)


def _is_session_window(rule: WindowRule, win: LiveWindow) -> bool:
    return bool(rule.session_hwnd and rule.session_pid) and (
        (win.hwnd, win.pid) == (rule.session_hwnd, rule.session_pid)
    )


def same_app_windows(rule: WindowRule, windows: list[LiveWindow]) -> list[LiveWindow]:
    """설정에서 직접 고를 수 있게 보여 줄, 같은 앱의 열린 창."""
    return [w for w in assign_order_indices(list(windows)) if _app_identity_matches(rule, w)]


def _usable_windows(rule: WindowRule, candidates: list[LiveWindow], strict_class: bool) -> dict[int, LiveWindow]:
    """이 칸에 놓을 수 있는 창. 앱이 같아야 하고, 사용자가 적은 제목 글이 있으면 꼭 들어 있어야 한다."""
    pattern = rule.title_contains.strip().lower()
    found = {
        idx: win
        for idx, win in enumerate(candidates)
        if _app_identity_matches(rule, win)
        and (rule.include_tool_window or not win.is_tool_window)
        and (not pattern or pattern in win.title.lower())
    }
    # 도구 창으로 저장한 칸은 도구 창부터, 클래스가 같은 창이 있으면 그 창만 본다 (대화상자 제외)
    if rule.include_tool_window:
        found = {i: w for i, w in found.items() if w.is_tool_window} or found
    if rule.class_name:
        same_class = {i: w for i, w in found.items() if w.class_name == rule.class_name}
        if same_class or strict_class:
            return same_class
    return found


def match_rules(
    rules: list[WindowRule],
    live_windows: list[LiveWindow],
    own_pid: int,
    *,
    strict_class: bool = False,
) -> MatchResult:
    """슬롯의 칸(WindowRule)과 지금 열린 창을 1:1로 짝짓는다. 다른 문서를 옮기느니 건너뛴다.

    1. 저장할 때 본 바로 그 창 → 제목이 같은 창 → 제목의 문서 부분이 같은 창 → 사용자가 적은 글이 든 창.
       한 번 짝지은 창은 다른 칸이 가져가지 않는다.
    2. 남은 칸도 하나, 남은 창도 하나면 제목이 달라도 그 창을 쓴다 (크롬처럼 제목이 늘 바뀌는 앱).
       저장할 때 같은 앱의 창이 둘 이상이었으면 다른 문서일 수 있으므로 쓰지 않는다.
    3. 그래도 모르면 ambiguous 로 돌려준다.
    """
    enabled = [r for r in rules if r.enabled]
    candidates = [w for w in live_windows if not is_protected_window(w, own_pid)]
    assign_order_indices(candidates)
    usable = [_usable_windows(rule, candidates, strict_class) for rule in enabled]
    matched: dict[int, int] = {}
    used: set[int] = set()

    def pair(r_idx: int, w_idx: int) -> None:
        matched[r_idx] = w_idx
        used.add(w_idx)

    for r_idx, rule in enumerate(enabled):
        for w_idx, win in enumerate(candidates):
            if w_idx not in used and _is_session_window(rule, win) and _app_identity_matches(rule, win):
                if rule.title_contains.strip().lower() in win.title.lower():
                    pair(r_idx, w_idx)
                    break

    levels: list[list[list[int]]] = [[], [], []]  # 제목이 같음, 문서 부분이 같음, 적은 글이 들어 있음
    for rule, windows in zip(enabled, usable):
        titles = [w.title for w in candidates if _app_identity_matches(rule, w)]
        same, alike = _windows_matching_title(rule, windows, titles)
        levels[0].append(same)
        levels[1].append(alike)
        levels[2].append(list(windows) if rule.title_contains.strip() else [])

    for level in levels:
        while True:
            groups: dict[frozenset[int], list[int]] = {}
            for r_idx, found in enumerate(level):
                free = frozenset(found) - used
                if free and r_idx not in matched:
                    groups.setdefault(free, []).append(r_idx)
            # 똑같이 맞는 창이 칸보다 많으면 어느 창인지 알 수 없다
            sure = next((g for g in sorted(groups.items(), key=lambda g: len(g[0])) if len(g[0]) <= len(g[1])), None)
            if sure is None:
                break
            for w_idx in sorted(sure[0], key=lambda i: candidates[i].order_index):
                waiting = [r for r in sure[1] if r not in matched]
                pair(min(waiting, key=lambda r: abs(enabled[r].order_index - candidates[w_idx].order_index)), w_idx)

    left = {r: [w for w in usable[r] if w not in used] for r in range(len(enabled)) if r not in matched}
    for r_idx, windows in left.items():
        if (
            len(windows) == 1
            and sum(windows[0] in others for others in left.values()) == 1
            and not enabled[r_idx].saved_among_many
        ):
            matched[r_idx] = windows[0]

    result = MatchResult()
    for r_idx, rule in enumerate(enabled):
        if r_idx in matched:
            result.matched.append((rule, candidates[matched[r_idx]]))
        elif left[r_idx]:
            result.ambiguous.append((rule, [candidates[w] for w in left[r_idx]]))
        else:
            result.unmatched.append(rule)
    return result


def match_rules_to_windows(
    rules: list[WindowRule],
    live_windows: list[LiveWindow],
    own_pid: int,
    *,
    strict_class: bool = False,
) -> tuple[list[tuple[WindowRule, LiveWindow]], list[WindowRule]]:
    """(짝지은 (rule, window) 목록, 짝이 없는 rule 목록)만 필요한 곳을 위한 줄임 형태."""
    result = match_rules(rules, live_windows, own_pid, strict_class=strict_class)
    matched_ids = {id(r) for r, _w in result.matched}
    return result.matched, [r for r in rules if r.enabled and id(r) not in matched_ids]


def _is_owned_by_any(
    win: LiveWindow,
    matched_hwnds: set[int],
    owner_map: dict[int, int],
) -> bool:
    """창의 소유자(GW_OWNER) 체인에 매칭된 창이 포함되어 있는지 확인한다."""
    cur = win.owner_hwnd
    visited: set[int] = {win.hwnd}
    for _ in range(8):
        if not cur or cur in visited:
            return False
        if cur in matched_hwnds:
            return True
        visited.add(cur)
        cur = owner_map.get(cur, 0)
    return False


def find_windows_to_minimize(
    live_windows: list[LiveWindow],
    matched_hwnds: set[int],
    own_pid: int,
) -> list[LiveWindow]:
    """'전환 시 다른 앱 창 최소화하기' 옵션용 대상 창을 안전하게 필터링한다.

    - 싹싹김치 창분할 자체 창(own_pid) 절대 제외
    - 작업표시줄, 바탕화면 등 시스템 창 절대 제외
    - 이미 최소화 상태이거나 툴윈도우인 창 제외
    - 이번 프로필에 포함된 창(matched_hwnds) 및 그 창이 소유한 대화상자(GW_OWNER) 제외
    """
    owner_map = {w.hwnd: w.owner_hwnd for w in live_windows}
    targets: list[LiveWindow] = []
    for win in live_windows:
        if is_protected_window(win, own_pid):
            continue
        if win.hwnd in matched_hwnds:
            continue
        if _is_owned_by_any(win, matched_hwnds, owner_map):
            continue
        if win.is_tool_window:
            continue
        if win.show_state == "minimized":
            continue
        targets.append(win)
    return targets


def match_auto_place_rule(
    win: LiveWindow,
    rules: list[AutoPlaceRule],
    own_pid: int,
) -> AutoPlaceRule | None:
    """새로 나타난 창이 자동 배치 규칙과 일치하는지 확인한다 (소유 대화상자·자체 창 제외)."""
    if is_protected_window(win, own_pid) or win.is_tool_window or win.owner_hwnd != 0:
        return None
    for rule in rules:
        if not rule.enabled:
            continue
        if not rule.exe_name or win.exe_name.lower() != rule.exe_name.lower():
            continue
        pattern = rule.title_contains.strip()
        if pattern and pattern.lower() not in win.title.lower():
            continue
        return rule
    return None
