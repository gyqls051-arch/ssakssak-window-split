"""새 화면(2026-12-16)의 시험: 포장 정보, 글꼴·그림, 잘림, 키보드 초점, 빠진 기능."""

from __future__ import annotations

import os
import re
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QFontDatabase, QFontMetrics
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QComboBox, QMenu, QPushButton, QScrollArea

from app import APP_NAME, APP_USER_MODEL_ID
from app.models import AppConfig, MonitorInfo, NormRect, PixelRect, WindowRule
from app.ui.dialogs import ConfirmDialog
from app.ui.pad import VirtualPadWindow
from app.ui.pad_layout import cell_type_sizes
from app.ui.settings import SettingsWindow
from app.ui.theme import build_stylesheet, get_theme, init_app_font, ui_font
from app.ui.widgets import Switch, describe_rect

ROOT = Path(__file__).resolve().parent.parent
TOPO = "1모니터"
SIZES = [(400, 600), (450, 600), (529, 700), (669, 600), (670, 600), (849, 700), (850, 760), (1280, 900)]


@pytest.fixture()
def app():
    inst = QApplication.instance() or QApplication([])
    init_app_font(inst)
    old = inst.styleSheet()
    inst.setStyleSheet(build_stylesheet(get_theme("light")))
    yield inst
    for widget in inst.topLevelWidgets():
        widget.close()
        widget.deleteLater()
    inst.setStyleSheet(old)
    inst.processEvents()
    inst.sendPostedEvents(None, 0)


def _config() -> AppConfig:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    for sid in range(1, 9):
        slot = cfg.get_slot(sid)
        slot.name = f"아주 긴 작업공간 이름 {sid} 입니다 정말로 깁니다"
        slot.set_rules_for_topology(TOPO, [
            WindowRule(app_label="아주 긴 이름을 가진 영상 편집 프로그램 2026", exe_name="a.exe", rect=NormRect(0, 0, 0.6, 1)),
            WindowRule(app_label="Chrome", exe_name="chrome.exe", rect=NormRect(0.6, 0, 0.4, 1)),
        ])
    return cfg


def _settings() -> SettingsWindow:
    mon = MonitorInfo(0, r"\\.\DISPLAY1", True, PixelRect(0, 0, 1920, 1040), PixelRect(0, 0, 1920, 1080))
    win = SettingsWindow(_config(), [mon], get_theme("light"))
    win.setMaximumSize(1280, 900)
    win._update_size_constraints = lambda: None  # 시험용 화면이 작아도 최대 크기까지 본다
    win.show()
    return win


def _pad() -> VirtualPadWindow:
    pad = VirtualPadWindow(_config(), get_theme("light"), TOPO)
    pad.show()
    return pad


# ── 포장 ──


def test_package_names_are_korean_and_ids_are_unchanged() -> None:
    assert APP_NAME == "싹싹창분할"
    iss = (ROOT / "installer.iss").read_text(encoding="utf-8")
    assert '#define MyAppName "싹싹창분할"' in iss
    # 공개용 값은 installer.iss 의 #else(공개용) 쪽에 있고, [Setup] 은 그 값을 가져다 쓴다(시험용은 다른 값: tests/test_installer_guard.py)
    public = iss.split("#else", 1)[1].split("#endif", 1)[0]
    assert '#define MyAppIdValue "{{8F54A3E1-9F67-4B8D-A90E-7D6C4A19E3B2}"' in public and "AppId={#MyAppIdValue}" in iss
    assert '#define MyAppDirName "WindowSplit"' in public
    assert r"DefaultDirName={localappdata}\SsakKimchi\{#MyAppDirName}" in iss
    assert r'#define MyAppMutex "Local\SsakKimchi_WindowSplit_SingleInstance_v1"' in public and "AppMutex={#MyAppMutex}" in iss
    assert '#define MyOutputName "SsakKimchiWindowSplit-Setup"' in public and "OutputBaseFilename={#MyOutputName}" in iss
    assert '#define MyRunValue "SsakKimchiWindowSplit"' in public and 'ValueName: "{#MyRunValue}"' in iss
    assert "싹싹김치 창분할.lnk" not in iss
    assert f'#define MyAppUserModelID "{APP_USER_MODEL_ID}"' in public
    assert iss.count('AppUserModelID: "{#MyAppUserModelID}"') == 2
    for pattern in re.findall(r"Wizard(?:Small)?ImageFile=(\S+)", iss):
        assert list(ROOT.glob(pattern.replace("\\", "/"))), pattern
    info = (ROOT / "file_version_info.txt").read_text(encoding="utf-8")
    values = dict(re.findall(r"StringStruct\(u'(\w+)', u'([^']*)'\)", info))
    assert values["FileDescription"] == values["ProductName"] == "싹싹창분할"
    assert values["InternalName"] == "SsakKimchiWindowSplit"
    assert values["OriginalFilename"] == "SsakKimchiWindowSplit.exe"
    assert values["CompanyName"] == "싹싹김치"


