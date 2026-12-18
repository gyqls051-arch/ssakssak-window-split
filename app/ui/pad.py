"""늘 떠 있는 작은 패드. 시안 7-split-pad 처럼 창 전체를 번호 칸에 쓴다 (고정/팝업 2가지 방식)."""

from __future__ import annotations

from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import QApplication, QMenu, QPushButton, QToolTip, QWidget

from app import APP_NAME
from app.models import (
    PAD_CHIP_HEIGHT,
    PAD_CHIP_MARGIN,
    PAD_CHIP_WIDTH,
    PAD_CLOSE_HEIGHT,
    PAD_CLOSE_INSET,
    PAD_CLOSE_WIDTH,
    PAD_LAYOUT_STRIP,
    PAD_DEFAULT_HEIGHT,
    PAD_DEFAULT_WIDTH,
    PAD_MAX_HEIGHT,
    PAD_MAX_WIDTH,
    PAD_MIN_HEIGHT,
    PAD_MIN_WIDTH,
    PAD_MODE_PINNED,
    PAD_MODE_POPUP,
    AppConfig,
    WorkspaceSlot,
)
from app.ui.pad_layout import (
    PAD_MODE_GRID,
    PAD_MODE_PAGED,
    PadLayoutInfo,
    compute_pad_layout,
    expand_from_chip,
    pick_work_area,
    rect_fully_inside,
    rect_touches_any,
    snap_to_nearest_edge,
)
from app.ui.dialogs import ToastOverlay
from app.ui.icons import draw_vector_icon, make_app_icon, make_icon
from app.ui.theme import LIGHT_THEME, SCRIM, ThemeTokens, color, mark_color, ui_font


PAD_HINT = "끌면 이동 · 오른쪽 클릭이나 길게 누르면 메뉴"
LONG_PRESS_MS = 600  # 칸을 이만큼 누르고 있으면 메뉴가 열린다


class PadKey(QPushButton):
    """패드 위 단추. 조금이라도 시스템 끌기 거리 이상 움직이면 클릭 대신 패드를 옮긴다."""

    paints_own_focus = True

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._press_pos: QPoint | None = None
        self._dragging = False
        self._hovered = False
        self._keyboard_focus = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setMouseTracking(True)

    def enterEvent(self, event) -> None:
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        reason = event.reason()
        if reason != Qt.FocusReason.ActiveWindowFocusReason:
            self._keyboard_focus = reason != Qt.FocusReason.MouseFocusReason
        super().focusInEvent(event)

    def paint_key(self, p: QPainter, fill: str) -> None:
        """둥근 칸 하나. 키보드 초점이 있으면 초점선을 두르고 칸을 그만큼 줄인다."""
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        radius = max(9.0, min(min(self.window().width(), self.window().height()) * 0.06, 22.0))
        rect = QRectF(self.rect())
        if self.hasFocus() and self._keyboard_focus:
            p.setPen(QPen(QColor(self.theme_now().focus), 2.0))
            p.drawRoundedRect(rect.adjusted(1, 1, -1, -1), radius, radius)
            rect.adjust(4, 4, -4, -4)
            radius = max(5.0, radius - 4)
        elif self.isDown():
            rect.adjust(1, 1, -1, -1)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(fill))
        p.drawRoundedRect(rect, radius, radius)

    def theme_now(self) -> ThemeTokens:
        pad = self._pad()
        return pad._theme if pad is not None else LIGHT_THEME

    def _pad(self) -> "VirtualPadWindow | None":
        win = self.window()
        return win if isinstance(win, VirtualPadWindow) else None

    def _cancel_long_press(self) -> None:
        """길게 누르기를 쓰는 칸이 덮어쓴다."""

    def mousePressEvent(self, event: QMouseEvent) -> None:
        self._dragging = False
        self._press_pos = None
        if event.button() == Qt.MouseButton.LeftButton:
            pad = self._pad()
            if pad is not None and pad.begin_resize_at(self.mapTo(pad, event.position().toPoint()), event.globalPosition().toPoint()):
                self._dragging = True  # 창 가장자리에 걸친 칸: 크기 조절이 먼저다
                event.accept()
                return
            self._press_pos = event.globalPosition().toPoint()
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        pad = self._pad()
        at = event.globalPosition().toPoint()
        if event.buttons() & Qt.MouseButton.LeftButton:
            if (
                not self._dragging
                and self._press_pos is not None
                and (at - self._press_pos).manhattanLength() >= QApplication.startDragDistance()
            ):
                self._dragging = True
                self.setDown(False)
                self._cancel_long_press()
                if pad is not None:
                    pad.begin_move(self._press_pos)
            if self._dragging:
                if pad is not None:
                    pad.continue_drag(at)
                event.accept()
                return
        elif pad is not None:
            edges = pad._hit_edges(self.mapTo(pad, event.position().toPoint()))
            self.setCursor(pad._cursor_for_edges(edges) if edges else Qt.CursorShape.PointingHandCursor)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._press_pos = None
        if self._dragging and event.button() == Qt.MouseButton.LeftButton:
            self._dragging = False
            self.setDown(False)
            pad = self._pad()
            if pad is not None:
                pad.end_drag()
            event.accept()
            return
        super().mouseReleaseEvent(event)


class _MoreKey(PadKey):
    """아홉 칸이 다 안 들어갈 때 마지막 칸: 다음 작업공간."""

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        t = self.theme_now()
        self.paint_key(p, t.pad_key_hover if self._hovered else t.pad_key)
        box = QRect(0, 0, 20, 20)
        box.moveCenter(self.rect().center())
        make_icon("more", t.pad_ink, 20).paint(p, box)


