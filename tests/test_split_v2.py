"""오너 실사용 피드백 4건(2026-12-18): 접은 패드 · 저장한 작업공간 지우기/이름/덮어쓰기 · 미리보기에서 모니터 옮기기 · 한 모니터 안 칸 배치.

실제 창, 마우스, 모니터를 건드리지 않는다 (offscreen Qt + 모의 창 목록).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QDialog, QMenu

from app.models import (
    PAD_CHIP_HEIGHT,
    PAD_CHIP_MARGIN,
    PAD_CHIP_WIDTH,
    PAD_MODE_POPUP,
    AppConfig,
    LiveWindow,
    MonitorInfo,
    NormRect,
    PixelRect,
    WindowRule,
    default_snap_templates,
)
from app.placement import (
    Placement,
    apply_placements,
    free_drop_rect,
    menu_zones,
    nearest_monitor_slot,
    zone_index_at,
    zones_for_template,
)
from app.storage import load_config, save_config
from app.ui.capture_dialog import CaptureDialog
from app.ui.pad import PadSlotButton, VirtualPadWindow
from app.ui.pad_layout import (
    expand_from_chip,
    pick_work_area,
    rect_touches_any,
    snap_to_nearest_edge,
)
from app.ui.theme import get_theme

TOPO = "1모니터"
LEFT = Qt.MouseButton.LeftButton
NOMOD = Qt.KeyboardModifier.NoModifier
ROOT = Path(__file__).resolve().parent.parent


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


def _cfg(filled: bool = True) -> AppConfig:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    if filled:
        cfg.get_slot(1).name = "편집"
        cfg.get_slot(1).set_rules_for_topology(TOPO, [WindowRule(app_label="A", exe_name="A.exe")])
    return cfg


def _pad(cfg: AppConfig | None = None, theme: str = "light") -> VirtualPadWindow:
    _app()
    pad = VirtualPadWindow(cfg or _cfg(), get_theme(theme), TOPO)
    pad.move(200, 150)
    pad.show()
    return pad


@contextmanager
def _menu_exec(handler):
    """QMenu.exec 를 모의로 바꾼다 (실제 메뉴가 뜨면 이벤트 루프가 멈춘다). handler(menu) 가 대신 불린다.

    Shiboken 의 QMenu 는 클래스 속성을 바꿔도 안 먹으므로, 코드가 쓰는 QMenu 이름을 하위 클래스로 바꾼다.
    """

    class _M(QMenu):
        def exec(self, *_a, **_k):  # noqa: A003 - Qt 이름
            return handler(self)

    with patch("app.ui.pad.QMenu", _M), patch("app.ui.capture_dialog.QMenu", _M):
        yield


def _screen_area() -> tuple[int, int, int, int]:
    g = QGuiApplication.primaryScreen().availableGeometry()
    return g.left(), g.top(), g.width(), g.height()


# ───────────────────────── 1. 접은 패드: 자리 계산 (Qt 없음) ─────────────────────────

AREA = (0, 0, 1920, 1040)  # 모니터 1 작업 영역 (작업 표시줄 제외)
W, H, M = PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT, PAD_CHIP_MARGIN


@pytest.mark.parametrize(
    "start, expected",
    [
        ((1000, 600), (1000, 1040 - H - M)),  # 아래 변이 가장 가깝다 → 아래에 붙고 가로 위치는 그대로
        ((1000, 20), (1000, M)),  # 위 변
        ((10, 400), (M, 400)),  # 왼쪽 변
        ((1900, 400), (1920 - W - M, 400)),  # 오른쪽 변
        ((10, 10), (M, M)),  # 모서리: 두 변 다 붙는다
        ((5000, 5000), (1920 - W - M, 1040 - H - M)),  # 영역 밖에서 놓아도 안으로
    ],
)
def test_chip_snaps_to_nearest_edge(start, expected) -> None:
    assert snap_to_nearest_edge(start[0], start[1], W, H, AREA, M) == expected


def test_chip_snap_always_inside_and_touching_an_edge() -> None:
    for x in range(-200, 2200, 97):
        for y in range(-200, 1300, 89):
            sx, sy = snap_to_nearest_edge(x, y, W, H, AREA, M)
            assert 0 <= sx and sx + W <= 1920 and 0 <= sy and sy + H <= 1040
            assert sx == M or sx + W == 1920 - M or sy == M or sy + H == 1040 - M


def test_pick_work_area_handles_negative_coordinates_and_removed_monitor() -> None:
    left = (-1920, 0, 1920, 1040)
    main = (0, 0, 1920, 1040)
    right_up = (1920, -300, 1280, 1000)
    areas = [left, main, right_up]
    assert pick_work_area(-5, 10, areas) == left
    assert pick_work_area(100, 100, areas) == main
    assert pick_work_area(2000, -100, areas) == right_up
    assert pick_work_area(5000, 100, areas) == right_up  # 어디에도 없으면 가장 가까운 영역
    assert pick_work_area(1, 1, []) is None


def test_expand_from_chip_stays_on_screen_and_at_the_edge() -> None:
    # 오른쪽 아래 구석에 붙은 알약을 펼치면 패드도 그 구석에 붙는다 (화면 밖으로 안 나간다)
    chip_x, chip_y = 1920 - W - M, 1040 - H - M
    x, y = expand_from_chip(chip_x, chip_y, W, H, 406, 441, AREA)
    assert (x + 406, y + 441) == (1920, 1040)
    # 가운데에 있으면 알약 중심에 맞춘다
    x, y = expand_from_chip(900, 500, W, H, 400, 400, AREA)
    assert (x + 200, y + 200) == (900 + W // 2, 500 + H // 2)


def test_saved_chip_position_is_trusted_only_when_visible() -> None:
    areas = [AREA]
    assert rect_touches_any(1800, 900, W, H, areas)
    assert not rect_touches_any(3000, 900, W, H, areas)  # 모니터가 빠져 밖에 남은 자리
    assert not rect_touches_any(-500, -500, W, H, areas)


# ───────────────────────── 1. 접은 패드: 창 동작 ─────────────────────────


def test_collapse_makes_fixed_size_chip_and_expand_restores_size() -> None:
    pad = _pad()
    pad.resize(420, 460)
    got: list = []
    pad.collapsed_changed.connect(lambda v: got.append(("collapsed", v)))
    pad.mini_position_changed.connect(lambda x, y: got.append(("mini", x, y)))
    pad.collapse()
    assert pad.is_collapsed() and (pad.width(), pad.height()) == (PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT)
    assert pad._chip.isVisible() and not pad._key_area.isVisible()
    # 어떤 방법으로도 알약 크기가 달라지지 않는다 (잘림의 뿌리)
    pad.resize(900, 900)
    assert (pad.width(), pad.height()) == (PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT)
    ax, ay, aw, ah = _screen_area()
    assert got[0] == ("collapsed", True) and got[1][0] == "mini"
    assert ax <= pad.x() and pad.x() + PAD_CHIP_WIDTH <= ax + aw
    assert ay <= pad.y() and pad.y() + PAD_CHIP_HEIGHT <= ay + ah
    pad.expand()
    assert not pad.is_collapsed() and (pad.width(), pad.height()) == (420, 460)
    assert pad._key_area.isVisible() and not pad._chip.isVisible()
    assert ("collapsed", False) in got


def test_collapsed_chip_sits_at_a_screen_edge_and_expand_stays_on_screen() -> None:
    pad = _pad()
    pad.collapse()
    ax, ay, aw, ah = _screen_area()
    touches = (
        pad.x() == ax + PAD_CHIP_MARGIN
        or pad.x() + PAD_CHIP_WIDTH == ax + aw - PAD_CHIP_MARGIN
        or pad.y() == ay + PAD_CHIP_MARGIN
        or pad.y() + PAD_CHIP_HEIGHT == ay + ah - PAD_CHIP_MARGIN
    )
    assert touches
    pad.expand()
    assert ax <= pad.x() and pad.x() + pad.width() <= ax + aw
    assert ay <= pad.y() and pad.y() + pad.height() <= ay + ah


def test_dragging_the_chip_snaps_to_edge_and_remembers_position_not_pad_position() -> None:
    pad = _pad()
    pad.collapse()
    ax, ay, aw, ah = _screen_area()
    minis: list = []
    poss: list = []
    pad.mini_position_changed.connect(lambda x, y: minis.append((x, y)))
    pad.position_changed.connect(lambda x, y: poss.append((x, y)))
    pad.begin_move(QPoint(pad.x() + 20, pad.y() + 20))
    pad.continue_drag(QPoint(ax + aw // 2, ay + ah // 2 + 40))  # 화면 한가운데쯤에 놓는다
    pad.end_drag()
    assert poss == []  # 펼친 패드의 위치(pad_position)는 건드리지 않는다
    assert len(minis) == 1
    x, y = minis[0]
    assert (pad.x(), pad.y()) == (x, y)
    assert (
        x == ax + PAD_CHIP_MARGIN
        or x + PAD_CHIP_WIDTH == ax + aw - PAD_CHIP_MARGIN
        or y == ay + PAD_CHIP_MARGIN
        or y + PAD_CHIP_HEIGHT == ay + ah - PAD_CHIP_MARGIN
    )


def test_chip_click_expands_but_drag_does_not() -> None:
    pad = _pad()
    pad.collapse()
    QTest.mouseClick(pad._chip, LEFT, NOMOD, QPoint(30, 20))
    assert not pad.is_collapsed()
    pad.collapse()
    QTest.mousePress(pad._chip, LEFT, NOMOD, QPoint(30, 20))
    QTest.mouseMove(pad._chip, QPoint(80, 20))
    QTest.mouseRelease(pad._chip, LEFT, NOMOD, QPoint(80, 20))
    assert pad.is_collapsed()


def test_chip_has_no_resize_edges_and_menu_offers_expand() -> None:
    pad = _pad()
    pad.collapse()
    assert pad._hit_edges(QPoint(1, 1)) == 0 and not pad.begin_resize_at(QPoint(1, 1), QPoint(5, 5))
    menu = QMenu()
    pad.add_pad_actions(menu)
    texts = [a.text() for a in menu.actions() if a.text()]
    assert texts[0] == "패드 펼치기" and "작게 접기" not in texts
    menu.actions()[0].trigger()
    assert not pad.is_collapsed()


def test_pad_menu_has_collapse_instead_of_os_minimize() -> None:
    pad = _pad()
    menu = QMenu()
    pad.add_pad_actions(menu)
    texts = [a.text() for a in menu.actions()]
    assert "최소화" not in texts and "작게 접기" in texts
    next(a for a in menu.actions() if a.text() == "작게 접기").trigger()
    assert pad.is_collapsed() and not pad.isMinimized()


def test_os_minimize_is_turned_into_the_chip_never_a_clipped_stub() -> None:
    pad = _pad()
    pad.showMinimized()
    QTest.qWait(30)
    assert pad.is_collapsed() and not pad.isMinimized() and pad.isVisible()
    assert (pad.width(), pad.height()) == (PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT)


def test_collapsed_chip_does_not_vanish_when_pad_loses_focus_in_popup_mode() -> None:
    cfg = _cfg()
    cfg.pad_mode = PAD_MODE_POPUP
    pad = _pad(cfg)
    pad.collapse()
    pad.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert pad.isVisible()
    pad.expand()
    pad.changeEvent(QEvent(QEvent.Type.ActivationChange))
    assert not pad.isVisible()  # 펼친 팝업 패드는 예전처럼 숨는다


def test_chip_off_screen_after_monitor_removal_is_brought_back() -> None:
    pad = _pad()
    pad.collapse()
    pad.move(9000, 9000)
    moved = pad.ensure_chip_visible()
    ax, ay, aw, ah = _screen_area()
    assert moved is not None and ax <= pad.x() < ax + aw and ay <= pad.y() < ay + ah
    assert pad.ensure_chip_visible() is None  # 이미 보이면 가만히 둔다


def test_collapse_restores_saved_position_when_still_visible() -> None:
    pad = _pad()
    ax, ay, aw, ah = _screen_area()
    want = QPoint(ax + aw - PAD_CHIP_WIDTH - PAD_CHIP_MARGIN, ay + 200)
    pad.collapse(want, notify=False)
    assert (pad.x(), pad.y()) == (want.x(), want.y())


@pytest.mark.parametrize("scale", ["1", "1.25", "1.5"])
def test_chip_is_not_clipped_at_100_125_150_percent_scale(scale) -> None:
    """배율은 프로세스를 시작할 때만 정해지므로 배율마다 따로 실행해 그려 본다."""
    env = dict(os.environ, QT_SCALE_FACTOR=scale, QT_QPA_PLATFORM="offscreen")
    done = subprocess.run(
        [sys.executable, "-X", "utf8", str(ROOT / "tests" / "_chip_probe.py")],
        env=env, capture_output=True, text=True, timeout=120, cwd=str(ROOT),
    )
    assert done.returncode == 0, done.stderr[-800:]
    result = json.loads(done.stdout.strip().splitlines()[-1])
    for theme_name, r in result.items():
        dpr = r["dpr"]
        assert abs(dpr - float(scale)) < 1e-6, (theme_name, dpr)
        assert r["size"] == r["expected"], (theme_name, r)
        assert r["logical"] == [PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT]
        assert r["mids_ok"], r["mids"]  # 네 변의 테두리가 다 그려졌다 = 위아래가 잘리지 않았다
        assert r["corner_alpha"] == 0  # 모서리는 둥글게 비어 있다
        x0, y0, x1, y1 = r["content_box"]
        w, h = r["size"]
        margin = 5 * dpr
        assert x0 >= margin and y0 >= margin and w - 1 - x1 >= margin and h - 1 - y1 >= margin, r


# ───────────────────────── 1. 접은 상태 저장 → 완전 종료 → 다시 실행 ─────────────────────────


class _Session:
    """설정 파일을 임시 폴더에 두고 컨트롤러를 켰다 끈다 (전역 단축키·업데이트·실제 창 조작 없음)."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def __enter__(self):
        from main import SsakWindowSplitController

        loaded = load_config(self.path)
        self._patches = [
            patch("main.Win32Backend"),
            patch("main.load_config", return_value=loaded),
            patch("main.save_config", side_effect=lambda c: save_config(c, self.path)),
            patch("main.check_for_update"),
            patch("app.hotkeys.GlobalHotkeyManager.reload", return_value=[]),
            patch("main.MagneticSnapController.start"),
            patch("main.AutoPlaceWatcher.start"),
        ]
        started = [p.start() for p in self._patches]
        backend = started[0].return_value
        backend.get_own_pid.return_value = 9999
        backend.enumerate_monitors.return_value = [
            MonitorInfo(0, "\\\\.\\DISPLAY1", True, PixelRect(0, 0, 800, 560), PixelRect(0, 0, 800, 600))
        ]
        backend.enumerate_windows.return_value = []
        self.ctrl = SsakWindowSplitController(_app(), start_minimized=True)
        self.ctrl._topo = TOPO
        return self.ctrl

    def __exit__(self, *exc) -> None:
        self.ctrl._quitting = True
        self.ctrl.cleanup_resources()
        if self.ctrl._settings is not None:
            self.ctrl._settings._geometry_save_timer.stop()
        for p in self._patches:
            p.stop()


