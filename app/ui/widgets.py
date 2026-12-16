"""여러 화면이 같이 쓰는 부품: 초점선, 스위치, 말줄임 글자, 테두리 없는 창의 이동·크기 조절, 둥근 대화상자."""

from __future__ import annotations

import os

from PySide6.QtCore import QEvent, QObject, QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QFontMetrics, QPainter, QPen
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from app.models import NormRect
from app.ui.icons import make_icon
from app.ui.theme import LIGHT_THEME, SCRIM, ThemeTokens, color, plain_label, ui_font


def describe_rect(rect: NormRect, maximized: bool = False) -> str:
    """0~1 좌표를 '왼쪽 64%' 처럼 읽히는 말로 바꾼다."""
    r = rect.clamped()
    w, h = round(r.w * 100), round(r.h * 100)
    left, right = r.x <= 0.02, r.x + r.w >= 0.98
    top, bottom = r.y <= 0.02, r.y + r.h >= 0.98
    if left and right and top and bottom:
        text = "전체 화면"
    elif top and bottom:
        text = f"{'왼쪽' if left else '오른쪽' if right else '가운데'} {w}%"
    elif left and right:
        text = f"{'위쪽' if top else '아래쪽' if bottom else '가운데'} {h}%"
    else:
        row = "위" if top else "아래" if bottom else "가운데"
        col = "왼쪽" if left else "오른쪽" if right else "가운데"
        text = f"{row if row == col else f'{col} {row}'} {w}×{h}%"
    return text + (" · 최대화" if maximized else "")


_APP_MARKS = {"adobe premiere pro": "Pr", "photoshop": "Ps", "afterfx": "Ae", "illustrator": "Ai"}


def app_mark(label: str, exe_name: str) -> str:
    """앱 목록 앞에 붙는 한두 글자 표시."""
    stem = os.path.splitext(exe_name.lower())[0]
    first = next((c for c in (label or exe_name) if c.isalnum()), "·")
    return _APP_MARKS.get(stem, first.upper())


def rule_line(parent: QWidget | None = None) -> QFrame:
    line = QFrame(parent)
    line.setObjectName("Rule")
    return line


def icon_button(icon_name: str, label: str, color: str, size: int = 18, width: int = 36) -> QPushButton:
    """그림만 있는 단추. 이름은 풍선 도움말과 화면 읽기 프로그램에 준다."""
    btn = QPushButton()
    btn.setProperty("variant", "icon")
    btn.setIcon(make_icon(icon_name, color, size))
    btn.setIconSize(QSize(size, size))
    btn.setFixedSize(width, 36)
    btn.setToolTip(label)
    btn.setAccessibleName(label)
    return btn


class ElideLabel(QLabel):
    """좁아지면 가운데를 줄이는 한 줄 글자. 전체 글은 풍선 도움말로 준다."""

    def __init__(self, text: str = "", role: str | None = None, mode=Qt.TextElideMode.ElideMiddle) -> None:
        super().__init__()
        self.setTextFormat(Qt.TextFormat.PlainText)
        self._mode = mode
        if role:
            self.setProperty("role", role)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def minimumSizeHint(self) -> QSize:
        return QSize(24, super().minimumSizeHint().height())

    def shown_text(self) -> str:
        return QFontMetrics(self.font()).elidedText(self.text(), self._mode, self.contentsRect().width())

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setPen(self.palette().color(self.foregroundRole()))
        shown = self.shown_text()
        p.drawText(self.contentsRect(), int(Qt.AlignmentFlag.AlignVCenter | self.alignment() & Qt.AlignmentFlag.AlignHorizontal_Mask), shown)
        if shown != self.text() and not self.toolTip():
            self.setToolTip(self.text())


class Switch(QCheckBox):
    """왼쪽에 글, 오른쪽 끝에 켜고 끄는 스위치가 있는 한 줄."""

    def __init__(self, text: str, theme: ThemeTokens = LIGHT_THEME) -> None:
        super().__init__(text)
        self._theme = theme
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        self.update()

    def hitButton(self, pos: QPoint) -> bool:
        return self.rect().contains(pos)

    def sizeHint(self) -> QSize:
        fm = QFontMetrics(ui_font(15, 710))
        return QSize(fm.horizontalAdvance(self.text()) + 64, 40)

    def minimumSizeHint(self) -> QSize:
        return QSize(120, 40)

    def switch_rect(self) -> QRectF:
        return QRectF(self.width() - 46, (self.height() - 25) / 2, 44, 25)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        t = self._theme
        box = self.switch_rect()
        p.setFont(ui_font(15, 710))
        p.setPen(QColor(t.ink if self.isEnabled() else t.faint))
        text_rect = QRectF(0, 0, box.left() - 12, self.height())
        p.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
            p.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, int(text_rect.width())),
        )
        on = self.isChecked()
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(t.point if on else t.switch_off))
        p.drawRoundedRect(box, 12.5, 12.5)
        p.setBrush(QColor(t.point_ink if on else t.switch_knob))
        p.drawEllipse(QRectF(box.right() - 21 if on else box.left() + 4, box.top() + 4, 17, 17))


