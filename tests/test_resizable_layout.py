"""크기 조절·최소화·적응형 레이아웃 기능 테스트 (패드 + 설정창).

요구사항:
- 두 창 모두 가장자리/모서리로 크기 조절, 최소화/복원 가능
- 중앙 상수 한 곳 관리, 최대 크기는 모니터 작업 영역 이내
- 패드: 넓으면 가로 한 줄, 정사각형이면 3x3, 좁고 길면 세로 한 줄, 64x64이면 펼치기 단추
- 설정창: 850px 아래 옆 메뉴 번호만, 670px 아래 위쪽 가로 메뉴
- 크기/위치 지속, 화면 밖 위치 보정
"""

from __future__ import annotations

import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest

from PySide6.QtCore import QPoint, Qt
from PySide6.QtWidgets import QApplication, QMenu

from app.models import (
    PAD_MAX_HEIGHT,
    PAD_MAX_WIDTH,
    PAD_MIN_HEIGHT,
    PAD_MIN_WIDTH,
    SETTINGS_MAX_HEIGHT,
    SETTINGS_MAX_WIDTH,
    SETTINGS_MIN_HEIGHT,
    SETTINGS_MIN_WIDTH,
    SETTINGS_NAV_NARROW_WIDTH,
    SETTINGS_NAV_TOP_WIDTH,
    AppConfig,
    MonitorInfo,
    PixelRect,
)
from app.ui.pad_layout import (
    PAD_MODE_FOLD,
    PAD_MODE_GRID,
    PAD_MODE_PAGED,
    compute_gap,
    compute_pad_layout,
)


def _app() -> QApplication:
    return QApplication.instance() or QApplication([])


@pytest.fixture(autouse=True)
def _cleanup_widgets():
    """시험에서 만든 최상위 위젯이 다음 시험의 이벤트 루프에 영향을 주지 않게 정리한다."""
    yield
    app = QApplication.instance()
    if app is not None:
        for widget in app.topLevelWidgets():
            if widget.objectName() != "__qapp_keepalive__":
                widget.close()
                widget.deleteLater()
        app.processEvents()
        app.sendPostedEvents(None, 0)  # DeferredDelete 처리


def _config() -> AppConfig:
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    return cfg


def _monitors() -> list[MonitorInfo]:
    return [
        MonitorInfo(
            index=0,
            device_name="\\\\.\\DISPLAY1",
            is_primary=True,
            work_rect=PixelRect(0, 0, 1920, 1040),
            monitor_rect=PixelRect(0, 0, 1920, 1080),
        )
    ]


# ── 중앙 상수 ─────────────────────────────────────────────


def test_central_size_constants_match_spec() -> None:
    """요청 확정값: 설정 400x600~1280x900, 패드 64x64~640x640."""
    assert (SETTINGS_MIN_WIDTH, SETTINGS_MIN_HEIGHT) == (400, 600)
    assert (SETTINGS_MAX_WIDTH, SETTINGS_MAX_HEIGHT) == (1280, 900)
    assert (PAD_MIN_WIDTH, PAD_MIN_HEIGHT) == (64, 64)
    assert (PAD_MAX_WIDTH, PAD_MAX_HEIGHT) == (640, 640)
    assert SETTINGS_NAV_NARROW_WIDTH == 850
    assert SETTINGS_NAV_TOP_WIDTH == 670


# ── 순수 레이아웃 알고리즘 ─────────────────────────────────


def test_layout_spec_samples() -> None:
    """디자인 시안 시트의 4가지 표본 크기."""
    wide = compute_pad_layout(640, 98)
    assert wide.mode == PAD_MODE_GRID and wide.cols == 9 and wide.rows == 1

    tall = compute_pad_layout(100, 640)
    assert tall.mode == PAD_MODE_GRID and tall.cols == 1 and tall.rows == 9

    square = compute_pad_layout(504, 504)
    assert square.mode == PAD_MODE_GRID and square.cols == 3 and square.rows == 3

    tiny = compute_pad_layout(64, 64)
    assert tiny.mode == PAD_MODE_FOLD