def test_collapsed_state_and_chip_position_survive_full_restart(tmp_path) -> None:
    cfg_path = tmp_path / "config.json"
    first = AppConfig()
    first.ensure_nine_slots()
    first.pad_size = [420, 460]
    save_config(first, cfg_path)

    with _Session(cfg_path) as ctrl:
        ctrl._pad.show()
        ctrl._pad.resize(420, 460)
        menu = QMenu()
        ctrl._pad.add_pad_actions(menu)
        next(a for a in menu.actions() if a.text() == "작게 접기").trigger()
        ax, ay, aw, ah = _screen_area()
        ctrl._pad.begin_move(QPoint(ctrl._pad.x() + 5, ctrl._pad.y() + 5))
        ctrl._pad.continue_drag(QPoint(ax + aw - 10, ay + 120))
        ctrl._pad.end_drag()
        chip_pos = [ctrl._pad.x(), ctrl._pad.y()]
        assert ctrl._config.pad_collapsed is True and ctrl._config.pad_mini_position == chip_pos

    on_disk = json.loads(cfg_path.read_text(encoding="utf-8"))
    assert on_disk["pad_collapsed"] is True and on_disk["pad_mini_position"] == chip_pos
    assert on_disk["pad_size"] == [420, 460]  # 알약이 펼친 크기를 덮어쓰지 않는다

    with _Session(cfg_path) as ctrl2:  # 완전 종료 후 재실행
        assert ctrl2._pad.is_collapsed()
        assert [ctrl2._pad.x(), ctrl2._pad.y()] == chip_pos
        ctrl2.show_pad(expand=False)  # 시작할 때는 알약 그대로
        assert ctrl2._pad.is_collapsed() and ctrl2._pad.isVisible()
        ctrl2.toggle_pad()  # 단축키/트레이: 접힌 것은 펼친다
        assert not ctrl2._pad.is_collapsed() and (ctrl2._pad.width(), ctrl2._pad.height()) == (420, 460)

    assert json.loads(cfg_path.read_text(encoding="utf-8"))["pad_collapsed"] is False


