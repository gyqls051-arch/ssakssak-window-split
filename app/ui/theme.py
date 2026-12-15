"""싹싹김치 패밀리 다크/라이트 디자인 토큰, PySide6 QSS 테마 생성기 및 PlainText 라벨 헬퍼."""

from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase
from PySide6.QtWidgets import QLabel, QWidget

from app.models import THEME_LIGHT

_RESOLVED_FONT_FAMILY = "Malgun Gothic"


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
    """Windows 일반 실행 및 offscreen 환경 모두에서 선명한 한글 폰트를 로드한다."""
    global _RESOLVED_FONT_FAMILY
    families = set(QFontDatabase.families())
    if "Pretendard" in families:
        _RESOLVED_FONT_FAMILY = "Pretendard"
    else:
        loaded_family = ""
        win_fonts = os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts")
        for fname in ("malgun.ttf", "malgunbd.ttf", "malgunsl.ttf"):
            fpath = os.path.join(win_fonts, fname)
            if os.path.isfile(fpath):
                fid = QFontDatabase.addApplicationFont(fpath)
                if fid >= 0:
                    fams = QFontDatabase.applicationFontFamilies(fid)
                    if fams and not loaded_family:
                        loaded_family = fams[0]
        if loaded_family:
            _RESOLVED_FONT_FAMILY = loaded_family
        elif "Malgun Gothic" in families:
            _RESOLVED_FONT_FAMILY = "Malgun Gothic"
        else:
            _RESOLVED_FONT_FAMILY = "Segoe UI"

    if app is not None:
        app.setFont(QFont(_RESOLVED_FONT_FAMILY, 10))
    return _RESOLVED_FONT_FAMILY


def ui_font(point_size: int = 10, weight: QFont.Weight = QFont.Weight.Normal) -> QFont:
    """QPainter에서 사용할 일관된 한글 UI 폰트 반환."""
    return QFont(_RESOLVED_FONT_FAMILY, point_size, weight)


@dataclass(frozen=True)
class ThemeTokens:
    name: str
    bg: str
    bg_elevated: str
    card: str
    card_hover: str
    surface_inset: str
    border: str
    border_strong: str
    ink: str
    ink_secondary: str
    muted: str
    faint: str
    accent: str
    accent_hover: str
    accent_pressed: str
    accent_soft: str
    accent_ink: str
    success: str
    success_soft: str
    warning: str
    warning_soft: str
    danger: str
    danger_soft: str


DARK_THEME = ThemeTokens(
    name="dark",
    bg="#161210",
    bg_elevated="#1d1814",
    card="#241e19",
    card_hover="#2d251f",
    surface_inset="#1a1512",
    border="#342b23",
    border_strong="#4a3e33",
    ink="#f5efe6",
    ink_secondary="#dfd6c9",
    muted="#b5aa9c",
    faint="#7d7366",
    accent="#ff6f42",
    accent_hover="#ff845c",
    accent_pressed="#e55a2e",
    accent_soft="#332016",
    accent_ink="#ffffff",
    success="#5cb878",
    success_soft="#1a2c20",
    warning="#e5b84b",
    warning_soft="#2f2614",
    danger="#ef6461",
    danger_soft="#331a1a",
)

LIGHT_THEME = ThemeTokens(
    name="light",
    bg="#faf7f1",
    bg_elevated="#f3ede3",
    card="#ffffff",
    card_hover="#f7f2ea",
    surface_inset="#f1ebe1",
    border="#e4dacb",
    border_strong="#cfc2b0",
    ink="#221c14",
    ink_secondary="#3b3227",
    muted="#645c50",
    faint="#968c7d",
    accent="#e85d2c",
    accent_hover="#d95220",
    accent_pressed="#bf4417",
    accent_soft="#fdeee4",
    accent_ink="#ffffff",
    success="#1f7a44",
    success_soft="#e8f5ec",
    warning="#a16207",
    warning_soft="#fef3c7",
    danger="#c81e1e",
    danger_soft="#fee2e2",
)