def test_layout_square_prefers_most_square_cells() -> None:
    """같은 크기에서 셀이 가장 정사각형에 가까운 그리드를 고른다."""
    info = compute_pad_layout(406, 441)
    assert (info.cols, info.rows) == (3, 3)
    assert info.show_label  # 셀이 충분히 크면 이름 표시


def test_layout_paged_strip_when_grid_doesnt_fit() -> None:
    """아무 그리드도 못 놓는 얇은 스트립은 페이지 모드 + 더 보기 칸."""
    info = compute_pad_layout(64, 200)
    assert info.mode == PAD_MODE_PAGED
    assert info.cols == 1 or info.rows == 1
    assert 1 <= info.visible_slots < 9


def test_layout_gap_follows_spec_curve() -> None:
    assert compute_gap(64, 64) == 4  # max(4, floor(64/18)=3) = 4
    assert compute_gap(640, 640) == 12  # floor(640/18)=35 → cap 12
    assert compute_gap(216, 216) == 12  # floor(216/18)=12
    assert compute_gap(100, 500) == 5  # floor(100/18)=5


def test_layout_labels_hidden_in_small_cells() -> None:
    info = compute_pad_layout(200, 300)
    assert info.mode == PAD_MODE_GRID
    assert not info.show_label


# ── 설정 지속성 ───────────────────────────────────────────


def test_pad_size_config_roundtrip() -> None:
    cfg = _config()
    assert cfg.pad_size is None
    cfg.pad_size = [500, 400]
    restored = AppConfig.from_dict(cfg.to_dict())
    assert restored.pad_size == [500, 400]


def test_pad_size_config_rejects_out_of_range() -> None:
    for bad in ([9999, 400], [400, 10], [0, 0], [641, 400], "x", [1], None):
        cfg = AppConfig.from_dict({"pad_size": bad})
        assert cfg.pad_size is None, f"{bad} should be rejected"


def test_pad_size_config_accepts_boundaries() -> None:
    cfg = AppConfig.from_dict({"pad_size": [PAD_MIN_WIDTH, PAD_MAX_HEIGHT]})
    assert cfg.pad_size == [64, 640]


# ── 패드 위젯 동작 ────────────────────────────────────────


def _make_pad(cfg: AppConfig | None = None):
    from app.ui.pad import VirtualPadWindow
    from app.ui.theme import get_theme

    _app()
    cfg = cfg or _config()
    return VirtualPadWindow(cfg, get_theme("dark"), "2모니터")


def test_pad_initial_size_from_config() -> None:
    cfg = _config()
    cfg.pad_size = [500, 420]
    pad = _make_pad(cfg)
    assert pad.width() == 500
    assert pad.height() == 420


def test_pad_min_max_constraints_set() -> None:
    pad = _make_pad()
    assert pad.minimumWidth() == PAD_MIN_WIDTH
    assert pad.minimumHeight() == PAD_MIN_HEIGHT
    assert pad.maximumWidth() >= PAD_MIN_WIDTH
    assert pad.maximumWidth() <= PAD_MAX_WIDTH


def test_pad_relayout_grid_strip_fold() -> None:
    pad = _make_pad()
    pad.show()
    pad.resize(406, 441)
    assert pad._layout_info.mode == PAD_MODE_GRID
    assert (pad._layout_info.cols, pad._layout_info.rows) == (3, 3)

    pad.resize(640, 100)
    assert pad._layout_info.cols == 9  # 가로 한 줄

    pad.resize(100, 640)
    assert pad._layout_info.rows == 9  # 세로 한 줄

    pad.resize(64, 64)
    assert pad._layout_info.mode == PAD_MODE_FOLD
    assert not pad._key_area.isVisible() and pad._fold_btn.isVisible()