def test_reset_pad_position_unfolds_a_collapsed_pad(tmp_path) -> None:
    with _Session(tmp_path / "c.json") as ctrl:
        ctrl._pad.show()
        ctrl._pad.collapse()
        ctrl.reset_pad_position()
        assert not ctrl._pad.is_collapsed() and ctrl._pad.isVisible()


# ───────────────────────── 2. 저장한 작업공간 지우기 · 이름 · 덮어쓰기 ─────────────────────────


def _capture_menu(btn: PadSlotButton) -> list[QMenu]:
    """context menu 를 열지 않고 (모의 exec) 만들어진 메뉴를 돌려준다."""
    seen: list[QMenu] = []
    with _menu_exec(lambda m: seen.append(m)):
        btn._open_context_menu(QPoint(3, 3))
    return seen


def test_filled_slot_menu_has_rename_overwrite_clear_and_each_emits() -> None:
    pad = _pad()
    btn = pad._buttons[0]
    got: list = []
    pad.slot_rename_requested.connect(lambda i: got.append(("rename", i)))
    pad.slot_capture_requested.connect(lambda i: got.append(("capture", i)))
    pad.slot_clear_requested.connect(lambda i: got.append(("clear", i)))

    def fake_exec(menu):
        by = {a.text().split("  ")[0]: a for a in menu.actions() if a.text()}
        assert {"이름 바꾸기…", "현재 화면으로 덮어쓰기…", "비우기 (빈 공간으로)…", "지금 전환"} <= set(by)
        for key in ("이름 바꾸기…", "현재 화면으로 덮어쓰기…", "비우기 (빈 공간으로)…"):
            by[key].trigger()

    with _menu_exec(fake_exec):
        btn._open_context_menu(QPoint(3, 3))
    assert got == [("rename", 1), ("capture", 1), ("clear", 1)]


