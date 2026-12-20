"""싹싹김치 공통 디자인 값, 전역 QSS, 글꼴, PlainText 라벨 도우미."""

from __future__ import annotations

import struct
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase
from PySide6.QtWidgets import QLabel, QWidget

from app.models import THEME_LIGHT

_FALLBACK_FAMILY = "Malgun Gothic"
_RESOLVED_FONT_FAMILY = _FALLBACK_FAMILY


def asset_path(filename: str) -> str:
    """소스 실행 및 PyInstaller onedir(_MEIPASS) 양쪽에서 app/assets/<filename> 경로를 반환한다."""
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        candidate = Path(meipass) / "app" / "assets" / filename
        if candidate.is_file():
            return candidate.as_posix()
    local = Path(__file__).resolve().parent.parent / "assets" / filename
    return local.as_posix()


def plain_label(
    text: str = "",
    parent: QWidget | None = None,
    *,
    role: str | None = None,
    word_wrap: bool = False,
) -> QLabel:
    """HTML/리치텍스트 해석(UNC 이미지 로드 등)을 원천 차단하는 PlainText 전용 QLabel 생성기."""
    lbl = QLabel(parent)
    lbl.setTextFormat(Qt.TextFormat.PlainText)
    lbl.setText(str(text))
    if role:
        lbl.setProperty("role", role)
    if word_wrap:
        lbl.setWordWrap(True)
    return lbl


# Windows 의 Qt 는 글꼴에 적힌 굵기마다 파일 전체를 메모리에 올린다(한 벌에 약 7MB). 화면은 이 셋만 쓴다.
_USED_WEIGHTS = (600, 700, 800)


def _font_with_used_weights() -> bytes:
    """글자 모양은 그대로 두고, 메모리에 읽은 글꼴의 굵기 목록(fvar)만 쓰는 것으로 줄인다."""
    data = bytearray(Path(asset_path("PretendardVariable.ttf")).read_bytes())
    tables = int.from_bytes(data[4:6], "big")
    fvar = next((int.from_bytes(data[r + 8:r + 12], "big") for r in range(12, 12 + 16 * tables, 16)
                 if data[r:r + 4] == b"fvar"), 0)
    if fvar:
        axes_at, _reserved, axes, axis_size, count, size = struct.unpack(">6H", data[fvar + 4:fvar + 16])
        first = fvar + axes_at + axes * axis_size
        listed = [bytes(data[first + size * i:first + size * (i + 1)]) for i in range(count)]
        used = [item for item in listed if int.from_bytes(item[4:6], "big") in _USED_WEIGHTS]
        if len(used) == len(_USED_WEIGHTS):
            data[first:first + size * len(used)] = b"".join(used)
            data[fvar + 12:fvar + 14] = struct.pack(">H", len(used))
    return bytes(data)


def init_app_font(app=None) -> str:
    """앱에 들어 있는 Pretendard 를 이 프로세스에만 등록한다 (설치, 내려받기 없음)."""
    global _RESOLVED_FONT_FAMILY
    if _RESOLVED_FONT_FAMILY == _FALLBACK_FAMILY:
        fid = QFontDatabase.addApplicationFontFromData(_font_with_used_weights())
        families = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        if families:
            _RESOLVED_FONT_FAMILY = families[0]
    if app is not None:
        app.setFont(ui_font(15, 560))
    return _RESOLVED_FONT_FAMILY


def ui_font(pixel_size: int = 15, weight: int = 560, spacing: float = 97.0) -> QFont:
    """QPainter 와 앱 기본 글꼴. 크기는 논리 px, 굵기는 100~900."""
    font = QFont(_RESOLVED_FONT_FAMILY)
    font.setPixelSize(max(1, int(pixel_size)))
    font.setWeight(QFont.Weight(int(weight)))
    font.setLetterSpacing(QFont.SpacingType.PercentageSpacing, spacing)
    return font