def test_font_is_bundled_with_license_and_nothing_loads_from_outside(app) -> None:
    assert (ROOT / "app/assets/PretendardVariable.ttf").is_file()
    assert "SIL OPEN FONT LICENSE" in (ROOT / "LICENSES/PRETENDARD-OFL-1.1.txt").read_text(encoding="utf-8").upper()
    assert "PRETENDARD-OFL-1.1.txt" in (ROOT / "THIRD_PARTY_NOTICES.md").read_text(encoding="utf-8")
    assert "Pretendard Variable" in QFontDatabase.families()
    for name in ("light", "dark"):
        for url in re.findall(r'url\("([^"]+)"\)', build_stylesheet(get_theme(name))):
            assert Path(url).is_file(), url


# ── 잘림 ──


@pytest.mark.parametrize("size", SIZES)
def test_settings_fits_at_every_size(app, size) -> None:
    win = _settings()
    for page in range(4):
        win.select_page(page)
        win.resize(*size)
        app.processEvents()
        assert (win.width(), win.height()) == size
        area = win._pages.currentWidget().findChild(QScrollArea)
        title = win._slot_name_edit
        assert title.contentsRect().height() >= QFontMetrics(title.font()).height() - 2, size
        # 가로로 넘치는 내용이 없다
        assert area.widget().minimumSizeHint().width() <= area.viewport().width(), (page, size)
        for btn in win.findChildren(QPushButton):
            if btn.isVisible() and btn.text() and btn not in win._nav_buttons:
                need = QFontMetrics(btn.font()).horizontalAdvance(btn.text().strip())
                assert btn.contentsRect().width() >= need, (page, size, btn.text())
        for combo in win.findChildren(QComboBox):
            if combo.isVisible():
                need = QFontMetrics(combo.font()).horizontalAdvance(combo.currentText())
                assert combo.width() - 44 >= need, (page, size, combo.currentText())


def test_toast_stays_inside_the_window(app) -> None:
    win = _settings()
    for size in SIZES:
        win.resize(*size)
        win.show_toast("아주 긴 알림 글입니다. " * 8, undo_callback=lambda: None)
        app.processEvents()
        assert win.rect().contains(win._toast.geometry()), size


def test_pad_label_is_readable_whenever_shown(app) -> None:
    pad = _pad()
    for w in range(64, 641, 24):
        for h in range(64, 641, 24):
            pad.resize(w, h)
            info = pad._layout_info
            if info.show_label:
                number, size = cell_type_sizes(info.cell_w, info.cell_h)
                label = QFontMetrics(ui_font(size, 720))
                assert size >= 12
                # 위아래 여백(8)과 번호, 이름이 서로 겹치지 않는다
                assert 16 + QFontMetrics(ui_font(number, 820)).capHeight() + label.capHeight() + 4 <= info.cell_h
                assert label.horizontalAdvance("저장하기") <= info.cell_w - 16


# ── 키보드 ──


def test_keyboard_focus_ring_and_enter(app) -> None:
    win = _settings()
    win.activateWindow()
    assert QTest.qWaitForWindowActive(win)
    win._pad_btn.setFocus(Qt.FocusReason.MouseFocusReason)
    assert win._ring.isHidden()
    QTest.keyClick(win._pad_btn, Qt.Key.Key_Tab)
    assert win.focusWidget() is win._gear_btn
    assert not win._ring.isHidden()
    ring, target = win._ring.geometry(), win._gear_btn
    assert ring.contains(target.rect().translated(target.mapTo(win, QPoint(0, 0))))
    QTest.keyClick(target, Qt.Key.Key_Return)
    assert win._pages.currentIndex() == 3


