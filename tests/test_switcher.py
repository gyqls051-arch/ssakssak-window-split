"""WorkspaceSwitcher 및 SwitchWorker 통합·회귀 테스트 (M3/M4/M5/M7/M8/M11/M12/M19)."""

from __future__ import annotations

import os
from pathlib import Path
from unittest.mock import patch

from PySide6.QtWidgets import QApplication

from app.models import (
    LAUNCH_POLICY_AUTO_LAUNCH,
    LAUNCH_POLICY_RUNNING_ONLY,
    AppConfig,
    LiveWindow,
    MonitorInfo,
    NormRect,
    PixelRect,
    WindowRule,
    WorkspaceSlot,
)
from app.switcher import SwitchReport, SwitchWorker, WorkspaceSwitcher, keep_app_settings
from app.win32_api import WindowOpResult


class _MockBackend:
    def __init__(self, windows: list[LiveWindow]) -> None:
        self.windows = list(windows)
        self.monitors = [
            MonitorInfo(
                index=0,
                device_name="\\\\.\\DISPLAY1",
                is_primary=True,
                work_rect=PixelRect(0, 0, 1920, 1040),
                monitor_rect=PixelRect(0, 0, 1920, 1080),
            )
        ]
        self.moved: list[tuple[int, PixelRect, str, bool, bool]] = []
        self.restored: list[int] = []
        self.minimized: list[int] = []
        self.deny_hwnds: set[int] = set()
        self.fail_hwnds: set[int] = set()
        self.hung_hwnds: set[int] = set()
        self.call_log: list[str] = []

    def get_own_pid(self) -> int:
        return 9999

    def is_window_alive(self, hwnd: int) -> bool:
        return any(w.hwnd == hwnd for w in self.windows)

    def is_window_hung(self, hwnd: int) -> bool:
        return hwnd in self.hung_hwnds

    def restore_window(self, hwnd: int) -> WindowOpResult:
        if hwnd in self.hung_hwnds:
            return WindowOpResult(ok=False, is_hung=True, message="hung")
        self.restored.append(hwnd)
        self.call_log.append(f"restore:{hwnd}")
        # M5: 최대화(8,8,8,8)였던 창이 restore_window 호출 시 일반 여백(7,0,7,7)으로 복귀하는 시뮬레이션
        for w in self.windows:
            if w.hwnd == hwnd and w.show_state in ("maximized", "minimized"):
                w.show_state = "normal"
                w.rect = PixelRect(93, 100, 907, 907)
                w.extended_rect = PixelRect(100, 100, 900, 900)
        return WindowOpResult(ok=True)

    def enumerate_monitors(self) -> list[MonitorInfo]:
        return list(self.monitors)

    def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]:
        return [w for w in self.windows if include_tool_windows or not w.is_tool_window]

    def get_window_rects(self, hwnd: int):
        self.call_log.append(f"rects:{hwnd}")
        for w in self.windows:
            if w.hwnd == hwnd:
                return (w.rect, w.extended_rect)
        return None

    def move_and_show_window(
        self,
        hwnd: int,
        target_rect: PixelRect,
        show_state: str,
        bring_to_front: bool = True,
        raise_zorder: bool = True,
    ):
        self.call_log.append(f"move:{hwnd}")
        if hwnd in self.deny_hwnds:
            return WindowOpResult(ok=False, access_denied=True, error_code=5, message="Access denied")
        if hwnd in self.fail_hwnds:
            return WindowOpResult(ok=False, error_code=1400, message="SetWindowPos failed")
        self.moved.append((hwnd, target_rect, show_state, bring_to_front, raise_zorder))
        return WindowOpResult(ok=True)

    def minimize_window(self, hwnd: int):
        self.minimized.append(hwnd)
        return WindowOpResult(ok=True)