def test_empty_slot_menu_has_no_rename_or_clear() -> None:
    pad = _pad()
    menus = _capture_menu(pad._buttons[4])
    texts = " ".join(a.text() for a in menus[0].actions())
    assert "현재 화면 저장" in texts and "이름 바꾸기" not in texts and "비우기" not in texts


def test_slot_keyboard_shortcuts_f2_and_delete_only_on_filled_slots() -> None:
    pad = _pad()
    got: list = []
    pad.slot_rename_requested.connect(lambda i: got.append(("rename", i)))
    pad.slot_clear_requested.connect(lambda i: got.append(("clear", i)))
    QTest.keyClick(pad._buttons[0], Qt.Key.Key_F2)
    QTest.keyClick(pad._buttons[0], Qt.Key.Key_Delete)
    QTest.keyClick(pad._buttons[4], Qt.Key.Key_F2)
    QTest.keyClick(pad._buttons[4], Qt.Key.Key_Delete)
    assert got == [("rename", 1), ("clear", 1)]


def test_long_press_opens_menu_and_does_not_also_switch_or_save() -> None:
    pad = _pad()
    btn = pad._buttons[0]
    btn._long_press.setInterval(40)  # 시험이 빨리 끝나게
    events: list = []
    pad.slot_switch_requested.connect(lambda i: events.append(("switch", i)))
    pad.slot_capture_requested.connect(lambda i: events.append(("capture", i)))
    opened: list = []
    with _menu_exec(lambda m: opened.append(m)):
        QTest.mousePress(btn, LEFT, NOMOD, QPoint(20, 20))
        QTest.qWait(120)
        QTest.mouseRelease(btn, LEFT, NOMOD, QPoint(20, 20))
    assert len(opened) == 1 and events == []
    assert not btn.isDown()


