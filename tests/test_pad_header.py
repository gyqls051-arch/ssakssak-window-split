"""패드 머리줄·첫 안내·칸 내용·저장 창의 처음 선택 시험 (2026-12-20).

실제 창·마우스를 건드리지 않는다 (offscreen Qt + 모의 Win32 + 임시 설정 파일).
"""

from __future__ import annotations

import json
import os
from unittest.mock import patch

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from app.models import PAD_MAX_HEIGHT, PAD_MAX_WIDTH, PAD_MIN_HEIGHT, PAD_MIN_WIDTH, AppConfig, NormRect, WindowRule
from app.ui.capture_dialog import windows_seen_on_screen
from app.ui.pad import GUIDE_SAVE, VirtualPadWindow
from app.ui.pad_layout import PAD_MODE_GRID, compute_pad_chrome, compute_pad_layout
from app.ui.theme import build_stylesheet, get_theme

from test_split_v2 import _app, _dialog, _mons, _Session, _win  # noqa: E402
from test_split_v2_fix6 import _cfg_file  # noqa: E402

LEFT = Qt.MouseButton.LeftButton


def _cfg(saved: int = 0) -> AppConfig:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    for slot in cfg.slots[:saved]:
        slot.set_rules_for_topology("1모니터", [WindowRule("Chrome", "chrome.exe", rect=NormRect(0, 0, 1, 1))])
    return cfg


def _pad(saved: int = 0, theme: str = "light") -> VirtualPadWindow:
    _app()
    pad = VirtualPadWindow(_cfg(saved), get_theme(theme), "1모니터")
    pad.show()
    return pad


# ───────── 자리 계산 ─────────


def test_header_never_takes_away_slots_and_nothing_overlaps_at_any_size() -> None:
    for guide in (False, True):
        for w in range(PAD_MIN_WIDTH, PAD_MAX_WIDTH + 1, 4):
            for h in range(PAD_MIN_HEIGHT, PAD_MAX_HEIGHT + 1, 4):
                full, chrome = compute_pad_layout(w, h), compute_pad_chrome(w, h, guide)
                at = (w, h, guide)
                assert chrome.layout.is_fold == full.is_fold, at
                if full.is_fold:
                    assert chrome.bar is None and not chrome.buttons
                    continue
                if full.mode == PAD_MODE_GRID:  # 아홉 칸이 보이던 크기에서는 지금도 아홉 칸이 보인다
                    assert chrome.layout.mode == PAD_MODE_GRID, at
                assert {"close", "fold"} <= set(chrome.buttons), at
                info = chrome.layout
                assert min(info.cell_w, info.cell_h) >= 24, at
                x, y, cw, ch = chrome.content
                assert x >= 0 and y >= 0 and x + cw <= w and y + ch <= h, at
                boxes = list(chrome.buttons.values())
                for i, (bx, by, bw, bh) in enumerate(boxes):
                    assert bx >= 0 and by >= 0 and bx + bw <= w and by + bh <= h, at
                    # 첫 칸은 content 안쪽으로 gap 만큼 들어간 자리부터다
                    beside = by + bh <= y + info.gap or bx >= x + cw - info.gap
                    assert beside, (at, chrome)
                    for ox, oy, ow, oh in boxes[i + 1:]:
                        assert bx + bw <= ox or ox + ow <= bx or by + bh <= oy or oy + oh <= by, at
                if chrome.guide is not None:
                    gx, gy, gw, gh = chrome.guide
                    assert gy >= chrome.bar[3] and gy + gh <= y and info.show_label, at


def test_header_does_not_change_the_window_size() -> None:
    cfg = _cfg(1)
    cfg.pad_size = [406, 441]
    _app()
    pad = VirtualPadWindow(cfg, get_theme("light"), "1모니터")
    pad.show()
    assert (pad.width(), pad.height()) == (406, 441)
    pad.refresh(cfg, get_theme("dark"), "1모니터", 1)
    assert (pad.width(), pad.height()) == (406, 441)
    pad.close()