def _live(
    hwnd: int,
    exe: str,
    title: str,
    pid: int = 100,
    cls: str = "MainClass",
    show_state: str = "normal",
    rect: PixelRect | None = None,
    ext_rect: PixelRect | None = None,
) -> LiveWindow:
    return LiveWindow(
        hwnd=hwnd,
        pid=pid,
        exe_name=exe,
        exe_path=f"C:\\Apps\\{exe}",
        class_name=cls,
        title=title,
        rect=rect or PixelRect(93, 100, 907, 907),
        extended_rect=ext_rect or PixelRect(100, 100, 900, 900),
        monitor_index=0,
        show_state=show_state,
    )


def test_switch_running_only_skips_closed_and_minimizes_others() -> None:
    backend = _MockBackend(
        [
            _live(1, "Claude.exe", "Claude Desktop"),
            _live(2, "spotify.exe", "Spotify"),
            _live(3, "WindowSplit.exe", "싹싹김치 창분할", pid=9999),
        ]
    )
    slot = WorkspaceSlot(slot_id=2, name="개발 모드")
    slot.set_rules_for_topology(
        "1모니터",
        [
            WindowRule(app_label="Claude", exe_name="Claude.exe", rect=NormRect(0.0, 0.0, 0.5, 1.0)),
            WindowRule(app_label="Codex", exe_name="Codex.exe", rect=NormRect(0.5, 0.0, 0.5, 1.0)),
        ],
    )
    cfg = AppConfig(
        global_launch_policy=LAUNCH_POLICY_RUNNING_ONLY,
        minimize_others_on_switch=True,
    )

    switcher = WorkspaceSwitcher(backend, sleep_fn=lambda _: None, is_elevated_fn=lambda: False)
    report = switcher.switch_slot(slot, cfg)

    assert report.moved_count == 1
    assert report.skipped_closed_count == 1
    assert report.minimized_others_count == 1
    assert backend.minimized == [2]
    hwnd, target_rect, _, _, _ = backend.moved[0]
    assert hwnd == 1
    assert target_rect == PixelRect(-7, 0, 967, 1047)


def test_m11_skips_minimize_when_zero_windows_placed() -> None:
    """M11: 슬롯 앱이 모두 꺼져 0개 배치된 경우 다른 창을 최소화하지 않는다."""
    backend = _MockBackend([_live(2, "spotify.exe", "Spotify")])
    slot = WorkspaceSlot(slot_id=1, name="빈 실행")
    slot.set_rules_for_topology(
        "1모니터",
        [WindowRule(app_label="Claude", exe_name="Claude.exe", rect=NormRect(0, 0, 0.5, 1))],
    )
    cfg = AppConfig(global_launch_policy=LAUNCH_POLICY_RUNNING_ONLY, minimize_others_on_switch=True)
    report = WorkspaceSwitcher(backend, sleep_fn=lambda _: None).switch_slot(slot, cfg)
    assert report.moved_count == 0
    assert report.minimized_others_count == 0
    assert backend.minimized == []


def test_m4_z_order_applied_in_reverse_and_focus_only_on_frontmost() -> None:
    """M4: 저장된 앞→뒤 순서([앞창 1, 뒤창 2])의 역순(2→1)으로 배치하고 앞창(1)에만 포커스."""
    backend = _MockBackend(
        [
            _live(1, "Claude.exe", "Front Window"),
            _live(2, "Code.exe", "Back Window"),
        ]
    )
    slot = WorkspaceSlot(slot_id=1, name="겹침 테스트")
    slot.set_rules_for_topology(
        "1모니터",
        [
            WindowRule(app_label="Claude", exe_name="Claude.exe", rect=NormRect(0.0, 0.0, 0.6, 1.0)),
            WindowRule(app_label="Code", exe_name="Code.exe", rect=NormRect(0.4, 0.0, 0.6, 1.0)),
        ],
    )
    report = WorkspaceSwitcher(backend, sleep_fn=lambda _: None).switch_slot(slot, AppConfig())
    assert report.moved_count == 2
    assert [m[0] for m in backend.moved] == [2, 1]
    assert backend.moved[0][3] is False  # 뒤창은 포커스 없음
    assert backend.moved[1][3] is True   # 맨 앞창만 포커스


