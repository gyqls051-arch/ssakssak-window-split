"""다중 창 매칭(M1 세션힌트/전체순번/제목힌트/클래스/AUMID), 최소화 안전 필터(M11), 1회 자동 배치(M15) 테스트."""

from __future__ import annotations

from app.matcher import find_windows_to_minimize, match_rules_to_windows
from app.models import (
    AppConfig,
    AutoPlaceRule,
    LiveWindow,
    MonitorInfo,
    NormRect,
    PixelRect,
    WindowRule,
    WorkspaceSlot,
)
from app.snap import AutoPlaceWatcher
from app.switcher import WorkspaceSwitcher, capture_windows_to_rules
from app.win32_api import WindowOpResult


def _win(
    hwnd: int,
    exe: str,
    title: str,
    left: int = 0,
    pid: int = 1000,
    cls: str = "Chrome_WidgetWin_1",
    is_tool: bool = False,
    show_state: str = "normal",
    owner_hwnd: int = 0,
    aumid: str = "",
) -> LiveWindow:
    rect = PixelRect(left, 0, left + 960, 1040)
    return LiveWindow(
        hwnd=hwnd,
        pid=pid,
        exe_name=exe,
        exe_path=f"C:\\Program Files\\{exe}",
        class_name=cls,
        title=title,
        rect=rect,
        extended_rect=rect,
        monitor_index=0,
        show_state=show_state,
        is_tool_window=is_tool,
        owner_hwnd=owner_hwnd,
        aumid=aumid,
    )


def _mon() -> list[MonitorInfo]:
    return [
        MonitorInfo(
            index=0,
            device_name="\\\\.\\DISPLAY1",
            is_primary=True,
            work_rect=PixelRect(0, 0, 1920, 1040),
            monitor_rect=PixelRect(0, 0, 1920, 1080),
        )
    ]


def test_multi_window_same_exe_matches_by_order_and_title() -> None:
    live = [
        _win(101, "chrome.exe", "YouTube Studio - Chrome", left=0),
        _win(102, "chrome.exe", "GitHub Pull Requests - Chrome", left=960),
    ]
    rules = [
        WindowRule(app_label="Chrome 문서", exe_name="chrome.exe", title_contains="GitHub", order_index=0),
        WindowRule(app_label="Chrome 스튜디오", exe_name="chrome.exe", title_contains="", order_index=0),
    ]
    matched, unmatched = match_rules_to_windows(rules, live, own_pid=9999)
    assert len(unmatched) == 0
    by_label = {r.app_label: w.hwnd for r, w in matched}
    assert by_label["Chrome 문서"] == 102
    assert by_label["Chrome 스튜디오"] == 101


def test_m1_two_windows_split_across_slots_and_subset_capture() -> None:
    """M1 회귀: 크롬 11(좌)·12(우)를 슬롯 1=11, 슬롯 2=12로 저장 후 1→2→1→2 전환 시 각각 11, 12, 11, 12 이동."""
    monitors = _mon()
    w11 = _win(11, "chrome.exe", "Docs - Chrome", left=0, pid=200)
    w12 = _win(12, "chrome.exe", "Studio - Chrome", left=960, pid=200)
    all_wins = [w11, w12]

    slot1_rules = capture_windows_to_rules([w11], monitors, all_windows=all_wins)
    slot2_rules = capture_windows_to_rules([w12], monitors, all_windows=all_wins)
    assert slot1_rules[0].order_index == 0
    assert slot2_rules[0].order_index == 1
    assert slot2_rules[0].session_hwnd == 12
    assert slot2_rules[0].title_hint == "Studio - Chrome"

    # 세션 중 반복 전환 (1→2→1→2)
    m1, _ = match_rules_to_windows(slot1_rules, all_wins, own_pid=9999)
    m2, _ = match_rules_to_windows(slot2_rules, all_wins, own_pid=9999)
    assert m1[0][1].hwnd == 11
    assert m2[0][1].hwnd == 12

    # 세션 힌트가 사라진 재시작 후(JSON 라운드트립)에도 order_index + title_hint로 정확 매칭
    reloaded_s2 = [WindowRule.from_dict(slot2_rules[0].to_dict())]
    assert reloaded_s2[0].session_hwnd == 0
    assert reloaded_s2[0].order_index == 1
    m2_after, _ = match_rules_to_windows(reloaded_s2, all_wins, own_pid=9999)
    assert m2_after[0][1].hwnd == 12

    # 크롬 3창 중 2·3번만 캡처해도 order_index=1, 2가 유지되어 2·3번 창이 매칭됨
    c1 = _win(31, "chrome.exe", "Tab A", left=0)
    c2 = _win(32, "chrome.exe", "Tab B", left=500)
    c3 = _win(33, "chrome.exe", "Tab C", left=1000)
    sub_rules = capture_windows_to_rules([c2, c3], monitors, all_windows=[c1, c2, c3])
    assert [r.order_index for r in sub_rules] == [1, 2]
    reloaded_sub = [WindowRule.from_dict(r.to_dict()) for r in sub_rules]
    sub_matched, _ = match_rules_to_windows(reloaded_sub, [c1, c2, c3], own_pid=9999)
    assert [w.hwnd for _, w in sub_matched] == [32, 33]