@dataclass(frozen=True)
class ThemeTokens:
    """화면에 쓰는 모든 색. 색을 바꿀 때는 아래 LIGHT_THEME 과 DARK_THEME 의 값만 고친다."""

    name: str
    # 바탕: 색 차이로만 나눈다
    bg: str  # 본문
    header: str  # 제목줄, 작업공간 목록, 알림 창 윗면
    preview: str  # 모니터 그림의 바탕
    field: str  # 입력 칸
    pill: str  # 보조 단추, 드롭다운
    pill_hover: str
    line: str
    border_strong: str
    # 글자
    ink: str
    muted: str
    faint: str  # 쓸 수 없는 단추의 글자
    danger: str
    # 주요 단추
    accent: str
    accent_hover: str
    accent_ink: str
    # 포인트 보라: 고른 것, 켜진 것, 초점선, 작은 표시에만 쓴다
    point: str
    point_ink: str
    point_soft: str  # 화면만큼 큰 면을 골랐을 때의 옅은 바탕
    focus: str
    # 작업공간 목록
    nav_hover: str
    nav_badge: str
    # 모니터 그림. 앱 목록의 표시도 window_colors 를 같이 쓴다
    monitor: str
    monitor_ink: str
    window_colors: tuple[str, ...]
    window_ink: str
    switch_off: str
    switch_knob: str
    toast: str
    toast_ink: str
    # 패드
    pad_bg: str
    pad_edge: str  # 바탕화면과 패드를 가르는 1px 테두리
    pad_key: str
    pad_key_hover: str
    pad_ink: str
    pad_close_hover: str  # 패드·알약의 끄기(X) 단추에 마우스를 올렸을 때의 바탕 (윈도우 닫기 단추와 같은 빨강)
    pad_close_hover_ink: str


LIGHT_THEME = ThemeTokens(
    name="light",
    bg="#ffffff",
    header="#f5f3ee",
    preview="#f5f3ee",
    field="#ffffff",
    pill="#f0eee8",
    pill_hover="#e5e2da",
    line="#eceae4",
    border_strong="#908d86",
    ink="#1d1c1e",
    muted="#64615b",
    faint="#94918a",
    danger="#ad2524",
    accent="#1d1c1e",
    accent_hover="#3a383b",
    accent_ink="#ffffff",
    point="#7b68c4",
    point_ink="#ffffff",
    point_soft="#eeebf7",
    focus="#7b68c4",
    nav_hover="#eae7df",
    nav_badge="#ffffff",
    monitor="#38363a",
    monitor_ink="#ffffff",
    window_colors=("#c3d5e6", "#efdda8", "#bfdccd", "#eec9b0", "#ecc9ce", "#b9d8d9", "#d9d3c5"),
    window_ink="#1d1c1e",
    switch_off="#8d8a83",
    switch_knob="#ffffff",
    toast="#1d1c1e",
    toast_ink="#ffffff",
    pad_bg="#ffffff",
    pad_edge="#8a877f",
    pad_key="#f3f1ec",
    pad_key_hover="#e5e2da",
    pad_ink="#1d1c1e",
    pad_close_hover="#c42b1c",
    pad_close_hover_ink="#ffffff",
)

DARK_THEME = ThemeTokens(
    name="dark",
    bg="#1b1b1d",
    header="#242426",
    preview="#242426",
    field="#242426",
    pill="#303033",
    pill_hover="#3d3d41",
    line="#2d2d30",
    border_strong="#7c7b80",
    ink="#f4f3f1",
    muted="#b4b2ae",
    faint="#7c7b80",
    danger="#ffb0a8",
    accent="#f4f3f1",
    accent_hover="#dcdad6",
    accent_ink="#1b1b1d",
    point="#a797e0",
    point_ink="#1b1b1d",
    point_soft="#35323f",
    focus="#b9abea",
    nav_hover="#303033",
    nav_badge="#38383c",
    monitor="#0f0f10",
    monitor_ink="#f4f3f1",
    window_colors=("#93a9be", "#c7b47c", "#8fb3a0", "#c69d83", "#c49da3", "#8aafb1", "#aea898"),
    window_ink="#1b1b1d",
    switch_off="#7c7b80",
    switch_knob="#f4f3f1",
    toast="#f4f3f1",
    toast_ink="#1b1b1d",
    pad_bg="#1f1f21",
    pad_edge="#6c6c72",
    pad_key="#333336",
    pad_key_hover="#47474b",
    pad_ink="#f4f3f1",
    pad_close_hover="#c42b1c",
    pad_close_hover_ink="#ffffff",
)

