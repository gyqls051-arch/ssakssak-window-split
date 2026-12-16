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


# ── 제목으로 같은 문서인지 보기 ───────────────────────────────

# 제목에 붙는 표시는 어느 앱이 붙이는지 아는 것만 지운다. 다른 앱에서는 파일 이름이나 검색어의 일부일 수 있다
# ("(1) 견적서.docx" 와 "(2) 견적서.docx", "● 중요.docx" 와 "중요.docx", "A* - 위키백과" 와 "A - 위키백과").
_COUNTER = re.compile(r"^\(\d{1,3}\+?\)\s+")  # "(3) 받은편지함". 연도 같은 네 자리 수는 제목이다
_BROWSERS = ("chrome.exe", "msedge.exe", "whale.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe")
_STAR_FIRST = re.compile(r"^\*")  # "*메모.txt - 메모장"
_STAR_LAST = re.compile(r"\s\*$")  # "... A.prproj *"
_DOT_FIRST = re.compile(r"^●\s")  # "● a.py - 폴더 - Visual Studio Code"
_UNSAVED = {
    "notepad.exe": _STAR_FIRST, "notepad++.exe": _STAR_FIRST,
    "adobe premiere pro.exe": _STAR_LAST, "afterfx.exe": _STAR_LAST, "photoshop.exe": _STAR_LAST,
    "code.exe": _DOT_FIRST, "cursor.exe": _DOT_FIRST,
}
_FILE_NAME = re.compile(r"[^\s.]\.[A-Za-z0-9]{1,10}(?![A-Za-z0-9])")  # 확장자가 있는 이름


def title_key(title: str, exe_name: str) -> str:
    """문서를 구분하는 제목 전체. 아는 앱의 알림 숫자와 저장 안 됨 표시만 하나 빼고 한 글자도 줄이지 않는다.

    앞부분이 같거나 비슷하다는 이유로 같은 문서로 보면 다른 문서를 옮기게 된다 ("회의 - 고객A" 와 "회의 - 고객C").
    """
    text, exe = title.strip(), exe_name.strip().lower()
    has_file = _FILE_NAME.search(text) is not None
    if exe in _BROWSERS and not has_file:
        return _COUNTER.sub("", text)
    # 이름 없는 새 문서("*제목 없음")는 서로 다른 문서일 수 있어 파일 이름이 있을 때만 지운다
    if exe in _UNSAVED and has_file:
        return _UNSAVED[exe].sub("", text)
    return text


def is_same_title(rule: WindowRule, win: LiveWindow) -> bool:
    """칸에 기억한 제목과 창 제목이 같은 문서를 가리키는지. 앱이 같은지는 부르는 쪽에서 본다."""
    key = title_key(win.title, win.exe_name)
    return bool(key) and title_key(rule.title_hint, win.exe_name) == key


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
    """슬롯의 칸(WindowRule)과 지금 열린 창을 1:1로 짝짓는다. 확실하지 않으면 옮기지 않는다.

    먼저 저장하거나 지정할 때 본 바로 그 창을 짝짓고(직접 지정한 칸부터), 그다음 아래 순서로 본다.
      1. 직접 지정한 칸: 제목이 같은 창
      2. 나머지 칸: 제목이 같은 창
      3. 사용자가 적은 글이 제목에 든 창
      4. 그 앱의 칸도 하나, 열린 창도 하나뿐이면 그 창 (크롬처럼 제목이 늘 바뀌는 앱). 문서를 기억하지 않은 칸은 남은 창 하나.
         저장할 때 같은 앱의 창이 둘 이상이었으면 쓰지 않는다.
    어느 단계든 맞는 창이 딱 하나이고 그 창을 바라는 칸도 딱 하나일 때만 짝짓는다.
    제목이 똑같은 창 여럿은 순서로 짐작하지 않는다. 내용이 다른 "제목 없음" 이 서로 뒤바뀔 수 있다.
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

    for r_idx in sorted(range(len(enabled)), key=lambda i: not enabled[i].pinned):
        rule = enabled[r_idx]
        for w_idx, win in enumerate(candidates):
            if w_idx not in used and _is_session_window(rule, win) and _app_identity_matches(rule, win):
                if rule.title_contains.strip().lower() in win.title.lower():
                    pair(r_idx, w_idx)
                    break

    same_title = [{i for i, w in windows.items() if is_same_title(rule, w)} for rule, windows in zip(enabled, usable)]
    levels = (
        {r: same_title[r] for r, rule in enumerate(enabled) if rule.pinned},
        dict(enumerate(same_title)),
        {r: set(usable[r]) for r, rule in enumerate(enabled) if rule.title_contains.strip()},
        dict(enumerate(map(set, usable))),
    )
    for step, wanted in enumerate(levels):
        found = True
        while found:
            free = {r: windows - used for r, windows in wanted.items() if r not in matched}
            found = False
            for r_idx, windows in free.items():
                if len(windows) != 1:
                    continue
                w_idx = next(iter(windows))
                if step == 3 and (
                    enabled[r_idx].saved_among_many
                    # 기억한 문서가 있는 칸은, 같은 앱의 다른 창이나 다른 칸이 있으면 남은 창이 그 문서인지 알 수 없다
                    or (enabled[r_idx].title_hint.strip() and (len(usable[r_idx]) > 1 or sum(w_idx in u for u in usable) > 1))
                ):
                    continue
                if sum(w_idx in others for others in free.values()) == 1:
                    pair(r_idx, w_idx)
                    found = True
                    break

    # 다른 칸에 직접 지정되어 자기 창을 내준 칸은 앱이 꺼진 것이 아니다 (또 켜지 않는다)
    given_away = {w for r, w in matched.items() if enabled[r].pinned}
    result = MatchResult()
    for r_idx, rule in enumerate(enabled):
        left = [w for w in usable[r_idx] if w not in used]
        if r_idx in matched:
            result.matched.append((rule, candidates[matched[r_idx]]))
        elif left or same_title[r_idx] & given_away:
            result.ambiguous.append((rule, [candidates[w] for w in left]))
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