def test_same_titles_are_not_guessed_by_position() -> None:
    """제목이 똑같은 창 둘 중 하나만 저장했으면 위치로 짐작하지 않는다. 둘 다 저장했어도 마찬가지다."""
    w1 = _win(101, "notepad.exe", "제목 없음", left=0)
    w2 = _win(102, "notepad.exe", "제목 없음", left=960)
    rule_second = WindowRule(app_label="메모장 #2", exe_name="notepad.exe", order_index=1)
    assert match_rules_to_windows([rule_second], [w1, w2], own_pid=9999) == ([], [rule_second])
    both = [WindowRule.from_dict(r.to_dict()) for r in capture_windows_to_rules([w2, w1], _mon())]
    assert match_rules_to_windows(both, [w1, w2], own_pid=9999) == ([], both)


def test_r2_restart_same_app_two_windows_tables_and_partial_match(tmp_path) -> None:
    """R2 회귀: JSON 저장→재로딩(세션 힌트 소멸) 후 1→2→1→2 = 11,12,11,12 및 좌우 맞교환 1→2→1 = A,B,A."""
    from app.storage import load_config, save_config

    monitors = _mon()

    class _StatefulBackend:
        def __init__(self, wins: list[LiveWindow]) -> None:
            self.windows = list(wins)
            self.moved_hwnds: list[int] = []

        def get_own_pid(self) -> int:
            return 9999

        def is_window_alive(self, hwnd: int) -> bool:
            return True

        def is_window_hung(self, hwnd: int) -> bool:
            return False

        def restore_window(self, hwnd: int) -> WindowOpResult:
            return WindowOpResult(ok=True)

        def enumerate_monitors(self) -> list[MonitorInfo]:
            return monitors

        def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]:
            return list(self.windows)

        def get_window_rects(self, hwnd: int):
            for w in self.windows:
                if w.hwnd == hwnd:
                    return (w.rect, w.extended_rect)
            return None

        def move_and_show_window(
            self, hwnd: int, target_rect: PixelRect, show_state: str, bring_to_front: bool = True, raise_zorder: bool = True
        ) -> WindowOpResult:
            self.moved_hwnds.append(hwnd)
            for w in self.windows:
                if w.hwnd == hwnd:
                    w.rect = target_rect
                    w.extended_rect = target_rect
            return WindowOpResult(ok=True)

        def minimize_window(self, hwnd: int) -> WindowOpResult:
            return WindowOpResult(ok=True)

    # 표 1: 슬롯 1 = A(11)를 왼쪽, 슬롯 2 = B(12)를 왼쪽 → JSON 저장/재로딩 → 1→2→1→2 = 11, 12, 11, 12
    w_a = _win(11, "Code.exe", "Project A.py", left=0, pid=300)
    w_b = _win(12, "Code.exe", "Project B", left=960, pid=300)
    slot1_rules = capture_windows_to_rules([w_a], monitors, all_windows=[w_a, w_b])
    slot2_rules = capture_windows_to_rules([w_b], monitors, all_windows=[w_a, w_b])
    # 슬롯 2도 왼쪽 배치로 지정 (review 표 1 조건 그대로)
    slot2_rules[0].rect = NormRect(0.0, 0.0, 0.5, 1.0)

    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.get_slot(1).set_rules_for_topology("1모니터", slot1_rules)
    cfg.get_slot(2).set_rules_for_topology("1모니터", slot2_rules)
    cfg_path = tmp_path / "r2_table1.json"
    save_config(cfg, cfg_path)
    reloaded = load_config(cfg_path).config
    assert reloaded.get_slot(1).rules_for_topology("1모니터")[0].session_hwnd == 0
    assert reloaded.get_slot(2).rules_for_topology("1모니터")[0].session_hwnd == 0

    # 재시작 후 B가 왼쪽(left=0), A가 오른쪽(left=960)으로 순서가 뒤집힌 상태에서도 정확 구분
    live1 = [
        _win(11, "Code.exe", "Project A.py", left=960, pid=900),
        _win(12, "Code.exe", "Project B", left=0, pid=900),
    ]
    backend1 = _StatefulBackend(live1)
    sw1 = WorkspaceSwitcher(backend1, sleep_fn=lambda _: None)
    for sid in (1, 2, 1, 2):
        sw1.switch_slot(reloaded.get_slot(sid), reloaded)
    assert backend1.moved_hwnds == [11, 12, 11, 12]

    # 표 2: 슬롯 1 = A왼쪽·B오른쪽, 슬롯 2 = B왼쪽·A오른쪽 → JSON 저장/재로딩 → 1→2→1 = A, B, A가 왼쪽
    a_left = _win(11, "Code.exe", "Project A.py", left=0, pid=300)
    b_right = _win(12, "Code.exe", "Project B", left=960, pid=300)
    s1_swap = capture_windows_to_rules([a_left, b_right], monitors, all_windows=[a_left, b_right])

    b_left = _win(12, "Code.exe", "Project B", left=0, pid=300)
    a_right = _win(11, "Code.exe", "Project A.py", left=960, pid=300)
    s2_swap = capture_windows_to_rules([b_left, a_right], monitors, all_windows=[b_left, a_right])

    cfg2 = AppConfig()
    cfg2.ensure_nine_slots()
    cfg2.get_slot(1).set_rules_for_topology("1모니터", s1_swap)
    cfg2.get_slot(2).set_rules_for_topology("1모니터", s2_swap)
    cfg2_path = tmp_path / "r2_table2.json"
    save_config(cfg2, cfg2_path)
    reloaded2 = load_config(cfg2_path).config

    live2 = [
        _win(11, "Code.exe", "Project A.py", left=0, pid=901),
        _win(12, "Code.exe", "Project B", left=960, pid=901),
    ]
    backend2 = _StatefulBackend(live2)
    sw2 = WorkspaceSwitcher(backend2, sleep_fn=lambda _: None)
    left_titles: list[str] = []
    for sid in (1, 2, 1):
        sw2.switch_slot(reloaded2.get_slot(sid), reloaded2)
        leftmost = min(backend2.windows, key=lambda w: w.rect.left)
        left_titles.append(leftmost.title)
    assert left_titles == ["Project A.py", "Project B", "Project A.py"]

    # 제목 전체가 같은 창이 하나면 그 창. 일부만 같거나 하나도 같지 않으면 순번으로 짐작하지 않는다
    r_partial = WindowRule(
        app_label="Code",
        exe_name="Code.exe",
        class_name="Chrome_WidgetWin_1",
        title_hint="Project A.py",
        order_index=0,
    )
    m_uniq, _ = match_rules_to_windows(
        [r_partial],
        [
            _win(21, "Code.exe", "Other Repo", left=0),
            _win(22, "Code.exe", "● Project A.py", left=960),
        ],
        own_pid=9999,
    )
    assert m_uniq[0][1].hwnd == 22

    r_ambig = WindowRule(
        app_label="Code",
        exe_name="Code.exe",
        class_name="Chrome_WidgetWin_1",
        title_hint="Project",
        order_index=1,
    )
    m_ambig, _ = match_rules_to_windows(
        [r_ambig],
        [
            _win(31, "Code.exe", "Project Alpha", left=0),
            _win(32, "Code.exe", "Project Beta", left=960),
        ],
        own_pid=9999,
    )
    assert m_ambig == []