# 화면 위에 겹치는 검은 막 (투명도는 쓰는 곳에서 정한다)
SCRIM = "#000000"


def color(value: str, alpha: int = 255) -> QColor:
    made = QColor(value)
    made.setAlpha(alpha)
    return made


def contrast(a: str, b: str) -> float:
    """두 색의 밝기 대비 (WCAG). 글자는 4.5, 그림과 표시는 3 이상이어야 한다."""

    def light(value: str) -> float:
        rgb = QColor(value)
        parts = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
                 for c in (rgb.redF(), rgb.greenF(), rgb.blueF())]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@lru_cache(maxsize=256)
def mark_color(value: str, ground: str) -> str:
    """사용자가 고른 작업공간 색을 바탕 위에서 보일 만큼만(대비 3) 어둡게 하거나 밝게 한다."""
    made = QColor(value)
    if not made.isValid() or contrast(value, ground) >= 3.0:
        return value
    darker = QColor(ground).lightnessF() > 0.5
    if darker:  # 옅은 색을 그대로 어둡게 하면 형광색이 되므로 채도도 같이 낮춘다
        h, s, l, _a = made.getHslF()
        made = QColor.fromHslF(max(0.0, h), s * 0.6, l)
    for _ in range(40):
        if contrast(made.name(), ground) >= 3.0:
            break
        h, s, l, _a = made.getHslF()
        made = QColor.fromHslF(max(0.0, h), s, max(0.0, l - 0.02) if darker else min(1.0, l + 0.02))
    return made.name()


def get_theme(theme_name: str) -> ThemeTokens:
    return LIGHT_THEME if theme_name == THEME_LIGHT else DARK_THEME