def test_m5_restores_maximized_window_before_measuring_dwm_margins() -> None:
    """M5: 최대화 창(8,8,8,8 여백)을 일반 배치할 때 복원 → 여백 측정 → 이동 순으로 처리해 top=-8 방지."""
    max_win = _live(
        10,
        "chrome.exe",
        "Max Chrome",
        show_state="maximized",
        rect=PixelRect(-8, -8, 1928, 1048),
        ext_rect=PixelRect(0, 0, 1920, 1040),
    )
    backend = _MockBackend([max_win])
    slot = WorkspaceSlot(slot_id=1, name="일반 복원")
    slot.set_rules_for_topology(
        "1모니터",
        [WindowRule(app_label="Chrome", exe_name="chrome.exe", rect=NormRect(0.0, 0.0, 0.5, 1.0), show_state="normal")],
    )
    report = WorkspaceSwitcher(backend, sleep_fn=lambda _: None).switch_slot(slot, AppConfig())
    assert report.moved_count == 1
    assert backend.call_log.index("restore:10") < backend.call_log.index("rects:10")
    # 복원 후 정상 여백(7,0,7,7)이 적용되어 top이 -8이 아니라 0이어야 함!
    assert backend.moved[0][1].top == 0
    assert backend.moved[0][1].left == -7


def test_m3_hung_window_is_skipped_and_reported() -> None:
    """M3: 응답 없는 창은 IsHungAppWindow로 건너뛰고 이슈 보고."""
    backend = _MockBackend([_live(10, "Premiere.exe", "Loading...")])
    backend.hung_hwnds.add(10)
    slot = WorkspaceSlot(slot_id=1, name="편집")
    slot.set_rules_for_topology(
        "1모니터",
        [WindowRule(app_label="Premiere", exe_name="Premiere.exe", rect=NormRect(0, 0, 1, 1))],
    )
    report = WorkspaceSwitcher(backend, sleep_fn=lambda _: None).switch_slot(slot, AppConfig())
    assert report.moved_count == 0
    assert backend.moved == []
    assert len(report.issues) == 1
    assert "응답하지 않아" in report.issues[0].reason_title
    assert "실패 1개" in report.summary_text()


def test_m19_cancellation_stops_remaining_moves_and_launch_wait() -> None:
    """M19(2): 취소 요청이 즉시 반영되어 남은 창 이동 및 실행 대기를 중단."""
    backend = _MockBackend([_live(1, "A.exe", "A"), _live(2, "B.exe", "B")])
    slot = WorkspaceSlot(slot_id=1, name="취소 테스트")
    slot.set_rules_for_topology(
        "1모니터",
        [
            WindowRule(app_label="A", exe_name="A.exe", rect=NormRect(0, 0, 0.5, 1)),
            WindowRule(app_label="B", exe_name="B.exe", rect=NormRect(0.5, 0, 0.5, 1)),
        ],
    )
    checks = [0]

    def _cancel_after_first() -> bool:
        checks[0] += 1
        return checks[0] >= 2

    report = WorkspaceSwitcher(backend, sleep_fn=lambda _: None).switch_slot(
        slot, AppConfig(), is_cancelled=_cancel_after_first
    )
    assert report.cancelled is True
    assert report.moved_count == 1
    assert "취소했습니다" in report.summary_text()


