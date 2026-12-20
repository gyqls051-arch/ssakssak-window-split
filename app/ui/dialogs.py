"""확인·실패·진행·알림 창과 종료 안내, 업데이트 안내창."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from app import APP_NAME, LATEST_RELEASE_URL, RELEASES_URL
from app.promo import PROMO_BADGE, PROMO_BUTTON, PROMO_DESC, PROMO_IMAGE, PROMO_TITLE, PROMO_URL
from app.storage import is_safe_https_url
from app.switcher import SwitchIssue
from app.ui.icons import character_pixmap, make_app_icon, make_icon
from app.ui.theme import ThemeTokens, asset_path, plain_label
from app.ui.widgets import SoftDialog
from ssak_update import format_update_notice
from app.updater import is_allowed_release_url


def open_safe_external_url(url: str) -> bool:
    """https:// 프로토콜을 검증한 뒤에만 외부 브라우저를 연다."""
    if not is_safe_https_url(url):
        return False
    return QDesktopServices.openUrl(QUrl(url))


def _rounded(pm: QPixmap, radius: float) -> QPixmap:
    out = QPixmap(pm.size())
    out.setDevicePixelRatio(pm.devicePixelRatio())
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, pm.width() / pm.devicePixelRatio(), pm.height() / pm.devicePixelRatio()), radius, radius)
    p.setClipPath(path)
    p.drawPixmap(0, 0, pm)
    p.end()
    return out


class _ClickableLabel(QLabel):
    """클릭 가능한 라벨. 인스턴스에 mousePressEvent를 monkeypatch하면 PySide6 객체 수명이 깨지므로
    반드시 서브클래스 + Signal로 구현한다."""

    clicked = Signal()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


def _button(label: str, variant: str = "", size: str = "mid") -> QPushButton:
    btn = QPushButton(label)
    if variant:
        btn.setProperty("variant", variant)
    btn.setProperty("scale", size)
    btn.setAutoDefault(False)
    return btn


class ConfirmDialog(SoftDialog):
    """확인창. 되돌리기 어려운 동작은 '취소'가 기본 단추이고 처음 초점도 받는다.

    cancel_label 을 비우면 단추 하나짜리 안내창이 된다.
    """

    def __init__(
        self,
        title: str,
        message: str,
        confirm_label: str,
        cancel_label: str = "취소",
        destructive: bool = False,
        theme: ThemeTokens | None = None,
        parent: QWidget | None = None,
        alternative_label: str | None = None,
    ) -> None:
        super().__init__(title, theme, parent)
        self.alternative_chosen = False
        self.set_card_width(400, 480)
        self.add_heading(title)
        self.root.addWidget(plain_label(message, word_wrap=True))
        self.root.addSpacing(4)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)
        self.cancel_btn = _button(cancel_label)
        self.cancel_btn.clicked.connect(self.reject)
        self.cancel_btn.setVisible(bool(cancel_label))
        self.confirm_btn = _button(confirm_label, "danger" if destructive else "primary")
        self.confirm_btn.clicked.connect(self.accept)
        btns.addWidget(self.cancel_btn)
        btns.addWidget(self.confirm_btn)
        self.root.addLayout(btns)

        # 범위가 더 넓은 동작은 주 단추와 떨어진 아래 줄에 둔다
        self.alternative_btn: QPushButton | None = None
        if alternative_label:
            self.alternative_btn = _button(alternative_label, "bare", "")
            self.alternative_btn.clicked.connect(self._choose_alternative)
            self.root.addWidget(self.alternative_btn, 0, Qt.AlignmentFlag.AlignRight)

        first = self.cancel_btn if destructive else self.confirm_btn
        first.setAutoDefault(True)
        first.setDefault(True)
        first.setFocus()

    def _choose_alternative(self) -> None:
        self.alternative_chosen = True
        self.accept()