# ───────── 머리줄 동작 ─────────


@pytest.mark.parametrize("size", [(406, 441), (640, 120), (640, 80), (120, 640)])
def test_header_buttons_work_and_do_not_press_slots(size) -> None:
    pad = _pad()
    pad.resize(*size)
    got: list[str] = []
    pad.open_settings_requested.connect(lambda: got.append("settings"))
    pad.quit_requested.connect(lambda: got.append("quit"))
    pad.slot_capture_requested.connect(lambda _s: got.append("capture"))
    if pad._gear_btn.isVisible():
        QTest.mouseClick(pad._gear_btn, LEFT)
        assert got == ["settings"]
    got.clear()
    QTest.mouseClick(pad._close_btn, LEFT)
    assert got == ["quit"]
    QTest.mouseClick(pad._min_btn, LEFT)
    assert pad.is_collapsed() and got == ["quit"]
    QTest.mouseClick(pad._chip, LEFT)
    assert not pad.is_collapsed() and (pad.width(), pad.height()) == size
    pad.close()


@pytest.mark.parametrize("size,grab", [((406, 441), (60, 18)), ((640, 120), (60, 14)), ((640, 80), (625, 70))])
def test_dragging_the_header_moves_the_pad(size, grab) -> None:
    pad = _pad()
    pad.resize(*size)
    pad.move(100, 100)
    spots: list[tuple[int, int]] = []
    pad.position_changed.connect(lambda x, y: spots.append((x, y)))
    at = QPoint(*grab)
    assert pad.childAt(at) in (None, pad._key_area)
    QTest.mousePress(pad, LEFT, pos=at)
    QTest.mouseMove(pad, at + QPoint(30, 20))
    QTest.mouseRelease(pad, LEFT, pos=at)
    assert (pad.x(), pad.y()) == (130, 120) and spots == [(130, 120)]
    assert (pad.width(), pad.height()) == size
    pad.close()


def test_pad_larger_than_the_screen_is_fitted_without_changing_the_saved_size(tmp_path) -> None:
    path = _cfg_file(tmp_path, pad_size=[406, 441], pad_position=[300, 100])
    with patch.object(VirtualPadWindow, "_work_areas", staticmethod(lambda: [(0, 0, 683, 336)])):  # 1366×768, 200%
        with _Session(path) as ctrl:
            pad = ctrl._pad
            assert (pad.x(), pad.y(), pad.width(), pad.height()) == (277, 0, 406, 336)
            assert ctrl._config.pad_size == [406, 441]


def test_switching_to_one_row_near_the_right_edge_keeps_the_buttons_on_screen(tmp_path) -> None:
    path = _cfg_file(tmp_path, pad_size=[406, 441], pad_position=[380, 60])
    with patch.object(VirtualPadWindow, "_work_areas", staticmethod(lambda: [(0, 0, 800, 800)])):
        with _Session(path) as ctrl:
            pad = ctrl._pad
            assert (pad.x(), pad.y()) == (380, 60)  # 바꾸기 전 자리는 그대로
            ctrl._toggle_pad_layout()
            assert (pad.width(), pad.height()) == (640, 120) and (pad.x(), pad.y()) == (160, 60)
            assert ctrl._config.pad_position == [160, 60]


def _areas(*areas):
    return patch.object(VirtualPadWindow, "_work_areas", staticmethod(lambda: list(areas)))


SMALL, NARROW, BIG = (0, 0, 683, 336), (0, 0, 600, 700), (0, 0, 1920, 1040)


def _size(ctrl) -> tuple[int, int]:
    return ctrl._pad.width(), ctrl._pad.height()


def _saved_size(path) -> list[int]:
    return json.loads(path.read_text(encoding="utf-8"))["pad_size"]


