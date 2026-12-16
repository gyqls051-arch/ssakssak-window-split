"""싹싹김치 공통 디자인 값, 전역 QSS, 글꼴, PlainText 라벨 도우미."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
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


def init_app_font(app=None) -> str:
    """앱에 들어 있는 Pretendard 를 이 프로세스에만 등록한다 (설치·내려받기 없음)."""
    global _RESOLVED_FONT_FAMILY
    if _RESOLVED_FONT_FAMILY == _FALLBACK_FAMILY:
        fid = QFontDatabase.addApplicationFont(asset_path("PretendardVariable.ttf"))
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
    name: str
    bg: str
    field: str  # 입력 칸
    pill: str  # 보조 단추·드롭다운 면
    pill_hover: str
    line: str
    border_strong: str
    ink: str
    muted: str
    faint: str  # 쓸 수 없는 단추의 글자
    accent: str  # 주요 동작 단추
    accent_hover: str
    accent_ink: str
    focus: str
    header: str  # 제목줄과 작업공간 목록의 대표 면
    header_ink: str
    nav_on: str
    nav_on_ink: str
    nav_badge: str
    nav_badge_ink: str
    preview: str
    preview_ink: str
    monitor: str
    toast: str
    toast_ink: str
    danger: str


LIGHT_THEME = ThemeTokens(
    name="light",
    bg="#faf9f4",
    field="#ffffff",
    pill="#ebeae5",
    pill_hover="#dddcd6",
    line="#dddcd8",
    border_strong="#939095",
    ink="#19181e",
    muted="#615f66",
    faint="#8d8b90",
    accent="#19181e",
    accent_hover="#34323c",
    accent_ink="#ffffff",
    focus="#4934c7",
    header="#bba4ff",
    header_ink="#19181e",
    nav_on="#211933",
    nav_on_ink="#ffffff",
    nav_badge="#d5c8ff",
    nav_badge_ink="#231646",
    preview="#e6deff",
    preview_ink="#403662",
    monitor="#302947",
    toast="#19181e",
    toast_ink="#ffffff",
    danger="#ad2524",
)

# 시안은 밝은 화면만 있다. 어두운 화면은 패드의 색(#211f2b·#3b384a·#bba4ff)에서 가져왔다.
DARK_THEME = ThemeTokens(
    name="dark",
    bg="#18161f",
    field="#211f2b",
    pill="#302d3c",
    pill_hover="#3f3b4e",
    line="#353241",
    border_strong="#7d788f",
    ink="#faf8ff",
    muted="#b9b5c6",
    faint="#7d788f",
    accent="#bba4ff",
    accent_hover="#cdbcff",
    accent_ink="#191329",
    focus="#f1cdff",
    header="#2b2540",
    header_ink="#faf8ff",
    nav_on="#bba4ff",
    nav_on_ink="#191329",
    nav_badge="#443c5f",
    nav_badge_ink="#faf8ff",
    preview="#2b2540",
    preview_ink="#d5cfe6",
    monitor="#0f0d16",
    toast="#faf8ff",
    toast_ink="#191329",
    danger="#ffb0a8",
)

# 패드는 화면 테마와 상관없이 늘 어두운 면을 쓴다 (시안 7-split-pad)
PAD_BG = "#211f2b"
PAD_KEY = "#3b384a"
PAD_INK = "#faf8ff"
PAD_KEY_HOVER = "#e4dcff"
PAD_HOVER_INK = "#20192d"
PAD_ACTIVE = "#bba4ff"
PAD_ACTIVE_INK = "#191329"

# 미리보기의 창과 앱 목록의 표시가 같은 색을 쓴다
WINDOW_COLORS = ("#b7a3ff", "#ffce5c", "#8ce0c3", "#ff9d6a", "#aadaff", "#f8a5b1", "#f2bbff")
WINDOW_INK = "#19181e"


def get_theme(theme_name: str) -> ThemeTokens:
    return LIGHT_THEME if theme_name == THEME_LIGHT else DARK_THEME


def build_stylesheet(t: ThemeTokens) -> str:
    """싹싹김치 공통 규칙(글자·단추·입력·목록·대화상자)을 담은 전역 QSS."""
    light = t.name == "light"
    check_svg = asset_path("check_white.svg" if light else "check_dark.svg")
    chevron_svg = asset_path("chevron_down_light.svg" if light else "chevron_down_dark.svg")
    return f"""
    * {{
        font-family: "{_RESOLVED_FONT_FAMILY}", "Malgun Gothic";
        color: {t.ink};
        selection-background-color: {PAD_ACTIVE};
        selection-color: {PAD_ACTIVE_INK};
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
    QPushButton[variant="toast"] {{
        background-color: transparent; color: {t.toast_ink}; font-weight: 760; padding: 0 8px;
        min-height: 32px; border-radius: 16px; text-decoration: underline;
    }}

    QWidget#Header {{ background-color: {t.header}; }}
    QWidget#Header QLabel {{ color: {t.header_ink}; font-size: 15px; font-weight: 780; }}
    QWidget#Header QPushButton {{ background-color: transparent; border-radius: 12px; padding: 0; min-height: 36px; }}
    QWidget#Header QPushButton:hover {{ background-color: {t.nav_badge}; }}
    QWidget#Header QPushButton[active="true"] {{ background-color: {t.nav_badge}; }}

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
        background-color: {t.accent}; border-color: {t.accent}; image: url("{check_svg}");
    }}
    QRadioButton::indicator {{
        width: 18px; height: 18px; border-radius: 10px; border: 1px solid {t.border_strong}; background-color: {t.field};
    }}
    QRadioButton::indicator:checked {{
        width: 8px; height: 8px; border: 6px solid {t.accent}; border-radius: 10px; background-color: {t.accent_ink};
    }}
    QProgressBar {{ background-color: {t.pill_hover}; border: none; border-radius: 4px; min-height: 8px; max-height: 8px; }}
    QProgressBar::chunk {{ background-color: {t.accent}; border-radius: 4px; }}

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
        background-color: #ffffff; color: #18141f; border: 1px solid #d4d2ca; padding: 5px 9px;
        font-size: 13px; font-weight: 700;
    }}
    """
