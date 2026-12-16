"""일관된 선 굵기의 기하학 벡터 아이콘 생성기 (이모지·유니코드 기호 대체 금지)."""

from __future__ import annotations

from functools import lru_cache

from PySide6.QtCore import QByteArray, QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtSvg import QSvgRenderer

from app.ui.theme import asset_path


def draw_vector_icon(
    painter: QPainter,
    name: str,
    rect: QRectF,
    color: QColor,
    stroke_width: float = 1.8,
) -> None:
    """지정된 사각형 안에 안티앨리어싱 벡터 아이콘을 그린다."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    pen = QPen(color, stroke_width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)

    x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
    cx, cy = x + w / 2, y + h / 2

    if name == "grid":
        g = w * 0.1
        bw = (w - g) / 2
        bh = (h - g) / 2
        painter.drawRoundedRect(QRectF(x, y, bw, bh), 2.5, 2.5)
        painter.drawRoundedRect(QRectF(x + bw + g, y, bw, bh), 2.5, 2.5)
        painter.drawRoundedRect(QRectF(x, y + bh + g, bw, bh), 2.5, 2.5)
        painter.drawRoundedRect(QRectF(x + bw + g, y + bh + g, bw, bh), 2.5, 2.5)
    elif name == "film":
        painter.drawRoundedRect(QRectF(x, y + h * 0.12, w, h * 0.76), 3.0, 3.0)
        painter.drawLine(QPointF(x + w * 0.25, y + h * 0.12), QPointF(x + w * 0.25, y + h * 0.88))
        painter.drawLine(QPointF(x + w * 0.75, y + h * 0.12), QPointF(x + w * 0.75, y + h * 0.88))
        painter.drawLine(QPointF(x, cy), QPointF(x + w * 0.25, cy))
        painter.drawLine(QPointF(x + w * 0.75, cy), QPointF(x + w, cy))
    elif name == "code":
        p1 = QPainterPath()
        p1.moveTo(x + w * 0.34, y + h * 0.24)
        p1.lineTo(x + w * 0.10, cy)
        p1.lineTo(x + w * 0.34, y + h * 0.76)
        painter.drawPath(p1)
        p2 = QPainterPath()
        p2.moveTo(x + w * 0.66, y + h * 0.24)
        p2.lineTo(x + w * 0.90, cy)
        p2.lineTo(x + w * 0.66, y + h * 0.76)
        painter.drawPath(p2)
        painter.drawLine(QPointF(x + w * 0.56, y + h * 0.18), QPointF(x + w * 0.44, y + h * 0.82))
    elif name == "doc":
        painter.drawRoundedRect(QRectF(x + w * 0.14, y + h * 0.06, w * 0.72, h * 0.88), 3.0, 3.0)
        painter.drawLine(QPointF(x + w * 0.30, y + h * 0.34), QPointF(x + w * 0.70, y + h * 0.34))
        painter.drawLine(QPointF(x + w * 0.30, y + h * 0.54), QPointF(x + w * 0.70, y + h * 0.54))
        painter.drawLine(QPointF(x + w * 0.30, y + h * 0.74), QPointF(x + w * 0.55, y + h * 0.74))
    elif name == "globe":
        painter.drawEllipse(QRectF(x + w * 0.08, y + h * 0.08, w * 0.84, h * 0.84))
        painter.drawEllipse(QRectF(x + w * 0.30, y + h * 0.08, w * 0.40, h * 0.84))
        painter.drawLine(QPointF(x + w * 0.10, cy), QPointF(x + w * 0.90, cy))
    elif name == "palette":
        painter.drawEllipse(QRectF(x + w * 0.08, y + h * 0.10, w * 0.84, h * 0.80))
        painter.setBrush(QBrush(color))
        for px, py in [(0.34, 0.38), (0.52, 0.30), (0.68, 0.44), (0.40, 0.62)]:
            painter.drawEllipse(QPointF(x + w * px, y + h * py), w * 0.055, h * 0.055)
    elif name == "audio":
        for bx, bh in [(0.16, 0.32), (0.38, 0.68), (0.60, 0.84), (0.82, 0.46)]:
            top = cy - h * bh / 2
            painter.drawLine(QPointF(x + w * bx, top), QPointF(x + w * bx, top + h * bh))
    elif name == "chat":
        painter.drawRoundedRect(QRectF(x + w * 0.08, y + h * 0.12, w * 0.84, h * 0.60), 4.0, 4.0)
        p = QPainterPath()
        p.moveTo(x + w * 0.28, y + h * 0.72)
        p.lineTo(x + w * 0.22, y + h * 0.90)
        p.lineTo(x + w * 0.46, y + h * 0.72)
        painter.drawPath(p)
    elif name == "layers":
        for offset in (0.16, 0.44, 0.70):
            p = QPainterPath()
            p.moveTo(cx, y + h * (offset - 0.10))
            p.lineTo(x + w * 0.90, y + h * (offset + 0.04))
            p.lineTo(cx, y + h * (offset + 0.18))
            p.lineTo(x + w * 0.10, y + h * (offset + 0.04))
            p.closeSubpath()
            painter.drawPath(p)
    elif name == "strip":
        painter.drawRoundedRect(QRectF(x + w * 0.06, y + h * 0.28, w * 0.88, h * 0.44), 3.0, 3.0)
        painter.drawLine(QPointF(x + w * 0.36, y + h * 0.28), QPointF(x + w * 0.36, y + h * 0.72))
        painter.drawLine(QPointF(x + w * 0.64, y + h * 0.28), QPointF(x + w * 0.64, y + h * 0.72))
    elif name == "monitor":
        painter.drawRoundedRect(QRectF(x + w * 0.08, y + h * 0.14, w * 0.84, h * 0.56), 3.0, 3.0)
        painter.drawLine(QPointF(cx, y + h * 0.70), QPointF(cx, y + h * 0.86))
        painter.drawLine(QPointF(x + w * 0.30, y + h * 0.86), QPointF(x + w * 0.70, y + h * 0.86))
    elif name == "snap":
        painter.drawRoundedRect(QRectF(x + w * 0.08, y + h * 0.12, w * 0.84, h * 0.76), 3.0, 3.0)
        painter.drawLine(QPointF(cx, y + h * 0.12), QPointF(cx, y + h * 0.88))
        painter.drawLine(QPointF(cx, cy), QPointF(x + w * 0.92, cy))
    else:
        painter.drawRoundedRect(QRectF(x + w * 0.14, y + h * 0.14, w * 0.72, h * 0.72), 3.0, 3.0)

    painter.restore()


# 디자인 묶음의 선 아이콘 (24x24 칸)
_PATHS = {
    "min": "M5 12h14",
    "max": "M5 5h14v14H5Z",
    "close": "M5 5l14 14M5 19L19 5",
    "plus": "M5 12h14M12 5v14",
    "settings": "M10 2h4l.8 2.4 2.1 1.2 2.5-.4 2 3.5-1.7 2v2.6l1.7 2-2 3.5-2.5-.4-2.1 1.2L14 22h-4l-.8-2.4-2.1-1.2"
    "-2.5.4-2-3.5 1.7-2v-2.6l-1.7-2 2-3.5 2.5.4 2.1-1.2ZM15.5 12a3.5 3.5 0 1 1-7 0a3.5 3.5 0 1 1 7 0",
    "folder": "M2 7Q2 4 5 4h5l3 3h6q3 0 3 3v7q0 3-3 3H5q-3 0-3-3ZM2 10h20",
    "down": "M7 10l5 5 5-5",
    "refresh": "M3 4v6h6M3 10a9 9 0 1 1 1 7",
    "check": "M4 12l5 5L20 6",
    "bin": "M3 6h18M9 6V3h6v3M6 6l1 15h10l1-15M10 10v7m4-7v7",
    "arrow": "M4 12h16m-6-6 6 6-6 6",
    "save": "M12 2v13m-5-5 5 5 5-5M4 16v5h16v-5",
    "more": "M5 12h.2M12 12h.2M19 12h.2",
    "warning": "M12 4v10M12 19h.2",
}


@lru_cache(maxsize=512)
def _line_pixmap(name: str, color: str, size: int, dpr: float, stroke: float) -> QPixmap:
    px = max(1, round(size * dpr))
    pm = QPixmap(px, px)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if name in _PATHS:
        width = 4.0 if name == "more" else (3.0 if name == "warning" else 1.9)
        svg = (
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
            f'stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"><path d="{_PATHS[name]}"/></svg>'
        )
        QSvgRenderer(QByteArray(svg.encode())).render(p, QRectF(0, 0, px, px))
    else:
        pad = max(1.5, size * 0.1) * dpr
        draw_vector_icon(p, name, QRectF(pad, pad, px - pad * 2, px - pad * 2), QColor(color), stroke * dpr)
    p.end()
    pm.setDevicePixelRatio(dpr)
    return pm


def make_icon(name: str, color_hex: str, size: int = 20, stroke_width: float = 1.8) -> QIcon:
    """단일 색상 선 아이콘. 화면 배율마다 따로 그려 125%·150% 에서도 흐려지지 않는다."""
    icon = QIcon()
    for dpr in (1.0, 1.25, 1.5, 2.0, 3.0):
        icon.addPixmap(_line_pixmap(name, color_hex, size, dpr, stroke_width))
    return icon


def color_icon(color_hex: str, size: int = 18) -> QIcon:
    """색 고르기 목록에 쓰는 색 점."""
    icon = QIcon()
    for dpr in (1.0, 1.25, 1.5, 2.0):
        pm = QPixmap(round(size * dpr), round(size * dpr))
        pm.fill(Qt.GlobalColor.transparent)
        pm.setDevicePixelRatio(dpr)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(color_hex))
        p.drawEllipse(QRectF(2, 2, size - 4, size - 4))
        p.end()
        icon.addPixmap(pm)
    return icon


@lru_cache(maxsize=1)
def _app_icon() -> QIcon:
    return QIcon(asset_path("app_icon.ico"))


def make_app_icon(_size: int = 64) -> QIcon:
    """싹싹김치 창분할 아이콘 (16~256px 크기별 그림이 든 ICO)."""
    return _app_icon()


@lru_cache(maxsize=1)
def character_pixmap() -> QPixmap:
    """배경이 없는 캐릭터 그림. 화면의 큰 면에만 쓴다."""
    return QPixmap(asset_path("character.png"))