def test_one_row_fitted_to_a_narrow_screen_saves_the_real_size_and_returns_on_a_big_one(tmp_path) -> None:
    path = _cfg_file(tmp_path, pad_size=[406, 441], pad_position=[20, 60])
    with _areas(NARROW), _Session(path) as ctrl:
        ctrl._toggle_pad_layout()
        assert _size(ctrl) == (600, 120)
        assert _saved_size(path) == [640, 120]
        ctrl._pad.collapse()
        ctrl._pad.expand()
        assert _size(ctrl) == (600, 120) and _saved_size(path) == [640, 120]
    with _areas(BIG), _Session(path) as ctrl:
        assert _size(ctrl) == (640, 120)


def test_folding_a_fitted_pad_keeps_the_real_size_even_across_a_restart(tmp_path) -> None:
    path = _cfg_file(tmp_path, pad_size=[406, 441], pad_position=[100, 0])
    with _areas(SMALL), _Session(path) as ctrl:
        assert _size(ctrl) == (406, 336)
        for _ in range(2):
            ctrl._pad.collapse()
            ctrl._pad.expand()
            assert _size(ctrl) == (406, 336) and _saved_size(path) == [406, 441]
        ctrl._pad.collapse()
    with _areas(SMALL), _Session(path) as ctrl:  # 접힌 채로 다시 켜서 작은 화면에서 편다
        ctrl._pad.expand()
        assert _size(ctrl) == (406, 336) and _saved_size(path) == [406, 441]
        ctrl._pad.collapse()
    with _areas(BIG), _Session(path) as ctrl:
        ctrl._pad.expand()
        assert _size(ctrl) == (406, 441)


def test_fitted_pad_grows_back_when_a_bigger_screen_is_connected(tmp_path) -> None:
    path = _cfg_file(tmp_path, pad_size=[406, 441], pad_position=[100, 0])
    with _Session(path) as ctrl:
        with _areas(SMALL):
            ctrl._ensure_pad_on_screen()
            assert _size(ctrl) == (406, 336)
            ctrl._pad.move(-50, 0)  # 일부러 화면 끝에 걸쳐 둔 자리는 크기가 맞으면 건드리지 않는다
            ctrl._ensure_pad_on_screen()
            assert ctrl._pad.x() == -50
        with _areas(BIG):
            ctrl._ensure_pad_on_screen()
            assert _size(ctrl) == (406, 441)


def test_resizing_a_fitted_pad_by_hand_saves_only_the_side_that_was_dragged(tmp_path) -> None:
    path = _cfg_file(tmp_path, pad_size=[406, 441], pad_position=[100, 0])
    with _areas(SMALL), _Session(path) as ctrl:
        pad = ctrl._pad
        pad.show()

        def drag(at: QPoint, by: QPoint) -> None:
            QTest.mousePress(pad, LEFT, pos=at)
            QTest.mouseMove(pad, at + by)
            QTest.mouseRelease(pad, LEFT, pos=at + by)

        drag(QPoint(404, 200), QPoint(40, 0))
        assert _size(ctrl) == (446, 336) and _saved_size(path) == [446, 441]
        drag(QPoint(200, 334), QPoint(0, -36))
        assert _size(ctrl) == (446, 300) and _saved_size(path) == [446, 300]  # 직접 바꾼 크기는 그대로 저장한다