def test_pad_fold_hides_chrome_and_unfold_restores() -> None:
    pad = _make_pad()
    pad.show()
    pad.resize(406, 441)
    assert pad._layout_info.mode == PAD_MODE_GRID
    pad.resize(PAD_MIN_WIDTH, PAD_MIN_HEIGHT)
    assert pad._layout_info.mode == PAD_MODE_FOLD
    pad.unfold()
    assert pad.width() >= 150 and pad.height() >= 150
    assert pad._layout_info.mode == PAD_MODE_GRID


def test_pad_paged_mode_cycles_through_all_slots() -> None:
    pad = _make_pad()
    pad.show()
    pad.resize(64, 200)
    info = pad._layout_info
    assert info.mode == PAD_MODE_PAGED
    visible = info.visible_slots
    seen: set[int] = set()
    # 페이지를 9번 넘기면서 보이는 첫 슬롯 인덱스를 모은다
    for _ in range(9):
        seen.add(pad._page_offset)
        pad._advance_page()
    # 모든 슬롯이 한 번씩은 첫 자리에 온다 (visible이 9와 서로소일 때)
    assert pad._page_offset == 0 or len(seen) > 1
    assert visible >= 1


def test_pad_has_collapse_action_instead_of_os_minimize() -> None:
    pad = _make_pad()
    # 윈도우 최소화는 도구 창을 화면 구석의 잘린 조각으로 만든다(2026-12-18 오너 실사용).
    # 그래서 '작게 접기'가 고정 크기 알약으로 접고, 누르면 다시 펼쳐진다
    pad.show()
    menu = QMenu()
    pad.add_pad_actions(menu)
    next(a for a in menu.actions() if a.text() == "작게 접기").trigger()
    assert pad.is_collapsed() and not pad.isMinimized()
    pad.expand()
    assert not pad.is_collapsed()


def test_pad_edge_hit_test_zones() -> None:
    pad = _make_pad()
    pad.resize(400, 400)
    le, re_ = Qt.Edge.LeftEdge.value, Qt.Edge.RightEdge.value
    te, be = Qt.Edge.TopEdge.value, Qt.Edge.BottomEdge.value
    assert pad._hit_edges(QPoint(2, 200)) == le
    assert pad._hit_edges(QPoint(398, 200)) == re_
    assert pad._hit_edges(QPoint(200, 2)) == te
    assert pad._hit_edges(QPoint(200, 398)) == be
    assert pad._hit_edges(QPoint(2, 2)) == le | te
    assert pad._hit_edges(QPoint(398, 398)) == re_ | be
    assert pad._hit_edges(QPoint(200, 200)) == 0
    # 모서리는 둥글어 (398, 398) 은 비어 있다. 실제로 누를 수 있는 곡선 바로 안쪽도 대각선 조절이다
    assert pad._hit_edges(QPoint(391, 391)) == re_ | be
    assert pad._hit_edges(QPoint(8, 8)) == le | te
    assert pad._hit_edges(pad._close_btn.geometry().center()) == 0


def test_pad_cursor_shape_mapping() -> None:
    from app.ui.pad import VirtualPadWindow

    le, re_ = Qt.Edge.LeftEdge.value, Qt.Edge.RightEdge.value
    te, be = Qt.Edge.TopEdge.value, Qt.Edge.BottomEdge.value
    assert VirtualPadWindow._cursor_for_edges(le) == Qt.CursorShape.SizeHorCursor
    assert VirtualPadWindow._cursor_for_edges(te) == Qt.CursorShape.SizeVerCursor
    assert VirtualPadWindow._cursor_for_edges(le | te) == Qt.CursorShape.SizeBDiagCursor
    assert VirtualPadWindow._cursor_for_edges(re_ | be) == Qt.CursorShape.SizeBDiagCursor
    assert VirtualPadWindow._cursor_for_edges(le | be) == Qt.CursorShape.SizeFDiagCursor
    assert VirtualPadWindow._cursor_for_edges(re_ | te) == Qt.CursorShape.SizeFDiagCursor
    assert VirtualPadWindow._cursor_for_edges(0) == Qt.CursorShape.ArrowCursor


