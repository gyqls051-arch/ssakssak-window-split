"""설정 창: 작업공간 아홉 개의 배치와 전환·자석 스냅·일반 설정."""

from __future__ import annotations

import os
import uuid
from typing import Callable

from PySide6.QtCore import QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QActionGroup, QColor, QFontMetrics, QGuiApplication, QPainter
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME, APP_VERSION, RELEASES_URL
from app.matcher import is_same_title, same_app_windows, title_key
from app.models import (
    LAUNCH_POLICY_AUTO_LAUNCH,
    LAUNCH_POLICY_INHERIT,
    LAUNCH_POLICY_RUNNING_ONLY,
    PAD_LAYOUT_GRID,
    PAD_LAYOUT_STRIP,
    PAD_MODE_PINNED,
    PAD_MODE_POPUP,
    PROMO_MODE_OFF,
    PROMO_MODE_ON_EXIT,
    SETTINGS_MAX_HEIGHT,
    SETTINGS_MAX_WIDTH,
    SETTINGS_MIN_HEIGHT,
    SETTINGS_MIN_WIDTH,
    SETTINGS_NAV_NARROW_WIDTH,
    SETTINGS_NAV_TOP_WIDTH,
    SLOT_ACCENTS,
    SLOT_ICON_KEYS,
    THEME_DARK,
    THEME_LIGHT,
    AppConfig,
    AutoPlaceRule,
    LiveWindow,
    MonitorInfo,
    NormRect,
    SnapTemplate,
    SnapZone,
    WindowRule,
    WorkspaceSlot,
)
from app.monitor import topology_key
from app.ui.capture_dialog import MonitorPreviewCanvas
from app.ui.dialogs import ConfirmDialog, ToastOverlay, open_safe_external_url
from app.ui.icons import character_pixmap, color_icon, draw_vector_icon, make_app_icon, make_icon
from app.ui.theme import ThemeTokens, plain_label, ui_font
from app.ui.widgets import (
    EdgeGrips,
    ElideLabel,
    KeyboardFocusWindow,
    QuietCombo,
    SecondsSpin,
    Switch,
    TextPromptDialog,
    app_mark,
    describe_rect,
    icon_button,
    rule_line,
    start_window_move,
)
from app.win32_api import round_window_corners

PAGE_SLOT, PAGE_SWITCH, PAGE_SNAP, PAGE_GENERAL = range(4)
PAGE_TABS = ((PAGE_SWITCH, "전환"), (PAGE_SNAP, "자석 스냅"), (PAGE_GENERAL, "일반"))


def _clamp(low: float, value: float, high: float) -> int:
    return round(max(low, min(high, value)))


def preview_height(width: int, height: int) -> int:
    """시안 6-split-window 의 미리보기 높이. 창이 낮아지면 목록보다 먼저 줄어든다."""
    if width < SETTINGS_NAV_TOP_WIDTH:
        if height < 770:
            return _clamp(130, height - 470, 211)
        return 130 if width < 530 else _clamp(131, width * 0.33, 230)
    if height < 755:
        return _clamp(158, height - 440, 230)
    return _clamp(150, height * 0.32, 302)


def _clear_layout(layout) -> None:
    while layout.count():
        widget = layout.takeAt(0).widget()
        if widget is not None:
            widget.hide()
            widget.deleteLater()


class _NavButton(QPushButton):
    """작업공간 목록의 한 칸: 번호표와 이름."""

    focus_radius = 16.0

    def __init__(self, slot_id: int, theme: ThemeTokens) -> None:
        super().__init__()
        self.slot_id = slot_id
        self.theme = theme
        self.name = ""
        self.icon_key = ""
        self.active = False
        self.plain = False  # 위쪽 가로 줄: 번호표 바탕 없이 번호만
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def minimumSizeHint(self) -> QSize:
        return QSize(32, 32)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self.theme
        w, h = self.width(), self.height()
        wide = w > 120
        p.setPen(Qt.PenStyle.NoPen)
        radius = 16.0 if h >= 44 else 12.0
        if self.active or self.underMouse():
            p.setBrush(QColor(t.point if self.active else t.nav_hover))
            p.drawRoundedRect(QRectF(0, 0, w, h), radius, radius)
        side = min(32, h - 6, w - 6)
        badge = QRectF(12 if wide else (w - side) / 2, (h - side) / 2, side, side)
        if not self.plain:
            p.setBrush(QColor(t.point_ink if self.active else t.nav_badge))
            p.drawRoundedRect(badge, 10.0, 10.0)
        p.setPen(QColor(t.ink if not self.active else t.point_ink if self.plain else t.point))
        p.setFont(ui_font(17, 760))
        p.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(self.slot_id))
        if not wide:
            return
        ink = QColor(t.point_ink if self.active else t.ink)
        right = w - 12.0
        if self.icon_key and w > 190:
            draw_vector_icon(p, self.icon_key, QRectF(right - 18, (h - 18) / 2, 18, 18), ink, 1.7)
            right -= 26
        p.setPen(ink)
        p.setFont(ui_font(17, 710 if self.icon_key else 560, 96.0))
        box = QRectF(badge.right() + 12, 0, right - badge.right() - 12, h)
        p.drawText(
            box,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            p.fontMetrics().elidedText(self.name, Qt.TextElideMode.ElideRight, int(box.width())),
        )


class _NameEdit(QLineEdit):
    """작업공간 이름. 고치지 않을 때 자리가 모자라면 끝을 … 로 줄여 보여 준다."""

    def paintEvent(self, event) -> None:
        metrics = self.fontMetrics()
        room = self.contentsRect().width() - 4
        if self.hasFocus() or metrics.horizontalAdvance(self.text()) <= room:
            super().paintEvent(event)
            return
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        p.drawText(
            self.contentsRect().adjusted(2, 0, -2, 0),
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            metrics.elidedText(self.text(), Qt.TextElideMode.ElideRight, room),
        )


class _NavPanel(QWidget):
    """작업공간 목록. 아래에 자리가 남으면 캐릭터를 보여 준다."""

    def __init__(self, theme: ThemeTokens) -> None:
        super().__init__()
        self.theme = theme
        self.art_top = 0

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(self.theme.header))
        room = self.height() - self.art_top - 28
        if self.width() < 200 or room < 84:
            return
        size = min(room, self.width() * 0.5, 130.0)
        pm = character_pixmap()
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, True)
        p.translate(self.width() / 2, self.art_top + 14 + room / 2)
        p.rotate(-8)
        p.drawPixmap(QRectF(-size / 2, -size / 2, size * pm.width() / pm.height(), size), pm, QRectF(pm.rect()))


class _Header(QWidget):
    """앱 이름, 패드·설정 단추, 최소화·크게·닫기. 빈 곳을 끌면 창이 움직인다."""

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("Header")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(52)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            start_window_move(self.window())

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.window().toggle_large()