@pytest.mark.parametrize(
    "at, by, shown, saved",
    [
        ((300, 118), (0, 30), (500, 150), [640, 150]),  # 높이만
        ((598, 60), (-150, 0), (450, 120), [450, 120]),  # 폭만
        ((598, 118), (-150, 30), (450, 150), [450, 150]),  # 모서리
        ((598, 118), (0, 30), (500, 150), [640, 150]),  # 모서리를 잡고 아래로만
        ((598, 60), (30, 0), (500, 120), [640, 120]),  # 화면 폭에 막혀 더 넓어지지 못함
        ((598, 118), (0, 0), (500, 120), [640, 120]),  # 제자리에서 움직임 신호만 옴
        ((598, 118), None, (600, 120), [640, 120]),  # 누르기만
    ],
)
def test_resizing_on_a_narrower_screen_saves_only_the_dragged_direction(tmp_path, at, by, shown, saved) -> None:
    path = _cfg_file(tmp_path, pad_size=[406, 441], pad_position=[0, 0])
    with _areas(NARROW, (600, 0, 500, 700)), _Session(path) as ctrl:
        pad = ctrl._pad
        ctrl._toggle_pad_layout()
        assert _size(ctrl) == (600, 120) and _saved_size(path) == [640, 120]
        pad.show()
        pad.move(600, 0)  # 폭 500 화면으로 옮긴다
        with patch.object(pad, "_current_max_size", lambda: (500, 700)):
            start = QPoint(*at)
            end = start + QPoint(*(by or (0, 0)))
            QTest.mousePress(pad, LEFT, pos=start)
            assert pad._resize_edges
            if by is not None:
                pad.continue_drag(pad.mapToGlobal(end))
            QTest.mouseRelease(pad, LEFT, pos=end)
        assert _size(ctrl) == shown and _saved_size(path) == saved
    with _areas(BIG), _Session(path) as ctrl:
        assert _size(ctrl) == tuple(saved)


# ───────── 끄기 단추: 모서리 여백 · 상태 · 초점 · 끌기 (2026-12-21) ─────────

SHAPES = [(406, 441), (640, 640), (200, 200), (640, 120), (400, 90), (130, 130), (96, 300), (64, 640), (640, 64)]


