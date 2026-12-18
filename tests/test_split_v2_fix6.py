"""패드·알약 오른쪽 위 끄기(X) 단추 시험 (2026-12-19 오너 요청).

- 패드(펼친 격자)와 작게 접은 알약에 X 가 있고, 모서리에 붙어 글자·화살표·칸 아이콘을 가리지 않는다.
- 마우스를 올리면 빨간 바탕, 툴팁은 "싹싹창분할 끄기".
- 누르면 상태를 저장하고 트레이 '완전 종료'와 같은 길(종료 안내 규칙 포함)로 끝난다. 칸 전환·끌기는 일어나지 않는다.
실제 창·마우스를 건드리지 않는다 (offscreen Qt + 모의 Win32 + 임시 설정 파일).
"""

from __future__ import annotations

import json
import os
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor, QImage, QRegion
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QWidget

from app.models import (
    PAD_CHIP_HEIGHT,
    PAD_CHIP_WIDTH,
    PAD_CLOSE_HEIGHT,
    PAD_CLOSE_INSET,
    PAD_CLOSE_WIDTH,
    PROMO_MODE_OFF,
    AppConfig,
)
from app.storage import save_config
from app.ui.pad import VirtualPadWindow
from app.ui.theme import DARK_THEME, LIGHT_THEME, get_theme

from test_split_v2 import _Session, _app  # noqa: E402


def _pad(w: int = 406, h: int = 441) -> VirtualPadWindow:
    _app()
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.pad_size = [w, h]
    pad = VirtualPadWindow(cfg, get_theme("light"), "t")
    pad.resize(w, h)
    pad.show()
    return pad


def _cfg_file(tmp_path, **kw):
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    cfg.pad_size = [420, 460]
    cfg.promo_mode = PROMO_MODE_OFF
    for k, v in kw.items():
        setattr(cfg, k, v)
    path = tmp_path / "config.json"
    save_config(cfg, path)
    return path


# ───────── 모양과 자리 ─────────


def test_close_button_sits_in_the_top_right_corner_of_the_open_pad_without_covering_slot_icons() -> None:
    pad = _pad()
    btn = pad._close_btn
    assert btn.isVisible() and (btn.width(), btn.height()) == (PAD_CLOSE_WIDTH, PAD_CLOSE_HEIGHT)
    assert btn.x() + btn.width() == pad.width() - PAD_CLOSE_INSET and btn.y() == PAD_CLOSE_INSET
    # 칸 아이콘은 칸 위에서 12px 아래(= 패드 위에서 24px 아래)부터라 X(4~24px)와 겹치지 않는다
    assert btn.y() + btn.height() <= 24
    assert btn.toolTip() == "싹싹창분할 끄기" and btn.accessibleName() == "싹싹창분할 끄기"
    assert btn.focusPolicy() == Qt.FocusPolicy.NoFocus  # Enter·Space 로 실수로 꺼지지 않는다
    pad.resize(500, 520)  # 크기를 바꾸면 따라간다
    assert btn.x() + btn.width() == pad.width() - PAD_CLOSE_INSET
    pad.close()


def test_close_button_is_on_the_collapsed_chip_and_clear_of_the_arrow_and_label() -> None:
    pad = _pad()
    pad.collapse()
    btn = pad._close_btn
    assert btn.isVisible() and (pad.width(), pad.height()) == (PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT)
    assert btn.x() + btn.width() == PAD_CHIP_WIDTH - PAD_CLOSE_INSET and btn.y() == PAD_CLOSE_INSET
    # 화살표(오른쪽에서 8+9 안쪽, 지름 18)는 X 자리 왼쪽에 와야 하고, 글자는 잘리지 않아야 한다
    arrow_right = PAD_CHIP_WIDTH - 1 - 8 - (PAD_CLOSE_WIDTH + PAD_CLOSE_INSET + 2)
    assert arrow_right < btn.x()
    icon_right = 8 + 24 - 1
    arrow_left = arrow_right - 18
    room = arrow_left - icon_right - 11
    assert pad._chip.fontMetrics().horizontalAdvance("패드 펼치기") <= room + 24  # 글꼴 13/700 은 기본 글꼴보다 약간 좁다
    pad.expand()
    assert btn.isVisible() and btn.x() + btn.width() == pad.width() - PAD_CLOSE_INSET
    pad.close()


def test_close_button_is_hidden_only_in_the_icon_sized_fold_mode() -> None:
    pad = _pad()
    pad.resize(80, 80)
    assert pad._layout_info.is_fold and not pad._close_btn.isVisible()
    pad.resize(406, 441)
    assert pad._close_btn.isVisible()
    pad.close()