class _RuleRow(QWidget):
    """앱별 배치 한 줄: 표시 · 이름 · 자리 · 실행 정책 · 더 보기."""

    policy_changed = Signal(str)
    title_requested = Signal()
    window_menu_requested = Signal(QMenu)
    picked = Signal()
    remove_requested = Signal()

    def __init__(self, rule: WindowRule, index: int, theme: ThemeTokens) -> None:
        super().__init__()
        self._compact: bool | None = None
        label = rule.app_label + (f" #{rule.order_index + 1}" if rule.order_index > 0 else "")
        self._theme = theme
        self._color = theme.window_colors[index % len(theme.window_colors)]
        self._picked = False
        self._is_folder = rule.exe_name.lower() == "explorer.exe"
        self._mark = QLabel()
        self._mark.setTextFormat(Qt.TextFormat.PlainText)
        self._mark.setAlignment(Qt.AlignmentFlag.AlignCenter)
        if not self._is_folder:
            self._mark.setText(app_mark(rule.app_label, rule.exe_name))
        self._name = ElideLabel(label, role="name")
        self._name.setToolTip("\n".join(x for x in (label, rule.exe_path or rule.aumid or rule.exe_name) if x))
        self._pos = ElideLabel("", role="muted", mode=Qt.TextElideMode.ElideRight)
        self.policy = QuietCombo(pill=True)
        self.policy.setAccessibleName(f"{label} 실행 정책")
        for text, value in (
            ("기본값 따르기", LAUNCH_POLICY_INHERIT),
            ("켜진 것만 배치", LAUNCH_POLICY_RUNNING_ONLY),
            ("꺼진 것도 자동 실행", LAUNCH_POLICY_AUTO_LAUNCH),
        ):
            self.policy.addItem(text, value)
        self.policy.currentIndexChanged.connect(lambda _i: self.policy_changed.emit(str(self.policy.currentData())))
        self.more = icon_button("more", f"{label} 더 보기", theme.ink, 20, 32)
        menu = QMenu(self.more)
        windows_menu = menu.addMenu("이 자리에 놓을 창 고르기")
        windows_menu.aboutToShow.connect(lambda: self.window_menu_requested.emit(windows_menu))
        menu.addAction("제목으로 창 구분하기").triggered.connect(lambda: self.title_requested.emit())
        menu.addAction("목록에서 빼기").triggered.connect(lambda: self.remove_requested.emit())
        self.more.setMenu(menu)
        self._grid = QGridLayout(self)
        self.sync(rule)

    def sync(self, rule: WindowRule) -> None:
        pos = f"모니터 {rule.monitor_index + 1} · {describe_rect(rule.rect, rule.show_state == 'maximized')}"
        if rule.title_contains:
            pos += f" · 제목 '{rule.title_contains}'"
        self._pos.setText(pos)
        self._pos.setToolTip(pos)
        old = self.policy.blockSignals(True)
        self.policy.setCurrentIndex(max(0, self.policy.findData(rule.launch_policy)))
        self.policy.blockSignals(old)

    def set_picked(self, on: bool) -> None:
        """모니터 그림에서 고른 창과 같은 색으로 표시한다."""
        if on != self._picked:
            self._picked = on
            self._paint_mark()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.picked.emit()
        super().mousePressEvent(event)

    def _paint_mark(self) -> None:
        t, on = self._theme, self._picked
        ink = t.point_ink if on else t.window_ink
        self._mark.setStyleSheet(
            f"background: {t.point if on else self._color}; color: {ink}; font-size: 14px; font-weight: 760;"
            f" border-radius: {8 if self._compact else 11}px;"
        )
        if self._is_folder:
            side = 18 if self._compact else 20
            self._mark.setPixmap(make_icon("folder", ink, side).pixmap(side, side))

    def set_compact(self, compact: bool, narrow: bool) -> None:
        g = self._grid
        self.policy.setFixedWidth(168 if compact else (165 if narrow else 192))
        if compact == self._compact:
            return
        self._compact = compact
        size = 26 if compact else 34
        self._mark.setFixedSize(size, size)
        self._paint_mark()
        parts = (self._mark, self._name, self._pos, self.policy, self.more)
        for w in parts:
            g.removeWidget(w)
        g.setHorizontalSpacing(6 if compact else 10)
        self.more.setFixedWidth(28 if compact else 32)
        g.setVerticalSpacing(0)
        g.setColumnStretch(1, 1)
        if compact:
            g.setContentsMargins(0, 4, 0, 4)
            g.setColumnStretch(2, 0)
            g.addWidget(self._mark, 0, 0)
            g.addWidget(self._name, 0, 1)
            g.addWidget(self._pos, 1, 1)
            g.addWidget(self.policy, 0, 3, 2, 1)
            g.addWidget(self.more, 0, 4, 2, 1)
        else:
            g.setContentsMargins(0, 8, 0, 8)
            g.setColumnStretch(2, 1)
            for col, w in enumerate(parts):
                g.addWidget(w, 0, col)