def build_stylesheet(t: ThemeTokens) -> str:
    """싹싹김치 공통 규칙(글자·단추·입력·목록·대화상자)을 담은 전역 QSS."""
    check_svg = asset_path("check_white.svg" if t.point_ink == "#ffffff" else "check_dark.svg")
    chevron_svg = asset_path("chevron_down_light.svg" if t.name == "light" else "chevron_down_dark.svg")
    # 글꼴은 하나만 적는다. 예비 글꼴을 같이 적으면 Qt 가 PC 의 모든 글꼴을 읽어 메모리를 약 250MB 더 쓴다.
    # 없는 글자는 적지 않아도 Windows 글꼴로 그려진다.
    return f"""
    * {{
        font-family: "{_RESOLVED_FONT_FAMILY}";
        color: {t.ink};
        selection-background-color: {t.point};
        selection-color: {t.point_ink};
        outline: none;
    }}
    QWidget#RootSurface {{ background-color: {t.bg}; }}
    QLabel {{ background: transparent; font-size: 15px; font-weight: 560; }}
    QLabel[role="title"] {{ font-size: 28px; font-weight: 840; }}
    QLabel[role="section"] {{ font-size: 19px; font-weight: 840; }}
    QLabel[role="name"] {{ font-size: 16px; font-weight: 760; }}
    QLabel[role="muted"] {{ font-size: 14px; color: {t.muted}; }}
    QLabel[role="danger"] {{ font-size: 15px; font-weight: 760; color: {t.danger}; }}
    QLabel[role="badge"], QLabel[role="pill"] {{
        font-size: 13px; font-weight: 720; background-color: {t.pill};
        border-radius: 12px; padding: 3px 10px;
    }}
    QLabel[role="ad"] {{
        font-size: 13px; font-weight: 720; color: {t.muted};
        border: 1px solid {t.border_strong}; border-radius: 5px; padding: 1px 6px;
    }}
    QFrame#Rule {{ background-color: {t.line}; border: none; max-height: 1px; min-height: 1px; }}
    QFrame#InsetCard {{ background-color: {t.pill}; border: none; border-radius: 15px; }}

    QPushButton {{
        background-color: {t.pill}; color: {t.ink}; border: none; border-radius: 18px;
        min-height: 36px; padding: 0 17px; font-size: 15px; font-weight: 710;
    }}
    QPushButton:hover {{ background-color: {t.pill_hover}; }}
    QPushButton:pressed {{ padding-top: 1px; }}
    QPushButton:disabled {{ color: {t.faint}; background-color: {t.pill}; }}
    QPushButton[scale="mid"] {{ min-height: 44px; border-radius: 22px; font-size: 16px; }}
    QPushButton[scale="bar"] {{ min-height: 48px; border-radius: 24px; font-size: 16px; padding: 0 20px; }}
    QPushButton[variant="primary"] {{ background-color: {t.accent}; color: {t.accent_ink}; }}
    QPushButton[variant="primary"]:hover {{ background-color: {t.accent_hover}; }}
    QPushButton[variant="primary"]:disabled {{ background-color: {t.pill}; color: {t.faint}; }}
    QPushButton[variant="line"] {{ background-color: transparent; border: 1px solid {t.border_strong}; }}
    QPushButton[variant="line"]:hover {{ background-color: {t.pill}; }}
    QPushButton[variant="bare"] {{ background-color: transparent; padding: 0 8px; font-size: 14px; }}
    QPushButton[variant="bare"]:hover {{ background-color: {t.pill}; }}
    QPushButton[variant="bare"]::menu-indicator {{ width: 0; image: none; }}
    QPushButton[variant="danger"] {{ background-color: {t.accent}; color: {t.accent_ink}; }}
    QPushButton[variant="danger"]:hover {{ background-color: {t.accent_hover}; }}
    QPushButton[variant="icon"] {{ background-color: transparent; border-radius: 18px; padding: 0; }}
    QPushButton[variant="icon"]:hover {{ background-color: {t.pill_hover}; }}
    QPushButton[variant="icon"]::menu-indicator {{ width: 0; image: none; }}
    QPushButton[variant="tab"] {{ background-color: transparent; color: {t.muted}; font-size: 15px; padding: 0 14px; }}
    QPushButton[variant="tab"]:hover {{ background-color: {t.pill}; color: {t.ink}; }}
    QPushButton[variant="tab"][active="true"] {{ background-color: {t.accent}; color: {t.accent_ink}; }}
    QPushButton[variant="pad"] {{ min-height: 0; padding: 0; background-color: transparent; }}
    QPushButton[variant="toast"] {{
        background-color: transparent; color: {t.toast_ink}; font-weight: 760; padding: 0 8px;
        min-height: 32px; border-radius: 16px; text-decoration: underline;
    }}

    QWidget#Header {{ background-color: {t.header}; }}
    QWidget#Header QLabel {{ font-size: 15px; font-weight: 780; }}
    QWidget#Header QPushButton {{ background-color: transparent; border-radius: 12px; padding: 0; min-height: 36px; }}
    QWidget#Header QPushButton:hover {{ background-color: {t.pill_hover}; }}
    QWidget#Header QPushButton[active="true"] {{ background-color: {t.pill_hover}; }}

    QLineEdit, QComboBox, QDoubleSpinBox, QPlainTextEdit {{
        background-color: {t.field}; border: 1px solid {t.border_strong}; border-radius: 15px;
        padding: 0 15px; font-size: 15px; font-weight: 560;
    }}
    QLineEdit, QComboBox, QDoubleSpinBox {{ min-height: 42px; }}
    QLineEdit {{ placeholder-text-color: {t.muted}; }}
    QPlainTextEdit {{ padding: 8px; font-size: 13px; }}
    QDoubleSpinBox::up-button, QDoubleSpinBox::down-button {{ width: 0; border: none; }}
    QLineEdit#SlotName {{
        background: transparent; border: none; border-bottom: 2px solid transparent; border-radius: 0;
        padding: 0; font-weight: 840; min-height: 34px;
    }}
    QLineEdit#SlotName:hover, QLineEdit#SlotName:focus {{ border-bottom-color: {t.border_strong}; }}
    QComboBox {{ padding-right: 2px; }}
    QComboBox[variant="pill"] {{
        background-color: {t.pill}; border: none; border-radius: 18px; min-height: 36px;
        padding: 0 2px 0 12px; font-size: 14px; font-weight: 710;
    }}
    QComboBox[variant="pill"]:hover {{ background-color: {t.pill_hover}; }}
    QComboBox::drop-down {{
        subcontrol-origin: padding; subcontrol-position: center right; border: none; width: 34px;
    }}
    QComboBox[variant="pill"]::drop-down {{ width: 30px; }}
    QComboBox::down-arrow {{ image: url("{chevron_svg}"); width: 18px; height: 18px; }}
    QComboBox QAbstractItemView {{
        background-color: {t.field}; border: 1px solid {t.border_strong}; border-radius: 0; padding: 4px;
        selection-background-color: {t.pill}; selection-color: {t.ink};
    }}
    QComboBox QAbstractItemView::item {{ min-height: 34px; padding: 0 8px; }}

    QCheckBox, QRadioButton {{ spacing: 9px; font-size: 15px; font-weight: 560; min-height: 32px; }}
    QCheckBox::indicator {{
        width: 18px; height: 18px; border-radius: 6px; border: 1px solid {t.border_strong}; background-color: {t.field};
    }}
    QCheckBox::indicator:checked {{
        background-color: {t.point}; border-color: {t.point}; image: url("{check_svg}");
    }}
    QRadioButton::indicator {{
        width: 18px; height: 18px; border-radius: 10px; border: 1px solid {t.border_strong}; background-color: {t.field};
    }}
    QRadioButton::indicator:checked {{
        width: 8px; height: 8px; border: 6px solid {t.point}; border-radius: 10px; background-color: {t.point_ink};
    }}
    QProgressBar {{ background-color: {t.pill_hover}; border: none; border-radius: 4px; min-height: 8px; max-height: 8px; }}
    QProgressBar::chunk {{ background-color: {t.point}; border-radius: 4px; }}

    QScrollArea, QScrollArea > QWidget > QWidget {{ border: none; background: transparent; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
    QScrollBar::handle:vertical {{ background: {t.border_strong}; border-radius: 3px; min-height: 32px; }}
    QScrollBar::handle:vertical:hover {{ background: {t.muted}; }}
    QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
    QScrollBar::handle:horizontal {{ background: {t.border_strong}; border-radius: 3px; min-width: 32px; }}
    QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; }}
    QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

    QMenu {{ background-color: {t.field}; border: 1px solid {t.border_strong}; padding: 6px; }}
    QMenu::item {{ padding: 8px 26px 8px 14px; border-radius: 10px; font-size: 14px; font-weight: 600; }}
    QMenu::item:selected {{ background-color: {t.pill}; }}
    QMenu::item:disabled {{ color: {t.muted}; }}
    QMenu::icon {{ padding-left: 10px; }}
    QMenu::separator {{ height: 1px; background: {t.line}; margin: 6px 8px; }}
    QToolTip {{
        background-color: {t.field}; color: {t.ink}; border: 1px solid {t.border_strong}; padding: 5px 9px;
        font-size: 13px; font-weight: 700;
    }}
    """