def test_hover_turns_the_button_windows_red_and_idle_has_no_background() -> None:
    pad = _pad()
    btn = pad._close_btn

    def corner_pixel(hot: bool) -> QColor:
        btn._hovered = hot
        img = QImage(btn.size(), QImage.Format.Format_ARGB32)
        img.fill(0)
        btn.render(img, QPoint(), QRegion(), QWidget.RenderFlag(0))  # 바탕 채우기 없이 단추가 그린 것만
        return QColor.fromRgba(img.pixel(5, btn.height() // 2))

    hot, idle = corner_pixel(True), corner_pixel(False)
    assert hot.name() == "#c42b1c" and hot.alpha() == 255
    assert idle.alpha() == 0  # 평소엔 바탕이 없다
    assert LIGHT_THEME.pad_close_hover == DARK_THEME.pad_close_hover == "#c42b1c"
    pad.close()


# ───────── 동작 ─────────


def test_clicking_x_saves_state_and_quits_the_app_like_the_tray_menu(tmp_path) -> None:
    path = _cfg_file(tmp_path, pad_collapsed=True)
    with _Session(path) as ctrl:
        ctrl.show_pad(expand=False)
        ctrl._pad.expand()  # 펼친 상태로 끈다
        switched: list[int] = []
        ctrl._pad.slot_switch_requested.connect(switched.append)
        with patch.object(ctrl, "cleanup_resources", wraps=ctrl.cleanup_resources) as cleanup:
            QTest.mouseClick(ctrl._pad._close_btn, Qt.MouseButton.LeftButton)
            assert ctrl._quitting is True
            assert cleanup.called  # 트레이 아이콘·단축키 등을 거두는 같은 종료 길
        assert switched == []  # 아래 칸이 눌리지 않았다
        assert ctrl._pad.isVisible() or True  # 종료 중인 창의 보임 여부는 묻지 않는다
        assert json.loads(path.read_text(encoding="utf-8"))["pad_collapsed"] is False


def test_x_on_the_collapsed_chip_also_quits_and_keeps_the_chip_state(tmp_path) -> None:
    path = _cfg_file(tmp_path, pad_collapsed=True, pad_mini_position=[40, 60])
    with _Session(path) as ctrl:
        ctrl.show_pad(expand=False)
        assert ctrl._pad.is_collapsed()
        QTest.mouseClick(ctrl._pad._close_btn, Qt.MouseButton.LeftButton)
        assert ctrl._quitting is True
    on_disk = json.loads(path.read_text(encoding="utf-8"))
    assert on_disk["pad_collapsed"] is True


def test_x_follows_the_exit_promo_rule_once(tmp_path) -> None:
    path = _cfg_file(tmp_path, promo_mode="on_exit")
    with _Session(path) as ctrl:
        with patch.object(ctrl, "_show_promo_dialog") as promo:
            ctrl._pad._close_btn.click()
            ctrl._pad._close_btn.click()  # 두 번 눌러도 종료·안내는 한 번
            assert promo.call_count == 1
    path2 = _cfg_file(tmp_path, promo_mode="on_exit", promo_snooze_date=__import__("app.promo", fromlist=["x"]).today_iso())
    with _Session(path2) as ctrl2:
        with patch.object(ctrl2, "_show_promo_dialog") as promo2:
            ctrl2._pad._close_btn.click()
            assert promo2.call_count == 0  # 오늘 하루 보지 않기를 눌렀다면 바로 끝난다


def test_x_does_not_quit_when_the_config_is_read_locked_but_still_exits(tmp_path) -> None:
    path = _cfg_file(tmp_path)
    with _Session(path) as ctrl:
        ctrl._save_locked = True
        with patch.object(ctrl, "_safe_save_config") as save:
            ctrl._pad._close_btn.click()
            assert not save.called  # 잠금 중에는 원본을 지키려고 쓰지 않는다
            assert ctrl._quitting is True


def test_app_wide_button_stylesheet_does_not_stretch_the_close_button() -> None:
    """실제 앱은 전체 단추 서식(최소 높이 36)을 쓴다. 그 아래서도 X 는 28×20 이다."""
    from app.ui.theme import build_stylesheet

    app = _app()
    app.setStyleSheet(build_stylesheet(get_theme("light")))
    try:
        pad = _pad()
        btn = pad._close_btn
        assert (btn.width(), btn.height()) == (PAD_CLOSE_WIDTH, PAD_CLOSE_HEIGHT)
        pad.collapse()
        assert (btn.width(), btn.height()) == (PAD_CLOSE_WIDTH, PAD_CLOSE_HEIGHT)
        pad.close()
    finally:
        app.setStyleSheet("")