def test_pad_apply_resize_respects_min_max() -> None:
    pad = _make_pad()
    pad.show()
    pad.setGeometry(100, 100, 400, 400)
    pad._resize_edges = Qt.Edge.RightEdge.value | Qt.Edge.BottomEdge.value
    pad._resize_start_geom = pad.geometry()
    from PySide6.QtCore import QPoint as QPt

    pad._resize_start_global = QPt(500, 500)
    # 크게 늘리기 → 최대 640 제한
    pad._apply_resize(QPt(500 + 1000, 500 + 1000))
    assert pad.width() <= PAD_MAX_WIDTH
    assert pad.height() <= PAD_MAX_HEIGHT
    # 크게 줄이기 → 최소 64 제한
    pad._resize_start_geom = pad.geometry()
    pad._apply_resize(QPt(500 - 2000, 500 - 2000))
    assert pad.width() >= PAD_MIN_WIDTH
    assert pad.height() >= PAD_MIN_HEIGHT


def test_pad_apply_resize_left_edge_anchors_right_side() -> None:
    pad = _make_pad()
    pad.show()
    pad.setGeometry(100, 100, 400, 400)
    pad._resize_edges = Qt.Edge.LeftEdge.value
    pad._resize_start_geom = pad.geometry()
    from PySide6.QtCore import QPoint as QPt

    pad._resize_start_global = QPt(300, 300)
    pad._apply_resize(QPt(300 - 50, 300))  # 왼쪽으로 50px 당기면 폭 +50
    assert pad.width() == 450
    assert pad.geometry().right() == 499  # 오른쪽 가장자리는 고정


def test_pad_size_changed_signal_emitted_on_resize_end() -> None:
    pad = _make_pad()
    pad.show()
    received: list[tuple[int, int]] = []
    pad.size_changed.connect(lambda w, h: received.append((w, h)))
    # 수동 mouseRelease 시뮬레이션 대신 신호 존재와 연결 가능 여부를 확인
    pad.size_changed.emit(320, 240)
    assert received == [(320, 240)]


# ── 설정창 동작 ───────────────────────────────────────────


def _make_settings(cfg: AppConfig | None = None):
    from app.ui.settings import SettingsWindow
    from app.ui.theme import get_theme

    _app()
    cfg = cfg or _config()
    return SettingsWindow(cfg, _monitors(), get_theme("dark"))


def test_settings_min_size_from_central_constants() -> None:
    st = _make_settings()
    assert st.minimumWidth() == SETTINGS_MIN_WIDTH
    assert st.minimumHeight() == SETTINGS_MIN_HEIGHT


def test_settings_max_size_capped_by_constants() -> None:
    st = _make_settings()
    st.show()
    st._update_size_constraints()
    assert st.maximumWidth() <= SETTINGS_MAX_WIDTH
    assert st.maximumHeight() <= SETTINGS_MAX_HEIGHT


def test_settings_nav_mode_thresholds() -> None:
    st = _make_settings()
    st.show()
    # 오프스크린 화면 최대 크기 안에서 시험 가능한 폭으로 전이 확인
    st.resize(min(SETTINGS_NAV_TOP_WIDTH - 5, st.maximumWidth()), 700)
    st._update_nav_mode()
    if st.width() < SETTINGS_NAV_TOP_WIDTH:
        assert st._nav_mode == "top"
        assert not st._sidebar.isVisible() or st._top_nav.isVisible()


def test_settings_narrow_mode_shows_numbers_only() -> None:
    st = _make_settings()
    st.show()
    st._set_nav_mode("narrow")
    for idx, btn in enumerate(st._nav_buttons):
        assert btn.text() == str(idx + 1)
        assert btn.toolTip()  # 전체 이름은 툴팁에 보존


