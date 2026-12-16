"""메인 설정 및 작업공간 관리 창 (모니터 미리보기, 앱별 켜짐/꺼짐 실행 정책, 자석 스냅, 자동 배치, 단축키/정보)."""

from __future__ import annotations

import os
import uuid
from typing import Callable

from PySide6.QtCore import QRect, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QIcon
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME, APP_VERSION, RELEASES_URL
from app.models import (    SETTINGS_MAX_HEIGHT,
    SETTINGS_MAX_WIDTH,
    SETTINGS_MIN_HEIGHT,
    SETTINGS_MIN_WIDTH,
    SETTINGS_NAV_NARROW_WIDTH,
    SETTINGS_NAV_TOP_WIDTH,

    LAUNCH_POLICY_AUTO_LAUNCH,
    LAUNCH_POLICY_INHERIT,
    LAUNCH_POLICY_RUNNING_ONLY,
    PAD_LAYOUT_GRID,
    PAD_LAYOUT_STRIP,
    PAD_MODE_PINNED,
    PAD_MODE_POPUP,
    PROMO_MODE_OFF,
    PROMO_MODE_ON_EXIT,
    SLOT_ACCENTS,
    SLOT_ICON_KEYS,
    THEME_DARK,
    THEME_LIGHT,
    AppConfig,
    AutoPlaceRule,
    MonitorInfo,
    NormRect,
    SnapTemplate,
    SnapZone,
)
from app.monitor import topology_key
from app.ui.capture_dialog import MonitorPreviewCanvas
from app.ui.dialogs import ConfirmDialog, EmptyStateCard, ToastOverlay, open_safe_external_url
from app.ui.icons import make_app_icon, make_icon
from app.ui.theme import ThemeTokens, plain_label


# 400px 폭에서도 잘리지 않는 탭 이름 (전체 이름은 툴팁)
NAV_SHORT_LABELS = ("슬롯", "실행", "스냅", "일반")


def _wrap_cell_widget(widget: QWidget, margin_h: int = 6, margin_v: int = 6) -> QWidget:
    """m1: 테이블 셀 내부 위젯이 행 경계선에 붙지 않도록 6px 여백 컨테이너로 감싼다."""
    container = QWidget()
    container.setStyleSheet("background: transparent;")
    layout = QHBoxLayout(container)
    layout.setContentsMargins(margin_h, margin_v, margin_h, margin_v)
    layout.setSpacing(0)
    layout.addWidget(widget)
    return container


