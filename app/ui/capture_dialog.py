"""현재 화면 배치 원클릭 캡처 다이얼로그 (실시간 모니터 미리보기 + 창 체크박스 + 다중 창/분리 패널 지원)."""

from __future__ import annotations

import os
from typing import Callable

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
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
from app.ui.icons import make_icon
from app.ui.theme import ThemeTokens, plain_label, ui_font

WINDOW_PREVIEW_COLORS = [
    "#ff6f42",
    "#3b82f6",
    "#10b981",
    "#8b5cf6",
    "#f59e0b",
    "#ec4899",
    "#06b6d4",
]


class MonitorPreviewCanvas(QWidget):
    """1·2·3대+ 멀티모니터와 저장/선택된 창 영역을 비율 그대로 시각화하는 캔버스."""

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
        self.setMinimumHeight(156)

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

        p.setPen(QPen(QColor(t.border), 1.0))
        p.setBrush(QColor(t.surface_inset))
        p.drawRoundedRect(QRectF(0.5, 0.5, self.width() - 1.0, self.height() - 1.0), 12.0, 12.0)

        if not self._monitors:
            p.setPen(QColor(t.muted))
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignCenter, "연결된 모니터 정보를 불러올 수 없습니다.")
            p.end()
            return

        min_x = min(m.monitor_rect.left for m in self._monitors)
        min_y = min(m.monitor_rect.top for m in self._monitors)
        max_x = max(m.monitor_rect.right for m in self._monitors)
        max_y = max(m.monitor_rect.bottom for m in self._monitors)
        total_w = max(1, max_x - min_x)
        total_h = max(1, max_y - min_y)

        pad_x, pad_top, pad_bottom = 18.0, 16.0, 24.0
        avail_w = max(60.0, self.width() - pad_x * 2)
        avail_h = max(60.0, self.height() - pad_top - pad_bottom)
        scale = min(avail_w / total_w, avail_h / total_h)

        draw_w = total_w * scale
        draw_h = total_h * scale
        offset_x = (self.width() - draw_w) / 2.0
        offset_y = pad_top + (avail_h - draw_h) / 2.0

        mon_rects: dict[int, QRectF] = {}
        for mon in self._monitors:
            mr = mon.monitor_rect
            rx = offset_x + (mr.left - min_x) * scale
            ry = offset_y + (mr.top - min_y) * scale
            rw = max(36.0, mr.width * scale)
            rh = max(24.0, mr.height * scale)
            m_rect = QRectF(rx + 2, ry + 2, rw - 4, rh - 4)
            mon_rects[mon.index] = m_rect

            p.setPen(QPen(QColor(t.border_strong), 1.4))
            p.setBrush(QColor(t.bg_elevated))
            p.drawRoundedRect(m_rect, 7.0, 7.0)

            lbl_rect = QRectF(m_rect.x(), m_rect.bottom() + 2, m_rect.width(), 16)
            p.setFont(ui_font(8, QFont.Weight.DemiBold))
            p.setPen(QColor(t.muted))
            tag = f"모니터 {mon.index + 1}" + (" (주)" if mon.is_primary else "") + f" · {mon.scale_percent}%"
            fm = QFontMetrics(p.font())
            p.drawText(lbl_rect, Qt.AlignmentFlag.AlignCenter, fm.elidedText(tag, Qt.TextElideMode.ElideRight, int(lbl_rect.width())))

        for idx, rule in enumerate(self._rules):
            if not rule.enabled:
                continue
            target_mon, _ = resolve_target_monitor(self._monitors, rule.monitor_index, rule.monitor_device)
            m_rect = mon_rects.get(target_mon.index)
            if m_rect is None:
                continue
            nr = rule.rect.clamped()
            wx = m_rect.x() + nr.x * m_rect.width() + 3
            wy = m_rect.y() + nr.y * m_rect.height() + 3
            ww = max(16.0, nr.w * m_rect.width() - 6)
            wh = max(14.0, nr.h * m_rect.height() - 6)
            w_rect = QRectF(wx, wy, ww, wh)

            color = QColor(WINDOW_PREVIEW_COLORS[idx % len(WINDOW_PREVIEW_COLORS)])
            fill = QColor(color.red(), color.green(), color.blue(), 64 if t.name == "dark" else 48)
            p.setPen(QPen(color, 1.6))
            p.setBrush(fill)
            p.drawRoundedRect(w_rect, 5.0, 5.0)

            p.setFont(ui_font(8, QFont.Weight.Bold))
            p.setPen(QColor(t.ink))
            fm = QFontMetrics(p.font())
            title = fm.elidedText(rule.app_label, Qt.TextElideMode.ElideRight, int(w_rect.width() - 6))
            p.drawText(w_rect.adjusted(3, 0, -3, 0), Qt.AlignmentFlag.AlignCenter, title)

        p.end()