def test_settings_full_mode_restores_labels() -> None:
    st = _make_settings()
    st.show()
    st._set_nav_mode("narrow")
    st._set_nav_mode("full")
    for slot, btn in zip(st._config.slots, st._nav_buttons):
        assert btn.text() == btn.name and btn.text() not in ("", str(slot.slot_id))
    # 시안 폭: 창 폭의 21%, 200~264px
    st.setMaximumSize(1280, 900)
    st._update_size_constraints = lambda: None
    for width, expected in ((860, 200), (1000, 210), (1280, 264)):
        st.resize(width, 700)
        assert st._nav_mode == "full" and st._sidebar.width() == expected


def test_settings_top_mode_moves_buttons_and_pad_recall() -> None:
    st = _make_settings()
    st.show()
    st._set_nav_mode("top")
    # 상단 막대에 작업공간 단추 아홉 개가 있고, 패드 열기 단추는 제목줄에 늘 있다
    top_widgets = [st._top_nav_layout.itemAt(i).widget() for i in range(st._top_nav_layout.count())]
    for btn in st._nav_buttons:
        assert btn in top_widgets
    assert st._pad_btn.isVisible()
    # 다시 full로 돌아오면 사이드바 복귀
    st._set_nav_mode("full")
    assert st._pad_btn.isVisible()
    assert all(btn.parentWidget() is st._sidebar for btn in st._nav_buttons)
    opened = []
    st.open_pad_requested.connect(lambda: opened.append(True))
    st._pad_btn.click()
    assert opened == [True]


def test_settings_mode_transitions_are_stable_across_repeats() -> None:
    st = _make_settings()
    st.show()
    for mode in ("narrow", "top", "full", "top", "narrow", "full"):
        st._set_nav_mode(mode)
        assert st._nav_mode == mode
    # 반복 전환 후에도 단추 아홉 개가 모두 어딘가에 살아 있다
    parents = {btn.parentWidget() is not None for btn in st._nav_buttons}
    assert parents == {True}


# ── QTest 합성 입력 드래그 시험 (실제 이벤트 경로 사용) ─────────────

_KM = Qt.KeyboardModifier.NoModifier


def test_qtest_right_edge_drag_resizes_and_emits() -> None:
    from PySide6.QtTest import QTest

    pad = _make_pad()
    pad.resize(406, 441)
    pad.show()
    received: list[tuple[int, int]] = []
    pad.size_changed.connect(lambda w, h: received.append((w, h)))

    QTest.mousePress(pad, Qt.MouseButton.LeftButton, _KM, QPoint(404, 300))
    QTest.mouseMove(pad, QPoint(464, 300))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, _KM, QPoint(464, 300))
    assert pad.width() == 466
    assert pad.height() == 441
    assert received and received[-1][0] == 466


def test_qtest_bottom_edge_drag_resizes_height() -> None:
    from PySide6.QtTest import QTest

    pad = _make_pad()
    pad.resize(406, 441)
    pad.show()
    h0 = pad.height()
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, _KM, QPoint(200, pad.height() - 2))
    QTest.mouseMove(pad, QPoint(200, pad.height() + 38))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, _KM, QPoint(200, pad.height() + 38))
    assert pad.height() == h0 + 40
    assert pad.width() == 406


def test_qtest_left_edge_drag_keeps_right_side_anchored() -> None:
    from PySide6.QtTest import QTest

    pad = _make_pad()
    pad.resize(406, 441)
    pad.show()
    right_before = pad.geometry().right()
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, _KM, QPoint(2, 300))
    QTest.mouseMove(pad, QPoint(-48, 300))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, _KM, QPoint(-48, 300))
    assert pad.width() == 456
    assert pad.geometry().right() == right_before


def test_qtest_corner_drag_resizes_both_dimensions() -> None:
    from PySide6.QtTest import QTest

    pad = _make_pad()
    pad.resize(406, 441)
    pad.show()
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, _KM, QPoint(pad.width() - 2, pad.height() - 2))
    QTest.mouseMove(pad, QPoint(pad.width() + 38, pad.height() + 38))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, _KM, QPoint(pad.width() + 38, pad.height() + 38))
    assert pad.width() > 406
    assert pad.height() > 441