def test_m9_aumid_matches_even_when_versioned_exe_path_changes() -> None:
    """M9: WindowsApps 버전 경로가 바뀌어도 AUMID로 정확 매칭."""
    rule = WindowRule(
        app_label="Claude",
        exe_name="Claude.exe",
        exe_path=r"C:\Program Files\WindowsApps\Claude_1.0.0_x64__abc\app\Claude.exe",
        aumid="Claude_abc!App",
    )
    updated_win = _win(
        501,
        "Claude.exe",
        "Claude",
        aumid="Claude_abc!App",
    )
    matched, unmatched = match_rules_to_windows([rule], [updated_win], own_pid=9999)
    assert len(unmatched) == 0
    assert matched[0][1].hwnd == 501


def test_tool_window_requires_explicit_opt_in() -> None:
    live = [
        _win(201, "Adobe Premiere Pro.exe", "Premiere Main", left=0, cls="PremierePro", is_tool=False),
        _win(202, "Adobe Premiere Pro.exe", "Program Monitor", left=960, cls="DroverLord", is_tool=True),
    ]

    rules_default = [
        WindowRule(app_label="Premiere 1", exe_name="Adobe Premiere Pro.exe", order_index=0, include_tool_window=False),
        WindowRule(app_label="Premiere 2", exe_name="Adobe Premiere Pro.exe", order_index=1, include_tool_window=False),
    ]
    matched, _ = match_rules_to_windows(rules_default[:1], live, own_pid=9999)
    assert [w.hwnd for _r, w in matched] == [201]
    # 칸이 둘인데 창이 하나면 어느 칸의 창인지 모른다
    assert match_rules_to_windows(rules_default, live, own_pid=9999)[0] == []

    rules_opt_in = [
        WindowRule(app_label="Premiere Main", exe_name="Adobe Premiere Pro.exe", order_index=0, include_tool_window=False),
        WindowRule(app_label="Premiere Panel", exe_name="Adobe Premiere Pro.exe", order_index=1, include_tool_window=True),
    ]
    matched2, unmatched2 = match_rules_to_windows(rules_opt_in, live, own_pid=9999)
    assert len(matched2) == 2
    assert len(unmatched2) == 0