class SecondsSpin(QDoubleSpinBox):
    """12.00 대신 12 로 보여 주는 초 입력 칸."""

    def textFromValue(self, value: float) -> str:
        return f"{value:g}"

    def wheelEvent(self, event) -> None:
        event.ignore()


class QuietCombo(QComboBox):
    """목록을 굴리다가 값이 바뀌지 않도록 휠을 넘겨 주는 드롭다운."""

    def __init__(self, pill: bool = False) -> None:
        super().__init__()
        if pill:
            self.setProperty("variant", "pill")
        self.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.setMinimumContentsLength(6)
        self.setMinimumWidth(96)

    def wheelEvent(self, event) -> None:
        event.ignore()


# ── 초점선 ───────────────────────────────────────────────


class _FocusRing(QWidget):
    """키보드로 옮긴 초점을 3px 선과 2px 간격으로 두른다. 마우스로 누른 초점에는 그리지 않는다."""

    PAD = 5

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._target: QWidget | None = None
        self._watched: list[QWidget] = []
        self.color = LIGHT_THEME.focus
        self.hide()

    def follow(self, target: QWidget | None) -> None:
        for w in self._watched:
            try:
                w.removeEventFilter(self)
            except RuntimeError:
                pass
        self._watched = []
        self._target = target
        cur = target
        while cur is not None and cur is not self.parentWidget():
            cur.installEventFilter(self)
            self._watched.append(cur)
            cur = cur.parentWidget()
        self._sync()

    def eventFilter(self, obj: QObject, event: QEvent) -> bool:
        kind = event.type()
        if kind == QEvent.Type.Destroy or (kind == QEvent.Type.DeferredDelete and obj is self._target):
            self._target = None
            self.hide()
        elif kind in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide):
            self._sync()
        return False

    def _sync(self) -> None:
        target, window = self._target, self.parentWidget()
        if target is None or not target.isVisibleTo(window) or target.visibleRegion().isEmpty() and target.isVisible():
            self.hide()
            return
        rect = QRect(target.mapTo(window, QPoint(0, 0)), target.size())
        self.setGeometry(rect.adjusted(-self.PAD, -self.PAD, self.PAD, self.PAD))
        self.show()
        self.raise_()
        self.update()

    def paintEvent(self, _event) -> None:
        if self._target is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        inner = min(self._target.width(), self._target.height()) / 2
        radius = min(inner, getattr(self._target, "focus_radius", inner if isinstance(self._target, QPushButton) else 15.0))
        p.setPen(QPen(QColor(self.color), 3.0))
        p.drawRoundedRect(rect, radius + 3.5, radius + 3.5)


class KeyboardFocusWindow:
    """창에 섞어 쓰는 초점선 (QWidget 과 함께 상속한다)."""

    def _init_focus_ring(self, theme: ThemeTokens) -> None:
        owner = self.parentWidget()
        self._by_keyboard = bool(getattr(owner.window(), "_by_keyboard", False)) if owner is not None else False
        self._ring = _FocusRing(self)
        self._ring.color = theme.focus
        QApplication.instance().focusChanged.connect(self._on_focus_changed)

    def focusNextPrevChild(self, forward: bool) -> bool:
        self._by_keyboard = True
        return super().focusNextPrevChild(forward)

    def _on_focus_changed(self, _old, new) -> None:
        if QApplication.mouseButtons() != Qt.MouseButton.NoButton:
            self._by_keyboard = False
        inside = new is not None and new.window() is self and new is not self
        wanted = inside and self._by_keyboard and not getattr(new, "paints_own_focus", False)
        self._ring.follow(new if wanted else None)


# ── 테두리 없는 창 ─────────────────────────────────────────


def start_window_move(window: QWidget) -> None:
    handle = window.windowHandle()
    if handle is not None:
        handle.startSystemMove()


