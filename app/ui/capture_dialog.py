"""현재 화면 배치 저장 창과 모니터 미리보기."""

from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import QPointF, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen, QRegion
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app.matcher import assign_order_indices, is_protected_window
from app.models import (
    SLOT_ACCENTS,
    SLOT_ICON_KEYS,
    AppConfig,
    LiveWindow,
    MonitorInfo,
    NormRect,
    WindowRule,
)
from app.monitor import find_monitor_for_rect, monitor_signature, pixel_to_norm, resolve_target_monitor, topology_key
from app.placement import (
    FREE_TEMPLATE_ID,
    Placement,
    apply_placements,
    free_drop_rect,
    menu_zones,
    nearest_monitor_slot,
    zone_index_at,
    zones_for_template,
)
from app.switcher import capture_windows_to_rules, keep_app_settings
from app.ui.dialogs import ConfirmDialog
from app.ui.icons import color_icon, make_icon
from app.ui.theme import ThemeTokens, color, plain_label, ui_font
from app.ui.widgets import ElideLabel, QuietCombo, SoftDialog, describe_rect, icon_button, rule_line


VISIBLE_SHARE = 0.05  # 창의 이만큼도 안 보이면 다른 창에 가려진 것으로 본다


def windows_seen_on_screen(windows: list[LiveWindow], monitors: list[MonitorInfo]) -> set[int]:
    """지금 화면에 보이는 창의 핸들. windows 는 맨 앞 창부터(EnumWindows 순서)여야 한다."""

    def area(region: QRegion) -> int:
        return sum(r.width() * r.height() for r in region)

    free = QRegion()
    for mon in monitors:
        free += QRect(*mon.monitor_rect.as_xywh())
    seen: set[int] = set()
    for win in windows:
        if win.show_state == "minimized":
            continue
        own = QRegion(QRect(*win.extended_rect.as_xywh()))
        if not monitors or area(own & free) >= max(1.0, area(own) * VISIBLE_SHARE):
            seen.add(win.hwnd)
        free -= own
    return seen