class SettingsWindow(KeyboardFocusWindow, QMainWindow):
    """작업공간을 보고 고치는 창. 배치는 시안 6-split-window 를 따른다."""

    config_changed = Signal()
    window_state_changed = Signal()  # 창 위치·크기·페이지만 바뀜 (화면을 다시 그리지 않음)
    capture_slot_requested = Signal(int)
    switch_slot_requested = Signal(int)
    hotkeys_reload_requested = Signal()
    theme_changed = Signal(str)
    autostart_toggled = Signal(bool)
    check_update_requested = Signal()
    update_auto_check_toggled = Signal(bool)
    open_pad_requested = Signal()

    def __init__(
        self,
        config: AppConfig,
        monitors: list[MonitorInfo],
        theme: ThemeTokens,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._monitors = monitors
        self._theme = theme
        self._topo = topology_key(monitors)
        self._selected_slot_id: int = 1
        self.windows_provider: Callable[[], list[LiveWindow]] = list
        self._syncing = False
        self._nav_mode = ""  # resizeEvent가 생성자 도중에도 올 수 있어 미리 둔다
        self._normal_geometry: QRect | None = None
        self._rows: list[_RuleRow] = []
        self._row_key: tuple = ()
        self._tab_buttons: list[tuple[int, int, QPushButton]] = []
        self._option_heads: list[QVBoxLayout] = []
        self._option_bodies: list[QVBoxLayout] = []
        self._switches: list[Switch] = []
        self._dirty_hotkey_values: dict[int, str] = {}
        self._geometry_save_timer = QTimer(self)
        self._geometry_save_timer.setSingleShot(True)
        self._geometry_save_timer.setInterval(450)
        self._geometry_save_timer.timeout.connect(self._commit_window_state)

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(make_app_icon())
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowSystemMenuHint
            | Qt.WindowType.WindowMinMaxButtonsHint
        )
        self.resize(900, 760)
        self.setMinimumSize(SETTINGS_MIN_WIDTH, SETTINGS_MIN_HEIGHT)
        self.setMaximumSize(SETTINGS_MAX_WIDTH, SETTINGS_MAX_HEIGHT)
        self._restore_window_geometry(config.settings_geometry)

        root_widget = QWidget()
        root_widget.setObjectName("RootSurface")
        self.setCentralWidget(root_widget)
        outer = QVBoxLayout(root_widget)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_header())

        # 작업공간 목록은 넓으면 왼쪽, 670px 아래에서는 제목줄 밑으로 간다
        self._nav_buttons = [_NavButton(sid, theme) for sid in range(1, 10)]
        for btn in self._nav_buttons:
            btn.clicked.connect(lambda _c=False, s=btn.slot_id: self._open_slot(s))
        self._top_nav = _NavPanel(theme)
        self._top_nav_layout = QHBoxLayout(self._top_nav)
        self._top_nav_layout.setContentsMargins(12, 4, 12, 10)
        self._top_nav_layout.setSpacing(3)
        outer.addWidget(self._top_nav)

        self._sidebar = _NavPanel(theme)
        self._side_layout = QVBoxLayout(self._sidebar)
        self._side_layout.setSpacing(0)
        self._nav_title = plain_label("작업공간", role="section")
        self._side_layout.addWidget(self._nav_title)
        self._side_layout.addStretch(1)

        pane = QHBoxLayout()
        pane.setContentsMargins(0, 0, 0, 0)
        pane.setSpacing(0)
        pane.addWidget(self._sidebar)
        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_slots_page())
        self._pages.addWidget(self._build_policy_page())
        self._pages.addWidget(self._build_snap_page())
        self._pages.addWidget(self._build_general_page())
        pane.addWidget(self._pages, 1)
        outer.addLayout(pane, 1)

        self._toast = ToastOverlay(theme, root_widget)
        self._init_focus_ring(theme)
        self._grips = EdgeGrips(self)

        self.refresh_all(config, monitors, theme)
        self._set_page_visual(config.settings_page)
        self._apply_responsive()
        self._geometry_save_timer.stop()

    def _build_header(self) -> QWidget:
        ink = self._theme.ink
        header = _Header()
        lay = QHBoxLayout(header)
        lay.setContentsMargins(14, 0, 6, 0)
        lay.setSpacing(0)
        icon = QLabel()
        icon.setPixmap(make_app_icon().pixmap(26, 26))
        lay.addWidget(icon)
        lay.addSpacing(8)
        lay.addWidget(plain_label(APP_NAME))
        lay.addStretch(1)
        self._header_buttons: list[tuple[QPushButton, str]] = []
        for attr, name, label, handler in (
            ("_pad_btn", "grid", "패드 열기", self.open_pad_requested.emit),
            ("_gear_btn", "settings", "설정", self._toggle_options),
            ("_min_btn", "min", "최소화", self.showMinimized),
            ("_max_btn", "max", "크게 보기", self.toggle_large),
            ("_close_btn", "close", "닫기", self.close),
        ):
            btn = icon_button(name, label, ink, 17, 40)
            btn.clicked.connect(lambda _c=False, fn=handler: fn())
            setattr(self, attr, btn)
            self._header_buttons.append((btn, name))
            lay.addWidget(btn)
            if attr == "_gear_btn":
                lay.addSpacing(4)
        return header

    # ── 작업공간 한 곳 ──
    def _build_slots_page(self) -> QWidget:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._work_scroll = scroll
        host = QWidget()
        self._work = QVBoxLayout(host)
        self._work.setSpacing(0)

        head = QHBoxLayout()
        head.setSpacing(6)
        self._slot_name_edit = _NameEdit()
        self._slot_name_edit.setObjectName("SlotName")
        self._slot_name_edit.setAccessibleName("작업공간 이름")
        self._slot_name_edit.setToolTip("눌러서 이름 바꾸기")
        self._slot_name_edit.setPlaceholderText("빈 공간")
        self._slot_name_edit.setMaxLength(28)
        self._slot_name_edit.editingFinished.connect(self._save_slot_meta)
        head.addWidget(self._slot_name_edit, 1)
        self._monitor_btn = QPushButton()
        self._monitor_btn.setProperty("variant", "bare")
        self._monitor_btn.setToolTip("연결된 모니터 보기")
        self._monitor_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._monitor_menu = QMenu(self._monitor_btn)
        self._monitor_btn.setMenu(self._monitor_menu)
        head.addWidget(self._monitor_btn)
        self._slot_more_btn = icon_button("more", "아이콘, 색, 비우기", self._theme.ink, 20)
        self._slot_menu = QMenu(self._slot_more_btn)
        self._slot_menu.aboutToShow.connect(self._fill_slot_menu)
        self._slot_more_btn.setMenu(self._slot_menu)
        head.addWidget(self._slot_more_btn)
        self._work.addLayout(head)

        self._monitor_canvas = MonitorPreviewCanvas(self._monitors, [], self._theme)
        self._monitor_canvas.window_clicked.connect(self._pick_window)
        self._preview_gap = QVBoxLayout()
        self._preview_gap.addWidget(self._monitor_canvas)
        self._work.addLayout(self._preview_gap)

        list_head = QHBoxLayout()
        list_head.addWidget(plain_label("앱별 배치", role="section"))
        list_head.addStretch(1)
        self._rule_count = plain_label("", role="muted")
        list_head.addWidget(self._rule_count)
        self._work.addLayout(list_head)
        self._work.addSpacing(6)

        self._rows_layout = QVBoxLayout()
        self._rows_layout.setSpacing(0)
        self._work.addLayout(self._rows_layout)
        self._empty_note = plain_label(
            "저장한 앱이 없습니다. 쓰고 싶은 대로 창을 놓은 다음 아래의 '현재 화면 저장'을 누르세요.",
            role="muted",
            word_wrap=True,
        )
        self._work.addWidget(self._empty_note)
        self._work.addStretch(1)
        scroll.setWidget(host)
        col.addWidget(scroll, 1)

        self._controls = QHBoxLayout()
        self._controls.setSpacing(10)
        self._capture_btn = QPushButton(" 현재 화면 저장")
        self._capture_btn.setProperty("scale", "bar")
        self._capture_btn.setAccessibleName("현재 화면 저장")
        self._capture_btn.setIconSize(QSize(20, 20))
        self._capture_btn.clicked.connect(lambda: self.capture_slot_requested.emit(self._selected_slot_id))
        self._controls.addWidget(self._capture_btn)
        self._controls.addStretch(1)
        self._test_switch_btn = QPushButton("지금 전환 ")
        self._test_switch_btn.setProperty("scale", "bar")
        self._test_switch_btn.setProperty("variant", "primary")
        self._test_switch_btn.setAccessibleName("지금 전환")
        self._test_switch_btn.setIconSize(QSize(20, 20))
        self._test_switch_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)
        self._test_switch_btn.clicked.connect(lambda: self.switch_slot_requested.emit(self._selected_slot_id))
        self._controls.addWidget(self._test_switch_btn)
        col.addLayout(self._controls)
        return page

    def _fill_slot_menu(self) -> None:
        """작업공간의 아이콘·색과 비우기."""
        menu, slot = self._slot_menu, self._config.get_slot(self._selected_slot_id)
        menu.clear()
        for title, items, current, setter, icon_of in (
            ("아이콘", SLOT_ICON_KEYS, slot.icon, self._set_slot_icon, lambda k: make_icon(k, self._theme.ink, 18)),
            ("색", SLOT_ACCENTS, slot.accent, self._set_slot_accent, color_icon),
        ):
            sub = menu.addMenu(title)
            group = QActionGroup(sub)
            for value, label in items:
                act = sub.addAction(icon_of(value), label + ("  (지금)" if value == current else ""))
                act.setCheckable(True)
                act.setChecked(value == current)
                group.addAction(act)
                act.triggered.connect(lambda _c=False, v=value, fn=setter: fn(v))
        menu.addSeparator()
        self._clear_action = menu.addAction("작업공간 비우기")
        self._clear_action.setEnabled(slot.active_rule_count(self._topo) > 0)
        self._clear_action.triggered.connect(lambda: self._confirm_clear_slot())

    # ── 설정 화면 공통 틀 ──
    def _option_page(self, page_index: int) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget()
        col = QVBoxLayout(page)
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)
        top = QVBoxLayout()
        top.setSpacing(12)
        top.addWidget(plain_label("설정", role="title"))
        tabs = QHBoxLayout()
        tabs.setSpacing(4)
        for index, label in PAGE_TABS:
            btn = QPushButton(label)
            btn.setProperty("variant", "tab")
            btn.setProperty("active", "true" if index == page_index else "false")
            btn.clicked.connect(lambda _c=False, i=index: self._open_tab(i))
            tabs.addWidget(btn)
            self._tab_buttons.append((page_index, index, btn))
        tabs.addStretch(1)
        top.addLayout(tabs)
        col.addLayout(top)
        self._option_heads.append(top)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setSpacing(10)
        self._option_bodies.append(lay)
        scroll.setWidget(host)
        col.addWidget(scroll, 1)
        return page, lay

    @staticmethod
    def _section(lay: QVBoxLayout, title: str, first: bool = False) -> None:
        if not first:
            lay.addSpacing(10)
            lay.addWidget(rule_line())
            lay.addSpacing(10)
        lay.addWidget(plain_label(title, role="section"))

    @staticmethod
    def _note(lay: QVBoxLayout, text: str) -> None:
        lay.addWidget(plain_label(text, role="muted", word_wrap=True))

    def _switch(self, lay: QVBoxLayout, text: str, handler: Callable) -> Switch:
        sw = Switch(text, self._theme)
        sw.toggled.connect(handler)
        self._switches.append(sw)
        lay.addWidget(sw)
        return sw

    @staticmethod
    def _field_row(lay: QVBoxLayout, text: str, field: QWidget) -> None:
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(plain_label(text, word_wrap=True), 1)
        field.setAccessibleName(text)
        row.addWidget(field)
        lay.addLayout(row)

    @staticmethod
    def _combo(items, handler: Callable, width: int = 210) -> QuietCombo:
        combo = QuietCombo()
        for text, value in items:
            combo.addItem(text, value)
        combo.currentIndexChanged.connect(handler)
        combo.setFixedWidth(width)
        return combo

    # ── 설정: 전환 ──
    def _build_policy_page(self) -> QWidget:
        page, lay = self._option_page(PAGE_SWITCH)
        self._section(lay, "꺼져 있는 앱", first=True)
        self._rb_running_only = QRadioButton("켜진 것만 배치")
        self._rb_auto_launch = QRadioButton("꺼진 것도 자동 실행")
        self._rb_running_only.toggled.connect(self._save_policy_settings)
        for radio, note in (
            (self._rb_running_only, "이미 열려 있는 앱만 앞으로 가져와 제자리에 놓습니다."),
            (self._rb_auto_launch, "꺼진 앱을 켜고 창이 뜰 때까지 기다렸다가 놓습니다."),
        ):
            lay.addWidget(radio)
            self._note(lay, note)
        self._timeout_spin = SecondsSpin()
        self._timeout_spin.setRange(3.0, 60.0)
        self._timeout_spin.setSingleStep(1.0)
        self._timeout_spin.setSuffix("초")
        self._timeout_spin.setFixedWidth(110)
        self._timeout_spin.valueChanged.connect(self._save_policy_settings)
        self._field_row(lay, "창이 뜨기를 기다리는 시간", self._timeout_spin)
        self._note(lay, "앱마다 다르게 하려면 작업공간의 앱 목록에서 바꾸세요.")

        self._section(lay, "나머지 창")
        self._chk_min_others = self._switch(lay, "다른 앱 창 최소화", self._save_policy_settings)
        self._note(
            lay,
            "작업공간에 없는 일반 앱 창만 내립니다. 이 앱, 작업 표시줄, 바탕 화면, 배치한 앱의 대화상자는 내리지 않습니다.",
        )
        self._chk_tool_exp = self._switch(lay, "분리 패널 포함 (실험)", self._save_policy_settings)
        self._note(
            lay,
            "Premiere Pro에서 떼어 낸 모니터 패널 같은 보조 창도 저장하고 배치합니다. 앱이 스스로 되돌리는 배치와 겹칠 수 있습니다.",
        )
        lay.addStretch(1)
        return page

    # ── 설정: 자석 스냅 ──
    def _build_snap_page(self) -> QWidget:
        page, lay = self._option_page(PAGE_SNAP)
        self._section(lay, "자석 스냅", first=True)
        self._chk_snap_enabled = self._switch(lay, "Shift를 누르고 창을 끌 때 붙이기", self._save_snap_settings)
        self._note(lay, "창을 끌면 화면에 나뉜 영역이 나타납니다. 원하는 영역에서 놓으면 빈틈없이 붙습니다.")
        self._snap_tpl_combo = self._combo((), self._save_snap_settings)
        self._field_row(lay, "화면 나누기", self._snap_tpl_combo)
        tpl_row = QHBoxLayout()
        tpl_row.setSpacing(8)
        tpl_row.addStretch(1)
        self._delete_custom_snap_btn = QPushButton("고른 분할 삭제")
        self._delete_custom_snap_btn.setProperty("variant", "bare")
        self._delete_custom_snap_btn.clicked.connect(self._delete_custom_snap_template)
        tpl_row.addWidget(self._delete_custom_snap_btn)
        add_custom_btn = QPushButton("60/40 분할 추가")
        add_custom_btn.setProperty("variant", "line")
        add_custom_btn.clicked.connect(self._add_custom_snap_template)
        tpl_row.addWidget(add_custom_btn)
        lay.addLayout(tpl_row)

        self._section(lay, "새로 켠 앱 자동 배치")
        self._chk_auto_place = self._switch(lay, "정해 둔 앱이 열리면 자리 잡기", self._save_snap_settings)
        self._note(lay, "앱이 새로 열릴 때 한 번만 놓습니다. 그 뒤에 직접 옮긴 창은 되돌리지 않습니다.")
        self._auto_exe_edit = QLineEdit()
        self._auto_exe_edit.setPlaceholderText("실행 파일 이름 (예: chrome.exe)")
        self._auto_exe_edit.setAccessibleName("자동 배치할 실행 파일 이름")
        self._auto_exe_edit.returnPressed.connect(self._add_auto_place_rule)
        lay.addWidget(self._auto_exe_edit)
        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        self._auto_mon_combo = QuietCombo()
        self._auto_mon_combo.setAccessibleName("놓을 모니터")
        add_row.addWidget(self._auto_mon_combo, 1)
        self._auto_zone_combo = QuietCombo()
        self._auto_zone_combo.setAccessibleName("놓을 자리")
        for label, coords in (
            ("왼쪽 절반", (0.0, 0.0, 0.5, 1.0)),
            ("오른쪽 절반", (0.5, 0.0, 0.5, 1.0)),
            ("왼쪽 70%", (0.0, 0.0, 0.7, 1.0)),
            ("오른쪽 30%", (0.7, 0.0, 0.3, 1.0)),
            ("전체 화면", (0.0, 0.0, 1.0, 1.0)),
        ):
            self._auto_zone_combo.addItem(label, coords)
        add_row.addWidget(self._auto_zone_combo, 1)
        add_auto_btn = QPushButton("추가")
        add_auto_btn.setProperty("variant", "primary")
        add_auto_btn.setProperty("scale", "mid")
        add_auto_btn.clicked.connect(self._add_auto_place_rule)
        add_row.addWidget(add_auto_btn)
        lay.addLayout(add_row)
        self._auto_list = QVBoxLayout()
        self._auto_list.setSpacing(0)
        lay.addLayout(self._auto_list)
        lay.addStretch(1)
        return page

    # ── 설정: 일반 ──
    def _build_general_page(self) -> QWidget:
        page, lay = self._option_page(PAGE_GENERAL)
        self._section(lay, "업데이트", first=True)
        row = QHBoxLayout()
        row.addWidget(plain_label(f"지금 버전 {APP_VERSION}"), 1)
        rel_btn = QPushButton("배포 페이지")
        rel_btn.setProperty("variant", "bare")
        rel_btn.setToolTip("GitHub 배포 페이지를 브라우저로 엽니다")
        rel_btn.clicked.connect(lambda: open_safe_external_url(RELEASES_URL))
        row.addWidget(rel_btn)
        self._update_btn = QPushButton("지금 확인")
        self._update_btn.setProperty("variant", "line")
        self._update_btn.clicked.connect(lambda: self.check_update_requested.emit())
        row.addWidget(self._update_btn)
        lay.addLayout(row)
        self._chk_update_auto = self._switch(lay, "시작할 때 확인", self._on_update_auto_toggled)
        self.set_update_auto_check_enabled(True)
        self._note(
            lay,
            "꺼도 사용 중지 안내가 있는지는 시작할 때 한 번 확인합니다. 새 버전 알림과 배너 정보는 받지 않습니다.",
        )

        self._section(lay, "패드")
        self._pad_mode_combo = self._combo(
            (("항상 위에 고정", PAD_MODE_PINNED), ("쓰고 나면 숨기기", PAD_MODE_POPUP)), self._save_pad_appearance
        )
        self._field_row(lay, "보이는 방식", self._pad_mode_combo)
        self._pad_layout_combo = self._combo(
            (("3×3 칸", PAD_LAYOUT_GRID), ("한 줄", PAD_LAYOUT_STRIP)), self._save_pad_appearance
        )
        self._field_row(lay, "모양", self._pad_layout_combo)

        self._section(lay, "단축키")
        self._note(lay, "어느 앱을 쓰고 있어도 듣는 단축키입니다. 비워 두면 쓰지 않습니다.")
        self._popup_hk_edit = QLineEdit()
        self._popup_hk_edit.setPlaceholderText("사용 안 함")
        self._popup_hk_edit.textChanged.connect(lambda text: self._mark_hotkey_dirty(0, text))
        self._popup_hk_edit.setFixedWidth(210)
        self._field_row(lay, "패드 열기", self._popup_hk_edit)
        self._hk_grid = QGridLayout()
        self._hk_grid.setHorizontalSpacing(10)
        self._hk_grid.setVerticalSpacing(8)
        self._hk_cells: list[tuple[QLabel, QLineEdit]] = []
        self._slot_hk_edits: list[QLineEdit] = []
        for idx in range(9):
            edit = QLineEdit()
            edit.setPlaceholderText("사용 안 함")
            edit.setAccessibleName(f"{idx + 1}번 작업공간 단축키")
            edit.textChanged.connect(lambda text, i=idx + 1: self._mark_hotkey_dirty(i, text))
            self._slot_hk_edits.append(edit)
            label = plain_label(f"{idx + 1}번", role="name")
            label.setFixedWidth(30)
            self._hk_cells.append((label, edit))
        lay.addLayout(self._hk_grid)
        apply_hk_btn = QPushButton("단축키 적용")
        apply_hk_btn.setProperty("variant", "primary")
        apply_hk_btn.setProperty("scale", "mid")
        apply_hk_btn.clicked.connect(self._save_hotkeys_and_general)
        lay.addWidget(apply_hk_btn, 0, Qt.AlignmentFlag.AlignRight)

        self._section(lay, "화면과 시작")
        self._theme_combo = self._combo((("밝게", THEME_LIGHT), ("어둡게", THEME_DARK)), self._on_theme_combo_changed)
        self._field_row(lay, "설정 창 색", self._theme_combo)
        self._chk_autostart = self._switch(lay, "Windows에 로그인하면 트레이에서 시작", self._on_autostart_toggled)
        self._promo_combo = self._combo(
            (("완전히 끝낼 때 한 번", PROMO_MODE_ON_EXIT), ("표시 안 함", PROMO_MODE_OFF)), self._save_promo_mode
        )
        self._field_row(lay, "추천 도구 안내", self._promo_combo)

        self._section(lay, "정보")
        self._note(
            lay,
            "무료로 쓰는 Windows 앱입니다. 로그인, 결제, 사용 기록 수집이 없고 설정은 이 PC의 "
            "%APPDATA%\\SsakKimchi\\WindowSplit 폴더에만 저장합니다. "
            "사용한 글꼴과 라이브러리의 라이선스는 설치 폴더의 LICENSES 폴더에 있습니다.",
        )
        lay.addStretch(1)
        return page

    # ── 화면 이동 ──
    def _set_page_visual(self, index: int) -> None:
        index = max(0, min(3, int(index)))
        self._pages.setCurrentIndex(index)
        gear = self._gear_btn
        gear.setProperty("active", "true" if index else "false")
        gear.setToolTip("작업공간으로 돌아가기" if index else "설정")
        gear.setAccessibleName(gear.toolTip())
        gear.style().unpolish(gear)
        gear.style().polish(gear)
        self._sync_nav()
        self._place_toast()

    def select_page(self, index: int) -> None:
        index = max(0, min(3, int(index)))
        self.commit_pending_edits()
        self._set_page_visual(index)
        if not self._syncing and self._config.settings_page != index:
            self._config.settings_page = index
            self.window_state_changed.emit()

    def _toggle_options(self) -> None:
        self.select_page(PAGE_SLOT if self._pages.currentIndex() else PAGE_GENERAL)

    def _open_tab(self, index: int) -> None:
        self.select_page(index)
        for page, target, btn in self._tab_buttons:
            if page == index and target == index:
                btn.setFocus()

    def _open_slot(self, slot_id: int) -> None:
        self.select_page(PAGE_SLOT)
        self.select_slot(slot_id)

    def toggle_large(self) -> None:
        """허용된 가장 큰 크기와 원래 크기를 오간다 (최대 1280x900)."""
        self._update_size_constraints()
        size = self.maximumSize()
        if self._normal_geometry is not None and self.size() == size:
            self.setGeometry(self._normal_geometry)
            self._normal_geometry = None
            return
        self._normal_geometry = QRect(self.geometry())
        area = self.screen().availableGeometry()
        center = self.geometry().center()
        x = max(area.left(), min(center.x() - size.width() // 2, area.right() - size.width() + 1))
        y = max(area.top(), min(center.y() - size.height() // 2, area.bottom() - size.height() + 1))
        self.setGeometry(x, y, size.width(), size.height())

    def keyPressEvent(self, event) -> None:
        """대화상자가 아닌 창에서도 Enter 로 초점 있는 단추를 누를 수 있게 한다."""
        btn = self.focusWidget()
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and isinstance(btn, QPushButton):
            btn.showMenu() if btn.menu() is not None else btn.click()
            return
        super().keyPressEvent(event)

    def commit_pending_edits(self) -> None:
        """Enter나 초점 이동 전에 적어 둔 슬롯 이름을 지금 슬롯에 저장한다."""
        if self._slot_name_edit.isModified():
            self._slot_name_edit.setModified(False)
            self._save_slot_meta()

    def select_slot(self, slot_id: int) -> None:
        self.commit_pending_edits()
        self._selected_slot_id = max(1, min(9, slot_id))
        self._refresh_slot_view()

    def show_toast(
        self,
        message: str,
        is_warning: bool = False,
        undo_callback: Callable[[], None] | None = None,
    ) -> None:
        self._toast.show_message(message, is_warning=is_warning, undo_callback=undo_callback)
        self._place_toast()

    def _place_toast(self) -> None:
        """알림은 아래 단추 줄 바로 위에 떠서 화면 배치를 밀지 않는다."""
        if self._toast.isHidden():
            return
        area = self._pages.geometry()
        self._toast.fit_width(min(520, area.width() - 32))
        bottom = 84 if self._pages.currentIndex() == PAGE_SLOT else 20
        self._toast.move(
            area.x() + (area.width() - self._toast.width()) // 2, area.bottom() - bottom - self._toast.height()
        )
        self._toast.raise_()

    def refresh_all(
        self,
        config: AppConfig,
        monitors: list[MonitorInfo],
        theme: ThemeTokens,
    ) -> None:
        self._syncing = True
        try:
            self._config = config
            self._monitors = monitors
            self._theme = theme
            self._topo = topology_key(monitors)

            self._apply_theme_to_parts(theme)
            self._monitor_btn.setText(f"모니터 {len(monitors)}대")
            self._monitor_menu.clear()
            for line in [m.display_label for m in monitors] or ["모니터 정보를 불러오지 못했습니다"]:
                self._monitor_menu.addAction(line)

            self._rb_running_only.setChecked(config.global_launch_policy == LAUNCH_POLICY_RUNNING_ONLY)
            self._rb_auto_launch.setChecked(config.global_launch_policy == LAUNCH_POLICY_AUTO_LAUNCH)
            self._timeout_spin.setValue(float(config.launch_timeout_sec))
            self._chk_min_others.setChecked(config.minimize_others_on_switch)
            self._chk_tool_exp.setChecked(config.include_tool_windows_experimental)

            self._chk_snap_enabled.setChecked(config.snap_enabled)
            self._snap_tpl_combo.clear()
            for tpl in config.all_snap_templates():
                self._snap_tpl_combo.addItem(tpl.name, tpl.template_id)
            t_idx = self._snap_tpl_combo.findData(config.snap_template_id)
            if t_idx >= 0:
                self._snap_tpl_combo.setCurrentIndex(t_idx)
            self._update_custom_snap_delete_button()

            self._chk_auto_place.setChecked(config.auto_place_enabled)
            self._auto_mon_combo.clear()
            for m in monitors:
                self._auto_mon_combo.addItem(f"모니터 {m.index + 1}", m.index)
            self._refresh_auto_place_table()

            pm_idx = self._pad_mode_combo.findData(config.pad_mode)
            if pm_idx >= 0:
                self._pad_mode_combo.setCurrentIndex(pm_idx)
            pl_idx = self._pad_layout_combo.findData(config.pad_layout)
            if pl_idx >= 0:
                self._pad_layout_combo.setCurrentIndex(pl_idx)
            self._set_hotkey_edit_text(0, self._popup_hk_edit, config.popup_hotkey)
            for idx, edit in enumerate(self._slot_hk_edits):
                self._set_hotkey_edit_text(idx + 1, edit, config.get_slot(idx + 1).hotkey)

            th_idx = self._theme_combo.findData(config.theme)
            if th_idx >= 0:
                self._theme_combo.setCurrentIndex(th_idx)
            pr_idx = self._promo_combo.findData(config.promo_mode)
            if pr_idx >= 0:
                self._promo_combo.setCurrentIndex(pr_idx)
            self._chk_autostart.setChecked(config.start_with_windows)

            self._refresh_slot_view()
        finally:
            self._syncing = False

    def _apply_theme_to_parts(self, theme: ThemeTokens) -> None:
        for btn, name in self._header_buttons:
            btn.setIcon(make_icon(name, theme.ink, 17))
        for panel in (self._sidebar, self._top_nav):
            panel.theme = theme
            panel.update()
        self._nav_title.setStyleSheet(f"color: {theme.ink};")
        for btn in self._nav_buttons:
            btn.theme = theme
            btn.update()
        for sw in self._switches:
            sw.apply_theme(theme)
        self._monitor_btn.setIcon(make_icon("down", theme.ink, 16))
        self._slot_more_btn.setIcon(make_icon("more", theme.ink, 20))
        self._ring.color = theme.focus
        self._toast.apply_theme(theme)

    def _mark_hotkey_dirty(self, key: int, text: str) -> None:
        """적용 전에 입력 중인 단축키가 전체 설정 새로고침에 지워지지 않게 기억한다."""
        if self._syncing:
            return
        if key == 0:
            saved = self._config.popup_hotkey
        elif 1 <= key <= 9:
            saved = self._config.get_slot(key).hotkey
        else:
            return
        if text.strip() == saved.strip():
            self._dirty_hotkey_values.pop(key, None)
        else:
            self._dirty_hotkey_values[key] = text

    def _set_hotkey_edit_text(self, key: int, edit: QLineEdit, saved_value: str) -> None:
        desired = self._dirty_hotkey_values.get(key, saved_value)
        if edit.text() != desired:
            edit.setText(desired)

    def set_update_auto_check_enabled(self, enabled: bool) -> None:
        old = self._chk_update_auto.blockSignals(True)
        try:
            self._chk_update_auto.setChecked(bool(enabled))
        finally:
            self._chk_update_auto.blockSignals(old)

    def _on_update_auto_toggled(self, checked: bool) -> None:
        if not self._syncing:
            self.update_auto_check_toggled.emit(bool(checked))

    def _restore_window_geometry(self, geometry: list[int] | None) -> None:
        """저장된 위치가 현재 화면 어딘가에 충분히 보일 때만 복원한다."""
        if not geometry or len(geometry) != 4:
            return
        try:
            rect = QRect(int(geometry[0]), int(geometry[1]), int(geometry[2]), int(geometry[3]))
        except (TypeError, ValueError):
            return
        if rect.width() < 300 or rect.height() < 240:
            return
        for screen in QGuiApplication.screens():
            visible = screen.availableGeometry().intersected(rect)
            if visible.width() >= 80 and visible.height() >= 80:
                self.setGeometry(rect)
                return

    def _commit_window_state(self) -> None:
        if self.isMinimized():
            return
        # setGeometry로 되돌리므로 제목줄을 뺀 안쪽 좌표로 저장한다 (x()/y()를 쓰면 열 때마다 밀린다)
        geom = list(self.geometry().getRect())
        page = int(self._pages.currentIndex())
        changed = self._config.settings_geometry != geom or self._config.settings_page != page
        if changed:
            self._config.settings_geometry = geom
            self._config.settings_page = page
            self.window_state_changed.emit()

    def moveEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().moveEvent(event)
        self._geometry_save_timer.start()
        self._update_size_constraints()

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._geometry_save_timer.start()
        self._apply_responsive()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._update_size_constraints()
        self._apply_responsive()
        round_window_corners(int(self.winId()))

    def _update_size_constraints(self) -> None:
        """최대 크기는 중앙 상수와 현재 모니터 작업 영역 중 작은 쪽."""
        max_w, max_h = SETTINGS_MAX_WIDTH, SETTINGS_MAX_HEIGHT
        try:
            screen = self.screen()
            if screen is not None:
                avail = screen.availableGeometry()
                max_w = min(max_w, avail.width())
                max_h = min(max_h, avail.height())
        except Exception:
            pass
        self.setMaximumSize(max_w, max_h)

    # ── 창 크기에 맞춘 배치 (시안 6-split-window) ────────────────
    def _apply_responsive(self) -> None:
        # 생성자 초기(resize 호출 시점)에는 부품이 아직 없을 수 있다.
        if not hasattr(self, "_grips"):
            return
        w, h = self.width(), self.height()
        self._update_nav_mode()
        self._grips.place()

        top_nav = w < SETTINGS_NAV_TOP_WIDTH
        low = h < (770 if top_nav else 755)
        side = 15 if top_nav else _clamp(16, w * 0.024, 32)
        top = 8 if top_nav else (14 if low else side)
        self._work.setContentsMargins(side, top, side, 4)
        self._preview_gap.setContentsMargins(0, 6 if low else 16, 0, 10 if low else 20)
        self._monitor_canvas.setFixedHeight(preview_height(w, h))
        font = ui_font(_clamp(28, w * 0.035, 44), 840, 94.5)
        self._slot_name_edit.setFont(font)
        self._slot_name_edit.setStyleSheet(f"font-size: {font.pixelSize()}px;")
        self._slot_name_edit.setFixedHeight(QFontMetrics(font).height() + 4)  # 받침이 잘리지 않게
        pad_y = 10 if low else 17
        self._controls.setContentsMargins(side, pad_y, side, pad_y)
        grow = QSizePolicy.Policy.Expanding if w < 530 else QSizePolicy.Policy.Preferred
        for btn in (self._capture_btn, self._test_switch_btn):
            btn.setSizePolicy(grow, QSizePolicy.Policy.Fixed)
            scale = "mid" if top_nav else "bar"
            if btn.property("scale") != scale:
                btn.setProperty("scale", scale)
                btn.style().unpolish(btn)
                btn.style().polish(btn)
        for index, stretch in enumerate((1, 0, 1) if w < 530 else (0, 1, 0)):
            self._controls.setStretch(index, stretch)
        for row in self._rows:
            row.set_compact(top_nav, w < SETTINGS_NAV_NARROW_WIDTH)

        for head in self._option_heads:
            head.setContentsMargins(side, max(top, 12), side, 8)
        for body in self._option_bodies:
            body.setContentsMargins(side, 12, side, 20)
        room = w if top_nav else w - self._sidebar.width()
        cols = 1 if room < 480 else (2 if room < 780 else 3)
        if self._hk_grid.property("cols") != cols:
            self._hk_grid.setProperty("cols", cols)
            for idx, (label, edit) in enumerate(self._hk_cells):
                self._hk_grid.addWidget(label, idx // cols, (idx % cols) * 2)
                self._hk_grid.addWidget(edit, idx // cols, (idx % cols) * 2 + 1)
        self._place_toast()

    def _update_nav_mode(self) -> None:
        w, h = self.width(), self.height()
        if w < SETTINGS_NAV_TOP_WIDTH:
            mode = "top"
        elif w < SETTINGS_NAV_NARROW_WIDTH:
            mode = "narrow"
        else:
            mode = "full"
        if mode != self._nav_mode:
            self._set_nav_mode(mode)
        button_h = 38 if mode == "top" or h < 670 else _clamp(40, h * 0.0685, 64)
        if mode != "top":
            self._sidebar.setFixedWidth(80 if mode == "narrow" else _clamp(200, w * 0.21, 264))
            self._nav_title.setContentsMargins(14, 0, 14, 12)
            self._side_layout.setContentsMargins(*((8, 14, 8, 8) if mode == "narrow" else (14, 18, 14, 12)))
            title_h = 0 if mode == "narrow" else self._nav_title.sizeHint().height()
            self._sidebar.art_top = 18 + title_h + button_h * 9
            self._sidebar.update()
        for btn in self._nav_buttons:
            btn.setFixedHeight(button_h)

    def _set_nav_mode(self, mode: str) -> None:
        """full: 번호와 이름 / narrow: 번호만 / top: 제목줄 아래 가로 번호."""
        self._nav_mode = mode
        focused = next((b for b in self._nav_buttons if b.hasFocus()), None)
        for idx, btn in enumerate(self._nav_buttons):
            self._side_layout.removeWidget(btn)
            self._top_nav_layout.removeWidget(btn)
            btn.plain = mode == "top"
            if mode == "top":
                self._top_nav_layout.addWidget(btn, 1)
            else:
                self._side_layout.insertWidget(1 + idx, btn)
        self._nav_title.setVisible(mode == "full")
        self._sidebar.setVisible(mode != "top")
        self._top_nav.setVisible(mode == "top")
        self._sync_nav()
        if focused is not None:
            focused.setFocus()

    def _sync_nav(self) -> None:
        on_slots = self._pages.currentIndex() == PAGE_SLOT
        for btn in self._nav_buttons:
            slot = self._config.get_slot(btn.slot_id)
            filled = slot.active_rule_count(self._topo) > 0
            btn.name = slot.name or (f"작업공간 {btn.slot_id}" if filled else "빈 공간")
            btn.icon_key = slot.icon if filled else ""
            btn.active = on_slots and btn.slot_id == self._selected_slot_id
            full = self._nav_mode == "full"
            btn.setText(btn.name if full else str(btn.slot_id))
            btn.setToolTip("" if full else btn.name)
            btn.setAccessibleName(f"{btn.slot_id}번 {btn.name}" + (", 지금 보는 작업공간" if btn.active else ""))
            btn.update()

    def _refresh_slot_view(self) -> None:
        was_syncing, self._syncing = self._syncing, True
        try:
            self._sync_nav()
            slot = self._config.get_slot(self._selected_slot_id)
            rules = slot.rules_for_topology(self._topo)
            self._monitor_canvas.set_message("" if rules else "현재 화면을 저장해 배치를 추가하세요")
            self._monitor_canvas.update_preview(self._monitors, rules, self._theme)
            if not self._slot_name_edit.isModified():  # 적는 중인 이름은 새로고침이 지우지 않는다
                if self._slot_name_edit.text() != slot.name:
                    self._slot_name_edit.setText(slot.name)
                    self._slot_name_edit.setCursorPosition(0)
                self._slot_name_edit.setToolTip(f"{slot.name}\n눌러서 이름 바꾸기" if slot.name else "눌러서 이름 짓기")

            has_rules = bool(rules)
            self._rule_count.setText(f"{len(rules)}개" if has_rules else "")
            self._empty_note.setVisible(not has_rules)
            self._test_switch_btn.setVisible(has_rules)
            # 빈 작업공간에서는 저장이 할 일이므로 주 단추로 바꾼다
            t = self._theme
            self._capture_btn.setProperty("variant", "line" if has_rules else "primary")
            self._capture_btn.style().unpolish(self._capture_btn)
            self._capture_btn.style().polish(self._capture_btn)
            self._capture_btn.setIcon(make_icon("save", t.ink if has_rules else t.accent_ink, 20))
            self._test_switch_btn.setIcon(make_icon("arrow", t.accent_ink, 20))
            self._sync_rule_rows(slot, rules)
        finally:
            self._syncing = was_syncing

    def _sync_rule_rows(self, slot: WorkspaceSlot, rules: list[WindowRule]) -> None:
        """같은 앱 목록이면 줄을 그대로 두고 값만 맞춘다 (키보드 초점이 사라지지 않게)."""
        key = (slot.slot_id, self._theme.name, tuple(id(r) for r in rules))
        if key == self._row_key and len(self._rows) == len(rules):
            for row, rule in zip(self._rows, rules):
                row.sync(rule)
            return
        self._row_key = key
        _clear_layout(self._rows_layout)
        self._rows = []
        for idx, rule in enumerate(rules):
            row = _RuleRow(rule, idx, self._theme)
            row.policy_changed.connect(lambda value, i=idx: self._update_rule_policy(i, value))
            row.window_menu_requested.connect(lambda menu, i=idx: self._fill_window_menu(i, menu))
            row.title_requested.connect(lambda i=idx: self._ask_rule_title(i))
            row.remove_requested.connect(lambda i=idx: self._delete_rule(i))
            row.set_compact(self.width() < SETTINGS_NAV_TOP_WIDTH, self.width() < SETTINGS_NAV_NARROW_WIDTH)
            self._rows_layout.addWidget(row)
            self._rows_layout.addWidget(rule_line())
            row.picked.connect(lambda i=idx: self._pick_window(i))
            self._rows.append(row)
        self._pick_window(0)

    def _pick_window(self, index: int) -> None:
        """목록이나 모니터 그림에서 누른 창 하나를 양쪽에서 같이 표시한다."""
        for i, row in enumerate(self._rows):
            row.set_picked(i == index)
        self._monitor_canvas.set_picked(index)

    def _on_focus_changed(self, old, new) -> None:
        super()._on_focus_changed(old, new)
        for i, row in enumerate(self._rows):
            if new is not None and row.isAncestorOf(new):
                self._pick_window(i)

    def _fill_window_menu(self, row_idx: int, menu: QMenu) -> None:
        """지금 열려 있는 같은 앱의 창을 보여 주고, 고른 창을 이 칸의 창으로 기억한다."""
        menu.clear()
        rules = self._config.get_slot(self._selected_slot_id).rules_for_topology(self._topo)
        windows = same_app_windows(rules[row_idx], self.windows_provider()) if row_idx < len(rules) else []
        for win in windows:
            text = win.title.strip() or "제목 없는 창"
            act = menu.addAction((text if len(text) <= 48 else text[:47] + "…").replace("&", "&&"))
            act.setToolTip(text)
            act.triggered.connect(lambda _c=False, w=win: self._remember_window(row_idx, w, windows))
        if not windows:
            menu.addAction("열려 있는 창이 없습니다").setEnabled(False)
        if row_idx < len(rules) and rules[row_idx].pinned:
            menu.addSeparator()
            menu.addAction("직접 고른 창 풀기").triggered.connect(lambda: self._release_window(row_idx))

    def _remember_window(self, row_idx: int, win: LiveWindow, windows: list[LiveWindow]) -> None:
        rules = self._config.get_slot(self._selected_slot_id).rules_for_topology(self._topo)
        if not 0 <= row_idx < len(rules):
            return
        rule, key = rules[row_idx], title_key(win.title, win.exe_name)
        twins = sum(title_key(w.title, w.exe_name) == key for w in windows)
        open_now = {(w.hwnd, w.pid) for w in windows}

        def points_here(other: WindowRule) -> bool:
            session = (other.session_hwnd, other.session_pid)
            if session in open_now:
                return session == (win.hwnd, win.pid)
            return twins == 1 and is_same_title(other, win)

        others = [i for i, r in enumerate(rules) if i != row_idx and r.enabled and same_app_windows(r, [win]) and points_here(r)]
        taken = next((i for i in others if rules[i].pinned), None)
        if taken is not None:
            self.show_toast(
                f"이 창은 {taken + 1}번째 줄에 이미 지정했습니다. 그 줄에서 먼저 풀거나 다른 창을 골라 주세요.", is_warning=True
            )
            return
        rule.bind_to(win, len(windows))
        self._after_slot_edit()
        message = f"{rule.app_label} 자리에 놓을 창을 기억했습니다."
        if others:
            message += f" {others[0] + 1}번째 줄도 이 창을 찾고 있으니 그 줄의 창을 다시 골라 주세요."
        elif twins > 1:
            message += " 제목이 같은 창이 또 있어, 그 앱을 껐다 켜면 구분할 수 없어 건너뜁니다."
        self.show_toast(message, is_warning=bool(others) or twins > 1)

    def _release_window(self, row_idx: int) -> None:
        rules = self._config.get_slot(self._selected_slot_id).rules_for_topology(self._topo)
        if 0 <= row_idx < len(rules):
            rules[row_idx].pinned = False
            self._after_slot_edit()
            self.show_toast(f"{rules[row_idx].app_label} 자리에 직접 고른 창을 풀었습니다.")

    def _ask_rule_title(self, row_idx: int) -> None:
        rules = self._config.get_slot(self._selected_slot_id).rules_for_topology(self._topo)
        if not 0 <= row_idx < len(rules):
            return
        dlg = TextPromptDialog(
            "제목으로 창 구분하기",
            "같은 앱의 창이 여러 개일 때, 창 제목에 이 글이 들어간 창만 고릅니다. 비우면 제목을 따지지 않습니다.",
            rules[row_idx].title_contains,
            "예: 타임라인",
            self._theme,
            self,
        )
        if dlg.exec() == QDialog.DialogCode.Accepted:
            self._update_rule_title(row_idx, dlg.text())

    def _set_slot_icon(self, key: str) -> None:
        self._config.get_slot(self._selected_slot_id).icon = key
        self._after_slot_edit()

    def _set_slot_accent(self, color: str) -> None:
        self._config.get_slot(self._selected_slot_id).accent = color
        self._after_slot_edit()

    def _after_slot_edit(self) -> None:
        self.config_changed.emit()
        self._refresh_slot_view()

    def _save_slot_meta(self) -> None:
        if self._syncing:
            return
        slot = self._config.get_slot(self._selected_slot_id)
        slot.name = self._slot_name_edit.text().strip()
        self._slot_name_edit.setModified(False)
        self._after_slot_edit()

    def _update_rule_title(self, row_idx: int, text: str) -> None:
        if self._syncing:
            return
        slot = self._config.get_slot(self._selected_slot_id)
        rules = slot.rules_for_topology(self._topo)
        if 0 <= row_idx < len(rules):
            rules[row_idx].title_contains = text.strip()
            self._after_slot_edit()

    def _update_rule_policy(self, row_idx: int, policy: str) -> None:
        if self._syncing:
            return
        slot = self._config.get_slot(self._selected_slot_id)
        rules = slot.rules_for_topology(self._topo)
        if 0 <= row_idx < len(rules):
            rule = rules[row_idx]
            rule.launch_policy = policy
            if policy == LAUNCH_POLICY_AUTO_LAUNCH and not rule.exe_path and not rule.aumid:
                chosen, _ = QFileDialog.getOpenFileName(
                    self,
                    f"{rule.app_label} 실행 파일(.exe) 선택",
                    "",
                    "실행 파일 (*.exe)",
                )
                if chosen and os.path.isfile(chosen):
                    rule.exe_path = chosen
            self.config_changed.emit()

    def _delete_rule(self, row_idx: int) -> None:
        slot_id = self._selected_slot_id
        topo = self._topo
        slot = self._config.get_slot(slot_id)
        rules = list(slot.rules_for_topology(topo))
        if 0 <= row_idx < len(rules):
            removed = rules.pop(row_idx)
            slot.set_rules_for_topology(topo, rules)
            self.config_changed.emit()
            self._refresh_slot_view()

            def _undo() -> None:
                s = self._config.get_slot(slot_id)
                cur = list(s.rules_for_topology(topo))
                cur.insert(min(row_idx, len(cur)), removed)
                s.set_rules_for_topology(topo, cur)
                self.config_changed.emit()
                self._refresh_slot_view()
                self.show_toast(f"'{removed.app_label}' 항목을 복원했습니다.")

            self.show_toast(
                f"'{removed.app_label}' 항목을 작업공간에서 제거했습니다.",
                undo_callback=_undo,
            )

    def _confirm_clear_slot(self) -> None:
        slot = self._config.get_slot(self._selected_slot_id)
        topo = self._topo
        slot_label = slot.name or f"작업공간 {slot.slot_id}"
        dlg = ConfirmDialog(
            title=f"{slot.slot_id}번 작업공간 비우기",
            message=(
                f"{slot.slot_id}번 작업공간('{slot_label}')에서 어떤 배치를 삭제할까요?\n\n"
                f"기본은 현재 화면 구성({topo})의 배치만 삭제합니다. "
                "다른 모니터 구성용으로 저장한 배치는 그대로 남습니다."
            ),
            confirm_label="현재 구성만 비우기",
            cancel_label="취소",
            destructive=True,
            theme=self._theme,
            parent=self,
            alternative_label="모든 화면 구성 비우기",
        )
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        if dlg.alternative_chosen:
            confirm_all = ConfirmDialog(
                title=f"{slot.slot_id}번 작업공간 전체 삭제 확인",
                message=(
                    f"정말 {slot.slot_id}번 작업공간의 모든 모니터 구성 배치를 삭제할까요?\n"
                    "이 동작은 다른 화면 구성용 배치까지 모두 지우며 되돌릴 수 없습니다."
                ),
                confirm_label="모든 구성 삭제",
                cancel_label="취소",
                destructive=True,
                theme=self._theme,
                parent=self,
            )
            if confirm_all.exec() != QDialog.DialogCode.Accepted:
                return
            removed_count = len(slot.layouts_by_topology)
            slot.layouts_by_topology.clear()
            slot.name = ""
            self.config_changed.emit()
            self._refresh_slot_view()
            self.show_toast(f"{slot.slot_id}번 작업공간의 모든 화면 구성 배치({removed_count}개)를 비웠습니다.")
            return

        had_current = topo in slot.layouts_by_topology
        slot.layouts_by_topology.pop(topo, None)
        if not slot.layouts_by_topology:
            slot.name = ""
        self.config_changed.emit()
        self._refresh_slot_view()
        if had_current:
            self.show_toast(f"{slot.slot_id}번 작업공간의 현재 화면 구성 배치만 비웠습니다.")
        else:
            self.show_toast(f"{slot.slot_id}번 작업공간에는 현재 화면 구성 배치가 없습니다.")

    def _save_policy_settings(self) -> None:
        if self._syncing:
            return
        self._config.global_launch_policy = (
            LAUNCH_POLICY_AUTO_LAUNCH
            if self._rb_auto_launch.isChecked()
            else LAUNCH_POLICY_RUNNING_ONLY
        )
        self._config.launch_timeout_sec = float(self._timeout_spin.value())
        self._config.minimize_others_on_switch = self._chk_min_others.isChecked()
        self._config.include_tool_windows_experimental = self._chk_tool_exp.isChecked()
        self.config_changed.emit()

    def _save_snap_settings(self) -> None:
        if self._syncing:
            return
        self._config.snap_enabled = self._chk_snap_enabled.isChecked()
        tpl_id = self._snap_tpl_combo.currentData()
        if tpl_id:
            self._config.snap_template_id = str(tpl_id)
        self._config.auto_place_enabled = self._chk_auto_place.isChecked()
        self.config_changed.emit()
        self._update_custom_snap_delete_button()

    @staticmethod
    def _snap_template_signature(template: SnapTemplate) -> tuple[tuple[float, float, float, float], ...]:
        return tuple(
            (
                round(zone.rect.x, 4),
                round(zone.rect.y, 4),
                round(zone.rect.w, 4),
                round(zone.rect.h, 4),
            )
            for zone in template.zones
        )

    def _update_custom_snap_delete_button(self) -> None:
        selected_id = str(self._snap_tpl_combo.currentData() or "")
        is_custom = any(t.template_id == selected_id for t in self._config.custom_snap_templates)
        self._delete_custom_snap_btn.setEnabled(is_custom)
        self._delete_custom_snap_btn.setToolTip(
            "선택한 사용자 분할 템플릿을 삭제합니다." if is_custom else "기본 제공 템플릿은 삭제할 수 없습니다."
        )

    def _add_custom_snap_template(self) -> None:
        desired_zones = [
            SnapZone("주 영역 (60%)", NormRect(0.0, 0.0, 0.6, 1.0)),
            SnapZone("보조 영역 (40%)", NormRect(0.6, 0.0, 0.4, 1.0)),
        ]
        desired = SnapTemplate(
            template_id="",
            name="사용자 분할 (60 / 40)",
            zones=desired_zones,
            is_custom=True,
        )
        desired_sig = self._snap_template_signature(desired)
        existing = next(
            (tpl for tpl in self._config.all_snap_templates() if self._snap_template_signature(tpl) == desired_sig),
            None,
        )
        if existing is not None:
            self._config.snap_template_id = existing.template_id
            self.config_changed.emit()
            self.refresh_all(self._config, self._monitors, self._theme)
            self.show_toast("같은 60/40 분할 템플릿이 이미 있어 새로 저장하지 않고 선택했습니다.")
            return

        tid = f"custom_{uuid.uuid4().hex[:6]}"
        tpl = SnapTemplate(
            template_id=tid,
            name="사용자 분할 (60 / 40)",
            zones=desired_zones,
            is_custom=True,
        )
        self._config.custom_snap_templates.append(tpl)
        self._config.snap_template_id = tid
        self.config_changed.emit()
        self.refresh_all(self._config, self._monitors, self._theme)
        self.show_toast("사용자 자석 스냅 템플릿(60/40)을 추가하고 적용했습니다.")

    def _delete_custom_snap_template(self) -> None:
        selected_id = str(self._snap_tpl_combo.currentData() or "")
        idx = next(
            (i for i, tpl in enumerate(self._config.custom_snap_templates) if tpl.template_id == selected_id),
            -1,
        )
        if idx < 0:
            self.show_toast("기본 제공 템플릿은 삭제할 수 없습니다.", is_warning=True)
            return
        removed = self._config.custom_snap_templates.pop(idx)
        fallback = self._config.all_snap_templates()[0].template_id
        self._config.snap_template_id = fallback
        self.config_changed.emit()
        self.refresh_all(self._config, self._monitors, self._theme)

        def _undo() -> None:
            if any(t.template_id == removed.template_id for t in self._config.custom_snap_templates):
                return
            self._config.custom_snap_templates.insert(min(idx, len(self._config.custom_snap_templates)), removed)
            self._config.snap_template_id = removed.template_id
            self.config_changed.emit()
            self.refresh_all(self._config, self._monitors, self._theme)
            self.show_toast("사용자 분할 템플릿을 복원했습니다.")

        self.show_toast("사용자 분할 템플릿을 삭제하고 기본 템플릿으로 바꿨습니다.", undo_callback=_undo)

    def _refresh_auto_place_table(self) -> None:
        _clear_layout(self._auto_list)
        if not self._config.auto_place_rules:
            self._auto_list.addWidget(plain_label("정해 둔 앱이 없습니다.", role="muted"))
        for idx, r in enumerate(self._config.auto_place_rules):
            row = QWidget()
            lay = QHBoxLayout(row)
            lay.setContentsMargins(0, 8, 0, 8)
            lay.setSpacing(10)
            name = ElideLabel(r.app_label, role="name")
            name.setToolTip(r.exe_name)
            lay.addWidget(name, 1)
            lay.addWidget(plain_label(f"모니터 {r.monitor_index + 1} · {describe_rect(r.rect)}", role="muted"))
            btn = icon_button("bin", f"{r.exe_name} 규칙 삭제", self._theme.ink)
            btn.clicked.connect(lambda _c=False, i=idx: self._remove_auto_place_rule(i))
            lay.addWidget(btn)
            self._auto_list.addWidget(row)
            self._auto_list.addWidget(rule_line())

    def _add_auto_place_rule(self) -> None:
        exe = self._auto_exe_edit.text().strip()
        if not exe:
            self.show_toast("자동 배치할 실행 파일명(예: Code.exe)을 입력해 주세요.", is_warning=True)
            return
        if not exe.lower().endswith(".exe"):
            exe += ".exe"
        mon_idx = int(self._auto_mon_combo.currentData() or 0)
        coords = self._auto_zone_combo.currentData() or (0.0, 0.0, 0.5, 1.0)
        rule = AutoPlaceRule(
            rule_id=uuid.uuid4().hex[:8],
            app_label=exe.rsplit(".", 1)[0],
            exe_name=exe,
            monitor_index=mon_idx,
            rect=NormRect(*coords),
        )
        self._config.auto_place_rules.append(rule)
        self._auto_exe_edit.clear()
        self.config_changed.emit()
        self._refresh_auto_place_table()
        self.show_toast(f"'{exe}' 새 창 자동 배치 규칙을 추가했습니다.")

    def _remove_auto_place_rule(self, idx: int) -> None:
        if 0 <= idx < len(self._config.auto_place_rules):
            removed = self._config.auto_place_rules.pop(idx)
            self.config_changed.emit()
            self._refresh_auto_place_table()

            def _undo() -> None:
                self._config.auto_place_rules.insert(
                    min(idx, len(self._config.auto_place_rules)), removed
                )
                self.config_changed.emit()
                self._refresh_auto_place_table()
                self.show_toast(f"'{removed.exe_name}' 자동 배치 규칙을 복원했습니다.")

            self.show_toast(
                f"'{removed.exe_name}' 자동 배치 규칙을 삭제했습니다.",
                undo_callback=_undo,
            )

    def _save_pad_appearance(self) -> None:
        """m15: 패드 모드·형태 변경 시 '단축키 적용' 버튼 없이 즉시 저장·반영."""
        if self._syncing:
            return
        self._config.pad_mode = str(self._pad_mode_combo.currentData() or PAD_MODE_PINNED)
        self._config.pad_layout = str(self._pad_layout_combo.currentData() or PAD_LAYOUT_GRID)
        self.config_changed.emit()

    def _save_promo_mode(self) -> None:
        if self._syncing:
            return
        self._config.promo_mode = str(self._promo_combo.currentData() or PROMO_MODE_ON_EXIT)
        self.config_changed.emit()

    def _save_hotkeys_and_general(self) -> None:
        if self._syncing:
            return
        self._config.pad_mode = str(self._pad_mode_combo.currentData() or PAD_MODE_PINNED)
        self._config.pad_layout = str(self._pad_layout_combo.currentData() or PAD_LAYOUT_GRID)
        # m15: 빈 문자열 = 해당 단축키 사용 안 함
        self._config.popup_hotkey = self._popup_hk_edit.text().strip()
        self._config.promo_mode = str(self._promo_combo.currentData() or PROMO_MODE_ON_EXIT)
        for idx, edit in enumerate(self._slot_hk_edits):
            self._config.get_slot(idx + 1).hotkey = edit.text().strip()
        self._dirty_hotkey_values.clear()
        self.config_changed.emit()
        self.hotkeys_reload_requested.emit()
        self.show_toast("단축키 및 일반 설정을 저장했습니다.")

    def _on_theme_combo_changed(self) -> None:
        if self._syncing:
            return
        new_theme = str(self._theme_combo.currentData() or THEME_DARK)
        self._config.theme = new_theme
        self.config_changed.emit()
        self.theme_changed.emit(new_theme)

    def _on_autostart_toggled(self, checked: bool) -> None:
        if self._syncing:
            return
        self.autostart_toggled.emit(checked)

    def closeEvent(self, event) -> None:
        self._geometry_save_timer.stop()
        self.commit_pending_edits()
        self._commit_window_state()
        event.ignore()
        self.hide()