class _EdgeGrip(QWidget):
    """창 가장자리를 덮는 투명한 손잡이."""

    def __init__(self, window: QWidget, edges: Qt.Edge, cursor: Qt.CursorShape) -> None:
        super().__init__(window)
        self.edges = edges
        self.setCursor(cursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            handle = self.window().windowHandle()
            if handle is not None:
                handle.startSystemResize(self.edges)
        event.accept()


class EdgeGrips:
    """여덟 방향 크기 조절 손잡이 묶음. inset 은 그림자처럼 창 안쪽에 남긴 여백."""

    SIDE, CORNER = 5, 12

    def __init__(self, window: QWidget, inset: int = 0) -> None:
        e, c = Qt.Edge, Qt.CursorShape
        self._window, self._inset = window, inset
        self.grips = [
            _EdgeGrip(window, e.LeftEdge, c.SizeHorCursor),
            _EdgeGrip(window, e.RightEdge, c.SizeHorCursor),
            _EdgeGrip(window, e.TopEdge, c.SizeVerCursor),
            _EdgeGrip(window, e.BottomEdge, c.SizeVerCursor),
            _EdgeGrip(window, e.TopEdge | e.LeftEdge, c.SizeFDiagCursor),
            _EdgeGrip(window, e.BottomEdge | e.RightEdge, c.SizeFDiagCursor),
            _EdgeGrip(window, e.TopEdge | e.RightEdge, c.SizeBDiagCursor),
            _EdgeGrip(window, e.BottomEdge | e.LeftEdge, c.SizeBDiagCursor),
        ]

    def place(self) -> None:
        i, s, k = self._inset, self.SIDE, self.CORNER
        w, h = self._window.width() - 2 * i, self._window.height() - 2 * i
        rects = [
            (0, k, s, h - 2 * k), (w - s, k, s, h - 2 * k), (k, 0, w - 2 * k, s), (k, h - s, w - 2 * k, s),
            (0, 0, k, s), (w - k, h - s, k, s), (w - k, 0, k, s), (0, h - s, k, s),
        ]
        for grip, (x, y, gw, gh) in zip(self.grips, rects):
            grip.setGeometry(i + x, i + y, gw, gh)
            grip.raise_()


class SoftDialog(KeyboardFocusWindow, QDialog):
    """반경 24 의 둥근 대화상자. 바탕을 끌면 움직이고 Esc 로 닫힌다."""

    SHADOW = 16
    PADDING = 24
    RADIUS = 24.0

    def __init__(self, title: str, theme: ThemeTokens | None, parent: QWidget | None = None, resizable: bool = False) -> None:
        super().__init__(parent)
        self.theme = theme or LIGHT_THEME
        self.setWindowTitle(title)
        self.setModal(True)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.root = QVBoxLayout(self)
        edge = self.SHADOW + self.PADDING
        self.root.setContentsMargins(edge, edge, edge, edge)
        self.root.setSpacing(14)
        self._grips = EdgeGrips(self, self.SHADOW) if resizable else None
        self._init_focus_ring(self.theme)

    def set_card_width(self, minimum: int, maximum: int) -> None:
        """그림자를 뺀 카드의 폭으로 정한다."""
        self.setMinimumWidth(minimum + 2 * self.SHADOW)
        self.setMaximumWidth(maximum + 2 * self.SHADOW)

    def add_heading(self, text: str, close: bool = False, role: str = "title") -> QLabel:
        row = QHBoxLayout()
        row.setSpacing(10)
        label = plain_label(text, role=role, word_wrap=True)
        row.addWidget(label, 1)
        if close:
            row.addWidget(self.close_button(), 0, Qt.AlignmentFlag.AlignTop)
        self.root.addLayout(row)
        return label

    def close_button(self) -> QPushButton:
        btn = icon_button("close", "닫기", self.theme.ink)
        btn.setAutoDefault(False)
        btn.clicked.connect(self.reject)
        return btn

    def card_rect(self) -> QRectF:
        s = self.SHADOW
        return QRectF(self.rect()).adjusted(s, s, -s, -s)

    def showEvent(self, event) -> None:  # noqa: N802 - Qt override
        # 줄바꿈되는 글의 높이를 실제 폭으로 다시 재서 위아래에 빈틈이 남지 않게 한다
        height = self.layout().totalHeightForWidth(self.width())
        if self._grips is None and height > 0:
            self.resize(self.width(), height)
        super().showEvent(event)

    def resizeEvent(self, event) -> None:  # noqa: N802 - Qt override
        super().resizeEvent(event)
        if self._grips is not None:
            self._grips.place()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            start_window_move(self)
        super().mousePressEvent(event)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        card = self.card_rect()
        p.setPen(Qt.PenStyle.NoPen)
        for i in range(self.SHADOW - 4, 0, -2):
            p.setBrush(color(SCRIM, 5))
            p.drawRoundedRect(card.adjusted(-i, -i + 4, i, i + 3), self.RADIUS + i, self.RADIUS + i)
        p.setBrush(QColor(self.theme.bg))
        p.setPen(QPen(QColor(self.theme.line), 1.0))
        p.drawRoundedRect(card.adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)


class TextPromptDialog(SoftDialog):
    """한 줄 글을 받는 작은 창."""

    def __init__(self, title: str, message: str, value: str, placeholder: str, theme: ThemeTokens, parent: QWidget | None = None) -> None:
        super().__init__(title, theme, parent)
        self.set_card_width(320, 420)
        self.add_heading(title)
        self.root.addWidget(plain_label(message, role="muted", word_wrap=True))
        self.edit = QLineEdit(value)
        self.edit.setPlaceholderText(placeholder)
        self.edit.setAccessibleName(title)
        self.root.addWidget(self.edit)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("취소")
        cancel.setProperty("scale", "mid")
        cancel.setAutoDefault(False)
        cancel.clicked.connect(self.reject)
        row.addWidget(cancel)
        ok = QPushButton("저장")
        ok.setProperty("variant", "primary")
        ok.setProperty("scale", "mid")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        row.addWidget(ok)
        self.root.addLayout(row)
        self.edit.setFocus()

    def text(self) -> str:
        return self.edit.text().strip()