def test_every_control_can_be_reached_by_tab(app) -> None:
    win = _settings()
    win.activateWindow()
    assert QTest.qWaitForWindowActive(win)
    for page in range(4):
        win.select_page(page)
        app.processEvents()
        wanted = {
            w for w in win.findChildren(QPushButton) + win.findChildren(Switch) + win.findChildren(QComboBox)
            if w.isVisible() and w.isEnabled()
        }
        win._pad_btn.setFocus()
        seen = set()
        for _ in range(120):
            seen.add(win.focusWidget())
            win.focusNextPrevChild(True)
        assert wanted <= seen, (page, [w.accessibleName() or w.text() for w in wanted - seen])


def test_pad_keyboard_only(app) -> None:
    pad = _pad()
    pad.activateWindow()
    assert QTest.qWaitForWindowActive(pad)
    got: list[int] = []
    pad.slot_switch_requested.connect(got.append)
    pad._buttons[0].setFocus(Qt.FocusReason.TabFocusReason)
    QTest.keyClick(pad._buttons[0], Qt.Key.Key_Tab)
    assert pad.focusWidget() is pad._buttons[1] and pad._buttons[1]._keyboard_focus
    QTest.keyClick(pad._buttons[1], Qt.Key.Key_Return)
    QTest.keyClick(pad, Qt.Key.Key_7)
    assert got == [2, 7]


def test_destructive_dialog_starts_on_cancel(app) -> None:
    dlg = ConfirmDialog("비우기", "삭제할까요?", "비우기", destructive=True, theme=get_theme("light"))
    dlg.show()
    assert dlg.focusWidget() is dlg.cancel_btn


# ── 기능이 빠지지 않았다 ──


def test_pad_menu_keeps_every_former_header_button(app) -> None:
    pad = _pad()
    fired: list[str] = []
    pad.toggle_layout_requested.connect(lambda: fired.append("layout"))
    pad.toggle_mode_requested.connect(lambda: fired.append("mode"))
    pad.open_settings_requested.connect(lambda: fired.append("settings"))
    pad.hide_requested.connect(lambda: fired.append("hide"))
    menu = QMenu()
    pad.add_pad_actions(menu)
    actions = {a.text(): a for a in menu.actions() if a.text()}
    for text in ("한 줄로 보기", "항상 위에 고정", "설정", "트레이로 숨기기"):
        actions[text].trigger()
    assert fired == ["layout", "mode", "settings", "hide"]
    assert actions["항상 위에 고정"].isCheckable()
    actions["작게 접기"].trigger()  # 예전 '최소화'는 알약으로 접는 동작이 됐다
    assert pad.is_collapsed() and not pad.isMinimized()


def test_slot_menu_sets_icon_color_and_clear(app) -> None:
    win = _settings()
    win._fill_slot_menu()
    subs = {m.title(): m for m in win._slot_menu.findChildren(QMenu)}
    subs["아이콘"].actions()[-1].trigger()
    subs["색"].actions()[-1].trigger()
    from app.models import SLOT_ACCENTS, SLOT_ICON_KEYS

    slot = win._config.get_slot(1)
    assert slot.icon == SLOT_ICON_KEYS[-1][0] and slot.accent == SLOT_ACCENTS[-1][0]
    assert win._clear_action.isEnabled()


def test_switch_toggles_from_label_and_space(app) -> None:
    sw = Switch("켜기")
    sw.resize(300, 40)
    sw.show()
    QTest.mouseClick(sw, Qt.MouseButton.LeftButton, pos=QPoint(10, 20))
    assert sw.isChecked()
    QTest.keyClick(sw, Qt.Key.Key_Space)
    assert not sw.isChecked()


@pytest.mark.parametrize(
    "rect,text",
    [
        (NormRect(0, 0, 1, 1), "전체 화면"),
        (NormRect(0, 0, 0.64, 1), "왼쪽 64%"),
        (NormRect(0.64, 0, 0.36, 1), "오른쪽 36%"),
        (NormRect(0, 0.5, 1, 0.5), "아래쪽 50%"),
        (NormRect(0.5, 0, 0.5, 0.5), "오른쪽 위 50×50%"),
    ],
)
def test_describe_rect(rect, text) -> None:
    assert describe_rect(rect) == text