def test_m7_auto_launch_launches_same_exe_once_and_skips_already_running(tmp_path: Path) -> None:
    """M7: 같은 exe_path 2창 저장 시 1회만 실행, 이미 켜진 앱의 2번째 창은 재실행 금지 + 안내."""
    prem_exe = tmp_path / "Premiere.exe"
    prem_exe.write_bytes(b"MZ")
    launched: list[list[str]] = []
    clock = [0.0]

    def _fake_popen(cmd, shell=True, env=None, cwd=None):
        assert shell is False
        launched.append(cmd)
        return object()

    # 케이스 1: 꺼진 상태에서 2창 규칙 -> 1회만 실행
    backend = _MockBackend([])

    def _sleep_open_two(_s: float) -> None:
        clock[0] += 0.3
        if not backend.windows:
            backend.windows.append(_live(50, "Premiere.exe", "Timeline"))
            backend.windows.append(_live(51, "Premiere.exe", "Monitor"))

    slot = WorkspaceSlot(slot_id=1, name="편집")
    slot.set_rules_for_topology(
        "1모니터",
        [
            WindowRule(app_label="Premiere 1", exe_name="Premiere.exe", exe_path=str(prem_exe), class_name="MainClass", title_hint="Timeline", order_index=0, launch_policy=LAUNCH_POLICY_AUTO_LAUNCH),
            WindowRule(app_label="Premiere 2", exe_name="Premiere.exe", exe_path=str(prem_exe), class_name="MainClass", title_hint="Monitor", order_index=1, launch_policy=LAUNCH_POLICY_AUTO_LAUNCH),
        ],
    )
    sw = WorkspaceSwitcher(
        backend,
        popen_factory=_fake_popen,
        sleep_fn=_sleep_open_two,
        monotonic_fn=lambda: clock[0],
        is_elevated_fn=lambda: False,
        launch_stability_sec=0.2,
    )
    report = sw.switch_slot(slot, AppConfig(launch_timeout_sec=3.0))
    assert len(launched) == 1
    assert report.moved_count == 2

    # 케이스 2 (버그 2-3 수정): 이미 1창이 실행 중이고 2번째 창만 없을 때
    # -> 같은 exe를 다시 실행해 추가 창을 열고, 새 창이 뜨면 둘 다 배치 (실패 창 대신 토스트 전용 이슈)
    launched.clear()
    backend2 = _MockBackend([_live(50, "Premiere.exe", "Timeline")])
    clock2 = [0.0]

    def _sleep_open_second(_s: float) -> None:
        clock2[0] += 0.3
        if len(backend2.windows) == 1:
            backend2.windows.append(_live(51, "Premiere.exe", "Monitor"))

    sw2 = WorkspaceSwitcher(
        backend2,
        popen_factory=_fake_popen,
        sleep_fn=_sleep_open_second,
        monotonic_fn=lambda: clock2[0],
        is_elevated_fn=lambda: False,
        launch_stability_sec=0.2,
    )
    report2 = sw2.switch_slot(slot, AppConfig(launch_timeout_sec=2.0))
    assert len(launched) == 1  # 추가 창을 열기 위해 같은 exe를 1회 다시 실행
    assert report2.moved_count == 2
    assert report2.issues == []

    # 케이스 3 (버그 2-3): 재실행해도 두 번째 창이 끝내 안 뜨면 모달 실패 창이 아니라 토스트 전용 이슈만 남긴다
    launched.clear()
    backend3 = _MockBackend([_live(50, "Premiere.exe", "Timeline")])
    clock3 = [0.0]

    def _sleep_no_window(_s: float) -> None:
        clock3[0] += 0.3

    sw3 = WorkspaceSwitcher(
        backend3,
        popen_factory=_fake_popen,
        sleep_fn=_sleep_no_window,
        monotonic_fn=lambda: clock3[0],
        is_elevated_fn=lambda: False,
        launch_stability_sec=0.2,
    )
    report3 = sw3.switch_slot(slot, AppConfig(launch_timeout_sec=2.0))
    assert len(launched) == 1
    assert report3.moved_count == 1
    assert len(report3.issues) == 1
    assert report3.issues[0].toast_only is True
    assert "제한 시간" in report3.issues[0].reason_title


