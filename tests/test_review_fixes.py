"""독립 검토(2026-12-16)에서 재현된 문제 8건의 회귀 시험."""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from app.matcher import match_rules_to_windows
from app.models import (
    LAUNCH_POLICY_AUTO_LAUNCH,
    PAD_MAX_HEIGHT,
    PAD_MAX_WIDTH,
    PAD_MIN_HEIGHT,
    PAD_MIN_WIDTH,
    PROMO_MODE_ON_EXIT,
    AppConfig,
    LiveWindow,
    MonitorInfo,
    NormRect,
    PixelRect,
    WindowRule,
    WorkspaceSlot,
)
from app.storage import LoadResult, load_config, save_config
from app.switcher import WorkspaceSwitcher
from app.ui.pad import PadSlotButton, VirtualPadWindow
from app.ui.settings import SettingsWindow
from app.ui.theme import get_theme
from app.win32_api import WindowOpResult

TOPO = "1모니터"
NOMOD = Qt.KeyboardModifier.NoModifier
LEFT = Qt.MouseButton.LeftButton


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _cleanup_widgets():
    yield
    app = QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            widget.close()
            widget.deleteLater()
        app.processEvents()
        app.sendPostedEvents(None, 0)


def _monitors() -> list[MonitorInfo]:
    return [
        MonitorInfo(0, "\\\\.\\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080))
    ]


def _config(filled: bool = True) -> AppConfig:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    if filled:
        for s in cfg.slots:
            s.name = f"작업 {s.slot_id}"
            s.set_rules_for_topology(TOPO, [WindowRule(app_label="A", exe_name="A.exe")])
    return cfg


def _win(hwnd: int, exe: str, title: str, *, cls: str = "Main", left: int = 0, pid: int = 10) -> LiveWindow:
    r = PixelRect(left, 0, left + 500, 500)
    return LiveWindow(hwnd, pid, exe, f"C:\\Apps\\{exe}", cls, title, r, r, 0)


class _Backend:
    def __init__(self, windows: list[LiveWindow] | None = None) -> None:
        self.windows = list(windows or [])
        self.moved: list[int] = []
        self.minimized: list[int] = []

    def get_own_pid(self) -> int:
        return 9999

    def enumerate_monitors(self):
        return _monitors()

    def enumerate_windows(self, include_tool_windows: bool = False):
        return list(self.windows)

    def get_window_rects(self, hwnd: int):
        return None

    def is_window_alive(self, hwnd: int) -> bool:
        return True

    def is_window_hung(self, hwnd: int) -> bool:
        return False

    def restore_window(self, hwnd: int) -> WindowOpResult:
        return WindowOpResult(ok=True)

    def move_and_show_window(self, hwnd, target_rect, show_state, bring_to_front=True, raise_zorder=True):
        self.moved.append(hwnd)
        return WindowOpResult(ok=True)

    def minimize_window(self, hwnd: int) -> WindowOpResult:
        self.minimized.append(hwnd)
        return WindowOpResult(ok=True)


# ── 1. 보이는 번호 = 눌리는 번호 ─────────────────────────────


def _pad(cfg: AppConfig | None = None) -> VirtualPadWindow:
    _app()
    pad = VirtualPadWindow(cfg or _config(), get_theme("dark"), TOPO)
    pad.show()
    return pad


def _owner_at(pad: VirtualPadWindow, pos: QPoint):
    w = pad.childAt(pos)
    while w is not None and not isinstance(w, QPushButton):
        w = w.parentWidget()
    return w


def _assert_pad_consistent(pad: VirtualPadWindow) -> None:
    where = (pad.width(), pad.height())
    info = pad._layout_info
    if info.is_fold:
        assert not any(b.isVisible() for b in pad._buttons), where
        return
    visible = [b for b in pad._buttons if b.isVisible()]
    ids = [b._slot.slot_id for b in visible]
    if info.mode == "grid":
        assert ids == list(range(1, 10)), where
    else:
        assert len(ids) == info.visible_slots and pad._more_btn.isVisible(), where
    keys = visible + ([pad._more_btn] if pad._more_btn.isVisible() else [])
    rects = []
    for key in keys:
        origin = key.mapTo(pad, QPoint(0, 0))
        rect = key.rect().translated(origin)
        assert pad.rect().contains(rect), (where, rect)
        # 칸이 실제로 다 보인다 (7px 만 보이던 문제)
        assert rect.width() >= 31 and rect.height() >= 31, (where, rect)
        assert key.visibleRegion().boundingRect() == key.rect(), (where, rect)
        for dx, dy in ((0.5, 0.5), (0.25, 0.25), (0.75, 0.75)):
            p = rect.topLeft() + QPoint(int(rect.width() * dx), int(rect.height() * dy))
            assert _owner_at(pad, p) is key, (where, p)
        for other in rects:
            assert not rect.intersects(other), (where, rect, other)
        rects.append(rect)


def test_1_visible_number_is_clicked_number_at_every_size() -> None:
    pad = _pad()
    sizes = [(w, h) for w in range(PAD_MIN_WIDTH, PAD_MAX_WIDTH + 1, 18) for h in range(PAD_MIN_HEIGHT, PAD_MAX_HEIGHT + 1, 18)]
    # 커졌다 작아졌다 하며 앞 크기의 찌꺼기가 남는지 본다
    order = [s for pair in zip(sizes, reversed(sizes)) for s in pair]
    for w, h in order:
        pad.resize(w, h)
        _assert_pad_consistent(pad)


@pytest.mark.parametrize("before,after", [((64, 640), (64, 200)), ((640, 640), (640, 64)), ((406, 441), (170, 130))])
def test_1_reported_sizes_click_runs_the_shown_slot(before, after) -> None:
    pad = _pad()
    got: list[int] = []
    pad.slot_switch_requested.connect(got.append)
    pad.resize(*before)
    pad.resize(*after)
    _assert_pad_consistent(pad)
    for btn in [b for b in pad._buttons if b.isVisible()]:
        center = btn.mapTo(pad, btn.rect().center())
        got.clear()
        QTest.mouseClick(_owner_at(pad, center), LEFT, NOMOD, btn.rect().center())
        assert got == [btn._slot.slot_id]


def test_1_paging_shows_every_slot_and_stays_consistent() -> None:
    pad = _pad()
    pad.resize(64, 200)
    seen: set[int] = set()
    for _ in range(9):
        _assert_pad_consistent(pad)
        seen |= {b._slot.slot_id for b in pad._buttons if b.isVisible()}
        pad._more_btn.click()
    assert seen == set(range(1, 10))


# ── 2. 끌기는 클릭이 아니다 ───────────────────────────────


def test_2_drag_inside_cell_is_not_a_click_but_jitter_is() -> None:
    pad = _pad()
    pad.move(300, 200)
    got: list[int] = []
    moves: list[tuple[int, int]] = []
    pad.slot_switch_requested.connect(got.append)
    pad.position_changed.connect(lambda x, y: moves.append((x, y)))
    btn = pad._buttons[4]
    c = btn.rect().center()
    limit = QApplication.startDragDistance()

    QTest.mousePress(btn, LEFT, NOMOD, c)
    QTest.mouseMove(btn, c + QPoint(limit - 1, 0))
    QTest.mouseRelease(btn, LEFT, NOMOD, c + QPoint(limit - 1, 0))
    assert got == [5]

    got.clear()
    start = pad.pos()
    QTest.mousePress(btn, LEFT, NOMOD, c)
    QTest.mouseMove(btn, c + QPoint(limit + 12, 0))
    QTest.mouseRelease(btn, LEFT, NOMOD, c)
    assert got == []
    assert pad.pos() != start  # 칸을 끌면 패드가 따라온다
    assert moves and moves[-1] == (pad.x(), pad.y())


def test_2_dragging_out_and_back_is_still_not_a_click() -> None:
    pad = _pad()
    got: list[int] = []
    pad.slot_switch_requested.connect(got.append)
    key = pad._buttons[0]
    c = key.rect().center()
    QTest.mousePress(key, LEFT, NOMOD, c)
    g = key.mapToGlobal(c)
    QTest.mouseMove(key, key.mapFromGlobal(g + QPoint(40, 0)))
    QTest.mouseMove(key, key.mapFromGlobal(g))
    QTest.mouseRelease(key, LEFT, NOMOD, key.mapFromGlobal(g))
    assert got == []


# ── 3. 위·왼쪽으로 크기를 바꾸면 위치도 저장 ─────────────────


def test_3_left_top_resize_saves_position() -> None:
    from main import SsakWindowSplitController

    cfg = _config()
    with _controller(cfg) as ctrl:
        assert isinstance(ctrl, SsakWindowSplitController)
        pad = ctrl._pad
        pad.resize(400, 400)
        pad.move(300, 200)
        pad.show()
        QTest.mousePress(pad, LEFT, NOMOD, QPoint(1, 1))
        QTest.mouseMove(pad, QPoint(-49, -39))
        QTest.mouseRelease(pad, LEFT, NOMOD, QPoint(-49, -39))
        assert (pad.width(), pad.height()) == (450, 440)
        assert cfg.pad_size == [450, 440]
        assert cfg.pad_position == [250, 160]


# ── 컨트롤러 도우미 (전역 단축키·업데이트·실제 창 조작 없음) ─────


class _controller:
    def __init__(self, cfg: AppConfig, load: LoadResult | None = None) -> None:
        self._load = load or LoadResult(config=cfg)
        self.saved: list[dict] = []

    def __enter__(self):
        from main import SsakWindowSplitController

        self._patches = [
            patch("main.Win32Backend", return_value=_Backend()),
            patch("main.load_config", return_value=self._load),
            patch("main.save_config", side_effect=lambda c: self.saved.append(json.loads(json.dumps(c.to_dict())))),
            patch("main.fetch_promo_async"),
            patch("main.check_for_update"),
            patch("app.hotkeys.GlobalHotkeyManager.reload", return_value=[]),
            patch("main.MagneticSnapController.start"),
            patch("main.AutoPlaceWatcher.start"),
        ]
        for p in self._patches:
            p.start()
        self.ctrl = SsakWindowSplitController(_app(), start_minimized=True)
        self.ctrl.test_saved = self.saved
        return self.ctrl

    def __exit__(self, *exc) -> None:
        self.ctrl._quitting = True
        self.ctrl.cleanup_resources()
        if self.ctrl._settings is not None:
            self.ctrl._settings._geometry_save_timer.stop()
        for p in self._patches:
            p.stop()


# ── 4. 크기를 바꾼 직후 적던 이름 ──────────────────────────


def test_4_name_typed_right_after_resize_survives() -> None:
    cfg = _config()
    with _controller(cfg) as ctrl:
        st = ctrl._ensure_settings()
        st.show()
        st.resize(760, 700)
        edit = st._slot_name_edit
        edit.setFocus()
        edit.selectAll()
        QTest.keyClicks(edit, "New name")
        QTest.qWait(650)  # 0.45초 저장 타이머가 돈다
        assert edit.text() == "New name"
        assert cfg.settings_geometry is not None  # 창 크기는 저장됐다
        QTest.keyClick(edit, Qt.Key.Key_Return)
        assert cfg.get_slot(1).name == "New name"


def test_4_pending_name_is_saved_when_slot_changes_or_window_closes() -> None:
    cfg = _config()
    with _controller(cfg) as ctrl:
        st = ctrl._ensure_settings()
        st.show()
        st._slot_name_edit.selectAll()
        QTest.keyClicks(st._slot_name_edit, "first")
        ctrl._open_settings_on_slot(2)
        assert cfg.get_slot(1).name == "first"
        assert cfg.get_slot(2).name == "작업 2"
        st._slot_name_edit.selectAll()
        QTest.keyClicks(st._slot_name_edit, "second")
        st.close()
        assert cfg.get_slot(2).name == "second"


# ── 5. 같은 앱은 한 번만 켠다 ──────────────────────────────


def _launcher(tmp_path: Path, rules_fn, open_after=None):
    exe = tmp_path / "App.exe"
    exe.write_bytes(b"MZ")
    launched: list[list[str]] = []
    clock = [0.0]
    backend = _Backend()

    class _Proc:
        def poll(self):
            return None

    def _popen(cmd, shell=True, env=None, cwd=None):
        launched.append(cmd)
        return _Proc()

    def _sleep(s: float) -> None:
        clock[0] += s
        if open_after is not None:
            open_after(clock[0], backend)

    slot = WorkspaceSlot(slot_id=1, name="시험")
    slot.set_rules_for_topology(TOPO, rules_fn(str(exe)))
    sw = WorkspaceSwitcher(
        backend, popen_factory=_popen, sleep_fn=_sleep, monotonic_fn=lambda: clock[0],
        is_elevated_fn=lambda: False, launch_stability_sec=0.0,
    )
    return sw, slot, launched, backend, clock


def test_5_same_app_written_differently_launches_once(tmp_path: Path) -> None:
    def rules(exe: str) -> list[WindowRule]:
        auto = dict(exe_name="App.exe", launch_policy=LAUNCH_POLICY_AUTO_LAUNCH)
        return [
            WindowRule(app_label="1", exe_path=exe, aumid="Pkg_abc!App", **auto),
            WindowRule(app_label="2", exe_path=exe, order_index=1, **auto),
            WindowRule(app_label="3", exe_path=exe.replace("\\", "/").upper().replace(".EXE", ".exe"), order_index=2, **auto),
        ]

    sw, slot, launched, _b, _c = _launcher(tmp_path, rules)
    sw.switch_slot(slot, AppConfig(launch_timeout_sec=3.0))
    assert len(launched) == 1


def test_5_pressing_again_while_still_loading_does_not_launch_twice(tmp_path: Path) -> None:
    def rules(exe: str) -> list[WindowRule]:
        return [WindowRule(app_label="느린 앱", exe_name="App.exe", exe_path=exe, launch_policy=LAUNCH_POLICY_AUTO_LAUNCH)]

    def opened(now: float, backend: _Backend) -> None:
        if now >= 5.0 and not backend.windows:
            backend.windows.append(_win(7, "App.exe", "열림"))

    sw, slot, launched, backend, clock = _launcher(tmp_path, rules, opened)
    cfg = AppConfig(launch_timeout_sec=3.0)
    first = sw.switch_slot(slot, cfg)
    assert first.moved_count == 0 and len(launched) == 1
    second = sw.switch_slot(slot, cfg)
    assert len(launched) == 1
    assert second.moved_count == 1 and backend.moved == [7]
    # 사용자가 앱을 닫은 뒤에는 다시 켤 수 있다
    backend.windows.clear()
    clock[0] = -100.0
    sw.switch_slot(slot, cfg)
    assert len(launched) == 2


# ── 6. 번호가 겹치게 깨진 설정 ──────────────────────────────


def test_6_duplicate_slot_numbers_are_backed_up_and_all_kept(tmp_path: Path) -> None:
    cfg = _config(filled=False)
    for sid, exe in ((1, "One.exe"), (2, "Two.exe"), (3, "Three.exe")):
        s = cfg.get_slot(sid)
        s.name = exe
        s.set_rules_for_topology(TOPO, [WindowRule(app_label=exe, exe_name=exe)])
    data = cfg.to_dict()
    data["slots"][1]["slot_id"] = 1  # 2번이 1번으로 깨짐
    data["slots"][2]["slot_id"] = 99
    path = tmp_path / "config.json"
    raw = json.dumps(data, ensure_ascii=False)
    path.write_text(raw, encoding="utf-8")

    res = load_config(path)
    assert res.backup_path and Path(res.backup_path).read_text(encoding="utf-8") == raw
    assert res.partially_recovered is True and res.save_locked is False
    assert [s.slot_id for s in res.config.slots] == list(range(1, 10))
    assert res.config.get_slot(1).name == "One.exe"
    names = {s.name for s in res.config.slots}
    assert {"One.exe", "Two.exe", "Three.exe"} <= names
    for s in res.config.slots:
        if s.name:
            assert s.rules_for_topology(TOPO)[0].exe_name == s.name
    hotkeys = [s.hotkey for s in res.config.slots if s.hotkey]
    assert len(hotkeys) == len(set(hotkeys))
    # 고친 설정은 바로 저장돼 다음 실행 때 백업이 또 쌓이지 않는다
    again = load_config(path)
    assert again.partially_recovered is False and again.backup_path == ""
    assert {s.name for s in again.config.slots} == names


def test_6_empty_duplicate_never_replaces_real_layout(tmp_path: Path) -> None:
    good = WorkspaceSlot(1, name="진짜")
    good.set_rules_for_topology(TOPO, [WindowRule(app_label="A", exe_name="A.exe")])
    data = {"slots": [WorkspaceSlot(1).to_dict(), good.to_dict()]}
    path = tmp_path / "config.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    res = load_config(path)
    assert res.config.get_slot(1).name == "진짜"


def test_6_user_is_told_about_partial_recovery() -> None:
    cfg = _config()
    load = LoadResult(config=cfg, backup_path="C:/x/config.json.bak", partially_recovered=True)
    with _controller(cfg, load) as ctrl:
        told: list[str] = []
        ctrl._notify_toast = lambda msg, is_warning=False: told.append(msg)
        ctrl.start()
        assert any("백업" in m and "살렸" in m for m in told)


def test_6_healthy_config_is_untouched(tmp_path: Path) -> None:
    path = tmp_path / "config.json"
    save_config(_config(), path)
    res = load_config(path)
    assert res.partially_recovered is False and res.backup_path == ""


# ── 7. 참고 문제 ────────────────────────────────────────


def test_7_nav_text_not_clipped_at_minimum_size() -> None:
    _app()
    st = SettingsWindow(_config(), _monitors(), get_theme("dark"))
    st.show()
    for w in (400, 450, 520, 600, 669):
        st.resize(w, 600)
        QApplication.processEvents()
        assert st.width() == w
        for btn in [*st._nav_buttons, st._pad_btn]:
            if btn.isVisible() and btn.text():
                assert btn.width() >= btn.minimumSizeHint().width(), (w, btn.text())
                assert btn.mapTo(st, btn.rect().bottomRight()).x() < w


def test_7_reopening_does_not_shift_window() -> None:
    cfg = _config()
    _app()
    seen = []
    for _ in range(4):
        st = SettingsWindow(cfg, _monitors(), get_theme("dark"))
        st.show()
        if not seen:
            st.setGeometry(120, 90, 760, 640)
        seen.append(st.geometry().getRect())
        st.close()
    assert len(set(seen[0:])) == 1


def test_7_minimized_settings_comes_back() -> None:
    cfg = _config()
    with _controller(cfg) as ctrl:
        ctrl._ensure_settings().show()
        ctrl._settings.showMinimized()
        assert ctrl._settings.isMinimized()
        ctrl.open_settings()
        assert not ctrl._settings.isMinimized() and ctrl._settings.isVisible()


def test_7_promo_only_on_exit() -> None:
    cfg = AppConfig.from_dict({"promo_mode": "on_start"})
    assert cfg.promo_mode == PROMO_MODE_ON_EXIT
    _app()
    st = SettingsWindow(cfg, _monitors(), get_theme("dark"))
    values = [st._promo_combo.itemData(i) for i in range(st._promo_combo.count())]
    assert values == ["on_exit", "off"]


# ── 8. 제목이 안 맞으면 아무 창이나 고르지 않는다 ────────────────


def _hint_rule(hint: str, order: int = 0, **kw) -> WindowRule:
    return WindowRule(app_label="Chrome", exe_name="chrome.exe", class_name="Main", title_hint=hint, order_index=order, **kw)


def test_8_single_window_is_used_even_if_title_changed() -> None:
    matched, unmatched = match_rules_to_windows([_hint_rule("메일", same_app_count=1)], [_win(1, "chrome.exe", "뉴스")], 9999)
    assert [w.hwnd for _, w in matched] == [1] and not unmatched


def test_8_several_windows_without_title_match_are_skipped() -> None:
    live = [_win(1, "chrome.exe", "뉴스"), _win(2, "chrome.exe", "지도", left=600)]
    matched, unmatched = match_rules_to_windows([_hint_rule("메일")], live, 9999)
    assert matched == [] and len(unmatched) == 1


def test_8_last_remaining_window_is_not_taken_when_several_were_saved() -> None:
    live = [_win(1, "chrome.exe", "메일"), _win(2, "chrome.exe", "지도", left=600)]
    rules = [_hint_rule("메일"), _hint_rule("일정", 1)]
    matched, unmatched = match_rules_to_windows(rules, live, 9999)
    assert {r.title_hint: w.hwnd for r, w in matched} == {"메일": 1} and len(unmatched) == 1


def test_8_session_window_wins_even_if_title_changed() -> None:
    live = [_win(1, "chrome.exe", "뉴스"), _win(2, "chrome.exe", "지도", left=600)]
    matched, _ = match_rules_to_windows([_hint_rule("메일", session_hwnd=2, session_pid=10)], live, 9999)
    assert [w.hwnd for _, w in matched] == [2]


def test_8_switch_reports_what_was_skipped_and_leaves_windows_alone() -> None:
    backend = _Backend([
        _win(1, "chrome.exe", "뉴스"), _win(2, "chrome.exe", "지도", left=600), _win(3, "note.exe", "메모"), _win(4, "etc.exe", "기타"),
    ])
    slot = WorkspaceSlot(1, name="조사")
    slot.set_rules_for_topology(TOPO, [
        _hint_rule("메일", launch_policy=LAUNCH_POLICY_AUTO_LAUNCH),
        WindowRule(app_label="메모", exe_name="note.exe", rect=NormRect(0, 0, 1, 1)),
    ])
    launched: list = []
    sw = WorkspaceSwitcher(backend, popen_factory=lambda *a, **k: launched.append(a), sleep_fn=lambda _s: None, is_elevated_fn=lambda: False)
    report = sw.switch_slot(slot, AppConfig(minimize_others_on_switch=True))
    assert backend.moved == [3]
    assert launched == []  # 이미 열려 있는 앱을 또 켜지 않는다
    assert backend.minimized == [4]  # 건너뛴 앱의 창은 그대로 둔다
    assert report.skipped_ambiguous_count == 1
    issue = report.issues[0]
    assert issue.toast_only and "Chrome" in issue.reason_title and "2개" in issue.reason_title
    assert "건너뜀" in report.summary_text() and "실패" not in report.summary_text()
