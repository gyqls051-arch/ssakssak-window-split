"""현재 화면 배치 저장 창과 모니터 미리보기."""

from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLineEdit,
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
    WindowRule,
)
from app.monitor import find_monitor_for_rect, pixel_to_norm, resolve_target_monitor, topology_key
from app.switcher import capture_windows_to_rules
from app.ui.dialogs import ConfirmDialog
from app.ui.icons import color_icon, make_icon
from app.ui.theme import ThemeTokens, plain_label, ui_font
from app.ui.widgets import ElideLabel, QuietCombo, SoftDialog, describe_rect, icon_button, rule_line


class MonitorPreviewCanvas(QWidget):
    """모니터와 창 배치를 실제 비율로 보여 주는 미리보기. 고른 창만 포인트 색으로 칠한다."""

    window_clicked = Signal(int)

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
        self.setMinimumHeight(110)
        self.setAccessibleName("모니터 배치 미리보기")

    def set_picked(self, index: int) -> None:
        self._picked = index
        self.update()

    def mousePressEvent(self, event) -> None:
        for idx, box in reversed(self._boxes):  # 겹치면 위에 그린 창
            if event.button() == Qt.MouseButton.LeftButton and box.contains(event.position()):
                self.window_clicked.emit(idx)
                event.accept()
                return
        super().mousePressEvent(event)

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
            p.setPen(QPen(QColor(t.monitor), 1.5))
            p.setBrush(QColor(t.point if picked else t.window_colors[idx % len(t.window_colors)]))
            p.drawRoundedRect(box, 6.0, 6.0)
            p.setPen(QColor(t.point_ink if picked else t.window_ink))
            p.setFont(ui_font(max(13, min(18, round(w * 0.0175))), 780))
            fm = p.fontMetrics()
            if box.height() >= fm.height() and box.width() >= 22:
                name = fm.elidedText(rule.app_label, Qt.TextElideMode.ElideRight, int(box.width() - 8))
                p.drawText(box.adjusted(4, 0, -4, 0), Qt.AlignmentFlag.AlignCenter, name)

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


class CaptureDialog(SoftDialog):
    """지금 열려 있는 창을 골라 1~9번 작업공간에 저장하는 창."""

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
        self._live_windows: list[LiveWindow] = []
        self._row_checks: list[tuple[QCheckBox, LiveWindow]] = []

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

        self._preview = MonitorPreviewCanvas(monitors, [], theme)
        root.addWidget(self._preview, 2)

        opt_row = QHBoxLayout()
        opt_row.setSpacing(6)
        self._count_lbl = plain_label("저장할 창", role="section")
        opt_row.addWidget(self._count_lbl)
        opt_row.addStretch(1)
        for text, handler in (
            ("전체 선택", lambda: self._set_all_checked(True)),
            ("선택 해제", lambda: self._set_all_checked(False)),
        ):
            btn = QPushButton(text)
            btn.setProperty("variant", "bare")
            btn.setAutoDefault(False)
            btn.clicked.connect(handler)
            opt_row.addWidget(btn)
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
        self._live_windows = [
            w for w in raw_windows if not is_protected_window(w, self._own_pid)
        ]
        assign_order_indices(self._live_windows)

        while self._list_layout.count():
            item = self._list_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._row_checks.clear()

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
                chk.setChecked(win.show_state != "minimized")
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
                pos_text = f"모니터 {mon.index + 1} · " + describe_rect(
                    pixel_to_norm(ref_rect, mon.work_rect), win.show_state == "maximized"
                )
                if win.show_state == "minimized":
                    pos_text += " · 최소화"
                rl.addWidget(plain_label(pos_text, role="muted"))

                self._list_layout.addWidget(row)
                self._list_layout.addWidget(rule_line())
                self._row_checks.append((chk, win))

        self._list_layout.addStretch(1)
        self._update_preview()

    def _set_all_checked(self, checked: bool) -> None:
        for chk, _ in self._row_checks:
            chk.setChecked(checked)

    def _selected_windows(self) -> list[LiveWindow]:
        return [w for chk, w in self._row_checks if chk.isChecked()]

    def _update_preview(self) -> None:
        selected = self._selected_windows()
        rules = capture_windows_to_rules(selected, self._monitors, all_windows=self._live_windows)
        self._preview.update_preview(self._monitors, rules, self._theme)
        self._count_lbl.setText(f"저장할 창 {len(selected)}/{len(self._live_windows)}")
        self._save_btn.setEnabled(len(selected) > 0)

    def _on_save(self) -> None:
        sid = int(self._slot_combo.currentData() or 1)
        slot = self._config.get_slot(sid)
        existing_count = slot.active_rule_count(self._topo)
        if existing_count > 0:
            dlg = ConfirmDialog(
                title=f"{sid}번을 덮어쓸까요?",
                message=(
                    f"'{slot.name or f'작업공간 {sid}'}'에 앱 {existing_count}개 배치가 저장되어 있습니다.\n"
                    "저장하면 지금 고른 창 배치로 바뀝니다."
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
        self.result_rules = capture_windows_to_rules(
            selected, self._monitors, all_windows=self._live_windows
        )
        self.accept()