class MonitorPreviewCanvas(QWidget):
    """모니터와 창 배치를 실제 비율로 보여 주는 미리보기. 고른 창만 포인트 색으로 칠한다."""

    window_clicked = Signal(int)
    # (규칙 번호, 모니터 번호, 놓은 자리 NormRect): 창을 끌어 놓았을 때. 편집 모드에서만 나온다
    window_dropped = Signal(int, int, object)

    def __init__(
        self,
        monitors: list[MonitorInfo],
        rules: list[WindowRule],
        theme: ThemeTokens,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._monitors = monitors
        self._rules = rules
        self._theme = theme
        self._message = ""
        self._picked = -1
        self._boxes: list[tuple[int, QRectF]] = []
        self._inners: list[tuple[int, QRectF]] = []  # 모니터마다 창이 놓이는 안쪽 영역
        self._editable = False
        self._zones: list[NormRect] = []
        self._press: tuple[int, QRectF, QPointF] | None = None
        self._drag_pos: QPointF | None = None
        self.setMinimumHeight(110)
        self.setAccessibleName("모니터 배치 미리보기")

    def set_picked(self, index: int) -> None:
        self._picked = index
        self.update()

    def set_editable(self, editable: bool) -> None:
        """켜면 미리보기의 창을 끌어 다른 모니터나 칸으로 옮길 수 있다."""
        self._editable = bool(editable)
        self.setMouseTracking(self._editable)

    def set_zones(self, zones: list[NormRect]) -> None:
        """모든 모니터 위에 점선으로 그릴 칸. 비우면 자유 배치."""
        self._zones = list(zones)
        self.update()

    def is_dragging(self) -> bool:
        return self._drag_pos is not None

    def _box_at(self, pos: QPointF) -> tuple[int, QRectF] | None:
        for idx, box in reversed(self._boxes):  # 겹치면 위에 그린 창
            if box.contains(pos):
                return idx, box
        return None

    def _drop_target(self, pos: QPointF) -> tuple[int, NormRect, int] | None:
        """끌고 있는 창을 지금 놓으면 가는 곳: (모니터 번호, 자리, 칸 번호(자유 배치는 -1))."""
        if self._press is None or not self._inners:
            return None
        idx, box, grab = self._press
        center = pos - grab + QPointF(box.width() / 2, box.height() / 2)
        mon, nx, ny = nearest_monitor_slot(
            [(m, r.x(), r.y(), r.width(), r.height()) for m, r in self._inners], center.x(), center.y()
        )
        if self._zones:
            zi = zone_index_at(self._zones, nx, ny)
            return mon, self._zones[zi], zi
        return mon, free_drop_rect(self._rules[idx].rect, nx, ny), -1

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            hit = self._box_at(event.position())
            if hit is not None:
                idx, box = hit
                self.window_clicked.emit(idx)
                if self._editable:
                    self._press = (idx, box, event.position() - box.topLeft())
                event.accept()
                return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        pos = event.position()
        if self._press is not None and event.buttons() & Qt.MouseButton.LeftButton:
            start = self._press[1].topLeft() + self._press[2]
            if self._drag_pos is not None or (pos - start).manhattanLength() >= QApplication.startDragDistance():
                self._drag_pos = pos
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
                self.update()
                event.accept()
                return
        elif self._editable:
            hand = Qt.CursorShape.OpenHandCursor if self._box_at(pos) is not None else Qt.CursorShape.ArrowCursor
            self.setCursor(hand)
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        press, dragging = self._press, self._drag_pos is not None
        if press is not None and event.button() == Qt.MouseButton.LeftButton:
            target = self._drop_target(event.position()) if dragging else None
            self._press, self._drag_pos = None, None
            self.setCursor(Qt.CursorShape.OpenHandCursor if self._editable else Qt.CursorShape.ArrowCursor)
            self.update()
            if target is not None:
                self.window_dropped.emit(press[0], target[0], target[1])
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key.Key_Escape and self._press is not None:
            self._press, self._drag_pos = None, None  # 끌다가 Esc: 놓지 않고 취소
            self.update()
            event.accept()
            return
        super().keyPressEvent(event)

    def set_message(self, message: str) -> None:
        """저장된 창이 없을 때 모니터 위에 보일 글."""
        self._message = message
        self.update()

    def update_preview(
        self,
        monitors: list[MonitorInfo],
        rules: list[WindowRule],
        theme: ThemeTokens | None = None,
    ) -> None:
        self._monitors = monitors
        self._rules = rules
        if theme is not None:
            self._theme = theme
        self.update()

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self._theme
        w, h = float(self.width()), float(self.height())
        small = h < 170
        self._boxes = []
        self._inners = []

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.preview))
        p.drawRoundedRect(QRectF(0, 0, w, h), 16.0 if small else 24.0, 16.0 if small else 24.0)

        if not self._monitors:
            p.setPen(QColor(t.muted))
            p.setFont(ui_font(14))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "연결된 모니터 정보를 불러올 수 없습니다.")
            p.end()
            return

        rects = [m.monitor_rect for m in self._monitors]
        min_x, min_y = min(r.left for r in rects), min(r.top for r in rects)
        total_w = max(1, max(r.right for r in rects) - min_x)
        total_h = max(1, max(r.bottom for r in rects) - min_y)

        side, top, bottom = (7.0, 6.0, 24.0) if small else (24.0, 18.0, 34.0)
        gap = 5.0 if small else 10.0
        scale = min((w - side * 2) / total_w, (h - top - bottom) / total_h)
        off_x = (w - total_w * scale) / 2
        off_y = top + (h - top - bottom - total_h * scale) / 2
        frame = 3.0 if small else 5.0

        mon_rects: dict[int, QRectF] = {}
        for mon, r in zip(self._monitors, rects):
            mon_rects[mon.index] = QRectF(
                off_x + (r.left - min_x) * scale + gap / 2,
                off_y + (r.top - min_y) * scale + gap / 2,
                max(30.0, r.width * scale - gap),
                max(20.0, r.height * scale - gap),
            )

        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.monitor))
        for rect in mon_rects.values():
            p.drawRoundedRect(rect, 8.0 if small else 10.0, 8.0 if small else 10.0)

        self._inners = [
            (mon.index, mon_rects[mon.index].adjusted(frame, frame, -frame, -frame)) for mon in self._monitors
        ]
        if self._zones:  # 미리 정해진 칸: 모든 모니터 위에 점선으로 보여 준다
            p.setBrush(Qt.BrushStyle.NoBrush)
            zone_pen = QPen(color(t.monitor_ink, 150), 1.2, Qt.PenStyle.DashLine)
            p.setFont(ui_font(12 if small else 13, 700))
            for _, inner in self._inners:
                for zi, z in enumerate(self._zones):
                    zr = self._zone_rect(inner, z)
                    p.setPen(zone_pen)
                    p.drawRoundedRect(zr, 5.0, 5.0)
                    if zr.width() >= 22 and zr.height() >= 18:
                        p.setPen(color(t.monitor_ink, 170))
                        p.drawText(zr, Qt.AlignmentFlag.AlignCenter, str(zi + 1))

        dragged = self._press[0] if self._press is not None and self._drag_pos is not None else -1
        for idx, rule in enumerate(self._rules):
            if not rule.enabled:
                continue
            target, _ = resolve_target_monitor(self._monitors, rule.monitor_index, rule.monitor_device)
            m_rect = mon_rects.get(target.index)
            if m_rect is None:
                continue
            inner = m_rect.adjusted(frame, frame, -frame, -frame)
            nr = rule.rect.clamped()
            box = QRectF(
                inner.x() + nr.x * inner.width() + 0.75,
                inner.y() + nr.y * inner.height() + 0.75,
                max(12.0, nr.w * inner.width() - 1.5),
                max(10.0, nr.h * inner.height() - 1.5),
            )
            self._boxes.append((idx, box))
            picked = idx == self._picked
            p.setOpacity(0.35 if idx == dragged else 1.0)  # 끄는 동안 제자리는 흐리게
            p.setPen(QPen(QColor(t.monitor), 1.5))
            p.setBrush(QColor(t.point if picked else t.window_colors[idx % len(t.window_colors)]))
            p.drawRoundedRect(box, 6.0, 6.0)
            p.setPen(QColor(t.point_ink if picked else t.window_ink))
            p.setFont(ui_font(max(13, min(18, round(w * 0.0175))), 780))
            fm = p.fontMetrics()
            if box.height() >= fm.height() and box.width() >= 22:
                name = fm.elidedText(rule.app_label, Qt.TextElideMode.ElideRight, int(box.width() - 8))
                p.drawText(box.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignCenter, name)
        p.setOpacity(1.0)

        if dragged >= 0 and self._drag_pos is not None and self._press is not None:
            self._paint_drag(p, t, w)

        p.setFont(ui_font(13 if small else 14))
        for mon in self._monitors:
            rect = mon_rects[mon.index]
            label = QRectF(rect.x(), rect.bottom() + (2 if small else 6), rect.width(), 18)
            inside = label.bottom() > h or any(label.intersects(o) for o in mon_rects.values())
            if inside:  # 위아래로 놓인 모니터는 이름을 화면 안쪽 아래에 쓴다
                label.moveBottom(rect.bottom() - frame - 2)
            text = f"모니터 {mon.index + 1}" + (" · 주 화면" if mon.is_primary else "")
            shown = p.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, int(rect.width()))
            if inside:
                chip = QRectF(0, 0, p.fontMetrics().horizontalAdvance(shown) + 14, 20)
                chip.moveCenter(label.center())
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(t.monitor))
                p.drawRoundedRect(chip, 8, 8)
                p.setPen(QColor(t.monitor_ink))
            else:
                p.setPen(QColor(t.muted))
            p.drawText(label, Qt.AlignmentFlag.AlignCenter, shown)

        if self._message and not self._rules:
            p.setFont(ui_font(15, 710))
            fm = p.fontMetrics()
            shown = fm.elidedText(self._message, Qt.TextElideMode.ElideRight, int(w - 56))
            chip = QRectF(0, 0, fm.horizontalAdvance(shown) + 30, 38)
            chip.moveCenter(QRectF(0, 0, w, h - (bottom - top)).center())
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(t.bg))
            p.drawRoundedRect(chip, 19, 19)
            p.setPen(QColor(t.ink))
            p.drawText(chip, Qt.AlignmentFlag.AlignCenter, shown)
        p.end()


    @staticmethod
    def _zone_rect(inner: QRectF, zone: NormRect) -> QRectF:
        return QRectF(
            inner.x() + zone.x * inner.width() + 1.0,
            inner.y() + zone.y * inner.height() + 1.0,
            max(6.0, zone.w * inner.width() - 2.0),
            max(6.0, zone.h * inner.height() - 2.0),
        )

    def _paint_drag(self, p: QPainter, t: ThemeTokens, w: float) -> None:
        """끌고 있는 창: 놓을 모니터와 칸을 포인트 색으로 보여 주고 창 그림자를 커서에 붙인다."""
        assert self._press is not None and self._drag_pos is not None
        idx, box, grab = self._press
        target = self._drop_target(self._drag_pos)
        if target is not None:
            mon, rect, _zi = target
            inner = next((r for m, r in self._inners if m == mon), None)
            if inner is not None:
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(t.point), 2.0))
                p.drawRoundedRect(inner.adjusted(-2, -2, 2, 2), 8.0, 8.0)
                zr = self._zone_rect(inner, rect.clamped())
                p.setBrush(color(t.point, 90))
                p.setPen(QPen(QColor(t.point), 2.0))
                p.drawRoundedRect(zr, 5.0, 5.0)
        ghost = QRectF(self._drag_pos - grab, box.size())
        p.setOpacity(0.85)
        p.setPen(QPen(QColor(t.point), 1.5))
        p.setBrush(QColor(t.point))
        p.drawRoundedRect(ghost, 6.0, 6.0)
        p.setOpacity(1.0)
        p.setPen(QColor(t.point_ink))
        p.setFont(ui_font(max(13, min(18, round(w * 0.0175))), 780))
        fm = p.fontMetrics()
        if ghost.height() >= fm.height() and ghost.width() >= 22:
            name = fm.elidedText(self._rules[idx].app_label, Qt.TextElideMode.ElideRight, int(ghost.width() - 8))
            p.drawText(ghost.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignCenter, name)