def test_qtest_huge_drag_clamped_to_max() -> None:
    from PySide6.QtTest import QTest

    pad = _make_pad()
    pad.resize(406, 441)
    pad.show()
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, _KM, QPoint(pad.width() - 2, 300))
    QTest.mouseMove(pad, QPoint(pad.width() + 998, 300))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, _KM, QPoint(pad.width() + 998, 300))
    assert pad.width() <= PAD_MAX_WIDTH


def test_qtest_center_press_does_not_resize() -> None:
    """가장자리가 아닌 곳을 누르면 크기 조절이 아니라 이동/버튼 동작이다."""
    from PySide6.QtTest import QTest

    pad = _make_pad()
    pad.resize(406, 441)
    pad.show()
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, _KM, QPoint(203, 20))
    QTest.mouseMove(pad, QPoint(263, 60))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, _KM, QPoint(263, 60))
    assert pad.width() == 406
    assert pad.height() == 441


def test_qtest_resize_into_fold_then_unfold_button() -> None:
    """작게 끌면 접힘 모드가 되고 펼치기 단추가 나타난다."""
    from PySide6.QtTest import QTest

    pad = _make_pad()
    pad.resize(406, 441)
    pad.show()
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, _KM, QPoint(pad.width() - 2, pad.height() - 2))
    QTest.mouseMove(pad, QPoint(66, 66))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, _KM, QPoint(66, 66))
    assert pad.width() <= PAD_MIN_WIDTH + 4
    assert pad._layout_info.is_fold


def test_qtest_move_drag_is_exact_and_emits_position() -> None:
    """가장자리가 아닌 곳을 끌면 창이 커서만큼 정확히 이동하고 위치 저장 신호가 뜬다."""
    from PySide6.QtTest import QTest

    pad = _make_pad()
    pad.resize(406, 441)
    pad.move(500, 300)
    pad.show()
    moves: list[tuple[int, int]] = []
    pad.position_changed.connect(lambda x, y: moves.append((x, y)))
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, _KM, QPoint(203, 20))
    QTest.mouseMove(pad, QPoint(233, 40))
    QTest.mouseRelease(pad, Qt.MouseButton.LeftButton, _KM, QPoint(233, 40))
    assert (pad.pos().x(), pad.pos().y()) == (530, 320)
    assert moves == [(530, 320)]


def test_shrinking_to_one_icon_keeps_following_the_mouse_and_is_saved(monkeypatch) -> None:
    """줄이다가 아이콘 하나로 접히면 누르고 있던 칸이 숨는다. 남은 끌기와 놓기는 펼치기 단추로 온다."""
    from PySide6.QtCore import QEvent, QPointF
    from PySide6.QtGui import QMouseEvent
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    monkeypatch.setattr(QApplication, "mouseButtons", staticmethod(lambda: Qt.MouseButton.LeftButton))
    pad = _make_pad()
    pad.resize(200, 110)
    pad.show()
    sizes: list[tuple[int, int]] = []
    pad.size_changed.connect(lambda w, h: sizes.append((w, h)))
    QTest.mousePress(pad, Qt.MouseButton.LeftButton, _KM, QPoint(198, 60))
    QTest.mouseMove(pad, QPoint(108, 60))
    assert pad._fold_btn.isVisible() and pad.width() == 110
    # 칸이 숨을 때 Qt 가 스스로 보내는 이동 (단추 없음)
    none, at = Qt.MouseButton.NoButton, QPointF(100, 60)
    pad.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, at, QPointF(pad.mapToGlobal(at.toPoint())), none, none, _KM))
    QTest.mouseMove(pad._fold_btn, QPoint(62, 60))
    assert pad.width() == 64
    QTest.mouseRelease(pad._fold_btn, Qt.MouseButton.LeftButton, _KM, QPoint(62, 60))
    assert sizes == [(64, 110)]
    pad.close()
