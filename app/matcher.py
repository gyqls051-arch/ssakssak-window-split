"""다중 창 매칭 엔진 및 전환 시 다른 창 최소화 안전 필터."""

from __future__ import annotations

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


def _score_candidate(
    rule: WindowRule,
    win: LiveWindow,
    *,
    strict_class: bool = False,
    unique_partial_title: bool = False,
) -> int:
    """규칙과 실제 창 간의 적합도 점수를 계산한다. 매칭 불가면 -1."""
    if not _app_identity_matches(rule, win):
        return -1
    if win.is_tool_window and not rule.include_tool_window:
        return -1

    score = 100

    # 세션 힌트(캡처 당시의 HWND+PID가 여전히 살아 있으면 최우선 매칭)
    if (
        rule.session_hwnd
        and rule.session_pid
        and win.hwnd == rule.session_hwnd
        and win.pid == rule.session_pid
    ):
        score += 500

    # 클래스명 일치 (자동 실행 대기 중에는 strict_class=True로 스플래시 화면 제외)
    if rule.class_name:
        if win.class_name == rule.class_name:
            score += 40
        elif strict_class:
            return -1
        else:
            score -= 15

    # 사용자가 명시한 창 제목 패턴 (강제 필터)
    pattern = rule.title_contains.strip()
    if pattern:
        if pattern.lower() in win.title.lower():
            score += 60
        else:
            return -1

    # 같은 exe 2창 이상 캡처 시 저장된 제목 힌트
    # - 완전 일치(+60): 세션 힌트가 없는 재시작 후에도 순번 차이(+35 vs -20 = 55)보다 우선
    # - 부분 일치: 일치 후보가 정확히 1개일 때만 순번보다 우선(+56), 2개 이상이면 보조(+14)
    hint = rule.title_hint.strip()
    if hint and win.title:
        hl = hint.lower()
        tl = win.title.lower()
        if hl == tl:
            score += 60
        elif hl in tl or tl in hl:
            score += 56 if unique_partial_title else 14

    # 다중 창 순서 일치 (전체 열린 창 기준 order_index)
    if win.order_index == rule.order_index:
        score += 35
    else:
        score -= min(20, abs(win.order_index - rule.order_index) * 5)

    return score


def _is_unique_partial_hint_match(
    rule: WindowRule,
    candidates: list[LiveWindow],
    *,
    strict_class: bool = False,
) -> bool:
    """규칙의 title_hint가 매칭 가능한 후보 중 정확히 1개에만(완전/부분) 일치하는지 확인한다."""
    hint = rule.title_hint.strip().lower()
    if not hint:
        return False
    pattern = rule.title_contains.strip().lower()
    match_count = 0
    for win in candidates:
        if not _app_identity_matches(rule, win):
            continue
        if win.is_tool_window and not rule.include_tool_window:
            continue
        if strict_class and rule.class_name and win.class_name != rule.class_name:
            continue
        if pattern and pattern not in win.title.lower():
            continue
        tl = win.title.lower()
        if tl and (hint == tl or hint in tl or tl in hint):
            match_count += 1
            if match_count > 1:
                return False
    return match_count == 1


@dataclass
class MatchResult:
    """규칙과 창을 짝지은 결과."""

    matched: list[tuple[WindowRule, LiveWindow]] = field(default_factory=list)
    unmatched: list[WindowRule] = field(default_factory=list)  # 열려 있는 창이 없음
    # 같은 앱 창이 여러 개인데 저장한 제목과 맞는 창이 없어 고르지 않은 규칙과 그 후보 창
    ambiguous: list[tuple[WindowRule, list[LiveWindow]]] = field(default_factory=list)


def _title_matches_hint(rule: WindowRule, win: LiveWindow) -> bool:
    hint = rule.title_hint.strip().lower()
    title = win.title.strip().lower()
    return bool(hint and title) and (hint in title or title in hint)


def _is_session_window(rule: WindowRule, win: LiveWindow) -> bool:
    return bool(rule.session_hwnd and rule.session_pid) and (
        (win.hwnd, win.pid) == (rule.session_hwnd, rule.session_pid)
    )


def match_rules(
    rules: list[WindowRule],
    live_windows: list[LiveWindow],
    own_pid: int,
    *,
    strict_class: bool = False,
) -> MatchResult:
    """슬롯의 WindowRule 목록을 현재 실행 중인 LiveWindow와 1:1로 짝짓는다.

    저장한 제목(title_hint)이 있는데 같은 앱 창이 여러 개이고 제목이 하나도 맞지 않으면 고르지 않는다.
    같은 앱 창이 하나뿐이면(브라우저·프리미어처럼 제목이 늘 바뀌는 앱) 제목과 무관하게 그 창을 쓴다.
    """
    enabled_rules = [r for r in rules if r.enabled]
    candidates = [w for w in live_windows if not is_protected_window(w, own_pid)]
    assign_order_indices(candidates)

    usable: dict[int, list[int]] = {}  # 규칙 -> 고를 수 있는 창
    unsure: set[int] = set()
    scored_pairs: list[tuple[int, int, int]] = []
    for r_idx, rule in enumerate(enabled_rules):
        unique_partial = _is_unique_partial_hint_match(rule, candidates, strict_class=strict_class)
        scores: dict[int, int] = {}
        for w_idx, win in enumerate(candidates):
            sc = _score_candidate(rule, win, strict_class=strict_class, unique_partial_title=unique_partial)
            if sc >= 0:
                scores[w_idx] = sc
        # 클래스가 같은 창이 있으면 그 창들만 진짜 후보로 센다 (대화상자 등은 제외)
        same_class = [i for i in scores if rule.class_name and candidates[i].class_name == rule.class_name]
        usable[r_idx] = same_class or list(scores)
        if (
            rule.title_hint.strip()
            and len(usable[r_idx]) > 1
            and not any(
                _title_matches_hint(rule, candidates[i]) or _is_session_window(rule, candidates[i])
                for i in scores
            )
        ):
            unsure.add(r_idx)
            continue
        scored_pairs.extend((sc, -r_idx, -w_idx) for w_idx, sc in scores.items())

    scored_pairs.sort(reverse=True)
    matched_map: dict[int, int] = {}
    used_windows: set[int] = set()
    for _score, neg_r, neg_w in scored_pairs:
        r_idx, w_idx = -neg_r, -neg_w
        if r_idx in matched_map or w_idx in used_windows:
            continue
        matched_map[r_idx] = w_idx
        used_windows.add(w_idx)

    # 제목이 맞는 창을 다른 규칙이 가져간 뒤 규칙 하나·창 하나만 남으면 그 짝은 분명하다
    left = {r: [w for w in usable[r] if w not in used_windows] for r in sorted(unsure)}
    for r_idx, windows in left.items():
        if len(windows) == 1 and sum(windows[0] in others for others in left.values()) == 1:
            matched_map[r_idx] = windows[0]

    result = MatchResult()
    for r_idx, rule in enumerate(enabled_rules):
        if r_idx in matched_map:
            result.matched.append((rule, candidates[matched_map[r_idx]]))
        elif left.get(r_idx):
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