def test_short_click_still_switches_and_never_opens_menu() -> None:
    pad = _pad()
    btn = pad._buttons[0]
    events: list = []
    pad.slot_switch_requested.connect(lambda i: events.append(i))
    opened: list = []
    with _menu_exec(lambda m: opened.append(m)):
        QTest.mouseClick(btn, LEFT, NOMOD, QPoint(20, 20))
        QTest.qWait(btn._long_press.interval() + 80)  # 타이머가 남아 있다면 지금 터진다
    assert events == [1] and opened == []


def test_dragging_a_slot_does_not_open_the_long_press_menu() -> None:
    pad = _pad()
    btn = pad._buttons[0]
    btn._long_press.setInterval(40)
    opened: list = []
    with _menu_exec(lambda m: opened.append(m)):
        QTest.mousePress(btn, LEFT, NOMOD, QPoint(20, 20))
        QTest.mouseMove(btn, QPoint(60, 60))
        QTest.qWait(120)
        QTest.mouseRelease(btn, LEFT, NOMOD, QPoint(60, 60))
    assert opened == []


def test_tooltip_tells_how_to_reach_the_menu() -> None:
    pad = _pad()
    assert "길게" in pad._buttons[0].toolTip() and "오른쪽 클릭" in pad._buttons[0].toolTip()


def test_rename_slot_through_controller_persists_and_empty_name_resets(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_cfg(), path)
    with _Session(path) as ctrl:
        slot = ctrl._config.get_slot(1)
        with patch("main.TextPromptDialog") as prompt:
            inst = prompt.return_value
            inst.exec.return_value = QDialog.DialogCode.Accepted
            inst.text.return_value = "영상 편집"
            ctrl._rename_slot(1)
            assert slot.name == "영상 편집"
            inst.exec.return_value = QDialog.DialogCode.Rejected
            inst.text.return_value = "버려질 이름"
            ctrl._rename_slot(1)
            assert slot.name == "영상 편집"  # 취소하면 그대로
            inst.exec.return_value = QDialog.DialogCode.Accepted
            inst.text.return_value = ""
            ctrl._rename_slot(1)
            assert slot.name == ""
            inst.text.return_value = "다시 이름"
            ctrl._rename_slot(1)
    assert load_config(path).config.get_slot(1).name == "다시 이름"  # 완전 종료 후에도 유지


def test_clear_slot_asks_first_and_cancel_keeps_everything(tmp_path) -> None:
    path = tmp_path / "c.json"
    save_config(_cfg(), path)
    with _Session(path) as ctrl:
        slot = ctrl._config.get_slot(1)
        with patch("main.ConfirmDialog") as confirm:
            confirm.return_value.exec.return_value = QDialog.DialogCode.Rejected
            ctrl._confirm_clear_slot(1)
            assert confirm.called and slot.active_rule_count(TOPO) == 1  # 물어봤고, 취소하면 그대로
            confirm.return_value.exec.return_value = QDialog.DialogCode.Accepted
            confirm.return_value.alternative_chosen = False
            ctrl._confirm_clear_slot(1)
            assert slot.active_rule_count(TOPO) == 0 and slot.name == ""
    reloaded = load_config(path).config.get_slot(1)
    assert reloaded.active_rule_count(TOPO) == 0 and reloaded.name == ""  # 재실행 후에도 비어 있다


# ───────────────────────── 3·4. 저장 창: 다른 모니터로 옮기기 · 칸 배치 ─────────────────────────


def test_placement_zones_and_menu() -> None:
    tpls = default_snap_templates()
    assert zones_for_template(tpls, "") == [] and zones_for_template(tpls, "nope") == []
    assert [label for label, _ in zones_for_template(tpls, "split_2")] == ["왼쪽 절반", "오른쪽 절반"]
    assert len(zones_for_template(tpls, "split_4")) == 4
    free = [label for label, _ in menu_zones(tpls, "")]
    assert free[0] == "전체 화면" and "왼쪽 절반" in free and "왼쪽 위" in free
    assert [label for label, _ in menu_zones(tpls, "split_3")] == ["전체 화면", "왼쪽", "가운데", "오른쪽"]
    rects = [(r.x, r.y, r.w, r.h) for _, r in menu_zones(tpls, "")]
    assert len(set(rects)) == len(rects)  # 같은 칸이 두 번 나오지 않는다