def test_m8_splash_screen_ignored_until_main_class_appears(tmp_path: Path) -> None:
    """M8: 시작 화면(다른 클래스)은 대기 중 건너뛰고 본 창(일치 클래스)이 안정화된 뒤 배치."""
    app_exe = tmp_path / "Resolve.exe"
    app_exe.write_bytes(b"MZ")
    backend = _MockBackend([])
    clock = [0.0]

    def _sleep_ticks(_s: float) -> None:
        clock[0] += 0.3
        if clock[0] < 0.7:
            # 스플래시 화면만 뜸
            backend.windows = [_live(90, "Resolve.exe", "Splash", cls="SplashWnd")]
        else:
            # 스플래시 사라지고 본 창 뜸
            backend.windows = [_live(91, "Resolve.exe", "DaVinci Resolve", cls="MainWindowClass")]

    slot = WorkspaceSlot(slot_id=1, name="편집")
    slot.set_rules_for_topology(
        "1모니터",
        [
            WindowRule(
                app_label="Resolve",
                exe_name="Resolve.exe",
                exe_path=str(app_exe),
                class_name="MainWindowClass",
                launch_policy=LAUNCH_POLICY_AUTO_LAUNCH,
            )
        ],
    )
    sw = WorkspaceSwitcher(
        backend,
        popen_factory=lambda cmd, shell=False, env=None, cwd=None: object(),
        sleep_fn=_sleep_ticks,
        monotonic_fn=lambda: clock[0],
        is_elevated_fn=lambda: False,
        launch_stability_sec=0.25,
    )
    report = sw.switch_slot(slot, AppConfig(launch_timeout_sec=5.0))
    assert report.moved_count == 1
    assert backend.moved[0][0] == 91  # 스플래시(90)가 아니라 본 창(91)!


def test_m19_launch_timeout_and_setwindowpos_failure_reported(tmp_path: Path) -> None:
    """M19(8,9): SetWindowPos 실패 및 실행 시간 초과 모두 SwitchIssue와 '실패 N개' 요약으로 보고."""
    app_exe = tmp_path / "SlowApp.exe"
    app_exe.write_bytes(b"MZ")
    backend = _MockBackend([_live(10, "FailApp.exe", "Fail")])
    backend.fail_hwnds.add(10)
    clock = [0.0]

    def _tick(_s: float) -> None:
        clock[0] += 1.0

    slot = WorkspaceSlot(slot_id=2, name="실패 검증")
    slot.set_rules_for_topology(
        "1모니터",
        [
            WindowRule(app_label="FailApp", exe_name="FailApp.exe", rect=NormRect(0, 0, 0.5, 1)),
            WindowRule(
                app_label="SlowApp",
                exe_name="SlowApp.exe",
                exe_path=str(app_exe),
                launch_policy=LAUNCH_POLICY_AUTO_LAUNCH,
            ),
        ],
    )
    sw = WorkspaceSwitcher(
        backend,
        popen_factory=lambda cmd, shell=False, env=None, cwd=None: object(),
        sleep_fn=_tick,
        monotonic_fn=lambda: clock[0],
        is_elevated_fn=lambda: False,
    )
    report = sw.switch_slot(slot, AppConfig(launch_timeout_sec=3.0))
    assert report.moved_count == 0
    assert len(report.issues) == 2
    assert "실패 2개" in report.summary_text()
    assert "전환 실패" in report.summary_text()