def _picture(widget, scale: float = 1.0) -> QImage:
    img = QImage(widget.size() * scale, QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(scale)
    img.fill(Qt.GlobalColor.transparent)
    widget.render(img, QPoint())
    return img


def test_header_buttons_are_square_evenly_spaced_and_centered_on_one_line() -> None:
    for w in range(PAD_MIN_WIDTH, PAD_MAX_WIDTH + 1, 8):
        for h in range(PAD_MIN_HEIGHT, PAD_MAX_HEIGHT + 1, 8):
            chrome = compute_pad_chrome(w, h)
            if not chrome.buttons:
                continue
            x, y, bw, bh = chrome.buttons["close"]
            assert bw == bh >= 26 and y == w - x - bw >= 4, (w, h)  # 위와 오른쪽 여백이 같다
            boxes = [chrome.buttons[k] for k in ("close", "fold", "settings") if k in chrome.buttons]
            side = chrome.bar[0] > 0  # 오른쪽에 세운 머리줄은 세로로 나란하다
            assert len({b[0] if side else b[1] for b in boxes}) == 1, (w, h)
            at = [b[1] if side else b[0] for b in boxes]
            assert len({abs(p - q) for p, q in zip(at, at[1:])}) == 1, (w, h)


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("scale", [1.0, 1.25, 1.5, 2.0])
def test_close_hover_stays_clear_of_the_rounded_corner_and_corners_stay_see_through(theme, scale) -> None:
    app = _app()
    app.setStyleSheet(build_stylesheet(get_theme(theme)))
    try:
        for size in [*SHAPES, "chip"]:
            pad = _pad(3, theme)
            if size == "chip":
                pad.collapse()
            else:
                pad.resize(*size)
            idle = _picture(pad, scale)
            pad._close_btn._hovered = True
            hot = _picture(pad, scale)
            w, h = hot.width(), hot.height()
            for x, y in ((0, 0), (w - 1, 0), (0, h - 1), (w - 1, h - 1)):
                assert hot.pixelColor(x, y).alpha() == 0, (size, x, y)  # 둥근 모서리 바깥에 바탕이 남지 않는다
            reach = round(4 * scale)
            red = 0
            for y in range(min(h, round(48 * scale))):
                for x in range(w - round(48 * scale), w):
                    if hot.pixelColor(x, y) == idle.pixelColor(x, y):
                        continue
                    red += 1
                    # 빨간 바탕에서 사방 4px 안은 모두 패드 안쪽이다 = 테두리·둥근 모서리와 떨어져 있다
                    for dx, dy in ((reach, 0), (0, -reach), (round(reach * 0.7), -round(reach * 0.7))):
                        assert 0 <= x + dx < w and 0 <= y + dy < h, (size, x, y)
                        assert idle.pixelColor(x + dx, y + dy).alpha() == 255, (size, x, y)
            assert red > 300 * scale * scale, size
            pad.close()
    finally:
        app.setStyleSheet("")


def test_idle_hover_press_and_focus_all_look_different() -> None:
    for theme in ("light", "dark"):
        pad = _pad(3, theme)
        pad.activateWindow()
        _app().processEvents()
        for btn in (pad._gear_btn, pad._min_btn, pad._close_btn):
            looks = [_picture(btn)]
            btn._hovered = True
            looks.append(_picture(btn))
            btn.setDown(True)
            looks.append(_picture(btn))
            btn.setDown(False)
            btn._hovered = False
            btn.setFocus(Qt.FocusReason.TabFocusReason)
            looks.append(_picture(btn))
            assert all(a != b for i, a in enumerate(looks) for b in looks[i + 1:]), (theme, btn._kind)
        pad.close()


@pytest.mark.parametrize("collapsed", [False, True])
def test_dragging_from_the_close_button_moves_the_pad_and_never_quits(collapsed) -> None:
    pad = _pad()
    pad.move(100, 100)
    if collapsed:
        pad.collapse()
    got: list[str] = []
    pad.quit_requested.connect(lambda: got.append("quit"))
    btn, size, before = pad._close_btn, pad.size(), pad.pos()
    at = btn.rect().center()
    QTest.mousePress(btn, LEFT, pos=at)
    btn.window().continue_drag(QPoint())  # 아직 끌기 전: 아무 일도 없다
    assert pad.pos() == before
    QTest.mouseMove(btn, at + QPoint(-40, 30))
    assert pad.pos() == before + QPoint(-40, 30) and not btn.isDown()
    QTest.mouseRelease(btn, LEFT, pos=at)  # 패드가 따라왔으니 포인터는 여전히 단추 위다
    assert got == [] and pad.size() == size
    QTest.mouseClick(btn, LEFT)
    assert got == ["quit"]
    pad.close()


def test_pressing_the_edge_beside_the_close_button_resizes_instead_of_quitting() -> None:
    pad = _pad()
    pad.resize(130, 130)  # 작은 패드에서는 단추가 크기 조절 자리와 2px 겹친다
    got: list[str] = []
    pad.quit_requested.connect(lambda: got.append("quit"))
    btn = pad._close_btn
    at = QPoint(btn.width() - 1, 10)
    QTest.mousePress(btn, LEFT, pos=at)
    assert pad._resize_edges == Qt.Edge.RightEdge.value
    QTest.mouseMove(btn, at + QPoint(20, 0))
    QTest.mouseRelease(btn, LEFT, pos=at)
    assert got == [] and pad.width() == 150
    pad.close()


def test_keyboard_reaches_the_close_button_but_folding_never_lands_on_it() -> None:
    pad = _pad()
    pad.activateWindow()
    _app().processEvents()
    got: list[str] = []
    pad.quit_requested.connect(lambda: got.append("quit"))
    pad._min_btn.setFocus(Qt.FocusReason.TabFocusReason)
    for collapsed in (True, False, True, False):  # Enter 를 거듭 눌러도 접기·펴기만 되풀이된다
        QTest.keyClick(pad.focusWidget(), Qt.Key.Key_Return)
        assert pad.is_collapsed() is collapsed
        assert pad.focusWidget() is (pad._chip if collapsed else pad._min_btn) and got == []
    QTest.keyClick(pad._min_btn, Qt.Key.Key_Tab)
    assert pad.focusWidget() is pad._close_btn and got == []
    pad.hide()
    pad.show()
    assert pad.focusWidget() is not pad._close_btn  # 숨겼다 열면 Enter 로 바로 꺼지지 않는다
    pad._close_btn.setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(pad._close_btn, Qt.Key.Key_Return)
    assert got == ["quit"]
    pad.close()


def test_folding_with_the_mouse_leaves_no_button_waiting_for_enter() -> None:
    pad = _pad()
    pad.activateWindow()
    _app().processEvents()
    got: list[str] = []
    pad.quit_requested.connect(lambda: got.append("quit"))
    pad._buttons[4].setFocus(Qt.FocusReason.MouseFocusReason)
    QTest.mouseClick(pad._min_btn, LEFT)
    assert pad.focusWidget() is not pad._close_btn
    QTest.mouseClick(pad._chip, LEFT)
    assert pad.focusWidget() is not pad._close_btn and not pad.is_collapsed()
    QTest.keyClick(pad.focusWidget() or pad, Qt.Key.Key_Return)
    assert got == []
    pad.close()


@pytest.mark.parametrize("how", ["mouse", "menu", "minimized"])
def test_close_button_loses_keyboard_focus_when_the_pad_folds_or_unfolds(how) -> None:
    """Tab 으로 끄기에 가 있다가 접거나 펴면, 이어 누른 Enter·Space 로 꺼지지 않고 초점 고리도 남지 않는다."""
    pad = _pad()
    pad.activateWindow()
    _app().processEvents()
    got: list[str] = []
    pad.quit_requested.connect(lambda: got.append("quit"))

    def toggle() -> None:
        if pad.is_collapsed():
            QTest.mouseClick(pad._chip, LEFT) if how == "mouse" else pad.expand()
        elif how == "mouse":
            QTest.mouseClick(pad._min_btn, LEFT)
        elif how == "menu":
            pad.collapse()
        else:
            pad.setWindowState(Qt.WindowState.WindowMinimized)
            pad._recover_from_minimized()

    for collapsed in (True, False):
        pad._close_btn.setFocus(Qt.FocusReason.TabFocusReason)
        assert pad._close_btn.hasFocus()
        toggle()
        assert pad.is_collapsed() is collapsed
        assert pad.focusWidget() is not pad._close_btn
        plain = _picture(pad._close_btn)
        for key in (Qt.Key.Key_Return, Qt.Key.Key_Space):
            QTest.keyClick(pad.focusWidget() or pad, key)
        assert got == [] and pad.is_collapsed() is collapsed
        pad._close_btn.setFocus(Qt.FocusReason.TabFocusReason)
        assert _picture(pad._close_btn) != plain  # 위의 그림에는 초점 고리가 없었다
    QTest.keyClick(pad._close_btn, Qt.Key.Key_Return)  # 일부러 다시 가서 누르면 끝난다
    assert got == ["quit"]
    pad.close()


# ───────── 첫 안내와 칸 ─────────


def test_guide_is_shown_only_until_the_first_workspace_is_saved() -> None:
    pad = _pad(0)
    pad.resize(406, 441)
    assert pad._chrome.guide is not None and pad.accessibleDescription().startswith(GUIDE_SAVE)
    assert [b._lead for b in pad._buttons] == [True] + [False] * 8
    assert {b.label_text() for b in pad._buttons} == {"저장하기"}
    pad.refresh(_cfg(1), get_theme("light"), "1모니터", 0)
    assert pad._chrome.guide is None and pad.accessibleDescription() == ""
    assert not any(b._lead for b in pad._buttons)
    assert pad._buttons[0].label_text() == "작업공간 1" and pad._buttons[1].label_text() == "저장하기"
    pad.close()


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("size", [(406, 441), (640, 120), (200, 300)])
def test_saved_slot_draws_its_window_layout(theme, size) -> None:
    t = get_theme(theme)

    def has(pad: VirtualPadWindow, color: str) -> bool:
        img = pad._buttons[0].grab().toImage()
        return any(img.pixelColor(x, y).name() == color for x in range(img.width()) for y in range(img.height()))

    saved, empty = _pad(1, theme), _pad(0, theme)
    for pad in (saved, empty):
        pad.resize(*size)
    assert has(saved, t.window_colors[0]) and not has(empty, t.window_colors[0])
    saved.close()
    empty.close()


# ───────── 저장 창의 처음 선택 ─────────


def test_only_windows_seen_on_screen_are_picked_first() -> None:
    mons = _mons(1)
    top, behind, beside, small = (
        _win(1, "a.exe", 0, 0, 900, 900), _win(2, "b.exe", 100, 100, 500, 500),
        _win(3, "c.exe", 950, 0, 700, 800), _win(4, "d.exe", 0, 0, 300, 300),
    )
    small.show_state = "minimized"
    assert windows_seen_on_screen([top, behind, beside, small], mons) == {1, 3}
    # 뒤에 있어도 일부가 보이면 고른다
    assert windows_seen_on_screen([top, _win(5, "e.exe", 500, 100, 800, 500)], mons) == {1, 5}
    # 어느 모니터에도 없는 창은 보이지 않는 창이다
    assert windows_seen_on_screen([_win(6, "f.exe", 90000, 0, 800, 500)], mons) == set()

    dlg = _dialog(mons, [top, behind, beside, small])
    assert {w.hwnd for c, w in dlg._row_checks if c.isChecked()} == {1, 3}
    assert dlg._pos_text(behind).endswith("가려짐") and dlg._pos_text(small).endswith("최소화")
    assert dlg._all_btn.text() == "전체 선택"
    dlg._all_btn.click()
    assert all(c.isChecked() for c, _ in dlg._row_checks) and dlg._all_btn.text() == "전체 해제"
    assert len(dlg._preview_windows) == 4 and dlg._save_btn.isEnabled()
    dlg._all_btn.click()
    assert not any(c.isChecked() for c, _ in dlg._row_checks) and not dlg._save_btn.isEnabled()
    assert dlg._all_btn.text() == "전체 선택"
    dlg.close()


def test_refresh_keeps_what_the_user_picked_and_placed() -> None:
    mons = _mons(2)
    front, hidden, side = _win(1, "a.exe", 0, 0, 900, 900), _win(2, "b.exe", 100, 100, 500, 500), _win(3, "c.exe", 950, 0, 700, 800)
    wins = [front, hidden, side]
    dlg = _dialog(mons, wins)
    dlg._windows_provider = lambda _tools: list(wins)

    def picked() -> set[int]:
        return {w.hwnd for c, w in dlg._row_checks if c.isChecked()}

    assert picked() == {1, 3}
    next(c for c, w in dlg._row_checks if w.hwnd == 3).setChecked(False)  # 보이는 창을 직접 끈다
    dlg._place_window(hidden, 1, NormRect(0.5, 0.0, 0.5, 1.0))  # 가려진 창의 자리를 정한다(켜진다)
    assert picked() == {1, 2}

    wins += [_win(4, "new-seen.exe", 1000, 850, 600, 200), _win(5, "new-hidden.exe", 10, 10, 300, 300)]
    dlg._reload_windows()
    assert picked() == {1, 2, 4}  # 새로 나타난 창만 보이는지로 고른다
    dlg._on_save()
    rule = next(r for r in dlg.result_rules if r.exe_name == "b.exe")
    assert {r.exe_name for r in dlg.result_rules} == {"a.exe", "b.exe", "new-seen.exe"}
    assert rule.monitor_index == 1 and (rule.rect.x, rule.rect.w) == (0.5, 0.5)

    # 같은 번호를 다른 프로그램이 다시 쓰면 새로 나타난 창이다
    reused = _win(2, "z.exe", 100, 100, 500, 500)
    reused.pid = 777
    wins[1] = reused
    dlg._reload_windows()
    assert picked() == {1, 4} and 2 not in dlg._placements
    dlg.close()