class ErrorReportDialog(SoftDialog):
    """무엇이 안 됐는지 · 원인 · 다음에 할 일 · 다시 시도 · 접히는 기술 정보."""

    retry_requested = Signal()

    def __init__(
        self,
        title: str,
        summary: str,
        issues: list[SwitchIssue],
        theme: ThemeTokens,
        can_retry: bool = True,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(title, theme, parent)
        self.set_card_width(460, 560)
        self.add_heading(title, close=True)
        self.root.addWidget(plain_label(summary, word_wrap=True))

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        container = QWidget()
        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(0, 0, 6, 0)
        c_layout.setSpacing(8)

        tech_lines: list[str] = []
        for idx, issue in enumerate(issues, start=1):
            card = QFrame()
            card.setObjectName("InsetCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(16, 14, 16, 14)
            cl.setSpacing(6)
            cl.addWidget(plain_label(issue.reason_title, role="danger", word_wrap=True))
            cl.addWidget(plain_label(issue.cause, role="muted", word_wrap=True))
            cl.addWidget(plain_label(issue.action_hint, word_wrap=True))
            c_layout.addWidget(card)
            if issue.technical_detail:
                tech_lines.append(f"[{idx}] {issue.app_label}: {issue.technical_detail}")

        scroll.setWidget(container)
        # 빈 여백 없이 내용 높이에 맞추되 길면 목록만 굴린다
        container.setFixedWidth(404)
        container.adjustSize()
        self._issue_scroll = scroll
        scroll.setFixedHeight(min(max(container.sizeHint().height() + 2, 84), 260))
        container.setMinimumWidth(0)
        container.setMaximumWidth(16777215)
        self.root.addWidget(scroll)

        self._detail_box = QPlainTextEdit()
        self._detail_box.setReadOnly(True)
        self._detail_box.setFixedHeight(96)
        self._detail_box.setPlainText("\n".join(tech_lines) or "추가 기술 정보가 없습니다.")
        self._detail_box.setVisible(False)
        self.root.addWidget(self._detail_box)

        footer = QHBoxLayout()
        footer.setSpacing(8)
        self._toggle_btn = _button("기술 정보 보기", "bare", "")
        self._toggle_btn.clicked.connect(self._toggle_details)
        footer.addWidget(self._toggle_btn)
        footer.addStretch(1)
        close_btn = _button("닫기", "" if can_retry else "primary")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        if can_retry:
            retry_btn = _button("다시 시도", "primary")
            retry_btn.clicked.connect(self._on_retry)
            footer.addWidget(retry_btn)
        self.root.addLayout(footer)
        close_btn.setFocus()

    def _toggle_details(self) -> None:
        vis = self._detail_box.isHidden()
        self._detail_box.setVisible(vis)
        self._toggle_btn.setText("기술 정보 접기" if vis else "기술 정보 보기")
        self.adjustSize()

    def _on_retry(self) -> None:
        self.retry_requested.emit()
        self.accept()


class SwitchProgressDialog(SoftDialog):
    """작업공간을 바꾸는 동안의 단계·진행률·중단 단추. 쓰던 창의 초점을 빼앗지 않고, 이 창을 누른 뒤에는 Esc 로도 중단한다."""

    cancel_requested = Signal()

    def __init__(self, slot_label: str, theme: ThemeTokens, parent: QWidget | None = None) -> None:
        super().__init__(f"'{slot_label}' 전환 중", theme, parent)
        self._allow_close = False
        self.setModal(False)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setWindowFlags(
            Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
        )
        self.set_card_width(400, 400)
        self.add_heading(f"'{slot_label}' 전환 중", role="section")

        line = QHBoxLayout()
        self._step_label = plain_label("저장된 앱 창을 확인하고 있습니다.", role="muted", word_wrap=True)
        line.addWidget(self._step_label, 1)
        self._percent = plain_label("8%", role="name")
        line.addWidget(self._percent, 0, Qt.AlignmentFlag.AlignBottom)
        self.root.addLayout(line)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(8)
        self._bar.setTextVisible(False)
        self._bar.setAccessibleName("전환 진행률")
        self.root.addWidget(self._bar)

        self._cancel_btn = _button("전환 중단")
        self._cancel_btn.setToolTip("Esc")
        self._cancel_btn.clicked.connect(self._on_cancel)
        self.root.addWidget(self._cancel_btn, 0, Qt.AlignmentFlag.AlignRight)

    def update_progress(self, percent: int, step_text: str) -> None:
        value = max(0, min(100, percent))
        self._bar.setValue(value)
        self._percent.setText(f"{value}%")
        self._step_label.setText(step_text)

    def finish_and_close(self) -> None:
        self._allow_close = True
        self.close()

    def reject(self) -> None:
        # m4: Esc를 누르면 창만 숨기지 않고 안전하게 전환 취소를 요청한다
        if self._allow_close:
            super().reject()
            return
        self._on_cancel()

    def _on_cancel(self) -> None:
        if not self._cancel_btn.isEnabled():
            return
        self._cancel_btn.setEnabled(False)
        self._step_label.setText("안전하게 중단하는 중입니다.")
        self.cancel_requested.emit()


class ToastOverlay(QFrame):
    """하던 일을 막지 않는 짧은 알림 (되돌리기 단추 선택)."""

    def __init__(self, theme: ThemeTokens, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._undo_cb: Callable[[], None] | None = None
        self._icon_name = "check"
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(18, 12, 14, 12)
        layout.setSpacing(12)

        self._ico = QLabel()
        layout.addWidget(self._ico)
        self._text = plain_label("", word_wrap=True)
        layout.addWidget(self._text, 1)
        self._undo_btn = _button("되돌리기", "toast", "")
        self._undo_btn.clicked.connect(self._handle_undo)
        self._undo_btn.hide()
        layout.addWidget(self._undo_btn)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)
        self.apply_theme(theme)
        self.hide()

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        self._ico.setPixmap(make_icon(self._icon_name, theme.toast_ink, 20).pixmap(20, 20))
        self._text.setStyleSheet(f"color: {theme.toast_ink}; font-size: 15px; font-weight: 640;")
        self.update()

    def show_message(
        self,
        message: str,
        is_warning: bool = False,
        duration_ms: int = 3200,
        undo_callback: Callable[[], None] | None = None,
    ) -> None:
        self._icon_name = "warning" if is_warning else "check"
        self.apply_theme(self._theme)
        self._text.setText(message)
        self.setAccessibleName(message)
        self._undo_cb = undo_callback
        self._undo_btn.setVisible(undo_callback is not None)
        self.show()
        # 긴 글은 읽을 시간을 더 준다
        read_ms = max(duration_ms, min(9000, 1400 + len(message) * 70))
        self._timer.start(max(read_ms, 5000) if undo_callback is not None else read_ms)

    def fit_width(self, width: int) -> None:
        """한 줄에 들어가면 글 길이만큼, 아니면 width 안에서 줄을 바꾼다."""
        fixed = 18 + 20 + 12 + 14 + (self._undo_btn.sizeHint().width() + 12 if not self._undo_btn.isHidden() else 0)
        text_w = self._text.fontMetrics().horizontalAdvance(self._text.text()) + 6
        self.setFixedWidth(min(width, fixed + text_w))
        text_h = self._text.heightForWidth(self.width() - fixed)
        self.setFixedHeight(max(48, text_h + 26))

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(self._theme.toast))
        p.drawRoundedRect(QRectF(self.rect()), 18.0, 18.0)

    def _handle_undo(self) -> None:
        cb = self._undo_cb
        self._undo_cb = None
        self._undo_btn.hide()
        self._timer.stop()
        self.hide()
        if cb is not None:
            cb()

    def _on_timeout(self) -> None:
        self._undo_cb = None
        self._undo_btn.hide()
        self.hide()


class ExitPromoDialog(SoftDialog):
    """앱을 완전히 끝낼 때 한 번만 뜨는 추천 도구 안내."""

    def __init__(
        self,
        theme: ThemeTokens,
        on_snooze_today: Callable[[], None] | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(f"{APP_NAME} 종료 안내", theme, parent)
        self._on_snooze_today = on_snooze_today
        self.root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(10)
        icon = QLabel()
        icon.setPixmap(make_app_icon().pixmap(26, 26))
        head.addWidget(icon)
        head.addWidget(plain_label(APP_NAME, role="section"))
        head.addStretch(1)
        head.addWidget(plain_label(PROMO_BADGE, role="ad"), 0, Qt.AlignmentFlag.AlignVCenter)
        head.addWidget(self.close_button())
        self.root.addLayout(head)

        image = self._load_promo_image()
        if image.isNull():
            self._build_text_card(self.root)
        else:
            self._build_image_card(self.root, image)

        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        self._snooze_chk = QCheckBox("오늘 하루 보지 않기")
        bottom.addWidget(self._snooze_chk)
        bottom.addStretch(1)
        open_btn = _button(PROMO_BUTTON, "line")
        open_btn.clicked.connect(self._open_promo)
        bottom.addWidget(open_btn)
        exit_btn = _button("종료하기", "primary")
        exit_btn.setDefault(True)
        exit_btn.clicked.connect(self._finish)
        bottom.addWidget(exit_btn)
        self.root.addLayout(bottom)
        exit_btn.setFocus()

    def _load_promo_image(self) -> QPixmap:
        return QPixmap(asset_path(PROMO_IMAGE))

    def _build_image_card(self, root: QVBoxLayout, image: QPixmap) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        available = screen.availableGeometry().size() if screen is not None else QSize(1280, 720)
        max_width = min(448, max(220, available.width() - 64))
        max_height = min(336, max(150, available.height() - 260))
        logical_size = image.size().scaled(QSize(max_width, max_height), Qt.KeepAspectRatio)

        dpr = screen.devicePixelRatio() if screen is not None else 1.0
        physical_width = min(image.width(), max(1, round(logical_size.width() * dpr)))
        shown = image.scaledToWidth(physical_width, Qt.SmoothTransformation)
        if logical_size.width() > 0:
            shown.setDevicePixelRatio(physical_width / logical_size.width())

        label = _ClickableLabel()
        label.setObjectName("AdImage")
        label.setPixmap(_rounded(shown, 15.0))
        label.setFixedSize(logical_size)
        alt = "광고: OFFCUT 사이트 열기"
        label.setAccessibleName(alt)
        label.setAccessibleDescription(alt)
        label.setToolTip(alt)
        label.setCursor(Qt.PointingHandCursor)
        label.clicked.connect(self._open_promo)
        root.addWidget(label, 0, Qt.AlignmentFlag.AlignHCenter)

    def _build_text_card(self, root: QVBoxLayout) -> None:
        card = QFrame()
        card.setObjectName("InsetCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(18, 18, 18, 18)
        cl.setSpacing(8)
        cl.addWidget(plain_label(PROMO_TITLE, role="section", word_wrap=True))
        cl.addWidget(plain_label(PROMO_DESC, word_wrap=True))
        card.setMinimumWidth(400)
        root.addWidget(card)

    def _open_promo(self) -> None:
        open_safe_external_url(PROMO_URL)
        self._finish()

    def _finish(self) -> None:
        if self._snooze_chk.isChecked() and self._on_snooze_today:
            self._on_snooze_today()
        self.accept()


class _Hero(QWidget):
    """대화상자 위쪽의 큰 제목과 캐릭터."""

    def __init__(self, theme: ThemeTokens, small: str, title: str) -> None:
        super().__init__()
        self._theme = theme
        self.setFixedHeight(124)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(24, 22, 150, 20)
        lay.setSpacing(6)
        for text, role in ((small, "name"), (title, "title")):
            lbl = plain_label(text, role=role, word_wrap=role == "title")
            lbl.setStyleSheet(f"color: {theme.ink};")
            lay.addWidget(lbl)
        lay.addStretch(1)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform, True)
        w, h = self.width(), self.height()
        path = QPainterPath()
        path.addRoundedRect(QRectF(0, 0, w, h), 24.0, 24.0)
        p.setClipPath(path)
        p.fillPath(path, QColor(self._theme.header))
        p.translate(w - 108, h / 2 + 8)
        p.rotate(-8)
        p.drawPixmap(QRectF(-50, -51, 100, 102), character_pixmap(), QRectF(character_pixmap().rect()))


class UpdateDialog(SoftDialog):
    """새 버전 안내창.

    flow 가 있으면(설치판 + 공개키) 주 단추가 '업데이트 받기' 이고 창 안에서 받기 → 확인 → 설치까지 이어진다.
    flow 가 없으면(무설치판 · 공개키 없음) 예전처럼 공식 GitHub 배포 페이지만 연다.
    """

    # 다시 눌러 볼 만한 실패(네트워크·공간·취소). 서명·파일 확인 실패는 다시 눌러도 같으므로 페이지 안내만 한다.
    RETRYABLE = ("offline", "timeout", "disk_full", "no_channel", "not_ready", "launch")
    install_requested = Signal(bool)

    def __init__(
        self,
        decision: dict | object,
        current_version: str,
        theme: ThemeTokens,
        parent: QWidget | None = None,
        on_snooze: Callable[[], bool] | None = None,
        on_skip: Callable[[str], bool] | None = None,
        prefs: object | dict | None = None,
        flow: object | None = None,
        minimized_start: Callable[[], bool] | None = None,
        install_kind: str = "",
    ) -> None:
        super().__init__("업데이트 안내", theme, parent)
        data = self._decision_dict(decision)
        self._on_snooze = on_snooze
        self._on_skip = on_skip
        self._current = current_version
        self._minimized_start = minimized_start or (lambda: False)
        kind = str(data.get("kind") or "error")
        latest = str(data.get("latest") or "")
        self._kind = kind
        self._flow = flow if kind in ("new_version", "force_update") else None
        self._latest = latest  # 사용자에게 안내한 버전. 받기는 이 버전으로 고정된다
        self._handed_off = False

        candidate_url = str(data.get("download_url") or data.get("manual_url") or LATEST_RELEASE_URL)
        self._url = candidate_url if is_allowed_release_url(candidate_url) else LATEST_RELEASE_URL
        self.set_card_width(460, 460)
        s = self.SHADOW
        self.root.setContentsMargins(s, s, s, s + 20)
        self.root.setSpacing(0)

        title_text = {
            "new_version": "새 버전이 나왔어요",
            "force_update": "꼭 필요한 업데이트",
            "manual_update": "직접 확인할 업데이트",
            "killswitch": "사용 중지 안내",
        }.get(kind, "업데이트 확인")
        version_text = f"지금 {current_version}" + (
            f"  →  새 버전 {latest}" if latest and latest != current_version else ""
        )
        self._hero = _Hero(theme, version_text, title_text)
        self.root.addWidget(self._hero)
        close = self.close_button()
        close.setParent(self)
        close.setIcon(make_icon("close", theme.ink, 18))
        close.move(s + 460 - 48, s + 12)

        body = QVBoxLayout()
        body.setContentsMargins(24, 20, 24, 0)
        body.setSpacing(12)
        notice = format_update_notice(current_version, data, prefs=prefs)
        self._notice = plain_label(notice or str(data.get("message") or "업데이트 정보를 확인하지 못했습니다."), word_wrap=True)
        body.addWidget(self._notice)
        if self._flow is not None:
            note = (
                "업데이트 받기를 누르면 공식 파일을 받아 진짜 공식 파일인지 확인한 뒤 설치해요. "
                "설치가 끝나면 앱이 다시 열리고, 작업공간·설정·패드 위치는 그대로예요."
            )
        elif install_kind == "portable":
            note = (
                "이 앱은 설치 없이 쓰는 ZIP 판이라 앱이 스스로 바꾸지 않아요. 다운로드 페이지에서 새 ZIP 을 받아 "
                "지금 쓰는 폴더에 풀어 덮어써 주세요. 작업공간과 설정은 그대로예요."
            )
        elif install_kind == "installed":
            note = "이번에는 앱 안에서 바로 바꿀 수 없어요. 다운로드 페이지에서 설치 파일을 받아 실행해 주세요. 지금 설치된 앱 위에 그대로 설치돼요."
        else:
            note = "업데이트 파일을 자동으로 덮어쓰지 않아요. 다운로드 페이지에서 직접 받아 설치해 주세요."
        self._note = plain_label(note, role="muted", word_wrap=True)
        body.addWidget(self._note)

        # 받는 동안·끝난 뒤·실패했을 때 보이는 줄 (처음에는 숨김)
        self._status = plain_label("", word_wrap=True)
        self._status.hide()
        body.addWidget(self._status)
        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setTextVisible(False)
        self._bar.setAccessibleName("업데이트 내려받기 진행률")
        self._bar.hide()
        body.addWidget(self._bar)
        body.addSpacing(4)

        main_row = QHBoxLayout()
        main_row.setSpacing(8)
        self._main_row = main_row
        self._primary: QPushButton | None = None
        if self._flow is not None:
            self._primary = _button(" 업데이트 받기", "primary")
            self._primary.setIcon(make_icon("refresh", theme.accent_ink, 20))
            self._primary.clicked.connect(self._begin_update)
            main_row.addWidget(self._primary)
        elif kind in ("new_version", "force_update", "manual_update", "killswitch"):
            self._primary = _button(" 다운로드 페이지 열기", "primary")
            self._primary.setIcon(make_icon("save", theme.accent_ink, 20))
            self._primary.clicked.connect(self._open_releases)
            main_row.addWidget(self._primary)
        self._close_btn = _button("닫기", "" if self._primary else "primary")
        self._close_btn.clicked.connect(self.reject)
        main_row.addWidget(self._close_btn)
        main_row.addStretch(1)
        body.addLayout(main_row)

        # 받는 중·확인 뒤에 쓰는 단추들 (처음에는 숨김)
        self._work_row = QHBoxLayout()
        self._work_row.setSpacing(8)
        self._cancel_btn = _button("취소")
        self._cancel_btn.clicked.connect(self._cancel_update)
        self._install_btn = _button(" 설치하고 다시 켜기", "primary")
        self._install_btn.setIcon(make_icon("refresh", theme.accent_ink, 20))
        self._install_btn.clicked.connect(self._confirm_install)
        self._page_btn = _button("다운로드 페이지 열기", "primary")
        self._page_btn.clicked.connect(self._open_releases)
        self._retry_btn = _button("다시 시도")
        self._retry_btn.clicked.connect(self._begin_update)
        self._later_btn = _button("나중에 하기")
        self._later_btn.clicked.connect(self._cancel_update)
        self._done_btn = _button("닫기")
        self._done_btn.clicked.connect(self.reject)
        for btn in (self._install_btn, self._page_btn, self._retry_btn, self._cancel_btn, self._later_btn, self._done_btn):
            btn.hide()
            self._work_row.addWidget(btn)
        self._work_row.addStretch(1)
        body.addLayout(self._work_row)

        self._later_widgets: list[QPushButton] = []
        self._later_row_layout: QHBoxLayout | None = None
        if kind in ("new_version", "manual_update") and not bool(data.get("required", False)):
            later = QHBoxLayout()
            self._later_row_layout = later
            snooze_btn = _button("7일 동안 안 보기", "bare", "")
            snooze_btn.clicked.connect(self._handle_snooze)
            later.addWidget(snooze_btn)
            self._later_widgets.append(snooze_btn)
            later.addStretch(1)
            if kind == "new_version" and latest:
                skip_btn = _button("이 버전 건너뛰기", "bare", "")
                skip_btn.clicked.connect(lambda: self._handle_skip(latest))
                later.addWidget(skip_btn)
                self._later_widgets.append(skip_btn)
            body.addLayout(later)
        self.root.addLayout(body)
        (self._primary or self._close_btn).setFocus()
        close.raise_()
        self._close_button = close

        if self._flow is not None:
            self._flow.state_changed.connect(self._on_flow_state)
            self.finished.connect(self._disconnect_flow)
            # 창을 닫았다 다시 열어도 지금 진행 중인 상태를 그대로 그린다(받는 중·준비됨·설치 넘기는 중)
            if self._flow.state in ("checking", "downloading", "ready", "installing"):
                self._render()

    def _disconnect_flow(self, _result: int = 0) -> None:
        if self._flow is not None:
            try:
                self._flow.state_changed.disconnect(self._on_flow_state)
            except (RuntimeError, TypeError):
                pass

    @staticmethod
    def _decision_dict(decision: dict | object) -> dict:
        if isinstance(decision, dict):
            return dict(decision)
        keys = (
            "kind",
            "message",
            "latest",
            "download_url",
            "release_notes",
            "release_tag",
            "sha256",
            "reason",
            "manual_url",
            "required",
        )
        return {key: getattr(decision, key, "") for key in keys}

    # ---- 보이는 단추 묶음 바꾸기
    def _resize_to_content(self) -> None:
        height = self.layout().totalHeightForWidth(self.width())
        if height > 0:
            self.resize(self.width(), height)

    def _show_view(self, *, info: bool, work_buttons: tuple[QPushButton, ...], status: str = "", bar: bool = False) -> None:
        for widget in (self._notice, self._note):
            widget.setVisible(info)
        self._status.setVisible(bool(status))
        self._status.setText(status)
        self._bar.setVisible(bar)
        for btn in (self._primary, self._close_btn):
            if btn is not None:
                btn.setVisible(info)
        for btn in self._later_widgets:
            btn.setVisible(info)
        for btn in (self._install_btn, self._page_btn, self._retry_btn, self._cancel_btn, self._later_btn, self._done_btn):
            btn.setVisible(btn in work_buttons)
            btn.setEnabled(True)
        self._resize_to_content()

    # ---- 단추 동작
    def _begin_update(self) -> None:
        if self._flow is None or self._flow.busy:
            return  # 두 번 눌러도 한 번만 시작한다
        self._flow.start(self._latest)

    def _cancel_update(self) -> None:
        if self._flow is None:
            self._show_info_view()
            return
        busy = self._flow.state in ("checking", "downloading")
        self._flow.cancel()
        if busy:
            # 받는 스레드가 멈출 때까지 잠깐 걸린다. 그 사이 한 번 더 누르지 않게 하고 알려 준다.
            self._cancel_btn.setEnabled(False)
            self._status.setText("취소하는 중이에요…")
        elif self._flow.state in ("cancelled", "idle", "failed"):
            self._show_info_view()

    def _show_info_view(self) -> None:
        self._show_view(info=True, work_buttons=())

    def _confirm_install(self) -> None:
        if self._flow is None:
            return
        self._install_btn.setEnabled(False)
        if not self._flow.confirm_install(self._minimized_start()):
            self._render()  # 거절된 눌림(저장 실패 · 이미 취소됨 등)이면 지금 상태 그대로 다시 그려 단추를 되살린다

    def _on_flow_state(self, _state: str = "", _info: dict | None = None) -> None:
        self._render()  # 화면은 신호에 실린 값이 아니라 흐름의 지금 상태만 읽어 그린다(신호 순서가 뒤섞여도 멈추지 않는다)

    def _render(self) -> None:
        if self._handed_off or self._flow is None:
            return
        state = self._flow.state
        info = dict(self._flow.last_info)
        latest = str(info.get("version") or self._latest)
        if state == "checking":
            self._bar.setRange(0, 0)
            self._show_view(info=False, work_buttons=(self._cancel_btn,), status="새 버전을 확인하는 중이에요…", bar=True)
        elif state == "downloading":
            total = int(info.get("total") or 0)
            done = int(info.get("done") or 0)
            if total > 0:
                self._bar.setRange(0, 100)
                self._bar.setValue(min(100, done * 100 // total))
                text = f"내려받는 중이에요… {done // (1024 * 1024)}MB / {max(1, total // (1024 * 1024))}MB"
            else:
                self._bar.setRange(0, 0)
                text = "내려받는 중이에요…"
            if not self._cancel_btn.isVisible():
                self._show_view(info=False, work_buttons=(self._cancel_btn,), status=text, bar=True)
            else:
                self._status.setText(text)
        elif state == "ready":
            self._bar.setRange(0, 100)
            self._bar.setValue(100)
            status = (
                f"v{latest} 내려받기와 확인을 마쳤어요. 지금 설치하면 설치 뒤 앱이 다시 열려요. "
                "작업공간과 설정, 패드 위치는 그대로예요."
            )
            if info.get("blocked"):
                # 설치를 시작하지 못했다(설정을 저장하지 못함 등). 앱은 그대로 켜져 있고 받은 파일도 그대로라 다시 눌러 볼 수 있다.
                status = str(info["blocked"])
            self._show_view(info=False, work_buttons=(self._install_btn, self._later_btn), status=status, bar=True)
            self._install_btn.setFocus()
        elif state == "installing":
            self._bar.setRange(0, 0)
            self._show_view(info=False, work_buttons=(), status="설치 프로그램을 여는 중이에요. 설치가 끝나면 앱이 다시 열려요…", bar=True)
        elif state == "handed_off":
            self._handed_off = True
            self.install_requested.emit(True)
            self.accept()
        elif state in ("cancelled", "idle"):
            self._show_info_view()
        elif state == "failed":
            code = str(info.get("code") or "unknown")
            message = str(info.get("message") or "업데이트를 마치지 못했어요.")
            if code == "changed":
                self._show_view(info=False, work_buttons=(self._done_btn,), status=message)
                return
            buttons = [self._page_btn]
            if code in self.RETRYABLE:
                buttons.append(self._retry_btn)
            buttons.append(self._done_btn)
            self._show_view(
                info=False,
                work_buttons=tuple(buttons),
                status=f"업데이트하지 못했어요. {message} 지금 쓰는 버전({self._current})은 그대로예요.",
            )

    def reject(self) -> None:
        # 받는 중에 창을 닫으면 취소로 본다. 설치를 넘기는 중(installing)에는 닫지 않는다.
        if self._flow is not None:
            if self._flow.state == "installing":
                return
            if self._flow.state in ("checking", "downloading", "ready"):
                self._flow.cancel()
        super().reject()

    def _handle_snooze(self) -> None:
        if self._on_snooze is None or self._on_snooze():
            self.accept()

    def _handle_skip(self, version: str) -> None:
        if self._on_skip is None or self._on_skip(version):
            self.accept()

    def _open_releases(self) -> None:
        open_safe_external_url(self._url or RELEASES_URL)
        self.accept()