def get_theme(theme_name: str) -> ThemeTokens:
    return LIGHT_THEME if theme_name == THEME_LIGHT else DARK_THEME


def build_stylesheet(t: ThemeTokens) -> str:
    """고대비·한글 폰트·일관된 포커스 링·체크/드롭다운 SVG·스크롤바를 갖춘 전역 QSS."""
    ff = _RESOLVED_FONT_FAMILY
    check_svg = asset_path("check_white.svg")
    chevron_svg = asset_path("chevron_down_light.svg" if t.name == "light" else "chevron_down_dark.svg")
    return f"""
    * {{
        font-family: "{ff}", "Pretendard", "Malgun Gothic", "Segoe UI", sans-serif;
        color: {t.ink};
        selection-background-color: {t.accent};
        selection-color: {t.accent_ink};
    }}
    QMainWindow, QDialog {{
        background-color: {t.bg};
    }}
    QWidget#RootSurface {{
        background-color: {t.bg};
    }}
    QFrame#Card, QWidget#Card {{
        background-color: {t.card};
        border: 1px solid {t.border};
        border-radius: 14px;
    }}
    QFrame#InsetCard {{
        background-color: {t.surface_inset};
        border: 1px solid {t.border};
        border-radius: 12px;
    }}
    QFrame#PadShell {{
        background-color: {t.bg_elevated};
        border: 1px solid {t.border_strong};
        border-radius: 18px;
    }}
    QLabel {{
        background: transparent;
        color: {t.ink};
    }}
    QLabel[role="title"] {{
        font-size: 18px;
        font-weight: 700;
        color: {t.ink};
    }}
    QLabel[role="section"] {{
        font-size: 14px;
        font-weight: 700;
        color: {t.ink};
    }}
    QLabel[role="muted"] {{
        font-size: 12px;
        color: {t.muted};
    }}
    QLabel[role="badge"] {{
        font-size: 11px;
        font-weight: 700;
        color: {t.accent};
        background-color: {t.accent_soft};
        border: 1px solid {t.border};
        border-radius: 9px;
        padding: 2px 9px;
    }}
    QLabel[role="pill"] {{
        font-size: 11px;
        font-weight: 600;
        color: {t.ink_secondary};
        background-color: {t.surface_inset};
        border: 1px solid {t.border};
        border-radius: 9px;
        padding: 2px 9px;
    }}
    QPushButton {{
        background-color: {t.card};
        color: {t.ink};
        border: 1px solid {t.border_strong};
        border-radius: 10px;
        padding: 7px 14px;
        font-size: 13px;
        font-weight: 600;
    }}
    QPushButton:hover {{
        background-color: {t.card_hover};
        border-color: {t.accent};
    }}
    QPushButton:pressed {{
        background-color: {t.surface_inset};
    }}
    QPushButton:focus {{
        border: 2px solid {t.accent};
    }}
    QPushButton:disabled {{
        color: {t.faint};
        background-color: {t.surface_inset};
        border-color: {t.border};
    }}
    QPushButton[variant="primary"] {{
        background-color: {t.accent};
        color: {t.accent_ink};
        border: 1px solid {t.accent};
        font-weight: 700;
    }}
    QPushButton[variant="primary"]:hover {{
        background-color: {t.accent_hover};
        border-color: {t.accent_hover};
    }}
    QPushButton[variant="primary"]:pressed {{
        background-color: {t.accent_pressed};
    }}
    QPushButton[variant="danger"] {{
        background-color: {t.danger_soft};
        color: {t.danger};
        border: 1px solid {t.danger};
        font-weight: 700;
    }}
    QPushButton[variant="danger"]:hover {{
        background-color: {t.danger};
        color: #ffffff;
    }}
    QPushButton[variant="ghost"] {{
        background-color: transparent;
        border: 1px solid transparent;
        padding: 6px 10px;
    }}
    QPushButton[variant="ghost"]:hover {{
        background-color: {t.card_hover};
        border-color: {t.border};
    }}
    QPushButton[variant="nav"] {{
        text-align: left;
        background-color: transparent;
        border: 1px solid transparent;
        border-radius: 10px;
        padding: 10px 12px;
        color: {t.muted};
        font-size: 13px;
        font-weight: 600;
    }}
    QPushButton[variant="nav"]:hover {{
        background-color: {t.card};
        color: {t.ink};
    }}
    QPushButton[variant="nav"][active="true"] {{
        background-color: {t.accent_soft};
        color: {t.accent};
        border: 1px solid {t.border};
        font-weight: 700;
    }}
    QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QPlainTextEdit {{
        background-color: {t.surface_inset};
        color: {t.ink};
        border: 1px solid {t.border_strong};
        border-radius: 9px;
        padding: 6px 10px;
        font-size: 13px;
    }}
    QComboBox {{
        padding-right: 28px;
    }}
    QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QPlainTextEdit:focus {{
        border: 2px solid {t.accent};
    }}
    QComboBox::drop-down {{
        subcontrol-origin: padding;
        subcontrol-position: center right;
        border: none;
        width: 26px;
    }}
    QComboBox::down-arrow {{
        image: url("{chevron_svg}");
        width: 12px;
        height: 12px;
    }}
    QComboBox QAbstractItemView {{
        background-color: {t.card};
        color: {t.ink};
        border: 1px solid {t.border_strong};
        selection-background-color: {t.accent_soft};
        selection-color: {t.accent};
        outline: none;
    }}
    QCheckBox {{
        spacing: 8px;
        font-size: 13px;
        color: {t.ink};
    }}
    QCheckBox::indicator {{
        width: 18px;
        height: 18px;
        border-radius: 5px;
        border: 1px solid {t.border_strong};
        background-color: {t.surface_inset};
    }}
    QCheckBox::indicator:checked {{
        background-color: {t.accent};
        border-color: {t.accent};
        image: url("{check_svg}");
    }}
    QProgressBar {{
        background-color: {t.surface_inset};
        border: 1px solid {t.border};
        border-radius: 7px;
        text-align: center;
        color: {t.ink};
        font-size: 12px;
        font-weight: 700;
        min-height: 18px;
    }}
    QProgressBar::chunk {{
        background-color: {t.accent};
        border-radius: 6px;
    }}
    QScrollArea {{
        border: none;
        background-color: transparent;
    }}
    QScrollArea > QWidget > QWidget {{
        background-color: transparent;
    }}
    QScrollBar:vertical {{
        background: transparent;
        width: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:vertical {{
        background: {t.border_strong};
        border-radius: 4px;
        min-height: 28px;
    }}
    QScrollBar::handle:vertical:hover {{
        background: {t.muted};
    }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
        height: 0px;
    }}
    QScrollBar:horizontal {{
        background: transparent;
        height: 8px;
        margin: 2px;
    }}
    QScrollBar::handle:horizontal {{
        background: {t.border_strong};
        border-radius: 4px;
        min-width: 28px;
    }}
    QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
        width: 0px;
    }}
    QTableWidget {{
        background-color: {t.surface_inset};
        alternate-background-color: {t.card};
        border: 1px solid {t.border};
        border-radius: 10px;
        gridline-color: {t.border};
        font-size: 12.5px;
    }}
    QHeaderView::section {{
        background-color: {t.bg_elevated};
        color: {t.muted};
        border: none;
        border-bottom: 1px solid {t.border};
        padding: 7px 8px;
        font-size: 12px;
        font-weight: 700;
    }}
    QMenu {{
        background-color: {t.card};
        color: {t.ink};
        border: 1px solid {t.border_strong};
        border-radius: 10px;
        padding: 6px;
    }}
    QMenu::item {{
        padding: 7px 14px;
        border-radius: 7px;
        font-size: 12.5px;
    }}
    QMenu::item:selected {{
        background-color: {t.accent_soft};
        color: {t.accent};
    }}
    QToolTip {{
        background-color: {t.card};
        color: {t.ink};
        border: 1px solid {t.border_strong};
        border-radius: 6px;
        padding: 5px 8px;
        font-size: 12px;
    }}
    """