def test_minimize_others_excludes_self_system_matched_and_owned_dialogs() -> None:
    """M11: 자체 창·작업표시줄·바탕화면·매칭된 창뿐 아니라 매칭된 창이 소유한 대화상자(GW_OWNER)도 제외."""
    own_pid = 4242
    live = [
        _win(1, "WindowSplit.exe", "싹싹김치 창분할", pid=own_pid, cls="Qt6QWindowIcon"),
        _win(2, "explorer.exe", "작업 표시줄", pid=500, cls="Shell_TrayWnd"),
        _win(3, "explorer.exe", "보조 작업 표시줄", pid=500, cls="Shell_SecondaryTrayWnd"),
        _win(4, "explorer.exe", "Program Manager", pid=500, cls="Progman"),
        _win(5, "explorer.exe", "", pid=500, cls="WorkerW"),
        _win(6, "Code.exe", "Workspace App", pid=2000),
        _win(60, "Code.exe", "다른 이름으로 저장", pid=2000, owner_hwnd=6),
        _win(61, "Code.exe", "덮어쓰기 확인", pid=2000, owner_hwnd=60),
        _win(7, "notepad.exe", "Other Note", pid=2001),
        _win(8, "calc.exe", "Already Min", pid=2002, show_state="minimized"),
        _win(9, "Premiere.exe", "Floating Panel", pid=2003, is_tool=True),
    ]
    targets = find_windows_to_minimize(live, matched_hwnds={6}, own_pid=own_pid)
    assert [w.hwnd for w in targets] == [7]