class CaptureDialog(QDialog):
    """현재 화면에 열려 있는 창을 체크박스로 골라 1~9번 슬롯에 원클릭 저장하는 다이얼로그."""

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
        super().__init__(parent)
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

        self.setWindowTitle("현재 화면 배치 캡처")
        self.setModal(True)
        self.resize(740, 620)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        head = QHBoxLayout()
        title = plain_label("현재 화면 배치 저장", role="title")
        head.addWidget(title)
        head.addStretch(1)
        topo_badge = plain_label(f"현재 구성: {self._topo} ({len(monitors)}대)", role="badge")
        head.addWidget(topo_badge)
        root.addLayout(head)

        meta_card = QFrame()
        meta_card.setObjectName("Card")
        ml = QHBoxLayout(meta_card)
        ml.setContentsMargins(14, 12, 14, 12)
        ml.setSpacing(10)

        ml.addWidget(plain_label("저장 슬롯"))
        self._slot_combo = QComboBox()
        self._slot_combo.setMinimumWidth(180)
        for s in config.slots:
            cnt = s.active_rule_count(self._topo)
            label = f"{s.slot_id}번 — {s.name or '비어 있음'}" + (f" (앱 {cnt}개)" if cnt else "")
            self._slot_combo.addItem(label, s.slot_id)
        self._slot_combo.setCurrentIndex(max(0, min(8, initial_slot_id - 1)))
        self._slot_combo.currentIndexChanged.connect(self._on_slot_changed)
        ml.addWidget(self._slot_combo)

        ml.addWidget(plain_label("이름"))
        self._name_edit = QLineEdit()
        self._name_edit.setMinimumWidth(130)
        self._name_edit.setPlaceholderText("예: 편집 모드, 개발 모드")
        self._name_edit.setMaxLength(28)
        ml.addWidget(self._name_edit, 1)

        self._icon_combo = QComboBox()
        for key, k_label in SLOT_ICON_KEYS:
            self._icon_combo.addItem(make_icon(key, theme.ink, 16), k_label, key)
        ml.addWidget(self._icon_combo)

        self._accent_combo = QComboBox()
        for hex_col, c_label in SLOT_ACCENTS:
            self._accent_combo.addItem(make_icon("grid", hex_col, 14), c_label, hex_col)
        ml.addWidget(self._accent_combo)
        root.addWidget(meta_card)

        self._preview = MonitorPreviewCanvas(monitors, [], theme)
        root.addWidget(self._preview)

        opt_row = QHBoxLayout()
        self._count_lbl = plain_label("포함할 창을 선택하세요", role="section")
        opt_row.addWidget(self._count_lbl)
        opt_row.addStretch(1)

        self._tool_chk = QCheckBox("실험적: 분리 패널(툴윈도우) 포함")
        self._tool_chk.setChecked(config.include_tool_windows_experimental)
        self._tool_chk.setToolTip(
            "Premiere Pro 분리 패널 등 특수 툴윈도우까지 목록에 표시합니다. 일부 앱은 재실행 시 위치가 달라질 수 있습니다."
        )
        self._tool_chk.toggled.connect(self._reload_windows)
        opt_row.addWidget(self._tool_chk)

        refresh_btn = QPushButton("새로고침")
        refresh_btn.setIcon(make_icon("refresh", theme.ink_secondary, 15))
        refresh_btn.clicked.connect(self._reload_windows)
        opt_row.addWidget(refresh_btn)
        root.addLayout(opt_row)

        tool_hint = plain_label(
            "같은 프로그램의 여러 창(예: 크롬 2개, 프리미어 좌/우 창)은 위치 순서대로 자동 번호(#1, #2)가 매겨집니다.",
            role="muted",
            word_wrap=True,
        )
        root.addWidget(tool_hint)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._scroll.viewport().setAutoFillBackground(False)
        self._list_host = QWidget()
        self._list_host.setStyleSheet("background: transparent;")
        self._list_layout = QVBoxLayout(self._list_host)
        self._list_layout.setContentsMargins(0, 0, 4, 0)
        self._list_layout.setSpacing(6)
        self._scroll.setWidget(self._list_host)
        root.addWidget(self._scroll, 1)

        footer = QHBoxLayout()
        sel_all_btn = QPushButton("전체 선택")
        sel_all_btn.setProperty("variant", "ghost")
        sel_all_btn.clicked.connect(lambda: self._set_all_checked(True))
        footer.addWidget(sel_all_btn)

        sel_none_btn = QPushButton("선택 해제")
        sel_none_btn.setProperty("variant", "ghost")
        sel_none_btn.clicked.connect(lambda: self._set_all_checked(False))
        footer.addWidget(sel_none_btn)

        footer.addStretch(1)

        cancel_btn = QPushButton("취소")
        cancel_btn.clicked.connect(self.reject)
        footer.addWidget(cancel_btn)

        self._save_btn = QPushButton("슬롯에 저장하기")
        self._save_btn.setProperty("variant", "primary")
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
        self._save_btn.setText(f"슬롯 {sid}에 저장하기")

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
                "현재 화면에 캡처할 수 있는 일반 프로그램 창이 없습니다. 앱을 연 뒤 '새로고침'을 눌러 주세요.",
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
                row_card = QFrame()
                row_card.setObjectName("InsetCard")
                rl = QHBoxLayout(row_card)
                rl.setContentsMargins(12, 9, 12, 9)
                rl.setSpacing(10)

                chk = QCheckBox()
                chk.setChecked(win.show_state != "minimized")
                chk.toggled.connect(self._update_preview)
                rl.addWidget(chk)

                info_col = QVBoxLayout()
                info_col.setSpacing(2)

                title_row = QHBoxLayout()
                title_row.setSpacing(6)
                app_lbl = plain_label(win.display_app_name)
                app_lbl.setStyleSheet("font-size: 13px; font-weight: 700;")
                title_row.addWidget(app_lbl)

                key = (win.aumid or win.exe_name).lower()
                if app_counts.get(key, 0) > 1:
                    ord_pill = plain_label(f"창 #{win.order_index + 1}", role="badge")
                    title_row.addWidget(ord_pill)
                if win.is_tool_window:
                    t_pill = plain_label("분리 패널", role="pill")
                    title_row.addWidget(t_pill)
                title_row.addStretch(1)
                info_col.addLayout(title_row)

                sub_title = win.title if len(win.title) <= 44 else win.title[:41] + "…"
                sub_lbl = plain_label(sub_title, role="muted")
                info_col.addWidget(sub_lbl)
                rl.addLayout(info_col, 1)

                ref_rect = win.capture_rect
                mon = (
                    find_monitor_for_rect(self._monitors, ref_rect)
                    if self._monitors
                    else resolve_target_monitor(self._monitors, win.monitor_index)[0]
                )
                nr = pixel_to_norm(ref_rect, mon.work_rect)
                pos_text = (
                    f"모니터 {mon.index + 1} · "
                    f"{round(nr.w * 100)}×{round(nr.h * 100)}%"
                )
                if win.show_state == "maximized":
                    pos_text += " · 최대화"
                elif win.show_state == "minimized":
                    pos_text += " · 최소화"
                pos_lbl = plain_label(pos_text, role="pill")
                rl.addWidget(pos_lbl)

                self._list_layout.addWidget(row_card)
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
        self._count_lbl.setText(f"열린 창 {len(self._live_windows)}개 중 {len(selected)}개 선택됨")
        self._save_btn.setEnabled(len(selected) > 0)

    def _on_save(self) -> None:
        sid = int(self._slot_combo.currentData() or 1)
        slot = self._config.get_slot(sid)
        existing_count = slot.active_rule_count(self._topo)
        if existing_count > 0:
            dlg = ConfirmDialog(
                title=f"슬롯 {sid} 덮어쓰기",
                message=(
                    f"슬롯 {sid}('{slot.name or f'슬롯 {sid}'}')에는 현재 {self._topo} 구성에 "
                    f"앱 {existing_count}개가 저장되어 있습니다.\n선택한 현재 화면 배치로 덮어쓸까요?"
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