class CaptureDialog(SoftDialog):
    """지금 열려 있는 창을 골라 1~9번 작업공간에 저장하는 창."""

    # 좁은 창에서도 안 잘리게 줄 글은 짧게, 전체 문장은 마우스를 올리면 보인다
    _HINT_FREE = "창을 끌어 옮기기"
    _HINT_FREE_LONG = "미리보기의 창을 끌어 다른 모니터나 원하는 자리에 놓으세요"
    _HINT_ZONES = "끌면 칸에 딱 맞음"
    _HINT_ZONES_LONG = "미리보기의 창을 끌어 놓으면 점선 칸 중 가장 가까운 칸에 딱 맞게 저장됩니다"

    def __init__(
        self,
        config: AppConfig,
        monitors: list[MonitorInfo],
        windows_provider: Callable[[bool], list[LiveWindow]],
        theme: ThemeTokens,
        initial_slot_id: int = 1,
        own_pid: int | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__("현재 화면 배치 저장", theme, parent, resizable=True)
        self._config = config
        self._monitors = monitors
        self._windows_provider = windows_provider
        self._theme = theme
        self._own_pid = os.getpid() if own_pid is None else own_pid
        self._topo = topology_key(monitors)
        self.monitor_signature = monitor_signature(monitors)  # 같은 대수라도 장치가 바뀐 것을 알아보는 지문
        self.topology = self._topo  # 이 창이 열릴 때의 화면 구성. 저장하는 쪽이 아직 같은 구성인지 확인하는 데 쓴다
        self._live_windows: list[LiveWindow] = []
        self._seen_handles: set[int] = set()  # 지금 화면에 보이는 창 (처음에 골라 두는 창)
        self._row_checks: list[tuple[QCheckBox, LiveWindow]] = []
        # 미리보기에서 사용자가 옮긴 창의 자리 (창 핸들 기준). 저장할 때 처음 캡처한 자리를 덮어쓴다
        self._placements: dict[int, Placement] = {}
        self._preview_windows: list[LiveWindow] = []  # 지금 미리보기에 그려진 (=저장할) 창, 규칙과 같은 순서
        self._row_pos: dict[int, QPushButton] = {}
        self._row_widgets: dict[int, QWidget] = {}
        self._templates = config.all_snap_templates()

        self.result_slot_id: int = initial_slot_id
        self.result_slot_name: str = ""
        self.result_icon: str = "grid"
        self.result_accent: str = SLOT_ACCENTS[0][0]
        self.result_rules: list[WindowRule] = []

        # 화면보다 크게 열리지 않게 하고, 좁혀도 저장 단추가 남게 한다
        screen = self.screen()
        avail = screen.availableGeometry() if screen is not None else None
        room_w, room_h = (avail.width(), avail.height()) if avail is not None else (1280, 720)
        self.setMinimumSize(min(452, room_w), min(540, room_h))
        self.resize(min(760, room_w), min(720, room_h))

        root = self.root
        root.setSpacing(12)
        head = self.add_heading("현재 화면 저장", close=True)
        head.setToolTip(f"모니터 {len(monitors)}대 구성으로 저장합니다")

        slot_row = QHBoxLayout()
        slot_row.setSpacing(8)
        self._slot_combo = QuietCombo()
        self._slot_combo.setAccessibleName("저장할 작업공간")
        for s in config.slots:
            cnt = s.active_rule_count(self._topo)
            label = f"{s.slot_id}. {s.name or '빈 공간'}" + (f" (앱 {cnt}개)" if cnt else "")
            self._slot_combo.addItem(label, s.slot_id)
        self._slot_combo.setCurrentIndex(max(0, min(8, initial_slot_id - 1)))
        self._slot_combo.currentIndexChanged.connect(self._on_slot_changed)
        slot_row.addWidget(self._slot_combo, 1)

        self._name_edit = QLineEdit()
        self._name_edit.setPlaceholderText("이름 (예: 편집 모드)")
        self._name_edit.setAccessibleName("작업공간 이름")
        self._name_edit.setMaxLength(28)
        slot_row.addWidget(self._name_edit, 1)
        root.addLayout(slot_row)

        zone_row = QHBoxLayout()
        zone_row.setSpacing(8)
        zone_row.addWidget(plain_label("칸 나누기", role="muted"))
        self._zone_combo = QuietCombo(pill=True)
        self._zone_combo.setAccessibleName("칸 나누기")
        self._zone_combo.setToolTip("고르면 모든 모니터에 칸이 점선으로 보이고, 창을 끌어 놓으면 가까운 칸에 딱 맞습니다")
        self._zone_combo.addItem("자유 배치", FREE_TEMPLATE_ID)
        for tpl in self._templates:
            self._zone_combo.addItem(tpl.name, tpl.template_id)
        self._zone_combo.currentIndexChanged.connect(self._on_zone_template_changed)
        zone_row.addWidget(self._zone_combo, 1)
        self._drag_hint = ElideLabel(self._HINT_FREE, role="muted")
        self._drag_hint.setToolTip(self._HINT_FREE_LONG)
        zone_row.addWidget(self._drag_hint, 2)
        root.addLayout(zone_row)

        self._preview = MonitorPreviewCanvas(monitors, [], theme)
        self._preview.set_editable(True)
        self._preview.window_clicked.connect(self._on_preview_window_clicked)
        self._preview.window_dropped.connect(self._on_window_dropped)
        root.addWidget(self._preview, 2)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(6)
        self._count_lbl = plain_label("저장할 창", role="section")
        opt_row.addWidget(self._count_lbl)
        opt_row.addStretch(1)
        self._all_btn = QPushButton("전체 선택")
        self._all_btn.setProperty("variant", "bare")
        self._all_btn.setAutoDefault(False)
        self._all_btn.clicked.connect(lambda: self._set_all_checked(not self._all_checked()))
        opt_row.addWidget(self._all_btn)
        refresh_btn = icon_button("refresh", "창 목록 새로고침", theme.ink)
        refresh_btn.setAutoDefault(False)
        refresh_btn.clicked.connect(self._reload_windows)
        opt_row.addWidget(refresh_btn)
        root.addLayout(opt_row)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.setMinimumHeight(96)
        self._list_host = QWidget()
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 6, 0)
        self._list_layout.setSpacing(0)
        self._scroll.setWidget(self._list_host)
        root.addWidget(self._scroll, 3)

        look_row = QHBoxLayout()
        look_row.setSpacing(8)
        self._icon_combo = QuietCombo(pill=True)
        self._icon_combo.setAccessibleName("아이콘")
        for key, k_label in SLOT_ICON_KEYS:
            self._icon_combo.addItem(make_icon(key, theme.ink, 18), k_label, key)
        look_row.addWidget(self._icon_combo, 1)
        self._accent_combo = QuietCombo(pill=True)
        self._accent_combo.setAccessibleName("색")
        for hex_col, c_label in SLOT_ACCENTS:
            self._accent_combo.addItem(color_icon(hex_col), c_label, hex_col)
        look_row.addWidget(self._accent_combo, 1)
        self._tool_chk = QCheckBox("분리 패널 포함")
        self._tool_chk.setChecked(config.include_tool_windows_experimental)
        self._tool_chk.setToolTip(
            "실험 기능: Premiere Pro 분리 패널 같은 보조 창도 목록에 보입니다. 일부 앱은 다시 켤 때 위치가 달라질 수 있습니다."
        )
        self._tool_chk.toggled.connect(self._reload_windows)
        look_row.addWidget(self._tool_chk)
        root.addLayout(look_row)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        footer.addStretch(1)
        cancel_btn = QPushButton("취소")
        cancel_btn.setProperty("scale", "mid")
        cancel_btn.setAutoDefault(False)
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)
        self._save_btn = QPushButton("저장")
        self._save_btn.setProperty("variant", "primary")
        self._save_btn.setProperty("scale", "mid")
        self._save_btn.setDefault(True)
        self._save_btn.clicked.connect(self._on_save)
        footer.addWidget(self._save_btn)
        root.addLayout(footer)

        self._on_slot_changed()
        self._reload_windows()
        # 줄이 늘어도 가장 작게 줄였을 때 글자가 겹치지 않게, 차지하는 세로 최소값만큼은 지켜 준다.
        # 화면이 낮아 그래도 모자라면(낮은 노트북 + 큰 배율) 미리보기와 목록의 최소 높이와 간격을 줄인다
        if self.layout().minimumSize().height() > room_h:
            self._preview.setMinimumHeight(92)
            self._scroll.setMinimumHeight(56)
            root.setSpacing(8)
        need = self.layout().minimumSize().height()
        self.setMinimumHeight(min(room_h, max(self.minimumHeight(), need)))
        if self.height() < self.minimumHeight():
            self.resize(self.width(), self.minimumHeight())

    def _on_slot_changed(self) -> None:
        sid = int(self._slot_combo.currentData() or 1)
        slot = self._config.get_slot(sid)
        self._name_edit.setText(slot.name or f"작업공간 {sid}")
        self._name_edit.setCursorPosition(0)
        i_idx = self._icon_combo.findData(slot.icon)
        if i_idx >= 0:
            self._icon_combo.setCurrentIndex(i_idx)
        a_idx = self._accent_combo.findData(slot.accent)
        if a_idx >= 0:
            self._accent_combo.setCurrentIndex(a_idx)
        self._save_btn.setText(f"{sid}번에 저장")

    def _reload_windows(self) -> None:
        raw_windows = list(self._windows_provider(self._tool_chk.isChecked()))
        # M13: 자체 창·작업표시줄·바탕화면은 분리 패널 토글과 무관하게 항상 제외
        # 같은 핸들이 두 번 오면 한 창으로 본다 (자리 기억·행 표시가 핸들 하나에 하나씩이라 규칙이 둘로 갈라지지 않게)
        seen_handles: set[int] = set()
        self._live_windows = []
        for w in raw_windows:
            if is_protected_window(w, self._own_pid) or w.hwnd in seen_handles:
                continue
            seen_handles.add(w.hwnd)
            self._live_windows.append(w)
        self._seen_handles = windows_seen_on_screen(self._live_windows, self._monitors)
        assign_order_indices(self._live_windows)

        # 이미 목록에 있던 창은 켜고 끈 상태를 그대로 두고, 새로 나타난 창만 보이는지로 고른다
        kept = {(w.hwnd, w.pid): chk.isChecked() for chk, w in self._row_checks}
        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._row_checks.clear()
        self._row_pos.clear()
        self._row_widgets.clear()
        # 사라진 창의 옮김은 버린다 (핸들이 다른 창에 다시 쓰일 수 있다)
        # 새로고침 사이 다른 프로그램이 같은 핸들을 다시 쓰면(프로세스 번호가 다르면) 이전 자리를 넘겨받지 않는다
        live_pids = {w.hwnd: w.pid for w in self._live_windows}
        self._placements = {
            h: pl for h, pl in self._placements.items() if live_pids.get(h) == pl.pid
        }

        if not self._live_windows:
            empty = plain_label(
                "저장할 수 있는 창이 없습니다. 앱을 연 뒤 새로고침을 눌러 주세요.",
                role="muted",
                word_wrap=True,
            )
            empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
            empty.setMinimumHeight(80)
            self._list_layout.addWidget(empty)
        else:
            app_counts: dict[str, int] = {}
            for w in self._live_windows:
                key = (w.aumid or w.exe_name).lower()
                app_counts[key] = app_counts.get(key, 0) + 1

            for win in self._live_windows:
                row = QWidget()
                rl = QHBoxLayout(row)
                rl.setContentsMargins(6, 8, 0, 8)
                rl.setSpacing(12)

                key = (win.aumid or win.exe_name).lower()
                name = win.display_app_name
                if app_counts.get(key, 0) > 1:
                    name += f" #{win.order_index + 1}"
                if win.is_tool_window:
                    name += " (분리 패널)"

                chk = QCheckBox()
                chk.setAccessibleName(f"{name}, {win.title}")
                chk.setChecked(kept.get((win.hwnd, win.pid), win.hwnd in self._seen_handles))
                chk.toggled.connect(self._update_preview)
                rl.addWidget(chk)

                info_col = QVBoxLayout()
                info_col.setSpacing(1)
                info_col.addWidget(ElideLabel(name, role="name"))
                info_col.addWidget(ElideLabel(win.title, role="muted"))
                rl.addLayout(info_col, 1)

                ref_rect = win.capture_rect
                mon = (
                    find_monitor_for_rect(self._monitors, ref_rect)
                    if self._monitors
                    else resolve_target_monitor(self._monitors, win.monitor_index)[0]
                )
                pos_btn = QPushButton()
                pos_btn.setProperty("variant", "bare")
                pos_btn.setAutoDefault(False)
                pos_btn.setCursor(Qt.CursorShape.PointingHandCursor)
                pos_btn.setMaximumWidth(210)
                pos_btn.setIcon(make_icon("down", self._theme.muted, 14))
                pos_btn.setLayoutDirection(Qt.LayoutDirection.RightToLeft)  # 아래 화살표가 글 오른쪽에 온다
                pos_btn.setAccessibleName(f"{name} 놓을 자리 바꾸기")
                pos_btn.clicked.connect(lambda _=False, w=win, b=pos_btn: self._open_place_menu(w, b))
                rl.addWidget(pos_btn)
                self._row_pos[win.hwnd] = pos_btn
                self._row_widgets[win.hwnd] = row

                self._list_layout.addWidget(row)
                self._list_layout.addWidget(rule_line())
                self._row_checks.append((chk, win))

        self._list_layout.addStretch(1)
        self._update_preview()

    def _all_checked(self) -> bool:
        return bool(self._row_checks) and all(chk.isChecked() for chk, _ in self._row_checks)

    def _set_all_checked(self, checked: bool) -> None:
        for chk, _ in self._row_checks:
            old = chk.blockSignals(True)  # 미리보기는 다 바꾼 뒤 한 번만 다시 그린다
            chk.setChecked(checked)
            chk.blockSignals(old)
        self._update_preview()

    def _selected_windows(self) -> list[LiveWindow]:
        return [w for chk, w in self._row_checks if chk.isChecked()]

    def _build_rules(self, selected: list[LiveWindow]) -> list[WindowRule]:
        """고른 창을 저장할 규칙으로 바꾸고, 미리보기에서 옮긴 창은 옮긴 자리로 덮어쓴다."""
        rules = capture_windows_to_rules(selected, self._monitors, all_windows=self._live_windows)
        return apply_placements(rules, selected, self._placements, self._monitors)

    def _update_preview(self) -> None:
        selected = self._selected_windows()
        rules = self._build_rules(selected)
        self._preview_windows = selected
        self._preview.update_preview(self._monitors, rules, self._theme)
        self._count_lbl.setText(f"저장할 창 {len(selected)}/{len(self._live_windows)}")
        self._save_btn.setEnabled(len(selected) > 0)
        self._all_btn.setText("전체 해제" if self._all_checked() else "전체 선택")
        self._all_btn.setEnabled(bool(self._row_checks))
        self._refresh_pos_buttons()

    # ── 미리보기에서 창 자리 바꾸기 ─────────────────────────
    def _zone_template_id(self) -> str:
        return str(self._zone_combo.currentData() or FREE_TEMPLATE_ID)

    def _on_zone_template_changed(self) -> None:
        zones = zones_for_template(self._templates, self._zone_template_id())
        self._preview.set_zones([rect for _label, rect in zones])
        self._drag_hint.setText(self._HINT_ZONES if zones else self._HINT_FREE)
        self._drag_hint.setToolTip(self._HINT_ZONES_LONG if zones else self._HINT_FREE_LONG)

    def _zone_label_for(self, rect: NormRect) -> str:
        """놓은 자리가 정해진 칸과 같으면 그 이름, 아니면 읽히는 말(왼쪽 64% 등)."""
        r = rect.clamped()
        for _tpl in self._templates:
            for zone in _tpl.zones:
                z = zone.rect.clamped()
                if abs(z.x - r.x) < 0.002 and abs(z.y - r.y) < 0.002 and abs(z.w - r.w) < 0.002 and abs(z.h - r.h) < 0.002:
                    return zone.label
        return describe_rect(r)

    def _pos_text(self, win: LiveWindow) -> str:
        placed = self._placements.get(win.hwnd)
        if placed is not None:
            return f"모니터 {placed.monitor_index + 1} · {placed.zone_label or describe_rect(placed.rect)}"
        ref_rect = win.capture_rect
        mon = (
            find_monitor_for_rect(self._monitors, ref_rect)
            if self._monitors
            else resolve_target_monitor(self._monitors, win.monitor_index)[0]
        )
        text = f"모니터 {mon.index + 1} · " + describe_rect(
            pixel_to_norm(ref_rect, mon.work_rect), win.show_state == "maximized"
        )
        if win.show_state == "minimized":
            return text + " · 최소화"
        return text if win.hwnd in self._seen_handles else text + " · 가려짐"

    def _refresh_pos_buttons(self) -> None:
        for win in self._live_windows:
            btn = self._row_pos.get(win.hwnd)
            if btn is None:
                continue
            text = self._pos_text(win)
            btn.setToolTip(f"{text}\n눌러서 모니터와 칸을 고릅니다. 미리보기에서 끌어 놓아도 됩니다")
            btn.setText(btn.fontMetrics().elidedText(text, Qt.TextElideMode.ElideRight, 170))

    def _place_window(self, win: LiveWindow, monitor_index: int, rect: NormRect, label: str = "") -> None:
        rect = rect.clamped()
        self._placements[win.hwnd] = Placement(monitor_index, rect, label or self._zone_label_for(rect), win.pid)
        chk = next((c for c, w in self._row_checks if w.hwnd == win.hwnd), None)
        if chk is not None and not chk.isChecked():
            chk.setChecked(True)  # 자리를 정했으면 저장할 창이다 (체크 변화가 미리보기를 다시 그린다)
        else:
            self._update_preview()

    def _on_window_dropped(self, rule_index: int, monitor_index: int, rect: object) -> None:
        if 0 <= rule_index < len(self._preview_windows) and isinstance(rect, NormRect):
            self._place_window(self._preview_windows[rule_index], monitor_index, rect)

    def _on_preview_window_clicked(self, rule_index: int) -> None:
        self._preview.set_picked(rule_index)
        if 0 <= rule_index < len(self._preview_windows):
            row = self._row_widgets.get(self._preview_windows[rule_index].hwnd)
            if row is not None:
                self._scroll.ensureWidgetVisible(row)

    def _open_place_menu(self, win: LiveWindow, anchor: QWidget) -> None:
        """창 한 줄에서 모니터와 칸을 메뉴로 고른다 (키보드로도 쓸 수 있는 같은 기능)."""
        menu = QMenu(self)
        zones = menu_zones(self._templates, self._zone_template_id())
        many = len(self._monitors) > 1
        subs: list[QMenu] = []  # 파이썬이 하위 메뉴를 지우지 않게 메뉴가 닫힐 때까지 붙들어 둔다
        for mon in self._monitors:
            target = menu
            if many:
                target = QMenu(f"모니터 {mon.index + 1}" + (" · 주 화면" if mon.is_primary else ""), menu)
                menu.addMenu(target)
                subs.append(target)
            for label, rect in zones:
                act = target.addAction(label)
                act.triggered.connect(
                    lambda _=False, i=mon.index, r=rect, lb=label: self._place_window(win, i, r, lb)
                )
        if win.hwnd in self._placements:
            menu.addSeparator()
            menu.addAction("처음 자리로 되돌리기").triggered.connect(lambda: self._reset_window(win))
        menu.exec(anchor.mapToGlobal(anchor.rect().bottomLeft()))
        menu.deleteLater()

    def _reset_window(self, win: LiveWindow) -> None:
        self._placements.pop(win.hwnd, None)
        self._update_preview()

    def _on_save(self) -> None:
        sid = int(self._slot_combo.currentData() or 1)
        slot = self._config.get_slot(sid)
        existing_count = slot.active_rule_count(self._topo)
        if existing_count > 0:
            dlg = ConfirmDialog(
                title=f"{sid}번을 덮어쓸까요?",
                message=(
                    f"'{slot.name or f'작업공간 {sid}'}'에 앱 {existing_count}개 배치가 저장되어 있습니다.\n"
                    "저장하면 지금 고른 창 배치로 바뀝니다. 같은 앱의 자동 실행과 제목 설정은 그대로 둡니다."
                ),
                confirm_label="덮어쓰기",
                cancel_label="취소",
                destructive=False,
                theme=self._theme,
                parent=self,
            )
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return

        selected = self._selected_windows()
        self.result_slot_id = sid
        self.result_slot_name = self._name_edit.text().strip() or f"작업공간 {sid}"
        self.result_icon = str(self._icon_combo.currentData() or "grid")
        self.result_accent = str(self._accent_combo.currentData() or SLOT_ACCENTS[0][0])
        self.result_rules = keep_app_settings(slot.rules_for_topology(self._topo), self._build_rules(selected))
        self.accept()