def test_auto_place_m15_rules_empty_tray_hide_owned_dialog_and_pause() -> None:
    """M15 회귀: 규칙 추가 전 기존 창 유지, 트레이 숨김→복귀 재이동 금지, 소유 대화상자 제외, 전환 중 일시정지."""

    class _FakeBackend:
        def __init__(self) -> None:
            self.windows: list[LiveWindow] = [_win(10, "Code.exe", "Existing VS Code")]
            self.alive_hwnds: set[int] = {10}
            self.moved: list[int] = []

        def get_own_pid(self) -> int:
            return 9999

        def is_window_alive(self, hwnd: int) -> bool:
            return hwnd in self.alive_hwnds

        def is_window_hung(self, hwnd: int) -> bool:
            return False

        def restore_window(self, hwnd: int) -> WindowOpResult:
            return WindowOpResult(ok=True)

        def enumerate_monitors(self) -> list[MonitorInfo]:
            return _mon()

        def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]:
            return list(self.windows)

        def get_window_rects(self, hwnd: int):
            return None

        def move_and_show_window(
            self, hwnd: int, target_rect: PixelRect, show_state: str, bring_to_front: bool = True, raise_zorder: bool = True
        ):
            self.moved.append(hwnd)
            return WindowOpResult(ok=True)

        def minimize_window(self, hwnd: int):
            return WindowOpResult(ok=True)

    cfg = AppConfig(auto_place_enabled=True, auto_place_rules=[])
    backend = _FakeBackend()
    watcher = AutoPlaceWatcher(backend, lambda: cfg)

    # 1) 규칙이 없을 때도 기존 창(10) 및 새로 열린 창(11)을 기록해야 함
    assert watcher.poll_once() == 0
    backend.windows.append(_win(11, "Code.exe", "Opened Before Rule"))
    backend.alive_hwnds.add(11)
    assert watcher.poll_once() == 0

    # 이제 규칙을 추가해도 이미 열려 있던 10, 11은 끌려가지 않음
    cfg.auto_place_rules.append(
        AutoPlaceRule(
            rule_id="r1",
            app_label="VS Code",
            exe_name="Code.exe",
            monitor_index=0,
            rect=NormRect(0.5, 0.0, 0.5, 1.0),
        )
    )
    assert watcher.poll_once() == 0
    assert backend.moved == []

    # 2) 진짜 새 창(20) -> 1회만 배치
    w20 = _win(20, "Code.exe", "New VS Code")
    backend.windows.append(w20)
    backend.alive_hwnds.add(20)
    assert watcher.poll_once() == 1
    assert backend.moved == [20]

    # 2-1) 그 앱이 켜져 있는 동안 새로 연 창(22)은 옮기지 않음
    w22 = _win(22, "Code.exe", "Second VS Code")
    backend.windows.append(w22)
    backend.alive_hwnds.add(22)
    assert watcher.poll_once() == 0
    assert backend.moved == [20]

    # 3) 트레이 숨김/가상 데스크톱 전환 시뮬레이션(enumerate에서 빠졌지만 IsWindow는 True) -> 복귀해도 재이동 금지
    backend.windows = [w for w in backend.windows if w.hwnd != 20]
    assert watcher.poll_once() == 0
    backend.windows.append(w20)
    assert watcher.poll_once() == 0
    assert backend.moved == [20]

    # 4) 같은 앱의 소유 대화상자("다른 이름으로 저장", owner_hwnd=20)는 자동 배치 금지
    dlg = _win(21, "Code.exe", "다른 이름으로 저장", owner_hwnd=20)
    backend.windows.append(dlg)
    backend.alive_hwnds.add(21)
    assert watcher.poll_once() == 0
    assert backend.moved == [20]

    # 5) 전환 중 일시 정지 상태에서는 새 창도 건드리지 않음
    watcher.set_paused(True)
    w30 = _win(30, "Code.exe", "Switched Launch")
    backend.windows.append(w30)
    backend.alive_hwnds.add(30)
    assert watcher.poll_once() == 0
    watcher.mark_seen([30])
    watcher.set_paused(False)
    assert watcher.poll_once() == 0
    assert backend.moved == [20]

    # 6) 자리를 잡아 준 뒤 띄운 창이 모두 닫히고 다시 열리면 한 번 더 놓음
    backend.windows = [w for w in backend.windows if w.hwnd not in (20, 21, 22)]
    backend.alive_hwnds -= {20, 21, 22}
    backend.windows.append(_win(40, "Code.exe", "Reopened"))
    backend.alive_hwnds.add(40)
    assert watcher.poll_once() == 1
    assert backend.moved == [20, 40]


def test_auto_place_places_main_window_after_login_window_is_hidden() -> None:
    """로그인 창을 닫지 않고 숨긴 뒤 본 창을 띄우는 앱도 본 창을 놓고, 그 뒤 새로 연 창은 그대로 둔다."""

    class _FakeBackend:
        def __init__(self) -> None:
            self.windows: list[LiveWindow] = []
            self.shown: set[int] = set()
            self.moved: list[int] = []

        def get_own_pid(self) -> int:
            return 9999

        def is_window_alive(self, hwnd: int) -> bool:
            return True

        def is_window_shown(self, hwnd: int) -> bool:
            return hwnd in self.shown

        def enumerate_monitors(self) -> list[MonitorInfo]:
            return []

        def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]:
            return list(self.windows)

        def get_window_rects(self, hwnd: int):
            return None

        def move_and_show_window(self, hwnd: int, **_kw) -> WindowOpResult:
            self.moved.append(hwnd)
            return WindowOpResult(ok=True)

    cfg = AppConfig(
        auto_place_rules=[AutoPlaceRule(rule_id="r1", app_label="메신저", exe_name="chat.exe")]
    )
    backend = _FakeBackend()
    watcher = AutoPlaceWatcher(backend, lambda: cfg)
    assert watcher.poll_once() == 0

    def _show(*hwnds: int, listed: tuple[int, ...] | None = None) -> int:
        backend.shown = set(hwnds)
        backend.windows = [_win(h, "chat.exe", f"메신저 {h}") for h in (hwnds if listed is None else listed)]
        return watcher.poll_once()

    assert _show(50) == 1  # 로그인 창
    assert _show(51) == 1  # 로그인 창(50)은 숨기고 본 창을 띄움
    assert _show(51, 52) == 0  # 그 앱이 켜져 있는 동안 새로 연 창
    assert _show(51, 52, 53, listed=(53,)) == 0  # 앞의 창들이 다른 가상 데스크톱에 있어도 마찬가지
    assert backend.moved == [50, 51]
