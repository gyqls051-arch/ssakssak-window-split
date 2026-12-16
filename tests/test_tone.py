"""색 규칙(2026-12-16): 흰 바탕에 보라는 포인트로만, 색 값은 theme.py 한 곳에서."""

from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from app.models import SLOT_ACCENTS, AppConfig, MonitorInfo, NormRect, PixelRect, WindowRule
from app.ui.pad import VirtualPadWindow
from app.ui.settings import SettingsWindow
from app.ui.theme import build_stylesheet, contrast, get_theme, init_app_font, mark_color

ROOT = Path(__file__).resolve().parent.parent
TOPO = "1모니터"


@pytest.fixture(params=["light", "dark"])
def theme(request):
    inst = QApplication.instance() or QApplication([])
    init_app_font(inst)
    old = inst.styleSheet()
    tokens = get_theme(request.param)
    inst.setStyleSheet(build_stylesheet(tokens))
    yield tokens
    for widget in inst.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    inst.setStyleSheet(old)
    inst.processEvents()
    inst.sendPostedEvents(None, 0)


def _config() -> AppConfig:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.get_slot(1).name = "편집"
    cfg.get_slot(1).set_rules_for_topology(TOPO, [
        WindowRule(app_label="Premiere", exe_name="a.exe", rect=NormRect(0, 0, 0.6, 1)),
        WindowRule(app_label="Chrome", exe_name="chrome.exe", rect=NormRect(0.6, 0, 0.4, 1)),
    ])
    return cfg


def _settings(theme) -> SettingsWindow:
    mon = MonitorInfo(0, r"\\.\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080))
    win = SettingsWindow(_config(), [mon], theme)
    win.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen, True)
    win.show()
    return win


def test_text_contrast_is_at_least_4_5(theme) -> None:
    t = theme
    pairs = [(t.ink, g) for g in (t.bg, t.header, t.preview, t.field, t.pill, t.pill_hover, t.nav_hover, t.nav_badge, t.point_soft)]
    pairs += [(t.muted, g) for g in (t.bg, t.header, t.preview, t.field, t.pill)]
    pairs += [(t.danger, t.bg), (t.danger, t.pill), (t.accent_ink, t.accent), (t.accent_ink, t.accent_hover)]
    pairs += [(t.point_ink, t.point), (t.toast_ink, t.toast), (t.monitor_ink, t.monitor)]
    pairs += [(t.window_ink, c) for c in t.window_colors]
    pairs += [(t.pad_ink, t.pad_key), (t.pad_ink, t.pad_key_hover)]
    assert [(a, b, round(contrast(a, b), 2)) for a, b in pairs if contrast(a, b) < 4.5] == []


def test_marks_and_focus_contrast_is_at_least_3(theme) -> None:
    t = theme
    pairs = [(t.focus, g) for g in (t.bg, t.header, t.pill, t.pad_bg, t.pad_key)]
    pairs += [(t.point, t.bg), (t.point, t.header), (t.switch_off, t.bg), (t.border_strong, t.bg)]
    pairs += [(t.pad_edge, "#ffffff" if t.name == "light" else "#14171d")]  # 같은 밝기의 바탕화면 위에서도 패드 끝이 보인다
    for value, _name in SLOT_ACCENTS:
        pairs += [(mark_color(value, g), g) for g in (t.pad_key, t.pad_key_hover)]
    assert [(a, b, round(contrast(a, b), 2)) for a, b in pairs if contrast(a, b) < 3.0] == []


def test_color_values_live_only_in_theme() -> None:
    found = []
    for path in (ROOT / "app" / "ui").glob("*.py"):
        if path.name != "theme.py":
            text = path.read_text(encoding="utf-8")
            found += [(path.name, m) for m in re.findall(r"#[0-9a-fA-F]{6}\b|QColor\(\d[^)]*\)|rgba?\(", text)]
    assert found == [], "색 값은 app/ui/theme.py 의 LIGHT_THEME / DARK_THEME 에 이름을 붙여 넣으세요"


def _purple_share(widget) -> float:
    img = widget.grab().toImage()
    hits = total = 0
    for y in range(0, img.height(), 3):
        for x in range(0, img.width(), 3):
            c = QColor(img.pixel(x, y))
            total += 1
            hits += 235 <= c.hslHue() <= 290 and c.hslSaturation() > 45
    return hits / total


@pytest.mark.parametrize("size", [(900, 760), (400, 600)])
def test_purple_is_only_a_point(theme, size) -> None:
    win = _settings(theme)
    win.resize(*size)
    QApplication.processEvents()
    assert 0.01 < _purple_share(win) < 0.12


def test_picked_window_is_shared_by_list_and_picture(theme) -> None:
    win = _settings(theme)
    win.resize(900, 760)
    QApplication.processEvents()
    canvas = win._monitor_canvas
    canvas.grab()
    assert canvas._picked == 0 and [r._picked for r in win._rows] == [True, False]
    box = dict(canvas._boxes)[1]
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=box.center().toPoint())
    assert canvas._picked == 1 and [r._picked for r in win._rows] == [False, True]
    corner = (box.topLeft() + QPointF(9, 9)).toPoint()
    assert canvas.grab().toImage().pixelColor(corner).name() == theme.point
    QTest.mouseClick(win._rows[0], Qt.MouseButton.LeftButton)
    assert canvas._picked == 0


def test_pad_follows_theme(theme) -> None:
    pad = VirtualPadWindow(_config(), theme, TOPO)
    pad.resize(406, 441)
    pad.refresh(_config(), theme, TOPO, 1)
    img = pad.grab().toImage()
    assert img.pixelColor(203, 5).name() == theme.pad_bg
    assert img.pixelColor(pad._buttons[0].geometry().center().x(), pad._buttons[0].y() + 8).name() == theme.point
    assert img.pixelColor(pad._buttons[4].geometry().center().x(), pad._buttons[4].y() + 8).name() == theme.pad_key