class SettingsWindow(QMainWindow):
    """싹싹김치 창분할 메인 설정창."""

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
        self._syncing = False
        self._nav_mode = "full"  # resizeEvent가 생성자 도중에도 올 수 있어 미리 둔다
        self._nav_full_labels: list[str] = []
        self._dirty_hotkey_values: dict[int, str] = {}
        self._geometry_save_timer = QTimer(self)
        self._geometry_save_timer.setSingleShot(True)
        self._geometry_save_timer.setInterval(450)
        self._geometry_save_timer.timeout.connect(self._commit_window_state)

        self.setWindowTitle(f"{APP_NAME} — 설정 및 작업공간 관리")
        self.setWindowIcon(make_app_icon(64))
        self.resize(1040, 700)
        self.setMinimumSize(SETTINGS_MIN_WIDTH, SETTINGS_MIN_HEIGHT)
        self.setMaximumSize(SETTINGS_MAX_WIDTH, SETTINGS_MAX_HEIGHT)
        self._restore_window_geometry(config.settings_geometry)

        root_widget = QWidget()
        root_widget.setObjectName("RootSurface")
        self.setCentralWidget(root_widget)
        outer_layout = QVBoxLayout(root_widget)
        outer_layout.setContentsMargins(0, 0, 0, 0)
        outer_layout.setSpacing(0)

        pane_widget = QWidget()
        main_layout = QHBoxLayout(pane_widget)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        # ── 좁은 폭용 상단 가로 탐색 막대 (평소 숨김) ──
        self._top_nav = QFrame()
        self._top_nav.setObjectName("Sidebar")
        self._top_nav.setStyleSheet(
            f"QFrame#Sidebar {{ background-color: {theme.bg_elevated}; border-bottom: 1px solid {theme.border}; }}"
        )
        self._top_nav_layout = QHBoxLayout(self._top_nav)
        self._top_nav_layout.setContentsMargins(10, 6, 10, 6)
        self._top_nav_layout.setSpacing(4)
        outer_layout.addWidget(self._top_nav)
        self._top_nav.hide()
        outer_layout.addWidget(pane_widget, 1)

        # ── 좌측 사이드바 ──
        sidebar = QFrame()
        sidebar.setObjectName("Sidebar")
        sidebar.setFixedWidth(240)
        sidebar.setStyleSheet(
            f"QFrame#Sidebar {{ background-color: {theme.bg_elevated}; border-right: 1px solid {theme.border}; }}"
        )
        self._sidebar = sidebar
        sb = QVBoxLayout(sidebar)
        sb.setContentsMargins(14, 18, 14, 16)
        sb.setSpacing(6)

        brand_row = QHBoxLayout()
        brand_row.setSpacing(10)
        b_ico = QLabel()
        b_ico.setPixmap(make_app_icon(32).pixmap(32, 32))
        brand_row.addWidget(b_ico)
        b_col = QVBoxLayout()
        b_col.setSpacing(1)
        b_name = plain_label(APP_NAME)
        b_name.setStyleSheet("font-size: 14px; font-weight: 800;")
        b_col.addWidget(b_name)
        b_ver = plain_label(f"v{APP_VERSION} · 완전 무료", role="muted")
        b_col.addWidget(b_ver)
        brand_row.addLayout(b_col, 1)
        sb.addLayout(brand_row)
        self._brand_labels = (b_name, b_ver)

        sb.addSpacing(12)

        self._nav_buttons: list[QPushButton] = []
        nav_items = [
            ("작업공간 슬롯 (1~9)", "grid"),
            ("실행 정책 · 전환 옵션", "bolt"),
            ("자석 스냅 · 자동 배치", "snap"),
            ("단축키 · 일반 · 정보", "settings"),
        ]
        for idx, (label, icon_name) in enumerate(nav_items):
            btn = QPushButton(label)
            btn.setProperty("variant", "nav")
            btn.setProperty("active", "true" if idx == 0 else "false")
            btn.setIcon(make_icon(icon_name, theme.accent if idx == 0 else theme.muted, 17))
            btn.clicked.connect(lambda _c=False, i=idx: self.select_page(i))
            self._nav_buttons.append(btn)
            sb.addWidget(btn)

        sb.addStretch(1)

        # 모니터 요약 카드
        self._mon_summary_card = QFrame()
        self._mon_summary_card.setObjectName("InsetCard")
        msl = QVBoxLayout(self._mon_summary_card)
        msl.setContentsMargins(12, 10, 12, 10)
        msl.setSpacing(4)
        ms_head = plain_label("감지된 모니터")
        ms_head.setStyleSheet("font-size: 11.5px; font-weight: 700;")
        msl.addWidget(ms_head)
        self._mon_summary_lbl = plain_label("", role="muted", word_wrap=True)
        msl.addWidget(self._mon_summary_lbl)
        sb.addWidget(self._mon_summary_card)

        pad_btn = QPushButton("가상 패드 띄우기")
        pad_btn.setProperty("variant", "primary")
        pad_btn.setIcon(make_icon("grid", theme.accent_ink, 16))
        pad_btn.clicked.connect(self.open_pad_requested.emit)
        sb.addWidget(pad_btn)
        self._pad_btn = pad_btn
        self._nav_mode = "full"
        self._nav_full_labels = [btn.text() for btn in self._nav_buttons]

        main_layout.addWidget(sidebar)

        # ── 우측 컨텐츠 스택 ──
        right_col = QVBoxLayout()
        right_col.setContentsMargins(24, 20, 24, 18)
        right_col.setSpacing(12)

        self._pages = QStackedWidget()
        self._pages.addWidget(self._build_slots_page())
        self._pages.addWidget(self._build_policy_page())
        self._pages.addWidget(self._build_snap_page())
        self._pages.addWidget(self._build_general_page())
        right_col.addWidget(self._pages, 1)

        self._toast = ToastOverlay(theme)
        right_col.addWidget(self._toast)

        main_layout.addLayout(right_col, 1)

        self.refresh_all(config, monitors, theme)
        self._set_page_visual(config.settings_page)
        self._geometry_save_timer.stop()

    # ── 페이지 1: 작업공간 슬롯 (1~9) ──
    def _build_slots_page(self) -> QWidget:
        page = QWidget()
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(14)

        top = QHBoxLayout()
        t_lbl = plain_label("작업공간 슬롯 관리", role="title")
        top.addWidget(t_lbl)
        top.addStretch(1)
        self._slot_topo_badge = plain_label("", role="badge")
        top.addWidget(self._slot_topo_badge)

        capture_now = QPushButton("현재 화면 캡처해서 저장")
        capture_now.setProperty("variant", "primary")
        capture_now.setIcon(make_icon("capture", self._theme.accent_ink, 16))
        capture_now.clicked.connect(lambda: self.capture_slot_requested.emit(self._selected_slot_id))
        top.addWidget(capture_now)
        lay.addLayout(top)

        chip_row = QHBoxLayout()
        chip_row.setSpacing(6)
        self._slot_tab_btns: list[QPushButton] = []
        for sid in range(1, 10):
            b = QPushButton(f"{sid}")
            b.setMinimumHeight(34)
            b.clicked.connect(lambda _c=False, s=sid: self.select_slot(s))
            self._slot_tab_btns.append(b)
            chip_row.addWidget(b, 1)
        lay.addLayout(chip_row)

        self._monitor_canvas = MonitorPreviewCanvas(self._monitors, [], self._theme)
        lay.addWidget(self._monitor_canvas)

        meta_card = QFrame()
        meta_card.setObjectName("Card")
        ml = QHBoxLayout(meta_card)
        ml.setContentsMargins(14, 12, 14, 12)
        ml.setSpacing(10)

        ml.addWidget(plain_label("슬롯 이름"))
        self._slot_name_edit = QLineEdit()
        self._slot_name_edit.setPlaceholderText("예: 편집 모드")
        self._slot_name_edit.setMaxLength(28)
        self._slot_name_edit.editingFinished.connect(self._save_slot_meta)
        ml.addWidget(self._slot_name_edit, 1)

        self._slot_icon_combo = QComboBox()
        for key, label in SLOT_ICON_KEYS:
            self._slot_icon_combo.addItem(make_icon(key, self._theme.ink, 15), label, key)
        self._slot_icon_combo.currentIndexChanged.connect(self._save_slot_meta)
        ml.addWidget(self._slot_icon_combo)

        self._slot_accent_combo = QComboBox()
        for hx, label in SLOT_ACCENTS:
            self._slot_accent_combo.addItem(make_icon("grid", hx, 14), label, hx)
        self._slot_accent_combo.currentIndexChanged.connect(self._save_slot_meta)
        ml.addWidget(self._slot_accent_combo)

        self._test_switch_btn = QPushButton("지금 전환")
        self._test_switch_btn.clicked.connect(lambda: self.switch_slot_requested.emit(self._selected_slot_id))
        ml.addWidget(self._test_switch_btn)

        self._clear_slot_btn = QPushButton("슬롯 비우기")
        self._clear_slot_btn.setProperty("variant", "danger")
        self._clear_slot_btn.clicked.connect(self._confirm_clear_slot)
        ml.addWidget(self._clear_slot_btn)
        lay.addWidget(meta_card)

        self._rules_stack = QStackedWidget()

        self._empty_slot_card = EmptyStateCard(
            title="아직 저장된 창 배치가 없습니다",
            description=(
                "지금 모니터에 띄워둔 프로그램 배치를 원클릭으로 이 슬롯에 저장하세요. "
                "저장 후에는 가상 패드 클릭이나 단축키 한 번으로 작업공간 전체를 즉시 전환할 수 있습니다."
            ),
            action_label="현재 화면 배치 캡처하기",
            theme=self._theme,
            icon_name="capture",
        )
        self._empty_slot_card.action_clicked.connect(
            lambda: self.capture_slot_requested.emit(self._selected_slot_id)
        )
        self._rules_stack.addWidget(self._empty_slot_card)

        table_wrap = QWidget()
        twl = QVBoxLayout(table_wrap)
        twl.setContentsMargins(0, 0, 0, 0)
        twl.setSpacing(6)

        t_hint = plain_label(
            "각 앱별로 '켜진 것만 배치' 또는 '꺼진 것도 자동 실행'을 개별 지정할 수 있습니다.",
            role="muted",
        )
        twl.addWidget(t_hint)

        self._rules_table = QTableWidget(0, 6)
        self._rules_table.setHorizontalHeaderLabels(
            ["앱 이름", "모니터 / 비율", "제목 구분(선택)", "실행 정책 (개별 토글)", "상태", "삭제"]
        )
        self._rules_table.verticalHeader().setVisible(False)
        self._rules_table.setAlternatingRowColors(True)
        self._rules_table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        hdr = self._rules_table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        hdr.setSectionResizeMode(4, QHeaderView.ResizeMode.ResizeToContents)
        hdr.setSectionResizeMode(5, QHeaderView.ResizeMode.Fixed)
        self._rules_table.setColumnWidth(2, 132)
        self._rules_table.setColumnWidth(3, 214)
        self._rules_table.setColumnWidth(5, 74)
        twl.addWidget(self._rules_table, 1)
        self._rules_stack.addWidget(table_wrap)

        lay.addWidget(self._rules_stack, 1)
        return page

    # ── 페이지 2: 실행 정책 · 전환 옵션 ──
    def _build_policy_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(14)

        title = plain_label("켜짐 / 꺼짐 실행 정책 및 전환 동작", role="title")
        lay.addWidget(title)

        pol_card = QFrame()
        pol_card.setObjectName("Card")
        pl = QVBoxLayout(pol_card)
        pl.setContentsMargins(18, 16, 18, 16)
        pl.setSpacing(10)

        p_sec = plain_label("꺼져 있는 앱 기본 처리 방식 (전역 기본값)", role="section")
        pl.addWidget(p_sec)

        p_desc = plain_label(
            "슬롯에 저장된 앱이 현재 꺼져 있을 때 어떻게 동작할지 선택합니다. "
            "슬롯 관리 탭에서 앱마다 따로 덮어쓸 수 있습니다.",
            role="muted",
            word_wrap=True,
        )
        pl.addWidget(p_desc)

        self._rb_running_only = QRadioButton("켜진 것만 배치하기 (권장) — 이미 열려 있는 앱만 즉시 앞으로 복귀 및 재배치")
        self._rb_auto_launch = QRadioButton("꺼진 것도 자동 실행하기 — 꺼진 앱을 자동으로 켜고 창이 뜰 때까지 기다려 배치")
        self._rb_running_only.toggled.connect(self._save_policy_settings)
        pl.addWidget(self._rb_running_only)
        pl.addWidget(self._rb_auto_launch)

        to_row = QHBoxLayout()
        to_row.addWidget(plain_label("자동 실행 후 새 창 대기 제한 시간"))
        self._timeout_spin = QDoubleSpinBox()
        self._timeout_spin.setRange(3.0, 60.0)
        self._timeout_spin.setSingleStep(1.0)
        self._timeout_spin.setSuffix(" 초")
        self._timeout_spin.valueChanged.connect(self._save_policy_settings)
        to_row.addWidget(self._timeout_spin)
        to_row.addStretch(1)
        pl.addLayout(to_row)
        lay.addWidget(pol_card)

        opt_card = QFrame()
        opt_card.setObjectName("Card")
        ol = QVBoxLayout(opt_card)
        ol.setContentsMargins(18, 16, 18, 16)
        ol.setSpacing(12)

        o_sec = plain_label("전환 시 창 정리 및 고급 인식", role="section")
        ol.addWidget(o_sec)

        self._chk_min_others = QCheckBox("전환 시 다른 앱 창 최소화하기")
        self._chk_min_others.toggled.connect(self._save_policy_settings)
        ol.addWidget(self._chk_min_others)

        min_note = plain_label(
            "선택한 슬롯에 포함되지 않은 일반 프로그램 창만 최소화합니다. "
            "싹싹김치 창분할 자체, 작업표시줄, 바탕화면, 배치된 앱의 대화상자는 절대 최소화하지 않습니다.",
            role="muted",
            word_wrap=True,
        )
        ol.addWidget(min_note)

        self._chk_tool_exp = QCheckBox("실험적: 분리 패널(툴윈도우) 포함")
        self._chk_tool_exp.toggled.connect(self._save_policy_settings)
        ol.addWidget(self._chk_tool_exp)

        tool_note = plain_label(
            "Premiere Pro의 모니터 분리 패널처럼 WS_EX_TOOLWINDOW 속성을 가진 보조 창도 캡처·배치 대상에 포함합니다. "
            "일부 크리에이티브 앱은 자체 레이아웃 복원과 겹칠 수 있습니다.",
            role="muted",
            word_wrap=True,
        )
        ol.addWidget(tool_note)
        lay.addWidget(opt_card)

        lay.addStretch(1)
        scroll.setWidget(host)
        return scroll

    # ── 페이지 3: 자석 스냅 · 자동 배치 ──
    def _build_snap_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(14)

        title = plain_label("자석 스냅 및 신규 앱 자동 배치", role="title")
        lay.addWidget(title)

        snap_card = QFrame()
        snap_card.setObjectName("Card")
        sl = QVBoxLayout(snap_card)
        sl.setContentsMargins(18, 16, 18, 16)
        sl.setSpacing(10)

        s_head = QHBoxLayout()
        s_sec = plain_label("마그네틱(자석) 스냅 — Shift + 창 드래그", role="section")
        s_head.addWidget(s_sec)
        s_head.addStretch(1)
        self._chk_snap_enabled = QCheckBox("자석 스냅 사용")
        self._chk_snap_enabled.toggled.connect(self._save_snap_settings)
        s_head.addWidget(self._chk_snap_enabled)
        sl.addLayout(s_head)

        s_desc = plain_label(
            "Shift 키를 누른 채 아무 일반 창이나 드래그하면 모니터에 반투명 분할 영역이 나타납니다. "
            "원하는 영역 위에서 마우스를 놓으면 투명 테두리(DWM)까지 보정해 빈틈없이 착 붙습니다.",
            role="muted",
            word_wrap=True,
        )
        sl.addWidget(s_desc)

        tpl_row = QHBoxLayout()
        tpl_row.addWidget(plain_label("활성 분할 템플릿"))
        self._snap_tpl_combo = QComboBox()
        self._snap_tpl_combo.currentIndexChanged.connect(self._save_snap_settings)
        tpl_row.addWidget(self._snap_tpl_combo, 1)

        add_custom_btn = QPushButton("+ 60/40 사용자 분할 추가")
        add_custom_btn.clicked.connect(self._add_custom_snap_template)
        tpl_row.addWidget(add_custom_btn)

        self._delete_custom_snap_btn = QPushButton("사용자 분할 삭제")
        self._delete_custom_snap_btn.setProperty("variant", "ghost")
        self._delete_custom_snap_btn.clicked.connect(self._delete_custom_snap_template)
        tpl_row.addWidget(self._delete_custom_snap_btn)
        sl.addLayout(tpl_row)
        lay.addWidget(snap_card)

        auto_card = QFrame()
        auto_card.setObjectName("Card")
        al = QVBoxLayout(auto_card)
        al.setContentsMargins(18, 16, 18, 16)
        al.setSpacing(10)

        a_head = QHBoxLayout()
        a_sec = plain_label("특정 앱 실행 시 자동 배치 규칙 (1회 적용)", role="section")
        a_head.addWidget(a_sec)
        a_head.addStretch(1)
        self._chk_auto_place = QCheckBox("자동 배치 감시 켜기")
        self._chk_auto_place.toggled.connect(self._save_snap_settings)
        a_head.addWidget(self._chk_auto_place)
        al.addLayout(a_head)

        a_desc = plain_label(
            "지정한 프로그램이 새로 열릴 때 딱 한 번 지정된 모니터와 위치에 배치합니다. "
            "이후 사용자가 직접 창을 옮겨도 강제로 되돌리지 않습니다.",
            role="muted",
            word_wrap=True,
        )
        al.addWidget(a_desc)

        add_row = QHBoxLayout()
        self._auto_exe_edit = QLineEdit()
        self._auto_exe_edit.setPlaceholderText("실행 파일명 (예: Code.exe, chrome.exe)")
        add_row.addWidget(self._auto_exe_edit, 1)

        self._auto_mon_combo = QComboBox()
        add_row.addWidget(self._auto_mon_combo)

        self._auto_zone_combo = QComboBox()
        self._auto_zone_combo.addItem("왼쪽 절반 (50%)", (0.0, 0.0, 0.5, 1.0))
        self._auto_zone_combo.addItem("오른쪽 절반 (50%)", (0.5, 0.0, 0.5, 1.0))
        self._auto_zone_combo.addItem("왼쪽 70%", (0.0, 0.0, 0.7, 1.0))
        self._auto_zone_combo.addItem("오른쪽 30%", (0.7, 0.0, 0.3, 1.0))
        self._auto_zone_combo.addItem("전체 화면", (0.0, 0.0, 1.0, 1.0))
        add_row.addWidget(self._auto_zone_combo)

        add_auto_btn = QPushButton("규칙 추가")
        add_auto_btn.setProperty("variant", "primary")
        add_auto_btn.clicked.connect(self._add_auto_place_rule)
        add_row.addWidget(add_auto_btn)
        al.addLayout(add_row)

        self._auto_table = QTableWidget(0, 4)
        self._auto_table.setHorizontalHeaderLabels(["프로그램", "대상 모니터", "배치 영역", "삭제"])
        self._auto_table.verticalHeader().setVisible(False)
        self._auto_table.setMinimumHeight(140)
        ah = self._auto_table.horizontalHeader()
        ah.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        ah.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        ah.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        ah.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        self._auto_table.setColumnWidth(3, 76)
        al.addWidget(self._auto_table)
        lay.addWidget(auto_card)

        lay.addStretch(1)
        scroll.setWidget(host)
        return scroll

    # ── 페이지 4: 단축키 · 일반 · 정보 ──
    def _build_general_page(self) -> QWidget:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        host = QWidget()
        lay = QVBoxLayout(host)
        lay.setContentsMargins(0, 0, 8, 0)
        lay.setSpacing(14)

        title = plain_label("단축키 · 일반 · 업데이트 정보", role="title")
        lay.addWidget(title)

        hk_card = QFrame()
        hk_card.setObjectName("Card")
        hl = QVBoxLayout(hk_card)
        hl.setContentsMargins(18, 16, 18, 16)
        hl.setSpacing(10)

        h_sec = plain_label("가상 패드 표시 방식 및 전역 단축키", role="section")
        hl.addWidget(h_sec)

        mode_row = QHBoxLayout()
        mode_row.addWidget(plain_label("가상 패드 모드"))
        self._pad_mode_combo = QComboBox()
        self._pad_mode_combo.addItem("항상 위 미니 패드 고정", PAD_MODE_PINNED)
        self._pad_mode_combo.addItem("팝업 핫키로 호출 (클릭·Esc 후 자동 숨김)", PAD_MODE_POPUP)
        # m15: 패드 모드 변경 시 즉시 저장
        self._pad_mode_combo.currentIndexChanged.connect(self._save_pad_appearance)
        mode_row.addWidget(self._pad_mode_combo, 1)

        mode_row.addWidget(plain_label("패드 형태"))
        self._pad_layout_combo = QComboBox()
        self._pad_layout_combo.addItem("3×3 가상 덱", PAD_LAYOUT_GRID)
        self._pad_layout_combo.addItem("1×9 컴팩트 가로 바", PAD_LAYOUT_STRIP)
        # m15: 패드 형태 변경 시 즉시 저장
        self._pad_layout_combo.currentIndexChanged.connect(self._save_pad_appearance)
        mode_row.addWidget(self._pad_layout_combo)
        hl.addLayout(mode_row)

        pop_row = QHBoxLayout()
        pop_row.addWidget(plain_label("가상 패드 팝업 단축키"))
        self._popup_hk_edit = QLineEdit()
        self._popup_hk_edit.setPlaceholderText("비우면 사용 안 함 (기본: Ctrl+Alt+Space)")
        self._popup_hk_edit.textChanged.connect(lambda text: self._mark_hotkey_dirty(0, text))
        pop_row.addWidget(self._popup_hk_edit)
        apply_hk_btn = QPushButton("단축키 적용")
        apply_hk_btn.setProperty("variant", "primary")
        apply_hk_btn.clicked.connect(self._save_hotkeys_and_general)
        pop_row.addWidget(apply_hk_btn)
        hl.addLayout(pop_row)

        hk_grid = QGridLayout()
        hk_grid.setSpacing(8)
        self._slot_hk_edits: list[QLineEdit] = []
        for idx in range(9):
            lbl = plain_label(f"슬롯 {idx + 1}", role="muted")
            edit = QLineEdit()
            edit.setPlaceholderText(f"비우면 사용 안 함 (예: Ctrl+Alt+{idx + 1})")
            edit.textChanged.connect(lambda text, i=idx + 1: self._mark_hotkey_dirty(i, text))
            self._slot_hk_edits.append(edit)
            r, c = idx // 3, (idx % 3) * 2
            hk_grid.addWidget(lbl, r, c)
            hk_grid.addWidget(edit, r, c + 1)
        hl.addLayout(hk_grid)
        lay.addWidget(hk_card)

        gen_card = QFrame()
        gen_card.setObjectName("Card")
        gl = QVBoxLayout(gen_card)
        gl.setContentsMargins(18, 16, 18, 16)
        gl.setSpacing(10)

        g_sec = plain_label("화면 테마 · 시스템 연동", role="section")
        gl.addWidget(g_sec)

        row_t = QHBoxLayout()
        row_t.addWidget(plain_label("테마"))
        self._theme_combo = QComboBox()
        self._theme_combo.addItem("싹싹김치 다크 (기본)", THEME_DARK)
        self._theme_combo.addItem("싹싹김치 라이트", THEME_LIGHT)
        self._theme_combo.currentIndexChanged.connect(self._on_theme_combo_changed)
        row_t.addWidget(self._theme_combo)

        row_t.addSpacing(16)
        row_t.addWidget(plain_label("추천 도구 안내 팝업"))
        self._promo_combo = QComboBox()
        self._promo_combo.addItem("완전 종료 시 1회 (기본)", PROMO_MODE_ON_EXIT)
        self._promo_combo.addItem("표시 안 함", PROMO_MODE_OFF)
        self._promo_combo.currentIndexChanged.connect(self._save_promo_mode)
        row_t.addWidget(self._promo_combo, 1)
        gl.addLayout(row_t)

        self._chk_autostart = QCheckBox("Windows 로그인 시 트레이로 자동 실행")
        self._chk_autostart.toggled.connect(self._on_autostart_toggled)
        gl.addWidget(self._chk_autostart)

        self._chk_update_auto = QCheckBox("시작 시 업데이트 자동 확인 (기본 켜짐)")
        self._chk_update_auto.setChecked(True)
        self._chk_update_auto.toggled.connect(self._on_update_auto_toggled)
        gl.addWidget(self._chk_update_auto)
        update_auto_note = plain_label(
            "꺼도 안전 확인을 위해 한 번 접속합니다. 이 확인은 사용 중지 안내에만 쓰이고, 일반 새 버전 알림과 배너 정보는 인터넷에서 받지 않습니다.",
            role="muted",
            word_wrap=True,
        )
        gl.addWidget(update_auto_note)
        lay.addWidget(gen_card)

        about_card = QFrame()
        about_card.setObjectName("Card")
        ab = QVBoxLayout(about_card)
        ab.setContentsMargins(18, 16, 18, 16)
        ab.setSpacing(8)

        ab_row = QHBoxLayout()
        ab_t = plain_label(f"{APP_NAME} v{APP_VERSION}", role="section")
        ab_row.addWidget(ab_t)
        ab_row.addStretch(1)

        upd_btn = QPushButton("업데이트 확인")
        upd_btn.clicked.connect(self.check_update_requested.emit)
        ab_row.addWidget(upd_btn)

        rel_btn = QPushButton("GitHub 릴리스 열기")
        rel_btn.setProperty("variant", "ghost")
        rel_btn.clicked.connect(lambda: open_safe_external_url(RELEASES_URL))
        ab_row.addWidget(rel_btn)
        ab.addLayout(ab_row)

        ab_desc = plain_label(
            "100% 무료·로컬 우선 Windows 유틸리티입니다. 로그인·결제·원격 수집이 없으며, "
            "모든 설정은 내 PC(%APPDATA%\\SsakKimchi\\WindowSplit\\config.json)에만 저장됩니다.",
            role="muted",
            word_wrap=True,
        )
        ab.addWidget(ab_desc)
        lay.addWidget(about_card)

        lay.addStretch(1)
        scroll.setWidget(host)
        return scroll

    # ── 네비게이션 및 새로고침 ──
    def _set_page_visual(self, index: int) -> None:
        index = max(0, min(3, int(index)))
        self._pages.setCurrentIndex(index)
        icons = ["grid", "bolt", "snap", "settings"]
        for i, btn in enumerate(self._nav_buttons):
            active = i == index
            btn.setProperty("active", "true" if active else "false")
            if self._nav_mode != "top":
                btn.setIcon(make_icon(icons[i], self._theme.accent if active else self._theme.muted, 17))
            btn.style().unpolish(btn)
            btn.style().polish(btn)

    def select_page(self, index: int) -> None:
        index = max(0, min(3, int(index)))
        self._set_page_visual(index)
        if not self._syncing and self._config.settings_page != index:
            self._config.settings_page = index
            self.config_changed.emit()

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

            self._sidebar.setStyleSheet(
                f"QFrame#Sidebar {{ background-color: {theme.bg_elevated}; border-right: 1px solid {theme.border}; }}"
            )
            self._toast.apply_theme(theme)

            mon_lines = [m.display_label for m in monitors]
            self._mon_summary_lbl.setText("\n".join(mon_lines) if mon_lines else "모니터 정보 없음")
            self._slot_topo_badge.setText(f"현재 구성: {self._topo}")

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
        self._update_nav_mode()

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().showEvent(event)
        self._update_size_constraints()
        self._update_nav_mode()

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

    # ── 적응형 탐색 (디자인 시안 6-split-window) ────────────────
    def _update_nav_mode(self) -> None:
        # 생성자 초기(resize 호출 시점)에는 탐색 위젯이 아직 없을 수 있다.
        if not getattr(self, "_nav_buttons", None) or not hasattr(self, "_sidebar"):
            return
        w = self.width()
        if w < SETTINGS_NAV_TOP_WIDTH:
            mode = "top"
        elif w < SETTINGS_NAV_NARROW_WIDTH:
            mode = "narrow"
        else:
            mode = "full"
        if mode != self._nav_mode:
            self._set_nav_mode(mode)

    def _set_nav_mode(self, mode: str) -> None:
        """full: 240px 옆 메뉴 / narrow: 번호만 옆 메뉴 / top: 위쪽 가로 메뉴."""
        self._nav_mode = mode
        sb_layout = self._sidebar.layout()

        if mode == "top":
            # 탐색 단추를 상단 가로 막대로 옮긴다
            for idx, btn in enumerate(self._nav_buttons):
                sb_layout.removeWidget(btn)
                btn.setText(NAV_SHORT_LABELS[idx])
                btn.setIcon(QIcon())
                btn.setToolTip(self._nav_full_labels[idx])
                self._top_nav_layout.addWidget(btn)
            sb_layout.removeWidget(self._pad_btn)
            self._pad_btn.setText("패드")
            self._top_nav_layout.addWidget(self._pad_btn)
            self._sidebar.hide()
            self._top_nav.show()
        else:
            # 옆 메뉴 복귀
            narrow = mode == "narrow"
            for idx, btn in enumerate(self._nav_buttons):
                if btn.parentWidget() is not self._sidebar:
                    self._top_nav_layout.removeWidget(btn)
                    sb_layout.insertWidget(2 + idx, btn)
                btn.setText(f"{idx + 1}" if narrow else self._nav_full_labels[idx])
                btn.setToolTip(self._nav_full_labels[idx] if narrow else "")
            if self._pad_btn.parentWidget() is not self._sidebar:
                self._top_nav_layout.removeWidget(self._pad_btn)
                sb_layout.addWidget(self._pad_btn)
            self._pad_btn.setText("패드" if narrow else "가상 패드 띄우기")
            for lbl in self._brand_labels:
                lbl.setVisible(not narrow)
            self._mon_summary_card.setVisible(not narrow)
            self._sidebar.setFixedWidth(64 if narrow else 240)
            self._sidebar.show()
            self._top_nav.hide()
            self._set_page_visual(self._pages.currentIndex())

    def _refresh_slot_view(self) -> None:
        self._syncing = True
        try:
            for idx, btn in enumerate(self._slot_tab_btns, start=1):
                slot = self._config.get_slot(idx)
                cnt = slot.active_rule_count(self._topo)
                short = (slot.name[:5] + "…") if len(slot.name) > 6 else (slot.name or f"슬롯{idx}")
                btn.setText(f"{idx}. {short}" if cnt else f"{idx}")
                is_sel = idx == self._selected_slot_id
                btn.setProperty("variant", "primary" if is_sel else "")
                btn.style().unpolish(btn)
                btn.style().polish(btn)

            slot = self._config.get_slot(self._selected_slot_id)
            rules = slot.rules_for_topology(self._topo)
            self._monitor_canvas.update_preview(self._monitors, rules, self._theme)

            if not self._slot_name_edit.isModified():  # 적는 중인 이름은 새로고침이 지우지 않는다
                self._slot_name_edit.setText(slot.name)
            ic_i = self._slot_icon_combo.findData(slot.icon)
            if ic_i >= 0:
                self._slot_icon_combo.setCurrentIndex(ic_i)
            ac_i = self._slot_accent_combo.findData(slot.accent)
            if ac_i >= 0:
                self._slot_accent_combo.setCurrentIndex(ac_i)

            has_rules = len(rules) > 0
            self._test_switch_btn.setEnabled(has_rules)
            self._clear_slot_btn.setEnabled(has_rules)
            self._rules_stack.setCurrentIndex(1 if has_rules else 0)

            self._rules_table.clearContents()
            self._rules_table.setRowCount(0)
            self._rules_table.setRowCount(len(rules))
            for row_idx, rule in enumerate(rules):
                app_text = rule.app_label
                if rule.order_index > 0:
                    app_text += f" (#{rule.order_index + 1})"
                item_app = QTableWidgetItem(app_text)
                item_app.setFlags(item_app.flags() & ~Qt.ItemFlag.ItemIsEditable)
                item_app.setToolTip(rule.exe_path or rule.aumid or rule.exe_name)
                self._rules_table.setItem(row_idx, 0, item_app)

                pos_str = (
                    f"모니터 {rule.monitor_index + 1} · "
                    f"{round(rule.rect.x * 100)}%,{round(rule.rect.y * 100)}% "
                    f"({round(rule.rect.w * 100)}×{round(rule.rect.h * 100)}%)"
                )
                item_pos = QTableWidgetItem(pos_str)
                item_pos.setFlags(item_pos.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self._rules_table.setItem(row_idx, 1, item_pos)

                title_edit = QLineEdit(rule.title_contains)
                title_edit.setPlaceholderText("예: 타임라인")
                title_edit.editingFinished.connect(
                    lambda r_idx=row_idx, ed=title_edit: self._update_rule_title(r_idx, ed.text())
                )
                self._rules_table.setCellWidget(row_idx, 2, _wrap_cell_widget(title_edit, 6, 6))

                pol_combo = QComboBox()
                pol_combo.addItem("전역 기본값 따름", LAUNCH_POLICY_INHERIT)
                pol_combo.addItem("켜진 것만 배치", LAUNCH_POLICY_RUNNING_ONLY)
                pol_combo.addItem("꺼진 것도 자동 실행", LAUNCH_POLICY_AUTO_LAUNCH)
                p_idx = pol_combo.findData(rule.launch_policy)
                if p_idx >= 0:
                    pol_combo.setCurrentIndex(p_idx)
                pol_combo.currentIndexChanged.connect(
                    lambda _i, r_idx=row_idx, cb=pol_combo: self._update_rule_policy(
                        r_idx, str(cb.currentData())
                    )
                )
                self._rules_table.setCellWidget(row_idx, 3, _wrap_cell_widget(pol_combo, 6, 6))

                state_item = QTableWidgetItem("최대화" if rule.show_state == "maximized" else "일반")
                state_item.setFlags(state_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
                self._rules_table.setItem(row_idx, 4, state_item)

                del_btn = QPushButton("제거")
                del_btn.setProperty("variant", "ghost")
                del_btn.clicked.connect(lambda _c=False, r_idx=row_idx: self._delete_rule(r_idx))
                self._rules_table.setCellWidget(row_idx, 5, _wrap_cell_widget(del_btn, 6, 6))
                self._rules_table.setRowHeight(row_idx, 52)
        finally:
            self._syncing = False

    def _save_slot_meta(self) -> None:
        if self._syncing:
            return
        slot = self._config.get_slot(self._selected_slot_id)
        slot.name = self._slot_name_edit.text().strip()
        self._slot_name_edit.setModified(False)
        slot.icon = str(self._slot_icon_combo.currentData() or "grid")
        slot.accent = str(self._slot_accent_combo.currentData() or SLOT_ACCENTS[0][0])
        self.config_changed.emit()
        self._refresh_slot_view()

    def _update_rule_title(self, row_idx: int, text: str) -> None:
        if self._syncing:
            return
        slot = self._config.get_slot(self._selected_slot_id)
        rules = slot.rules_for_topology(self._topo)
        if 0 <= row_idx < len(rules):
            rules[row_idx].title_contains = text.strip()
            self.config_changed.emit()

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
                f"'{removed.app_label}' 항목을 슬롯에서 제거했습니다.",
                undo_callback=_undo,
            )

    def _confirm_clear_slot(self) -> None:
        slot = self._config.get_slot(self._selected_slot_id)
        topo = self._topo
        slot_label = slot.name or f"슬롯 {slot.slot_id}"
        dlg = ConfirmDialog(
            title=f"슬롯 {slot.slot_id} 비우기",
            message=(
                f"슬롯 {slot.slot_id}('{slot_label}')에서 어떤 배치를 삭제할까요?\n\n"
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
                title=f"슬롯 {slot.slot_id} 전체 삭제 확인",
                message=(
                    f"정말 슬롯 {slot.slot_id}의 모든 모니터 구성 배치를 삭제할까요?\n"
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
            self.show_toast(f"슬롯 {slot.slot_id}의 모든 화면 구성 배치({removed_count}개)를 비웠습니다.")
            return

        had_current = topo in slot.layouts_by_topology
        slot.layouts_by_topology.pop(topo, None)
        if not slot.layouts_by_topology:
            slot.name = ""
        self.config_changed.emit()
        self._refresh_slot_view()
        if had_current:
            self.show_toast(f"슬롯 {slot.slot_id}의 현재 화면 구성 배치만 비웠습니다.")
        else:
            self.show_toast(f"슬롯 {slot.slot_id}에는 현재 화면 구성 배치가 없습니다.")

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
        rules = self._config.auto_place_rules
        self._auto_table.setRowCount(len(rules))
        for idx, r in enumerate(rules):
            item0 = QTableWidgetItem(f"{r.app_label} ({r.exe_name})")
            item0.setFlags(item0.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._auto_table.setItem(idx, 0, item0)
            item1 = QTableWidgetItem(f"모니터 {r.monitor_index + 1}")
            item1.setFlags(item1.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._auto_table.setItem(idx, 1, item1)
            area_str = f"{round(r.rect.x * 100)}%,{round(r.rect.y * 100)}% ({round(r.rect.w * 100)}×{round(r.rect.h * 100)}%)"
            item2 = QTableWidgetItem(area_str)
            item2.setFlags(item2.flags() & ~Qt.ItemFlag.ItemIsEditable)
            self._auto_table.setItem(idx, 2, item2)
            btn = QPushButton("삭제")
            btn.setProperty("variant", "ghost")
            btn.clicked.connect(lambda _c=False, i=idx: self._remove_auto_place_rule(i))
            self._auto_table.setCellWidget(idx, 3, _wrap_cell_widget(btn, 6, 4))
            self._auto_table.setRowHeight(idx, 46)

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
