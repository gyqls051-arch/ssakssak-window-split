"""마그네틱(자석) 스냅 반투명 영역 오버레이 창 (Shift + 창 드래그 시 표시, Per-Monitor DPI 정확 정렬)."""

from __future__ import annotations

from PySide6.QtCore import QRect, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QWidget

from app.models import MonitorInfo, PixelRect, SnapTemplate
from app.monitor import rects_differ_significantly
from app.ui.theme import PAD_BG, PAD_INK, ThemeTokens, ui_font
from app.win32_api import IS_WINDOWS, get_window_physical_rect, set_window_physical_rect


def _normalize_device_name(name: str) -> str:
    cleaned = (name or "").strip().upper()
    if cleaned.startswith("\\\\.\\"):
        cleaned = cleaned[4:]
    return cleaned


def _find_matching_screen(monitor: MonitorInfo, screens):
    """Win32 MonitorInfo에 해당하는 QScreen을 장치 이름 -> 물리 원점+크기 순으로 우선 매칭한다."""
    if not screens:
        return None

    # 1순위: 장치 이름 정규화 비교 (동일 해상도 모니터 2대 확실히 구분)
    target_dev = _normalize_device_name(monitor.device_name)
    if target_dev:
        for scr in screens:
            scr_name_fn = getattr(scr, "name", None)
            if callable(scr_name_fn):
                scr_dev = _normalize_device_name(str(scr_name_fn() or ""))
                if scr_dev and scr_dev == target_dev:
                    return scr

    # 2순위: 물리 원점(좌표) + 물리 크기 비교 (Qt 6 Windows 원점=물리 좌표 또는 배율 곱 좌표 모두 대응)
    mr = monitor.monitor_rect
    target_dpr = max(1.0, monitor.dpi_x / 96.0)
    origin_matches: list[tuple[int, float, object]] = []
    size_only_matches: list[object] = []

    for scr in screens:
        sdpr = max(1.0, float(scr.devicePixelRatio()))
        sg = scr.geometry()
        phys_w = round(sg.width() * sdpr)
        phys_h = round(sg.height() * sdpr)
        if abs(phys_w - mr.width) > 8 or abs(phys_h - mr.height) > 8:
            continue
        size_only_matches.append(scr)

        direct_origin = abs(sg.x() - mr.left) <= 8 and abs(sg.y() - mr.top) <= 8
        scaled_origin = (
            abs(round(sg.x() * sdpr) - mr.left) <= 8
            and abs(round(sg.y() * sdpr) - mr.top) <= 8
        )
        if direct_origin:
            origin_matches.append((0, abs(sdpr - target_dpr), scr))
        elif scaled_origin:
            origin_matches.append((1, abs(sdpr - target_dpr), scr))

    if origin_matches:
        origin_matches.sort(key=lambda item: (item[0], item[1]))
        return origin_matches[0][2]

    # 3순위: 크기 일치 후보가 단일 화면뿐일 때만 사용 (동일 해상도 다중 모니터 오매칭 방지)
    if len(screens) == 1 and len(size_only_matches) == 1:
        return size_only_matches[0]
    return None


def compute_logical_overlay_rect(monitor: MonitorInfo) -> QRect:
    """Win32 물리 픽셀 work_rect를 Qt 논리 좌표(QRect)로 변환한다 (동일 해상도·혼합 DPI 대응)."""
    wr = monitor.work_rect
    dpr = max(1.0, monitor.dpi_x / 96.0)

    # 장치 이름 또는 물리 원점으로 일치하는 QScreen이 있으면 해당 화면의 논리 원점·배율 기준으로 정확 변환
    screens = QGuiApplication.screens()
    scr = _find_matching_screen(monitor, screens)
    if scr is not None:
        sdpr = max(1.0, float(scr.devicePixelRatio()))
        sg = scr.geometry()
        rel_x = wr.left - monitor.monitor_rect.left
        rel_y = wr.top - monitor.monitor_rect.top
        lx = sg.x() + round(rel_x / sdpr)
        ly = sg.y() + round(rel_y / sdpr)
        lw = max(320, round(wr.width / sdpr))
        lh = max(240, round(wr.height / sdpr))
        return QRect(lx, ly, lw, lh)

    # 폴백: 모니터 DPI 비율로 단순 변환
    return QRect(
        round(wr.left / dpr),
        round(wr.top / dpr),
        max(320, round(wr.width / dpr)),
        max(240, round(wr.height / dpr)),
    )


