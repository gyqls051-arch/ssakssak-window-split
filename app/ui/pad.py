"""Stream Deck형 플로팅 가상 패드 (3x3 그리드 / 1x9 컴팩트 스트립, 고정/팝업 2가지 모드)."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QFontMetrics, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from app.models import (
    PAD_LAYOUT_GRID,
    PAD_LAYOUT_STRIP,
    PAD_MODE_PINNED,
    PAD_MODE_POPUP,
    AppConfig,
    WorkspaceSlot,
)
from app.ui.dialogs import ToastOverlay
from app.ui.icons import draw_vector_icon, make_app_icon, make_icon
from app.ui.theme import ThemeTokens, plain_label, ui_font


class PadSlotButton(QPushButton):
    """가상 패드 개별 키 버튼 (슬롯 번호 1~9, 벡터 아이콘, 악센트, 짧은 이름, 앱 수 / 빈 슬롯 CTA)."""

    capture_requested = Signal(int)
    edit_requested = Signal(int)
    clear_requested = Signal(int)
    switch_requested = Signal(int)

    def __init__(
        self,
        slot: WorkspaceSlot,
        theme: ThemeTokens,
        topology_key: str,
        compact: bool = False,
        is_active: bool = False,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._slot = slot
        self._theme = theme
        self._topology_key = topology_key
        self._compact = compact
        self._is_active = is_active
        self._hovered = False
        self._pressed = False

        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._open_context_menu)
        self.clicked.connect(self._on_clicked)
        self._sync_size()
        self._sync_tooltip()

    def update_slot(
        self,
        slot: WorkspaceSlot,
        theme: ThemeTokens,
        topology_key: str,
        compact: bool,
        is_active: bool,
    ) -> None:
        self._slot = slot
        self._theme = theme
        self._topology_key = topology_key
        self._compact = compact
        self._is_active = is_active
        self._sync_size()
        self._sync_tooltip()
        self.update()

    def _sync_size(self) -> None:
        if self._compact:
            self.setFixedSize(QSize(78, 76))
        else:
            self.setFixedSize(QSize(116, 108))

    def _sync_tooltip(self) -> None:
        count = self._slot.active_rule_count(self._topology_key)
        hk = self._slot.hotkey or "단축키 없음"
        if count > 0:
            name = self._slot.name or f"슬롯 {self._slot.slot_id}"
            self.setToolTip(f"[{self._slot.slot_id}] {name} · 앱 {count}개 ({hk})\n우클릭으로 덮어쓰기/편집")
        else:
            self.setToolTip(f"슬롯 {self._slot.slot_id} 비어 있음 · 클릭하면 현재 화면 배치를 저장합니다 ({hk})")

    def _on_clicked(self) -> None:
        count = self._slot.active_rule_count(self._topology_key)
        if count > 0:
            self.switch_requested.emit(self._slot.slot_id)
        else:
            self.capture_requested.emit(self._slot.slot_id)

    def _open_context_menu(self, pos: QPoint) -> None:
        menu = QMenu(self)
        count = self._slot.active_rule_count(self._topology_key)
        if count > 0:
            act_go = menu.addAction("이 작업공간으로 전환")
            act_go.triggered.connect(lambda: self.switch_requested.emit(self._slot.slot_id))
            act_cap = menu.addAction("현재 화면으로 덮어쓰기…")
            act_cap.triggered.connect(lambda: self.capture_requested.emit(self._slot.slot_id))
        else:
            act_cap = menu.addAction("현재 화면 배치 저장…")
            act_cap.triggered.connect(lambda: self.capture_requested.emit(self._slot.slot_id))

        act_edit = menu.addAction("설정창에서 세부 편집…")
        act_edit.triggered.connect(lambda: self.edit_requested.emit(self._slot.slot_id))

        if count > 0:
            menu.addSeparator()
            act_clear = menu.addAction("슬롯 비우기…")
            act_clear.triggered.connect(lambda: self.clear_requested.emit(self._slot.slot_id))

        menu.exec(self.mapToGlobal(pos))

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self._pressed = False
        self.update()
        super().leaveEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._pressed = True
            self.update()
        super().mousePressEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._pressed = False
        self.update()
        super().mouseReleaseEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        t = self._theme
        count = self._slot.active_rule_count(self._topology_key)
        is_empty = count == 0
        accent = QColor(self._slot.accent or t.accent)

        rect = QRectF(1.5, 1.5, self.width() - 3.0, self.height() - 3.0)
        if self._pressed:
            rect.translate(0, 1.0)

        if is_empty:
            bg = QColor(t.card_hover if self._hovered else t.surface_inset)
            border_color = QColor(t.accent if self._hovered else t.border_strong)
            pen = QPen(border_color, 1.4, Qt.PenStyle.DashLine)
        else:
            if self._is_active:
                bg = QColor(t.card_hover)
                pen = QPen(accent, 2.0)
            elif self._hovered:
                bg = QColor(t.card_hover)
                pen = QPen(accent, 1.6)
            else:
                bg = QColor(t.card)
                pen = QPen(QColor(t.border_strong), 1.2)

        p.setPen(pen)
        p.setBrush(bg)
        p.drawRoundedRect(rect, 13.0, 13.0)

        num_rect = QRectF(rect.x() + 7, rect.y() + 6, 19, 17)
        p.setPen(Qt.PenStyle.NoPen)
        if not is_empty and self._is_active:
            p.setBrush(accent)
            num_ink = QColor("#ffffff")
        else:
            p.setBrush(QColor(t.bg_elevated))
            num_ink = QColor(t.muted)
        p.drawRoundedRect(num_rect, 5.0, 5.0)
        p.setFont(ui_font(9, QFont.Weight.Bold))
        p.setPen(num_ink)
        p.drawText(num_rect, Qt.AlignmentFlag.AlignCenter, str(self._slot.slot_id))

        if not is_empty:
            badge_text = f"{count}" if self._compact else f"앱 {count}"
            bw = 22.0 if self._compact else 38.0
            b_rect = QRectF(rect.right() - bw - 7, rect.y() + 6, bw, 17)
            soft = QColor(accent.red(), accent.green(), accent.blue(), 42 if t.name == "dark" else 30)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(soft)
            p.drawRoundedRect(b_rect, 5.0, 5.0)
            p.setFont(ui_font(8, QFont.Weight.Bold))
            p.setPen(accent)
            p.drawText(b_rect, Qt.AlignmentFlag.AlignCenter, badge_text)

        ico_box_sz = 26.0 if self._compact else 34.0
        ico_x = rect.center().x() - ico_box_sz / 2
        ico_y = rect.y() + (23.0 if self._compact else 27.0)
        ico_box = QRectF(ico_x, ico_y, ico_box_sz, ico_box_sz)
        p.setPen(Qt.PenStyle.NoPen)
        if is_empty:
            p.setBrush(QColor(t.bg_elevated))
            p.drawRoundedRect(ico_box, 8.0, 8.0)
            draw_vector_icon(
                p,
                "plus",
                ico_box.adjusted(6, 6, -6, -6),
                QColor(t.accent if self._hovered else t.muted),
                stroke_width=1.8,
            )
        else:
            tint = QColor(accent.red(), accent.green(), accent.blue(), 44 if t.name == "dark" else 28)
            p.setBrush(tint)
            p.drawRoundedRect(ico_box, 9.0, 9.0)
            draw_vector_icon(
                p,
                self._slot.icon,
                ico_box.adjusted(7, 7, -7, -7),
                accent,
                stroke_width=1.9,
            )

        label_y = ico_box.bottom() + (4.0 if self._compact else 7.0)
        label_rect = QRectF(rect.x() + 6, label_y, rect.width() - 12, 20)
        font = ui_font(8 if self._compact else 9, QFont.Weight.Bold if not is_empty else QFont.Weight.Medium)
        p.setFont(font)
        fm = QFontMetrics(font)
        raw_text = (
            ("+ 저장" if self._compact else "+ 현재 화면 저장")
            if is_empty
            else (self._slot.name or f"슬롯 {self._slot.slot_id}")
        )
        elided = fm.elidedText(raw_text, Qt.TextElideMode.ElideRight, int(label_rect.width()))
        p.setPen(QColor(t.muted if is_empty else t.ink))
        p.drawText(label_rect, Qt.AlignmentFlag.AlignCenter, elided)

        if not self._compact and not is_empty:
            hk_rect = QRectF(rect.x() + 6, label_rect.bottom() - 1, rect.width() - 12, 15)
            p.setFont(ui_font(7))
            p.setPen(QColor(t.faint))
            p.drawText(hk_rect, Qt.AlignmentFlag.AlignCenter, self._slot.hotkey or "단축키 없음")

        p.end()


class VirtualPadWindow(QWidget):
    """Stream Deck 스타일 플로팅 가상 패드 메인 창."""

    slot_switch_requested = Signal(int)
    slot_capture_requested = Signal(int)
    slot_edit_requested = Signal(int)
    slot_clear_requested = Signal(int)
    open_settings_requested = Signal()
    toggle_layout_requested = Signal()
    toggle_mode_requested = Signal()
    hide_requested = Signal()
    position_changed = Signal(int, int)

    def __init__(
        self,
        config: AppConfig,
        theme: ThemeTokens,
        topology_key: str,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._config = config
        self._theme = theme
        self._topology_key = topology_key
        self._active_slot_id: int = 0
        self._drag_offset: QPoint | None = None

        self.setWindowTitle("싹싹김치 창분할 — 가상 패드")
        self.setWindowIcon(make_app_icon(64))
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self._apply_window_flags()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 6, 6, 6)

        self._shell = QFrame()
        self._shell.setObjectName("PadShell")
        shell_layout = QVBoxLayout(self._shell)
        shell_layout.setContentsMargins(14, 12, 14, 14)
        shell_layout.setSpacing(10)

        header = QHBoxLayout()
        header.setSpacing(8)

        brand_ico = QLabel()
        brand_ico.setPixmap(make_app_icon(22).pixmap(22, 22))
        header.addWidget(brand_ico)

        self._title_lbl = plain_label("싹싹김치 창분할")
        self._title_lbl.setStyleSheet("font-size: 13px; font-weight: 800;")
        header.addWidget(self._title_lbl)

        self._topo_pill = plain_label(topology_key, role="pill")
        header.addWidget(self._topo_pill)

        header.addStretch(1)

        self._layout_btn = QPushButton()
        self._layout_btn.setProperty("variant", "ghost")
        self._layout_btn.setFixedSize(30, 28)
        self._layout_btn.clicked.connect(self.toggle_layout_requested.emit)
        header.addWidget(self._layout_btn)

        self._mode_btn = QPushButton()
        self._mode_btn.setProperty("variant", "ghost")
        self._mode_btn.setFixedSize(30, 28)
        self._mode_btn.clicked.connect(self.toggle_mode_requested.emit)
        header.addWidget(self._mode_btn)

        self._settings_btn = QPushButton()
        self._settings_btn.setProperty("variant", "ghost")
        self._settings_btn.setFixedSize(30, 28)
        self._settings_btn.setToolTip("설정 및 작업공간 관리 열기")
        self._settings_btn.clicked.connect(self.open_settings_requested.emit)
        header.addWidget(self._settings_btn)

        self._hide_btn = QPushButton()
        self._hide_btn.setProperty("variant", "ghost")
        self._hide_btn.setFixedSize(30, 28)
        self._hide_btn.setToolTip("트레이로 숨기기 (Esc)")
        self._hide_btn.clicked.connect(self.hide_requested.emit)
        header.addWidget(self._hide_btn)

        shell_layout.addLayout(header)

        self._grid_host = QWidget()
        self._grid = QGridLayout(self._grid_host)
        self._grid.setContentsMargins(0, 0, 0, 0)
        self._grid.setSpacing(8)
        shell_layout.addWidget(self._grid_host)

        self._buttons: list[PadSlotButton] = []
        for slot in config.slots:
            btn = PadSlotButton(
                slot=slot,
                theme=theme,
                topology_key=topology_key,
                compact=(config.pad_layout == PAD_LAYOUT_STRIP),
                is_active=(slot.slot_id == self._active_slot_id),
            )
            btn.switch_requested.connect(self._handle_slot_switch)
            btn.capture_requested.connect(self.slot_capture_requested.emit)
            btn.edit_requested.connect(self.slot_edit_requested.emit)
            btn.clear_requested.connect(self.slot_clear_requested.emit)
            self._buttons.append(btn)

        self._footer_hint = plain_label("", role="muted")
        self._footer_hint.setStyleSheet("font-size: 11px;")
        shell_layout.addWidget(self._footer_hint)

        self._toast = ToastOverlay(theme)
        shell_layout.addWidget(self._toast)

        outer.addWidget(self._shell)
        self.refresh(config, theme, topology_key, self._active_slot_id)

    def _apply_window_flags(self) -> None:
        flags = (
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
        )
        self.setWindowFlags(flags)

    def _handle_slot_switch(self, slot_id: int) -> None:
        self.slot_switch_requested.emit(slot_id)
        if self._config.pad_mode == PAD_MODE_POPUP:
            self.hide()

    def refresh(
        self,
        config: AppConfig,
        theme: ThemeTokens,
        topology_key: str,
        active_slot_id: int | None = None,
    ) -> None:
        self._config = config
        self._theme = theme
        self._topology_key = topology_key
        if active_slot_id is not None:
            self._active_slot_id = active_slot_id

        self._topo_pill.setText(topology_key)
        is_strip = config.pad_layout == PAD_LAYOUT_STRIP
        is_pinned = config.pad_mode == PAD_MODE_PINNED
        pop_hk = config.popup_hotkey or "트레이 아이콘"

        self._layout_btn.setIcon(
            make_icon("grid" if is_strip else "strip", theme.ink_secondary, 16)
        )
        self._layout_btn.setToolTip(
            "3×3 가상 패드로 보기" if is_strip else "1×9 컴팩트 가로 바로 보기"
        )

        self._mode_btn.setIcon(
            make_icon("pin", theme.accent if is_pinned else theme.muted, 16)
        )
        self._mode_btn.setToolTip(
            "현재: 항상 위 고정 (클릭 시 팝업 자동 숨김으로 전환)"
            if is_pinned
            else f"현재: 팝업 모드 ({pop_hk}로 호출, 클릭·Esc 후 자동 숨김)"
        )

        self._settings_btn.setIcon(make_icon("settings", theme.ink_secondary, 16))
        self._hide_btn.setIcon(make_icon("close", theme.muted, 15))
        self._toast.apply_theme(theme)

        mode_label = (
            "항상 위 고정 모드"
            if is_pinned
            else f"팝업 모드 · {pop_hk} 호출 / 클릭·Esc 자동 숨김"
        )
        snap_label = "자석 스냅 켜짐 (Shift+드래그)" if config.snap_enabled else "자석 스냅 꺼짐"
        self._footer_hint.setText(f"{mode_label}  ·  {snap_label}")

        while self._grid.count():
            item = self._grid.takeAt(0)
            if item.widget():
                item.widget().setParent(self._grid_host)

        for idx, (slot, btn) in enumerate(zip(config.slots, self._buttons)):
            btn.update_slot(
                slot=slot,
                theme=theme,
                topology_key=topology_key,
                compact=is_strip,
                is_active=(slot.slot_id == self._active_slot_id),
            )
            if is_strip:
                self._grid.addWidget(btn, 0, idx)
            else:
                self._grid.addWidget(btn, idx // 3, idx % 3)

        self.adjustSize()

    def show_toast(self, message: str, is_warning: bool = False) -> None:
        self._toast.show_message(message, is_warning=is_warning)
        self.adjustSize()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.hide_requested.emit()
            return
        if Qt.Key.Key_1 <= key <= Qt.Key.Key_9:
            slot_id = key - Qt.Key.Key_0
            slot = self._config.get_slot(slot_id)
            if slot.active_rule_count(self._topology_key) > 0:
                self._handle_slot_switch(slot_id)
            else:
                self.slot_capture_requested.emit(slot_id)
            return
        super().keyPressEvent(event)

    def changeEvent(self, event: QEvent) -> None:
        if (
            event.type() == QEvent.Type.ActivationChange
            and not self.isActiveWindow()
            and self._config.pad_mode == PAD_MODE_POPUP
            and self.isVisible()
        ):
            self.hide()
        super().changeEvent(event)

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_offset = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None and event.buttons() & Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_offset)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if self._drag_offset is not None:
            self._drag_offset = None
            pos = self.pos()
            self.position_changed.emit(pos.x(), pos.y())
        super().mouseReleaseEvent(event)