def test_m12_worker_emits_report_even_on_unexpected_exception() -> None:
    """M12: 백엔드 예외 발생 시에도 SwitchWorker가 반드시 finished_report를 방출한다."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    app = QApplication.instance() or QApplication([])

    class _ExplodingBackend(_MockBackend):
        def enumerate_windows(self, include_tool_windows: bool = False):
            raise RuntimeError("boom!")

    slot = WorkspaceSlot(slot_id=1, name="예외 슬롯")
    slot.set_rules_for_topology(
        "1모니터",
        [WindowRule(app_label="A", exe_name="A.exe")],
    )
    worker = SwitchWorker(WorkspaceSwitcher(_ExplodingBackend([])), slot, AppConfig())
    received: list[SwitchReport] = []
    worker.finished_report.connect(received.append)
    worker.run()  # 동기 실행으로 시그널 검증
    app.processEvents()

    assert len(received) == 1
    assert received[0].has_issues is True
    assert "boom!" in received[0].issues[0].technical_detail
    assert "실패 1개" in received[0].summary_text()


def test_switch_reports_access_denied_issue_clearly() -> None:
    backend = _MockBackend([_live(10, "Taskmgr.exe", "작업 관리자")])
    backend.deny_hwnds.add(10)
    slot = WorkspaceSlot(slot_id=3, name="시스템")
    slot.set_rules_for_topology(
        "1모니터",
        [WindowRule(app_label="작업 관리자", exe_name="Taskmgr.exe", rect=NormRect(0, 0, 0.5, 1))],
    )
    cfg = AppConfig()
    report = WorkspaceSwitcher(backend, sleep_fn=lambda _: None).switch_slot(slot, cfg)
    assert report.moved_count == 0
    assert len(report.issues) == 1
    assert "관리자 권한" in report.issues[0].cause
    assert "실패 1개" in report.summary_text()


def test_overwrite_keeps_launch_and_title_settings_of_same_app() -> None:
    """덮어써도 같은 앱의 자동 실행·제목 설정은 남고, 자리만 새 배치를 따른다."""
    old = [
        WindowRule("메모장", "notepad.exe", title_contains="회의", title_hint="회의 1", pinned=False,
                   launch_policy=LAUNCH_POLICY_AUTO_LAUNCH, rect=NormRect(0.0, 0.0, 0.5, 1.0)),
        WindowRule("Word", "WINWORD.EXE", title_hint="보고서", pinned=True, launch_policy=LAUNCH_POLICY_RUNNING_ONLY),
        WindowRule("Word", "WINWORD.EXE", title_contains="없는 글", title_hint="옛 문서"),
    ]
    moved = NormRect(0.5, 0.0, 0.5, 1.0)
    new = [
        WindowRule("메모장", "notepad.exe", title_hint="회의 2", rect=moved),
        WindowRule("Word", "WINWORD.EXE", title_hint="새 문서"),
        WindowRule("Word", "WINWORD.EXE", title_hint="보고서"),
        WindowRule("Chrome", "chrome.exe", title_hint="뉴스"),
    ]
    memo, fresh, report, chrome = keep_app_settings(old, new)
    assert (memo.launch_policy, memo.title_contains, memo.rect) == (LAUNCH_POLICY_AUTO_LAUNCH, "회의", moved)
    assert (report.launch_policy, report.pinned) == (LAUNCH_POLICY_RUNNING_ONLY, True)
    assert (fresh.launch_policy, fresh.title_contains, fresh.pinned) == ("inherit", "", False)
    assert (chrome.launch_policy, chrome.title_contains) == ("inherit", "")


def test_closed_apps_are_offered_and_launched_only_when_asked(tmp_path: Path) -> None:
    """재부팅 뒤처럼 모두 꺼져 있으면 켤 수 있는 앱을 알려 주고, 켜겠다고 답했을 때만 켠다."""
    app_exe = tmp_path / "Memo.exe"
    app_exe.write_bytes(b"MZ")
    slot = WorkspaceSlot(slot_id=1, name="아침")
    slot.set_rules_for_topology(
        "1모니터",
        [
            WindowRule("메모", "Memo.exe", exe_path=str(app_exe)),
            WindowRule("메일", "Mail.exe", exe_path=str(app_exe), launch_policy=LAUNCH_POLICY_RUNNING_ONLY),
        ],
    )
    backend, launched, clock = _MockBackend([]), [], [0.0]

    def _popen(cmd, **_kw):
        launched.append(cmd)
        backend.windows = [_live(50, "Memo.exe", "메모")]
        return object()

    def _tick(sec: float) -> None:
        clock[0] += sec

    sw = WorkspaceSwitcher(backend, popen_factory=_popen, sleep_fn=_tick, monotonic_fn=lambda: clock[0],
                           is_elevated_fn=lambda: False)
    report = sw.switch_slot(slot, AppConfig())
    assert (report.moved_count, report.launchable_labels, launched) == (0, ["메모"], [])
    report = sw.switch_slot(slot, AppConfig(), launch_closed=True)
    assert launched == [[str(app_exe)]] and report.moved_count == 1 and report.skipped_closed_count == 1


def test_launched_app_that_hangs_while_loading_is_placed_once_it_responds(tmp_path: Path) -> None:
    """자동으로 켠 앱이 불러오는 동안 응답이 없어도 제한 시간 안에 풀리면 제자리에 놓고, 끝까지 안 풀리면 그때 알린다."""
    exe = tmp_path / "Heavy.exe"
    exe.write_bytes(b"MZ")
    slot = WorkspaceSlot(1, "편집")
    slot.set_rules_for_topology(
        "1모니터", [WindowRule("Heavy", "Heavy.exe", exe_path=str(exe), launch_policy=LAUNCH_POLICY_AUTO_LAUNCH)]
    )

    def _switch(responds_at: float) -> tuple[_MockBackend, SwitchReport]:
        backend = _MockBackend([])
        clock = [0.0]

        def _sleep(dt: float) -> None:
            clock[0] += dt
            if clock[0] >= responds_at:
                backend.hung_hwnds.clear()

        def _popen(*_a, **_kw):
            backend.windows.append(_live(70, "Heavy.exe", "Heavy"))
            backend.hung_hwnds.add(70)
            return object()

        switcher = WorkspaceSwitcher(
            backend,
            popen_factory=_popen,
            sleep_fn=_sleep,
            monotonic_fn=lambda: clock[0],
            is_elevated_fn=lambda: False,
        )
        return backend, switcher.switch_slot(slot, AppConfig(launch_timeout_sec=10.0))

    backend, report = _switch(responds_at=4.0)
    assert [m[0] for m in backend.moved] == [70]
    assert (report.moved_count, report.launched_count, report.issues) == (1, 1, [])

    backend, report = _switch(responds_at=999.0)
    assert backend.moved == []
    assert len(report.issues) == 1
    assert "응답하지 않아" in report.issues[0].reason_title


def test_unreachable_exe_does_not_stop_the_other_apps_from_starting(tmp_path: Path) -> None:
    """권한 없는 폴더나 끊긴 드라이브에 있는 앱 하나 때문에 전환 전체가 오류로 끝나지 않고, 나머지 앱은 켜서 놓는다."""
    paths = {name: tmp_path / f"{name}.exe" for name in ("Lost", "Good")}
    for path in paths.values():
        path.write_bytes(b"MZ")
    slot = WorkspaceSlot(1, "업무")
    slot.set_rules_for_topology(
        "1모니터",
        [
            WindowRule(name, f"{name}.exe", exe_path=str(path), launch_policy=LAUNCH_POLICY_AUTO_LAUNCH)
            for name, path in paths.items()
        ],
    )
    backend = _MockBackend([])
    clock = [0.0]
    real_is_file = Path.is_file

    def _is_file(self: Path, *args, **kwargs) -> bool:
        if self.name == "Lost.exe":
            raise PermissionError(13, "access denied")
        return real_is_file(self, *args, **kwargs)

    def _popen(cmd, **_kw):
        backend.windows.append(_live(80, Path(cmd[0]).name, "Good"))
        return object()

    switcher = WorkspaceSwitcher(
        backend,
        popen_factory=_popen,
        sleep_fn=lambda dt: clock.__setitem__(0, clock[0] + dt),
        monotonic_fn=lambda: clock[0],
        is_elevated_fn=lambda: False,
    )
    with patch.object(Path, "is_file", _is_file):
        report = switcher.switch_slot(slot, AppConfig())

    assert [m[0] for m in backend.moved] == [80]
    assert [issue.app_label for issue in report.issues] == ["Lost"]