class SnapOverlayWindow(QWidget):
    """모니터 작업 영역 위에 깜빡임 없이 반투명 분할 존을 실제 판정 영역과 정확히 일치시켜 그리는 오버레이."""

    def __init__(self, theme: ThemeTokens, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._monitor: MonitorInfo | None = None
        self._template: SnapTemplate | None = None
        self._active_zone_idx: int = -1

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        if self.isVisible():
            self.update()

    def set_state(
        self,
        monitor: MonitorInfo,
        template: SnapTemplate,
        active_zone_idx: int,
    ) -> None:
        self._monitor = monitor
        self._template = template
        self._active_zone_idx = active_zone_idx

        # M2: 논리 좌표로 먼저 배치한 뒤, Windows에서는 물리 픽셀 SetWindowPos로 125%/150% 오차 제거
        logical = compute_logical_overlay_rect(monitor)
        self.setGeometry(logical)
        if not self.isVisible():
            self.show()
        if IS_WINDOWS and QGuiApplication.platformName() != "offscreen":
            wr: PixelRect = monitor.work_rect
            target = PixelRect(
                wr.left,
                wr.top,
                wr.left + max(320, wr.width),
                wr.top + max(240, wr.height),
            )
            hwnd = int(self.winId())
            set_window_physical_rect(hwnd, target, topmost=True)
            actual = get_window_physical_rect(hwnd)
            if actual is not None and rects_differ_significantly(target, actual, tolerance=2):
                set_window_physical_rect(hwnd, target, topmost=True)
        self.update()

    def paintEvent(self, _event) -> None:
        if self._template is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        outer_gap = 10.0

        painter.fillRect(self.rect(), QColor(21, 18, 31, 85))

        t = self._theme
        accent = QColor(t.accent)
        card_fill = QColor(t.bg)
        card_fill.setAlpha(210)
        border_idle = QColor(t.border_strong)
        border_idle.setAlpha(150)

        # m7: 실제 판정 영역(0..w, 0..h)과 1:1 일치하도록 전체 작업 영역에 존을 그림
        for idx, zone in enumerate(self._template.zones):
            r = zone.rect.clamped()
            zx = r.x * w + outer_gap
            zy = r.y * h + outer_gap
            zw = max(40.0, r.w * w - outer_gap * 2)
            zh = max(40.0, r.h * h - outer_gap * 2)
            rect = QRectF(zx, zy, zw, zh)

            is_active = idx == self._active_zone_idx
            if is_active:
                fill = QColor(t.header)
                fill.setAlpha(225)
                pen = QPen(QColor(t.bg), 3.0)
            else:
                fill = card_fill
                pen = QPen(border_idle, 1.8, Qt.PenStyle.DashLine)

            painter.setPen(pen)
            painter.setBrush(fill)
            painter.drawRoundedRect(rect, 24.0, 24.0)

            badge_w, badge_h = 36.0, 36.0
            bx = rect.center().x() - badge_w / 2
            by = rect.center().y() - 38.0
            badge_rect = QRectF(bx, by, badge_w, badge_h)
            painter.setPen(Qt.PenStyle.NoPen)
            ink = QColor(t.header_ink if is_active else t.ink)
            painter.setBrush(QColor(t.header_ink) if is_active else accent)
            painter.drawRoundedRect(badge_rect, 11.0, 11.0)

            painter.setFont(ui_font(18, 760))
            painter.setPen(QColor(t.header) if is_active else QColor(t.accent_ink))
            painter.drawText(badge_rect, Qt.AlignmentFlag.AlignCenter, str(idx + 1))

            painter.setFont(ui_font(20, 760))
            painter.setPen(ink)
            lbl_rect = QRectF(rect.x() + 12, by + badge_h + 12, rect.width() - 24, 28)
            painter.drawText(lbl_rect, Qt.AlignmentFlag.AlignCenter, zone.label)

            painter.setFont(ui_font(15))
            painter.setPen(ink)
            pct_text = f"{round(r.w * 100)}% × {round(r.h * 100)}%"
            pct_rect = QRectF(rect.x() + 12, by + badge_h + 40, rect.width() - 24, 22)
            painter.drawText(pct_rect, Qt.AlignmentFlag.AlignCenter, pct_text)

        # 안내 필은 실제 영역 위에 가볍게 겹쳐 표시 (경계선 왜곡 없음)
        pill_w = min(600.0, w - 40.0)
        pill_rect = QRectF((w - pill_w) / 2.0, 18.0, pill_w, 44.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(PAD_BG))
        painter.drawRoundedRect(pill_rect, 18.0, 18.0)
        painter.setFont(ui_font(15, 710))
        painter.setPen(QColor(PAD_INK))
        hint = f"{self._template.name} · 마우스를 놓으면 붙고 Esc를 누르면 취소됩니다"
        painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, hint)
        painter.end()
