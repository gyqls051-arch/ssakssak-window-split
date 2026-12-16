"""일관된 선 굵기의 기하학 벡터 아이콘 생성기 (이모지·유니코드 기호 대체 금지)."""

from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap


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
    elif name == "plus":
        painter.drawLine(QPointF(cx, y + h * 0.18), QPointF(cx, y + h * 0.82))
        painter.drawLine(QPointF(x + w * 0.18, cy), QPointF(x + w * 0.82, cy))
    elif name == "capture":
        painter.drawRoundedRect(QRectF(x + w * 0.10, y + h * 0.22, w * 0.80, h * 0.62), 3.5, 3.5)
        painter.drawEllipse(QPointF(cx, y + h * 0.53), w * 0.17, h * 0.17)
        painter.drawLine(QPointF(x + w * 0.34, y + h * 0.22), QPointF(x + w * 0.42, y + h * 0.12))
        painter.drawLine(QPointF(x + w * 0.42, y + h * 0.12), QPointF(x + w * 0.58, y + h * 0.12))
        painter.drawLine(QPointF(x + w * 0.58, y + h * 0.12), QPointF(x + w * 0.66, y + h * 0.22))
    elif name == "settings":
        painter.drawEllipse(QPointF(cx, cy), w * 0.18, h * 0.18)
        painter.drawEllipse(QPointF(cx, cy), w * 0.36, h * 0.36)
        for dx, dy in [(0, -0.46), (0, 0.46), (-0.46, 0), (0.46, 0)]:
            painter.drawLine(
                QPointF(cx + w * dx * 0.78, cy + h * dy * 0.78),
                QPointF(cx + w * dx, cy + h * dy),
            )
    elif name == "pin":
        painter.drawLine(QPointF(x + w * 0.26, y + h * 0.20), QPointF(x + w * 0.74, y + h * 0.20))
        painter.drawLine(QPointF(x + w * 0.34, y + h * 0.20), QPointF(x + w * 0.30, y + h * 0.56))
        painter.drawLine(QPointF(x + w * 0.66, y + h * 0.20), QPointF(x + w * 0.70, y + h * 0.56))
        painter.drawLine(QPointF(x + w * 0.20, y + h * 0.56), QPointF(x + w * 0.80, y + h * 0.56))
        painter.drawLine(QPointF(cx, y + h * 0.56), QPointF(cx, y + h * 0.90))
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
    elif name == "bolt":
        p = QPainterPath()
        p.moveTo(x + w * 0.56, y + h * 0.08)
        p.lineTo(x + w * 0.22, y + h * 0.54)
        p.lineTo(x + w * 0.50, y + h * 0.54)
        p.lineTo(x + w * 0.42, y + h * 0.92)
        p.lineTo(x + w * 0.78, y + h * 0.44)
        p.lineTo(x + w * 0.50, y + h * 0.44)
        p.closeSubpath()
        painter.drawPath(p)
    elif name == "close":
        painter.drawLine(QPointF(x + w * 0.22, y + h * 0.22), QPointF(x + w * 0.78, y + h * 0.78))
        painter.drawLine(QPointF(x + w * 0.78, y + h * 0.22), QPointF(x + w * 0.22, y + h * 0.78))
    elif name == "minus":
        painter.drawLine(QPointF(x + w * 0.20, cy), QPointF(x + w * 0.80, cy))
    elif name == "warning":
        p = QPainterPath()
        p.moveTo(cx, y + h * 0.12)
        p.lineTo(x + w * 0.90, y + h * 0.86)
        p.lineTo(x + w * 0.10, y + h * 0.86)
        p.closeSubpath()
        painter.drawPath(p)
        painter.drawLine(QPointF(cx, y + h * 0.40), QPointF(cx, y + h * 0.62))
        painter.drawPoint(QPointF(cx, y + h * 0.74))
    elif name == "check":
        p = QPainterPath()
        p.moveTo(x + w * 0.18, y + h * 0.52)
        p.lineTo(x + w * 0.42, y + h * 0.76)
        p.lineTo(x + w * 0.84, y + h * 0.26)
        painter.drawPath(p)
    elif name == "sun":
        painter.drawEllipse(QPointF(cx, cy), w * 0.22, h * 0.22)
        for dx, dy in [(0, -0.42), (0, 0.42), (-0.42, 0), (0.42, 0), (-0.30, -0.30), (0.30, 0.30), (-0.30, 0.30), (0.30, -0.30)]:
            painter.drawLine(QPointF(cx + w * dx * 0.72, cy + h * dy * 0.72), QPointF(cx + w * dx, cy + h * dy))
    elif name == "moon":
        p = QPainterPath()
        p.addEllipse(QRectF(x + w * 0.14, y + h * 0.14, w * 0.72, h * 0.72))
        cut = QPainterPath()
        cut.addEllipse(QRectF(x + w * 0.38, y + h * 0.08, w * 0.62, h * 0.62))
        painter.drawPath(p.subtracted(cut))
    elif name == "refresh":
        painter.drawArc(QRectF(x + w * 0.14, y + h * 0.14, w * 0.72, h * 0.72), 40 * 16, 285 * 16)
        painter.drawLine(QPointF(x + w * 0.74, y + h * 0.14), QPointF(x + w * 0.82, y + h * 0.34))
        painter.drawLine(QPointF(x + w * 0.82, y + h * 0.34), QPointF(x + w * 0.62, y + h * 0.34))
    else:
        painter.drawRoundedRect(QRectF(x + w * 0.14, y + h * 0.14, w * 0.72, h * 0.72), 3.0, 3.0)

    painter.restore()


def make_icon(name: str, color_hex: str, size: int = 20, stroke_width: float = 1.8) -> QIcon:
    """단일 색상 벡터 QIcon 생성."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pm)
    pad = max(2.0, size * 0.12)
    draw_vector_icon(
        painter,
        name,
        QRectF(pad, pad, size - pad * 2, size - pad * 2),
        QColor(color_hex),
        stroke_width=stroke_width,
    )
    painter.end()
    return QIcon(pm)


def make_app_icon(size: int = 64) -> QIcon:
    """싹싹김치 창분할 브랜드 앱 아이콘 (김치 주황 타일 + 3분할 화이트 창 레이아웃)."""
    pm = QPixmap(size, size)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    margin = size * 0.06
    bg_rect = QRectF(margin, margin, size - margin * 2, size - margin * 2)
    p.setPen(Qt.PenStyle.NoPen)
    p.setBrush(QColor("#e85d2c"))
    p.drawRoundedRect(bg_rect, size * 0.24, size * 0.24)

    # 내부 3분할 창 타일 (좌측 큰 창 + 우측 상하 2창)
    pad = size * 0.21
    gap = size * 0.08
    inner_w = size - pad * 2
    inner_h = size - pad * 2
    left_w = inner_w * 0.48
    right_w = inner_w - left_w - gap
    half_h = (inner_h - gap) / 2
    r = max(2.0, size * 0.07)

    p.setBrush(QColor("#ffffff"))
    p.drawRoundedRect(QRectF(pad, pad, left_w, inner_h), r, r)
    p.setBrush(QColor(255, 255, 255, 220))
    p.drawRoundedRect(QRectF(pad + left_w + gap, pad, right_w, half_h), r, r)
    p.setBrush(QColor(255, 255, 255, 175))
    p.drawRoundedRect(QRectF(pad + left_w + gap, pad + half_h + gap, right_w, half_h), r, r)
    p.end()
    return QIcon(pm)