def test_zone_index_and_free_drop() -> None:
    quad = [z for _, z in zones_for_template(default_snap_templates(), "split_4")]
    assert zone_index_at(quad, 0.1, 0.1) == 0 and zone_index_at(quad, 0.9, 0.1) == 1
    assert zone_index_at(quad, 0.1, 0.9) == 2 and zone_index_at(quad, 0.9, 0.9) == 3
    assert zone_index_at(quad, 0.5, 0.5) in range(4)
    assert zone_index_at([], 0.5, 0.5) == -1
    r = free_drop_rect(NormRect(0.1, 0.1, 0.4, 0.5), 0.95, 0.95)
    assert r.x + r.w <= 1.0 + 1e-9 and r.y + r.h <= 1.0 + 1e-9 and (r.w, r.h) == (0.4, 0.5)


def test_nearest_monitor_slot_across_three_monitors() -> None:
    boxes = [(0, 0.0, 0.0, 100.0, 60.0), (1, 110.0, 0.0, 100.0, 60.0), (2, 220.0, 0.0, 40.0, 100.0)]
    assert nearest_monitor_slot(boxes, 160.0, 30.0) == (1, 0.5, 0.5)
    mon, nx, ny = nearest_monitor_slot(boxes, 400.0, 500.0)  # 밖에서 놓으면 가장 가까운 모니터 모서리
    assert mon == 2 and (nx, ny) == (1.0, 1.0)