class _FoldKey(PadKey):
    """가장 작을 때는 앱 아이콘만 보인다. 누르면 펼쳐진다."""

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        # 아이콘 둘레의 투명한 곳도 잡고 끌 수 있게 눈에 안 보이는 바탕을 깐다
        p.fillRect(self.rect(), color(SCRIM, 1))
        side = min(self.width(), self.height())
        box = QRect(0, 0, side, side)
        box.moveCenter(self.rect().center())
        make_app_icon().paint(p, box)
        if self.hasFocus() and self._keyboard_focus:
            p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            p.setPen(QPen(QColor(self.theme_now().focus), 2.0))
            p.drawRoundedRect(QRectF(box).adjusted(1, 1, -1, -1), side * 0.24, side * 0.24)


class _MiniChip(PadKey):
    """작게 접은 패드. 앱 아이콘 · '패드 펼치기' · 화살표를 한 알약에 담고, 크기는 고정이라 잘리지 않는다."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setText("")

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self.theme_now()
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        radius = rect.height() / 2.0 - 8.0  # 알약이 아니라 모서리가 둥근 직사각형(패드와 같은 말씨)
        p.setPen(QPen(QColor(t.pad_edge), 1.0))
        p.setBrush(QColor(t.pad_key_hover if self._hovered or self.isDown() else t.pad_bg))
        p.drawRoundedRect(rect, radius, radius)
        if self.hasFocus() and self._keyboard_focus:
            p.setPen(QPen(QColor(t.focus), 2.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(rect.adjusted(2, 2, -2, -2), max(3.0, radius - 2), max(3.0, radius - 2))
        h = float(self.height())
        icon = QRect(0, 0, 24, 24)
        icon.moveCenter(QPoint(int(rect.left()) + 8 + 12, int(h / 2)))
        make_app_icon().paint(p, icon)
        arrow = QRect(0, 0, 18, 18)
        arrow.moveCenter(QPoint(int(rect.right()) - 8 - 9 - (PAD_CLOSE_WIDTH + PAD_CLOSE_INSET + 2), int(h / 2)))  # 오른쪽 끝은 끄기(X) 자리
        p.save()
        p.translate(arrow.center())
        p.rotate(180.0)  # 위쪽 화살표: 펼친다
        p.translate(-arrow.center().x(), -arrow.center().y())
        make_icon("down", t.pad_ink, 18).paint(p, arrow)
        p.restore()
        p.setPen(QColor(t.pad_ink))
        p.setFont(ui_font(13, 700, 97.0))
        text_rect = QRectF(icon.right() + 7, 0, arrow.left() - icon.right() - 11, h)
        shown = p.fontMetrics().elidedText("패드 펼치기", Qt.TextElideMode.ElideRight, int(text_rect.width()))
        p.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, shown)


class _CloseKey(QPushButton):
    """패드·알약 오른쪽 위의 끄기(X) 단추. 윈도우 창의 닫기 단추처럼 평소엔 글자만, 마우스를 올리면 빨간 바탕."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self._hovered = False
        # 앱 전체 단추 서식(최소 높이 36·알약 모양)이 이 작은 단추를 키우지 않게 이 단추만 서식을 덮는다
        self.setStyleSheet("QPushButton { min-width: 0; min-height: 0; padding: 0; border: none; background: transparent; }")
        self.setFixedSize(PAD_CLOSE_WIDTH, PAD_CLOSE_HEIGHT)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # 실수로 Enter·Space 로 꺼지지 않게 마우스 전용
        self.setCursor(Qt.CursorShape.ArrowCursor)
        self.setMouseTracking(True)
        self.setToolTip(f"{APP_NAME} 끄기")
        self.setAccessibleName(f"{APP_NAME} 끄기")

    def enterEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._hovered = True
        self.update()
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._hovered = False
        self.update()
        super().leaveEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802 - Qt override
        win = self.window()
        t = win._theme if isinstance(win, VirtualPadWindow) else LIGHT_THEME
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        hot = self._hovered or self.isDown()
        if hot:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.pad_close_hover))
            p.drawRoundedRect(QRectF(self.rect()), 6, 6)
        ink = QColor(t.pad_close_hover_ink if hot else t.pad_ink)
        p.setPen(QPen(ink, 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        cx, cy, r = self.width() / 2.0, self.height() / 2.0, 4.5
        p.drawLine(QPointF(cx - r, cy - r), QPointF(cx + r, cy + r))
        p.drawLine(QPointF(cx - r, cy + r), QPointF(cx + r, cy - r))


class PadSlotButton(PadKey):
    """작업공간 한 칸: 큰 번호, 이름, 작업공간 색. 칸이 작으면 이름 대신 색 막대를 그린다."""

    capture_requested = Signal(int)
    edit_requested = Signal(int)
    clear_requested = Signal(int)
    rename_requested = Signal(int)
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

        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._open_context_menu)
        self.clicked.connect(self._on_clicked)
        # 길게 누르기: 오른쪽 클릭을 모르는 사람도 메뉴(이름 바꾸기·지우기)를 찾을 수 있게 한다
        self._long_press = QTimer(self)
        self._long_press.setSingleShot(True)
        self._long_press.setInterval(LONG_PRESS_MS)
        self._long_press.timeout.connect(self._on_long_press)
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
        self._sync_tooltip()
        self.update()

    def _sync_tooltip(self) -> None:
        sid = self._slot.slot_id
        count = self._slot.active_rule_count(self._topology_key)
        hk = f"\n{self._slot.hotkey}" if self._slot.hotkey else ""
        if count > 0:
            name = self._slot.name or f"작업공간 {sid}"
            self.setToolTip(f"{sid} {name} · 앱 {count}개{hk}\n{PAD_HINT}")
        else:
            name = self._slot.name or "빈 공간"
            self.setToolTip(f"{sid} {name} · 누르면 현재 화면을 저장합니다{hk}\n{PAD_HINT}")
        self.setAccessibleName(f"{sid} {name}" + (", 지금 쓰는 작업공간" if self._is_active else ""))

    def label_text(self) -> str:
        if self._slot.name:
            return self._slot.name
        filled = self._slot.active_rule_count(self._topology_key) > 0
        return f"작업공간 {self._slot.slot_id}" if filled else "빈 공간"

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        # 이름이 안 보이는 작은 칸은 키보드로 옮겨 가도 이름을 알려 준다
        if self._compact and self._keyboard_focus and self.isVisible():
            QToolTip.showText(self.mapToGlobal(QPoint(0, self.height())), self.toolTip(), self)

    def _cancel_long_press(self) -> None:
        self._long_press.stop()

    def mousePressEvent(self, event: QMouseEvent) -> None:
        super().mousePressEvent(event)
        if event.button() == Qt.MouseButton.LeftButton and not self._dragging:
            self._long_press.start()

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        self._long_press.stop()
        super().mouseReleaseEvent(event)

    def _on_long_press(self) -> None:
        if not self.isDown() or self._dragging:
            return
        # 누름을 풀어 두어, 메뉴를 닫은 뒤의 손 떼기가 클릭(전환·저장)으로 이어지지 않게 한다
        self.setDown(False)
        self._open_context_menu(self.mapFromGlobal(QCursor.pos()))

    def keyPressEvent(self, event: QKeyEvent) -> None:
        filled = self._slot.active_rule_count(self._topology_key) > 0
        if filled and event.key() == Qt.Key.Key_Delete:
            self.clear_requested.emit(self._slot.slot_id)
            return
        if filled and event.key() == Qt.Key.Key_F2:
            self.rename_requested.emit(self._slot.slot_id)
            return
        super().keyPressEvent(event)

    def _on_clicked(self) -> None:
        count = self._slot.active_rule_count(self._topology_key)
        if count > 0:
            self.switch_requested.emit(self._slot.slot_id)
        else:
            self.capture_requested.emit(self._slot.slot_id)

    def _open_context_menu(self, pos: QPoint) -> None:
        sid = self._slot.slot_id
        menu = QMenu(self)
        menu.setToolTipsVisible(True)
        count = self._slot.active_rule_count(self._topology_key)
        if count > 0:
            menu.addAction("지금 전환").triggered.connect(lambda: self.switch_requested.emit(sid))
            menu.addSeparator()
            act_rename = menu.addAction("이름 바꾸기…  F2")
            act_rename.triggered.connect(lambda: self.rename_requested.emit(sid))
            act_cap = menu.addAction("현재 화면으로 덮어쓰기…")
            act_cap.setToolTip("지금 열려 있는 창들로 이 칸을 다시 저장합니다")
            act_cap.triggered.connect(lambda: self.capture_requested.emit(sid))
            menu.addAction("작업공간 편집").triggered.connect(lambda: self.edit_requested.emit(sid))
            menu.addSeparator()
            act_clear = menu.addAction("비우기 (빈 공간으로)…  Del")
            act_clear.setToolTip("저장한 배치를 지우고 이 칸을 비웁니다. 지우기 전에 한 번 더 물어봅니다")
            act_clear.triggered.connect(lambda: self.clear_requested.emit(sid))
        else:
            menu.addAction("현재 화면 저장").triggered.connect(lambda: self.capture_requested.emit(sid))
            menu.addAction("작업공간 편집").triggered.connect(lambda: self.edit_requested.emit(sid))
        pad = self._pad()
        if pad is not None:
            menu.addSeparator()
            pad.add_pad_actions(menu)

        menu.exec(self.mapToGlobal(pos))
        menu.deleteLater()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        empty = self._slot.active_rule_count(self._topology_key) == 0
        t = self._theme
        if self._is_active:
            fill, ink = t.point, t.point_ink
        else:
            fill, ink = (t.pad_key_hover if self._hovered else t.pad_key), t.pad_ink
        self.paint_key(p, fill)

        w, h = float(self.width()), float(self.height())
        label = not self._compact
        num_color = QColor(ink)
        if empty and not self._is_active and not self._hovered:
            num_color.setAlpha(165)
        num = int(min(66.0, w * 0.58, h * (0.49 if label else 0.64)))
        size = min(18, int(w / 6)) if label else 0
        # 시안처럼 번호와 이름을 한 덩이로 가운데에 둔다 (이름 줄 높이는 글자의 1.5배)
        block = num + (2 + size * 1.5 if label else 0)
        top = (h - block) / 2
        p.setPen(num_color)
        p.setFont(ui_font(num, 820, 96.0))
        p.drawText(
            QRectF(0, top - num * 0.25, w, num * 1.5), Qt.AlignmentFlag.AlignCenter, str(self._slot.slot_id)
        )
        mark = QColor(ink if self._is_active else mark_color(self._slot.accent or t.point, fill))
        if label:
            p.setFont(ui_font(size, 710, 96.0))
            room = w - 12
            text = p.fontMetrics().elidedText(self.label_text(), Qt.TextElideMode.ElideRight, int(room))
            p.drawText(QRectF(6, top + num + 2, room, size * 1.5), Qt.AlignmentFlag.AlignCenter, text)
            if not empty and min(w, h) >= 112:
                side = min(24.0, w * 0.15)
                box = QRectF(w - side - 12, 12, side, side)
                draw_vector_icon(p, self._slot.icon, box, mark, 1.8)
        elif not empty:
            bar = QRectF(w * 0.385, h * 0.94 - 4, w * 0.23, 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(mark)
            p.drawRoundedRect(bar, 2, 2)


class VirtualPadWindow(QWidget):
    """패드 창. 밝은 색 설정에서는 희고 어두운 색 설정에서는 검다."""

    slot_switch_requested = Signal(int)
    slot_capture_requested = Signal(int)
    slot_edit_requested = Signal(int)
    slot_clear_requested = Signal(int)
    batch_finished = Signal()  # 접기·펼치기의 상태 신호가 모두 나간 뒤 한 번
    slot_rename_requested = Signal(int)
    open_settings_requested = Signal()
    toggle_layout_requested = Signal()
    toggle_mode_requested = Signal()
    hide_requested = Signal()
    quit_requested = Signal()  # 오른쪽 위 X 단추: 저장하고 앱을 끝낸다
    position_changed = Signal(int, int)
    size_changed = Signal(int, int)
    collapsed_changed = Signal(bool)  # 작게 접었다 / 펼쳤다
    mini_position_changed = Signal(int, int)  # 접은 패드를 옮겼다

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
        self._modal_child_open = False
        self._batching = False
        self._drag_offset: QPoint | None = None
        self._resize_edges: int = 0
        self._resize_start_global: QPoint | None = None
        self._resize_start_geom: QRect | None = None
        self._page_offset = 0
        self._layout_info: PadLayoutInfo | None = None
        self._last_unfolded_size: QSize | None = None
        self._collapsed = False
        self._expanded_size: QSize | None = None

        self.setWindowTitle(f"{APP_NAME} 패드")
        self.setWindowIcon(make_app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setMouseTracking(True)
        self.setMinimumSize(PAD_MIN_WIDTH, PAD_MIN_HEIGHT)
        self.setMaximumSize(PAD_MAX_WIDTH, PAD_MAX_HEIGHT)
        self._apply_window_flags()

        # 칸들이 앉는 바탕. 접히면 통째로 숨고 펼치기 단추만 남는다
        self._key_area = QWidget(self)

        # 페이지 스트립 모드의 '더 보기' 단추 (미리 만들어 두고 필요할 때만 배치)
        self._more_btn = _MoreKey(self._key_area)
        self._more_btn.setToolTip("다음 작업공간")
        self._more_btn.setAccessibleName("다음 작업공간")
        self._more_btn.clicked.connect(self._advance_page)
        self._more_btn.hide()

        self._buttons: list[PadSlotButton] = []
        for slot in config.slots:
            btn = PadSlotButton(
                slot=slot,
                theme=theme,
                topology_key=topology_key,
                is_active=(slot.slot_id == self._active_slot_id),
                parent=self._key_area,
            )
            btn.switch_requested.connect(self._handle_slot_switch)
            btn.capture_requested.connect(self.slot_capture_requested.emit)
            btn.edit_requested.connect(self.slot_edit_requested.emit)
            btn.clear_requested.connect(self.slot_clear_requested.emit)
            btn.rename_requested.connect(self.slot_rename_requested.emit)
            self._buttons.append(btn)

        # 알림은 칸 자리를 빼앗지 않게 패드 바깥에 따로 띄운다
        self._toast = ToastOverlay(theme, self)
        self._toast.setWindowFlags(
            Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self._toast.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)

        # 접힘(64x64급) 모드에서 칸 대신 보이는 펼치기 단추
        self._fold_btn = _FoldKey(self)
        self._fold_btn.setToolTip("패드 펼치기")
        self._fold_btn.setAccessibleName("패드 펼치기")
        self._fold_btn.clicked.connect(self.unfold)
        self._fold_btn.hide()

        # 작게 접은 상태에서 칸 대신 보이는 알약 (고정 크기)
        self._chip = _MiniChip(self)
        self._chip.setAccessibleName("패드 펼치기")
        # clicked(bool)의 checked(False)가 expand(notify)로 들어가 저장 신호가 꺼지지 않게 감싼다 (2026-12-19 실기 확인)
        self._chip.clicked.connect(lambda: self.expand())
        self._chip.hide()

        # 끄기(X) 단추: 칸·알약 위에 얹는다 (맨 마지막에 만들어 맨 위)
        self._close_btn = _CloseKey(self)
        self._close_btn.clicked.connect(lambda: self.quit_requested.emit())

        initial_size = config.pad_size or [406, 441]
        self.resize(
            max(PAD_MIN_WIDTH, min(PAD_MAX_WIDTH, initial_size[0])),
            max(PAD_MIN_HEIGHT, min(PAD_MAX_HEIGHT, initial_size[1])),
        )
        self.refresh(config, theme, topology_key, self._active_slot_id)
        self._enable_tracking_recursive()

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

        self._toast.apply_theme(theme)
        hotkey = f"\n{config.popup_hotkey}" if config.popup_hotkey else ""
        self._chip.setToolTip(f"클릭하면 패드가 펼쳐집니다 · 끌면 화면 가장자리로 옮깁니다{hotkey}")

        for slot, btn in zip(config.slots, self._buttons):
            btn.update_slot(
                slot=slot,
                theme=theme,
                topology_key=topology_key,
                compact=btn._compact,
                is_active=(slot.slot_id == self._active_slot_id),
            )

        self._relayout()

    def show_toast(self, message: str, is_warning: bool = False) -> None:
        self._toast.show_message(message, is_warning=is_warning)
        self._place_toast()

    def _place_toast(self) -> None:
        if not self._toast.isVisible():
            return
        self._toast.fit_width(max(240, min(400, self.width())))
        frame = self.frameGeometry()
        x, y = frame.center().x() - self._toast.width() // 2, frame.bottom() + 6
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left(), min(x, area.right() - self._toast.width() + 1))
            if y + self._toast.height() > area.bottom():
                y = max(area.top(), frame.top() - self._toast.height() - 6)
        self._toast.move(x, y)

    def moveEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().moveEvent(event)
        if hasattr(self, "_toast"):
            self._place_toast()

    def hideEvent(self, event) -> None:  # noqa: N802 - Qt override
        self._toast.hide()
        super().hideEvent(event)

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
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and isinstance(self.focusWidget(), PadKey):
            self.focusWidget().click()
            return
        super().keyPressEvent(event)

    def set_modal_child_open(self, open: bool) -> None:
        self._modal_child_open = bool(open)

    def _has_owned_popup_or_modal(self) -> bool:
        for widget in (QApplication.activeModalWidget(), QApplication.activePopupWidget()):
            cur = widget
            while cur is not None:
                if cur is self:
                    return True
                cur = cur.parentWidget()
        return False

    def closeEvent(self, event) -> None:
        self._modal_child_open = True
        try:
            super().closeEvent(event)
        finally:
            QTimer.singleShot(0, self._clear_modal_child_flag)

    def _clear_modal_child_flag(self) -> None:
        self._modal_child_open = False

    def changeEvent(self, event: QEvent) -> None:
        if (
            event.type() == QEvent.Type.ActivationChange
            and not self.isActiveWindow()
            and self._config.pad_mode == PAD_MODE_POPUP
            and self.isVisible()
            and not self._collapsed  # 접어 둔 알약은 사라지지 않는다 (어디 있는지 늘 보이게)
            and not self._modal_child_open
            and not self._has_owned_popup_or_modal()
        ):
            self.hide()
        if event.type() == QEvent.Type.WindowStateChange and self.isMinimized():
            # 어떤 경로로든 윈도우 최소화가 걸리면 잘린 조각으로 남지 않게 작은 알약으로 바꾼다
            QTimer.singleShot(0, self._recover_from_minimized)
        super().changeEvent(event)

    def _recover_from_minimized(self) -> None:
        if not self.isMinimized():
            return
        self.setWindowState(self.windowState() & ~Qt.WindowState.WindowMinimized)
        self.collapse()
        self.show()

    # ── 크기 조절/이동 ─────────────────────────────────────────
    _RESIZE_MARGIN = 6  # 가장자리 감지 폭 (논리 px)

    def _hit_edges(self, pos: QPoint) -> int:
        """창 안쪽 가장자리/모서리 감지. Qt.Edge 비트 조합을 돌려준다."""
        edges = 0
        if self._collapsed:
            return 0  # 접은 알약은 크기를 바꾸지 않는다
        m = self._RESIZE_MARGIN
        x, y = pos.x(), pos.y()
        w, h = self.width(), self.height()
        if x < m:
            edges |= Qt.Edge.LeftEdge.value
        elif x >= w - m:
            edges |= Qt.Edge.RightEdge.value
        if y < m:
            edges |= Qt.Edge.TopEdge.value
        elif y >= h - m:
            edges |= Qt.Edge.BottomEdge.value
        return edges

    @staticmethod
    def _cursor_for_edges(edges: int) -> Qt.CursorShape:
        le, re_ = Qt.Edge.LeftEdge.value, Qt.Edge.RightEdge.value
        te, be = Qt.Edge.TopEdge.value, Qt.Edge.BottomEdge.value
        horiz = edges & (le | re_)
        vert = edges & (te | be)
        if horiz and vert:
            # TL·BR 모서리는 "\" 대각, TR·BL 모서리는 "/" 대각
            nwse = (edges & le and edges & te) or (edges & re_ and edges & be)
            return Qt.CursorShape.SizeBDiagCursor if nwse else Qt.CursorShape.SizeFDiagCursor
        if horiz:
            return Qt.CursorShape.SizeHorCursor
        if vert:
            return Qt.CursorShape.SizeVerCursor
        return Qt.CursorShape.ArrowCursor

    def _current_max_size(self) -> tuple[int, int]:
        """중앙 상수와 현재 모니터 작업 영역 중 더 작은 쪽을 최대 크기로 쓴다."""
        max_w, max_h = PAD_MAX_WIDTH, PAD_MAX_HEIGHT
        try:
            screen = self.screen() or QApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                max_w = min(max_w, avail.width())
                max_h = min(max_h, avail.height())
        except Exception:
            pass
        return max_w, max_h

    def _apply_resize(self, global_pos: QPoint) -> None:
        if self._resize_start_global is None or self._resize_start_geom is None:
            return
        dx = global_pos.x() - self._resize_start_global.x()
        dy = global_pos.y() - self._resize_start_global.y()
        start = self._resize_start_geom
        x, y, w, h = start.x(), start.y(), start.width(), start.height()
        edges = self._resize_edges
        if edges & Qt.Edge.RightEdge.value:
            w = start.width() + dx
        elif edges & Qt.Edge.LeftEdge.value:
            w = start.width() - dx
        if edges & Qt.Edge.BottomEdge.value:
            h = start.height() + dy
        elif edges & Qt.Edge.TopEdge.value:
            h = start.height() - dy
        max_w, max_h = self._current_max_size()
        w = max(PAD_MIN_WIDTH, min(max_w, w))
        h = max(PAD_MIN_HEIGHT, min(max_h, h))
        if edges & Qt.Edge.LeftEdge.value:
            x = start.x() + (start.width() - w)
        if edges & Qt.Edge.TopEdge.value:
            y = start.y() + (start.height() - h)
        self.setGeometry(x, y, w, h)

    # 칸(PadKey)과 빈 자리가 같은 끌기 동작을 쓴다
    def begin_resize_at(self, pos: QPoint, global_pos: QPoint) -> bool:
        edges = self._hit_edges(pos)
        if not edges:
            return False
        self._resize_edges = edges
        self._resize_start_global = QPoint(global_pos)
        self._resize_start_geom = QRect(self.geometry())
        self._drag_offset = None
        return True

    def begin_move(self, global_pos: QPoint) -> None:
        self._drag_offset = global_pos - self.frameGeometry().topLeft()

    def continue_drag(self, global_pos: QPoint) -> None:
        if self._resize_edges:
            self._apply_resize(global_pos)
        elif self._drag_offset is not None:
            self.move(global_pos - self._drag_offset)

    def end_drag(self) -> None:
        if self._resize_edges:
            moved = self._resize_start_geom is not None and self._resize_start_geom.topLeft() != self.pos()
            self._resize_edges = 0
            self._resize_start_global = None
            self._resize_start_geom = None
            self.unsetCursor()
            self.size_changed.emit(self.width(), self.height())
            if moved:  # 왼쪽·위쪽 가장자리를 끌면 위치도 바뀐다
                self.position_changed.emit(self.x(), self.y())
        elif self._drag_offset is not None:
            self._drag_offset = None
            if self._collapsed:
                x, y = self._snap_chip(self.x(), self.y())
                self.move(x, y)
                self.mini_position_changed.emit(x, y)
            else:
                self.position_changed.emit(self.x(), self.y())

    def mousePressEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            at = event.globalPosition().toPoint()
            if not self.begin_resize_at(event.position().toPoint(), at):
                self.begin_move(at)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:
        if event.buttons() & Qt.MouseButton.LeftButton:
            self.continue_drag(event.globalPosition().toPoint())
            return
        self._resize_edges = 0
        self.setCursor(self._cursor_for_edges(self._hit_edges(event.position().toPoint())))
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.end_drag()
        super().mouseReleaseEvent(event)

    # ── 적응형 레이아웃 ──────────────────────────────────────
    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        self._relayout()
        self._place_toast()

    def paintEvent(self, _event) -> None:
        if self._collapsed or (self._layout_info is not None and self._layout_info.is_fold):
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        radius = max(14.0, min(min(self.width(), self.height()) * 0.08, 32.0))
        p.setPen(QPen(QColor(self._theme.pad_edge), 1.0))
        p.setBrush(QColor(self._theme.pad_bg))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), radius, radius)

    def _relayout(self) -> None:
        """현재 창 크기에 맞춰 접힘 여부를 정하고 칸을 다시 놓는다."""
        if not getattr(self, "_buttons", None) or not hasattr(self, "_fold_btn"):
            return
        if self._collapsed:
            self._key_area.hide()
            self._fold_btn.hide()
            self._chip.setGeometry(self.rect())
            self._chip.show()
            self._place_close(True)
            self.update()
            return
        self._chip.hide()
        self._layout_info = compute_pad_layout(self.width(), self.height())
        fold = self._layout_info.is_fold
        self._key_area.setGeometry(self.rect())
        self._fold_btn.setGeometry(self.rect())
        self._key_area.setVisible(not fold)
        self._fold_btn.setVisible(fold)
        self.update()
        if fold:
            self._place_close(False)
            return
        if self._layout_info.mode == PAD_MODE_GRID and max(self.width(), self.height()) >= 200:
            # 칸이 다 보이는 넉넉한 크기(한 줄 640×120 포함)만 '펼친 크기'로 기억
            self._last_unfolded_size = QSize(self.width(), self.height())
        self._place_keys()
        self._place_close(True)

    def _close_covers_a_key(self) -> bool:
        """X 자리가 보이는 칸의 가운데 절반(가로·세로 25~75%)을 가리는가. 좁은 막대에서는 칸이 눌리지 않게 X 를 숨긴다."""
        spot = QRect(
            self.width() - PAD_CLOSE_WIDTH - PAD_CLOSE_INSET, PAD_CLOSE_INSET, PAD_CLOSE_WIDTH, PAD_CLOSE_HEIGHT
        )
        keys = [b for b in (*self._buttons, self._more_btn) if b.isVisible()]
        for key in keys:
            g = key.geometry()
            core = QRect(
                g.x() + g.width() // 4, g.y() + g.height() // 4, max(1, g.width() // 2), max(1, g.height() // 2)
            )
            if core.intersects(spot):
                return True
        return False

    def _place_close(self, visible: bool) -> None:
        """끄기(X) 단추를 오른쪽 위 모서리에 둔다. 아이콘 하나로 줄어든 64×64급이거나 칸 가운데를 가리게 되면 숨긴다(트레이로 끈다)."""
        btn = getattr(self, "_close_btn", None)
        if btn is None:
            return
        if visible and not self._collapsed and self._close_covers_a_key():
            visible = False
        btn.setVisible(visible)
        btn.update()  # 테마가 바뀌었을 수 있다
        if visible:
            btn.move(self.width() - PAD_CLOSE_WIDTH - PAD_CLOSE_INSET, PAD_CLOSE_INSET)
            btn.raise_()

    def _place_keys(self) -> None:
        """칸을 배치한다. 보이지 않는 칸은 반드시 숨긴다."""
        info = self._layout_info
        if info is None or info.is_fold or not getattr(self, "_buttons", None):
            return
        paged = info.mode == PAD_MODE_PAGED
        if not paged:
            self._page_offset = 0
        shown: list[QPushButton] = (
            [self._buttons[(self._page_offset + k) % 9] for k in range(info.visible_slots)] + [self._more_btn]
            if paged
            else list(self._buttons)
        )
        for btn in (*self._buttons, self._more_btn):
            if btn not in shown:
                btn.hide()
        for k, btn in enumerate(shown):
            col, row = k % info.cols, k // info.cols
            left = round(info.gap + col * (info.cell_w + info.gap))
            top = round(info.gap + row * (info.cell_h + info.gap))
            right = round((col + 1) * (info.cell_w + info.gap))
            bottom = round((row + 1) * (info.cell_h + info.gap))
            if isinstance(btn, PadSlotButton):
                btn._compact = not info.show_label
            btn.setGeometry(left, top, right - left, bottom - top)
            btn.show()
            btn.update()

    def _advance_page(self) -> None:
        """페이지 스트립 모드에서 다음 슬롯 묶음으로 넘긴다."""
        info = self._layout_info
        visible = info.visible_slots if info is not None and info.mode == PAD_MODE_PAGED else 1
        self._page_offset = (self._page_offset + max(1, visible)) % 9
        self._place_keys()

    def contextMenuEvent(self, event) -> None:  # noqa: N802 - Qt override
        menu = QMenu(self)
        self.add_pad_actions(menu)
        menu.exec(event.globalPos())
        menu.deleteLater()

    def add_pad_actions(self, menu: QMenu) -> None:
        """패드에는 단추 줄이 없으므로 패드 기능은 모두 이 메뉴에 둔다."""
        if self._collapsed:
            menu.addAction("패드 펼치기").triggered.connect(lambda: self.expand())  # triggered(bool) 가 notify 로 새지 않게
            menu.addSeparator()
            menu.addAction("설정").triggered.connect(lambda: self.open_settings_requested.emit())
            menu.addAction("트레이로 숨기기").triggered.connect(lambda: self.hide_requested.emit())
            return
        if self._layout_info is not None and self._layout_info.is_fold:
            menu.addAction("패드 펼치기").triggered.connect(self.unfold)
        menu.setToolTipsVisible(True)
        strip = self._config.pad_layout == PAD_LAYOUT_STRIP
        menu.addAction("3×3 칸으로 보기" if strip else "한 줄로 보기").triggered.connect(
            lambda: self.toggle_layout_requested.emit()
        )
        pinned = menu.addAction("항상 위에 고정")
        pinned.setCheckable(True)
        pinned.setChecked(self._config.pad_mode == PAD_MODE_PINNED)
        pinned.setToolTip("끄면 전환하거나 다른 창을 누를 때 패드가 숨습니다")
        pinned.triggered.connect(lambda: self.toggle_mode_requested.emit())
        menu.addSeparator()
        menu.addAction("설정").triggered.connect(lambda: self.open_settings_requested.emit())
        fold_act = menu.addAction("작게 접기")
        fold_act.setToolTip("패드를 화면 가장자리의 작은 단추로 접습니다. 단추를 누르면 다시 펼쳐집니다")
        fold_act.triggered.connect(lambda: self.collapse())
        menu.addAction("트레이로 숨기기").triggered.connect(lambda: self.hide_requested.emit())

    def unfold(self) -> None:
        """접힘 상태에서 직전(또는 기본) 크기로 펼친다."""
        size = self._last_unfolded_size or self._default_expanded_size()
        max_w, max_h = self._current_max_size()
        self.resize(
            max(PAD_MIN_WIDTH, min(max_w, size.width())),
            max(PAD_MIN_HEIGHT, min(max_h, size.height())),
        )
        self.size_changed.emit(self.width(), self.height())
        screen = self.screen() or QApplication.primaryScreen()
        if screen is not None:  # 화면 끝에 접어 둔 패드가 펼쳐지며 밖으로 나가지 않게 한다
            area = screen.availableGeometry()
            x = max(area.left(), min(self.x(), area.right() - self.width() + 1))
            y = max(area.top(), min(self.y(), area.bottom() - self.height() + 1))
            if (x, y) != (self.x(), self.y()):
                self.move(x, y)
                self.position_changed.emit(x, y)

    # ── 작게 접기 (최소화 대신) ──────────────────────────────
    # 윈도우 최소화는 작업 표시줄 단추가 없는 도구 창을 화면 구석의 잘린 조각으로 만든다.
    # 그래서 '접기'는 크기가 고정된 알약 하나로 바꾸고, 화면 가장자리에 붙여 위치를 기억한다.

    def is_collapsed(self) -> bool:
        return self._collapsed

    @staticmethod
    def _work_areas() -> list[tuple[int, int, int, int]]:
        areas = []
        for screen in QGuiApplication.screens():
            g = screen.availableGeometry()
            areas.append((g.left(), g.top(), g.width(), g.height()))
        return areas

    def _snap_chip(self, x: int, y: int) -> tuple[int, int]:
        areas = self._work_areas()
        if not areas:
            return x, y
        cx, cy = x + PAD_CHIP_WIDTH // 2, y + PAD_CHIP_HEIGHT // 2
        area = pick_work_area(cx, cy, areas)
        return snap_to_nearest_edge(x, y, PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT, area, PAD_CHIP_MARGIN)

    def _default_expanded_size(self) -> QSize:
        """저장된 패드 크기가 쓸 만하면(접힘 크기가 아니면) 그것, 아니면 기본 크기."""
        size = self._config.pad_size
        if size and not compute_pad_layout(size[0], size[1]).is_fold:
            return QSize(size[0], size[1])
        return QSize(PAD_DEFAULT_WIDTH, PAD_DEFAULT_HEIGHT)

    def collapse(self, pos: QPoint | None = None, notify: bool = True) -> None:
        """패드를 작은 알약으로 접는다. pos 가 없으면 기억해 둔 자리, 없으면 패드가 있던 쪽 가장자리."""
        if self._collapsed:
            return
        size = self.size()
        if self._layout_info is None or self._layout_info.is_fold:  # 이미 아이콘 하나로 줄여 둔 패드
            size = self._last_unfolded_size or self._default_expanded_size()
        self._expanded_size = QSize(size)
        center = self.frameGeometry().center()
        self._collapsed = True
        self.setFixedSize(PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT)
        want = pos
        if want is None and self._config.pad_mini_position:
            want = QPoint(self._config.pad_mini_position[0], self._config.pad_mini_position[1])
        areas = self._work_areas()
        if want is not None and areas and rect_touches_any(
            want.x(), want.y(), PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT, areas
        ):
            x, y = self._snap_chip(want.x(), want.y())
        else:
            x, y = self._snap_chip(center.x() - PAD_CHIP_WIDTH // 2, center.y() - PAD_CHIP_HEIGHT // 2)
        self.move(x, y)
        self._relayout()
        if notify:
            self._notify_batch(
                lambda: (self.collapsed_changed.emit(True), self.mini_position_changed.emit(self.x(), self.y()))
            )

    def expand(self, notify: bool = True) -> None:
        """접은 알약을 있던 자리에서 펼친다 (화면 밖으로 나가지 않게)."""
        if not self._collapsed:
            return
        areas = self._work_areas()
        chip = self.geometry()
        self._collapsed = False
        self.setMinimumSize(PAD_MIN_WIDTH, PAD_MIN_HEIGHT)
        self.setMaximumSize(PAD_MAX_WIDTH, PAD_MAX_HEIGHT)
        size = self._expanded_size or self._default_expanded_size()
        w = max(PAD_MIN_WIDTH, min(PAD_MAX_WIDTH, size.width()))
        h = max(PAD_MIN_HEIGHT, min(PAD_MAX_HEIGHT, size.height()))
        x, y = chip.x(), chip.y()
        if areas:
            area = pick_work_area(chip.center().x(), chip.center().y(), areas)
            w, h = min(w, area[2]), min(h, area[3])
            x, y = expand_from_chip(chip.x(), chip.y(), chip.width(), chip.height(), w, h, area)
        self.setGeometry(x, y, w, h)
        self._relayout()
        if notify:
            self._notify_batch(
                lambda: (
                    self.collapsed_changed.emit(False),
                    self.size_changed.emit(self.width(), self.height()),
                    self.position_changed.emit(self.x(), self.y()),
                )
            )

    def is_batching(self) -> bool:
        """접기·펼치기가 여러 상태 신호를 연달아 보내는 중인가 (받는 쪽이 저장을 한 번으로 모으게)."""
        return self._batching

    def _notify_batch(self, emit_all) -> None:
        self._batching = True
        try:
            emit_all()
        finally:
            self._batching = False
        self.batch_finished.emit()

    def ensure_chip_visible(self) -> QPoint | None:
        """모니터가 빠져 알약이 화면 밖에 남았으면 주 모니터 오른쪽 아래 가장자리로 데려온다."""
        areas = self._work_areas()
        if not self._collapsed or not areas:
            return None
        cx, cy = self.x() + PAD_CHIP_WIDTH // 2, self.y() + PAD_CHIP_HEIGHT // 2
        if rect_touches_any(self.x(), self.y(), PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT, areas):
            # 일부라도 보이면 그 영역 안으로 통째로 밀어 넣는다 (24×24만 보인 채 방치되지 않게)
            area = pick_work_area(cx, cy, areas)
            if area is None or rect_fully_inside(self.x(), self.y(), PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT, area):
                return None
            x, y = snap_to_nearest_edge(self.x(), self.y(), PAD_CHIP_WIDTH, PAD_CHIP_HEIGHT, area, PAD_CHIP_MARGIN)
            self.move(x, y)
            self.mini_position_changed.emit(x, y)
            return QPoint(x, y)
        primary = QGuiApplication.primaryScreen()
        g = primary.availableGeometry() if primary is not None else None
        # 알려진 작업 영역 목록 안에서 고른다 (주 모니터 영역이 목록에 있으면 그것, 아니면 첫 영역)
        prim = (g.left(), g.top(), g.width(), g.height()) if g is not None else None
        area = prim if prim in areas else areas[0]
        x = area[0] + area[2] - PAD_CHIP_WIDTH - PAD_CHIP_MARGIN
        y = area[1] + area[3] - PAD_CHIP_HEIGHT - PAD_CHIP_MARGIN
        self.move(x, y)
        self.mini_position_changed.emit(x, y)
        return QPoint(x, y)

    def _enable_tracking_recursive(self) -> None:
        """가장자리 커서 피드백이 자식 위젯 위에서도 동작하도록 마우스 추적을 켠다."""
        self.setMouseTracking(True)
        for child in self.findChildren(QWidget):
            child.setMouseTracking(True)