def _mons(n: int = 3) -> list[MonitorInfo]:
    rows = [
        (0, "\\\\.\\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080)),
        (1, "\\\\.\\DISPLAY2", False, PixelRect(1920, 0, 3840, 1040), PixelRect(1920, 0, 3840, 1080)),
        (2, "\\\\.\\DISPLAY3", False, PixelRect(3840, -400, 4560, 1040), PixelRect(3840, -400, 4560, 1080)),
    ]
    return [MonitorInfo(*r) for r in rows[:n]]


def _win(hwnd: int, exe: str, left: int = 100, top: int = 100, w: int = 800, h: int = 500) -> LiveWindow:
    r = PixelRect(left, top, left + w, top + h)
    return LiveWindow(hwnd, 100 + hwnd, exe, f"C:\\Apps\\{exe}", "Main", f"{exe} 창", r, r, 0)


def _dialog(monitors: list[MonitorInfo] | None = None, windows: list[LiveWindow] | None = None) -> CaptureDialog:
    _app()
    mons = monitors or _mons(3)
    wins = windows if windows is not None else [_win(1, "chrome.exe"), _win(2, "ego.exe", 500, 300)]
    dlg = CaptureDialog(
        config=_cfg(filled=False), monitors=mons, windows_provider=lambda _tools: list(wins),
        theme=get_theme("light"), initial_slot_id=2, own_pid=9999,
    )
    dlg.resize(760, 720)
    dlg.show()
    QTest.qWait(10)
    dlg._preview.grab()  # 그려야 창 상자 위치가 정해진다
    return dlg


def _drag(canvas, start: QPointF, end: QPointF) -> None:
    QTest.mousePress(canvas, LEFT, NOMOD, start.toPoint())
    QTest.mouseMove(canvas, ((start + end) / 2).toPoint())
    QTest.mouseMove(canvas, end.toPoint())
    QTest.mouseRelease(canvas, LEFT, NOMOD, end.toPoint())
    canvas.grab()


def _inner(canvas, monitor: int):
    return dict(canvas._inners)[monitor]


def _rule_for(dlg: CaptureDialog, hwnd: int) -> WindowRule:
    dlg._on_save()
    return next(r for r in dlg.result_rules if r.session_hwnd == hwnd)


def test_dialog_at_smallest_size_does_not_overlap_rows() -> None:
    """'칸 나누기' 줄을 넣은 뒤에도 가장 작게 줄인 창에서 위젯이 서로 겹치지 않는다 (줄이 늘면 최소 높이도 는다)."""
    wins = [_win(i, f"a{i}.exe", 10 * i) for i in range(1, 8)]
    dlg = _dialog(windows=wins)
    dlg.resize(100, 100)  # 줄일 수 있는 만큼 줄인다
    QTest.qWait(10)
    assert dlg.height() >= dlg.layout().minimumSize().height()
    assert dlg.width() >= dlg.layout().minimumSize().width()
    assert dlg._preview.height() >= dlg._preview.minimumHeight() and dlg._scroll.height() >= dlg._scroll.minimumHeight()


def test_save_without_touching_preview_keeps_captured_position() -> None:
    dlg = _dialog()
    r = _rule_for(dlg, 1)
    assert r.monitor_index == 0 and r.rect.w == pytest.approx(800 / 1920, abs=1e-3)


def test_drag_window_in_preview_to_another_monitor_changes_saved_monitor() -> None:
    dlg = _dialog()
    canvas = dlg._preview
    box = dict(canvas._boxes)[0]  # chrome (규칙 0번)은 모니터 1
    _drag(canvas, box.center(), _inner(canvas, 1).center())
    placed = dlg._placements[1]
    assert placed.monitor_index == 1
    # 크기는 그대로, 놓은 곳 중심에 맞는다
    assert placed.rect.w == pytest.approx(800 / 1920, abs=1e-3)
    assert placed.rect.h == pytest.approx(500 / 1040, abs=1e-3)
    assert placed.rect.x + placed.rect.w / 2 == pytest.approx(0.5, abs=0.06)
    rule = _rule_for(dlg, 1)
    assert rule.monitor_index == 1 and rule.monitor_device == "\\\\.\\DISPLAY2"
    assert _rule_for(dlg, 2).monitor_index == 0  # 건드리지 않은 창은 그대로


def test_drag_to_third_monitor_and_back() -> None:
    dlg = _dialog()
    canvas = dlg._preview
    _drag(canvas, dict(canvas._boxes)[0].center(), _inner(canvas, 2).center())
    assert dlg._placements[1].monitor_index == 2
    _drag(canvas, dict(canvas._boxes)[0].center(), _inner(canvas, 0).center())
    assert dlg._placements[1].monitor_index == 0


def test_tiny_movement_is_a_click_not_a_drag() -> None:
    dlg = _dialog()
    canvas = dlg._preview
    c = dict(canvas._boxes)[0].center()
    QTest.mouseClick(canvas, LEFT, NOMOD, c.toPoint())
    assert dlg._placements == {} and canvas._picked == 0


def test_zone_template_draws_zones_and_drop_snaps_into_right_half() -> None:
    dlg = _dialog()
    canvas = dlg._preview
    assert canvas._zones == []
    dlg._zone_combo.setCurrentIndex(dlg._zone_combo.findData("split_2"))
    assert len(canvas._zones) == 2  # 칸이 미리보기에 보인다
    canvas.grab()
    inner = _inner(canvas, 0)
    drop_at = QPointF(inner.x() + inner.width() * 0.85, inner.y() + inner.height() * 0.4)
    _drag(canvas, dict(canvas._boxes)[0].center(), drop_at)
    placed = dlg._placements[1]
    assert placed.monitor_index == 0 and placed.zone_label == "오른쪽 절반"
    assert (placed.rect.x, placed.rect.y, placed.rect.w, placed.rect.h) == (0.5, 0.0, 0.5, 1.0)
    rule = _rule_for(dlg, 1)
    assert (rule.rect.x, rule.rect.w, rule.show_state) == (0.5, 0.5, "normal")


def test_four_way_corners_on_second_monitor() -> None:
    dlg = _dialog()
    canvas = dlg._preview
    dlg._zone_combo.setCurrentIndex(dlg._zone_combo.findData("split_4"))
    canvas.grab()
    inner = _inner(canvas, 1)
    want = {(0.1, 0.1): "왼쪽 위", (0.9, 0.1): "오른쪽 위", (0.1, 0.9): "왼쪽 아래", (0.9, 0.9): "오른쪽 아래"}
    for (fx, fy), label in want.items():
        _drag(canvas, dict(canvas._boxes)[0].center(),
              QPointF(inner.x() + inner.width() * fx, inner.y() + inner.height() * fy))
        placed = dlg._placements[1]
        assert (placed.monitor_index, placed.zone_label) == (1, label)
        assert placed.rect.w == 0.5 and placed.rect.h == 0.5


def test_row_menu_picks_monitor_and_zone_without_dragging() -> None:
    dlg = _dialog()
    dlg._zone_combo.setCurrentIndex(dlg._zone_combo.findData("split_3"))
    win = next(w for _c, w in dlg._row_checks if w.hwnd == 2)
    chosen: list[str] = []

    def fake_exec(menu):
        monitors = {a.text(): a.menu() for a in menu.actions() if a.menu() is not None}
        assert list(monitors)[0].startswith("모니터 1") and len(monitors) == 3
        sub = next(m for t, m in monitors.items() if t.startswith("모니터 3"))
        assert [a.text() for a in sub.actions()] == ["전체 화면", "왼쪽", "가운데", "오른쪽"]
        next(a for a in sub.actions() if a.text() == "가운데").trigger()
        chosen.append("ok")

    with _menu_exec(fake_exec):
        dlg._open_place_menu(win, dlg._row_pos[2])
    assert chosen == ["ok"]
    assert dlg._placements[2].monitor_index == 2 and dlg._placements[2].zone_label == "가운데"
    assert dlg._row_pos[2].toolTip().startswith("모니터 3 · 가운데")
    assert _rule_for(dlg, 2).monitor_index == 2


def test_reset_window_returns_to_captured_position() -> None:
    dlg = _dialog()
    win = next(w for _c, w in dlg._row_checks if w.hwnd == 1)
    dlg._place_window(win, 1, NormRect(0, 0, 0.5, 1))
    assert _rule_for(dlg, 1).monitor_index == 1
    dlg._reset_window(win)
    assert 1 not in dlg._placements
    assert _rule_for(dlg, 1).monitor_index == 0


def test_placing_an_unchecked_window_checks_it_and_survives_refresh() -> None:
    dlg = _dialog()
    chk, win = next((c, w) for c, w in dlg._row_checks if w.hwnd == 2)
    chk.setChecked(False)
    dlg._place_window(win, 1, NormRect(0.5, 0, 0.5, 1), "오른쪽 절반")
    assert next(c for c, w in dlg._row_checks if w.hwnd == 2).isChecked()
    dlg._reload_windows()  # 새로고침해도 자리가 남는다
    assert dlg._placements[2].monitor_index == 1
    assert _rule_for(dlg, 2).monitor_index == 1


def test_placement_of_a_window_that_disappeared_is_dropped() -> None:
    wins = [_win(1, "chrome.exe"), _win(2, "ego.exe", 500, 300)]
    dlg = _dialog(windows=wins)
    win = next(w for _c, w in dlg._row_checks if w.hwnd == 2)
    dlg._place_window(win, 1, NormRect(0, 0, 0.5, 1))
    wins.pop()  # 창 2가 닫혔다
    dlg._reload_windows()
    assert 2 not in dlg._placements


def test_escape_while_dragging_cancels_the_drop() -> None:
    dlg = _dialog()
    canvas = dlg._preview
    box = dict(canvas._boxes)[0]
    end = _inner(canvas, 1).center().toPoint()
    QTest.mousePress(canvas, LEFT, NOMOD, box.center().toPoint())
    QTest.mouseMove(canvas, end)
    assert canvas.is_dragging()
    QTest.keyClick(canvas, Qt.Key.Key_Escape)
    QTest.mouseRelease(canvas, LEFT, NOMOD, end)
    assert not canvas.is_dragging() and dlg._placements == {}


def test_placement_is_saved_and_kept_after_restart(tmp_path) -> None:
    dlg = _dialog()
    canvas = dlg._preview
    dlg._zone_combo.setCurrentIndex(dlg._zone_combo.findData("split_2"))
    canvas.grab()
    inner = _inner(canvas, 1)
    _drag(canvas, dict(canvas._boxes)[0].center(),
          QPointF(inner.x() + inner.width() * 0.2, inner.y() + inner.height() * 0.5))
    dlg._on_save()
    cfg = _cfg(filled=False)
    cfg.get_slot(2).name = dlg.result_slot_name
    cfg.get_slot(2).set_rules_for_topology("3모니터", dlg.result_rules)
    path = tmp_path / "c.json"
    save_config(cfg, path)
    back = load_config(path).config.get_slot(2).rules_for_topology("3모니터")
    chrome = next(r for r in back if r.exe_name == "chrome.exe")
    assert (chrome.monitor_index, chrome.monitor_device) == (1, "\\\\.\\DISPLAY2")
    assert (chrome.rect.x, chrome.rect.y, chrome.rect.w, chrome.rect.h) == (0.0, 0.0, 0.5, 1.0)


def test_apply_placements_ignores_missing_monitor() -> None:
    win = _win(1, "a.exe")
    rule = WindowRule(app_label="a", exe_name="a.exe", monitor_index=0, rect=NormRect(0.2, 0.2, 0.3, 0.3))
    apply_placements([rule], [win], {1: Placement(7, NormRect(0, 0, 1, 1))}, _mons(2))
    assert rule.monitor_index == 0 and rule.rect.x == 0.2  # 사라진 모니터로는 옮기지 않는다
    apply_placements([rule], [win], {1: Placement(1, NormRect(0, 0, 0.5, 1))}, _mons(2))
    assert rule.monitor_index == 1 and rule.rect.w == 0.5


def test_single_monitor_still_supports_zones_and_far_drops_do_not_fail() -> None:
    dlg = _dialog(monitors=_mons(1))
    canvas = dlg._preview
    dlg._zone_combo.setCurrentIndex(dlg._zone_combo.findData("split_4"))
    canvas.grab()
    inner = _inner(canvas, 0)
    _drag(canvas, dict(canvas._boxes)[0].center(), QPointF(inner.right() - 3, inner.bottom() - 3))
    assert dlg._placements[1].zone_label == "오른쪽 아래"
    # 위젯 밖까지 끌어도 가까운 칸이 정해진다 (오류 없음)
    _drag(canvas, dict(canvas._boxes)[0].center(), QPointF(canvas.width() + 400, canvas.height() + 400))
    assert dlg._placements[1].zone_label == "오른쪽 아래"


# ───────────────────────── 설정 파일: 새 값의 안전한 읽기 ─────────────────────────


@pytest.mark.parametrize("raw", [None, "x", [1], [1, 2, 3], ["a", "b"], {"x": 1}])
def test_bad_mini_position_values_are_dropped(raw) -> None:
    cfg = AppConfig.from_dict({"pad_mini_position": raw, "pad_collapsed": "yes"})
    assert cfg.pad_mini_position is None and cfg.pad_collapsed is False


def test_old_config_without_new_keys_loads_expanded() -> None:
    cfg = AppConfig.from_dict({"pad_size": [406, 441]})
    assert cfg.pad_collapsed is False and cfg.pad_mini_position is None
    back = AppConfig.from_dict(AppConfig(pad_collapsed=True, pad_mini_position=[5, 6]).to_dict())
    assert back.pad_collapsed is True and back.pad_mini_position == [5, 6]
