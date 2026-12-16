"""5대 필수 UI 상태창(확인·실패·로딩/진행·빈 상태·완료 토스트) 및 OFFCUT 1회 팝업 / 업데이트 안내창."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QGuiApplication, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QDialog,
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

from app import DEFAULT_OFFCUT_URL, LATEST_RELEASE_URL, RELEASES_URL
from app.models import PROMO_MODE_ON_START
from app.promo import FIXED_PROMO_BADGE, PROMO_EXIT_IMAGE, PROMO_START_IMAGE, PromoInfo
from app.storage import is_safe_https_url
from app.switcher import SwitchIssue
from app.ui.icons import make_icon
from app.ui.theme import ThemeTokens, asset_path, plain_label
from ssak_update import format_update_notice
from app.updater import is_allowed_release_url


def open_safe_external_url(url: str) -> bool:
    """https:// 프로토콜을 검증한 뒤에만 외부 브라우저를 연다."""
    if not is_safe_https_url(url):
        return False
    return QDesktopServices.openUrl(QUrl(url))


class _ClickableLabel(QLabel):
    """클릭 가능한 라벨. 인스턴스에 mousePressEvent를 monkeypatch하면 PySide6 객체 수명이 깨지므로
    반드시 서브클래스 + Signal로 구현한다."""

    clicked = Signal()

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class ConfirmDialog(QDialog):
    """1) 확인창: 되돌리기 어려운 동작에 구체적 동사 라벨 버튼을 제공한다.

    파괴적(destructive=True) 동작에서는 Enter 오작동 방지를 위해 '취소'를 기본 버튼으로 둔다.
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
        super().__init__(parent)
        self.alternative_chosen = False
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(400)
        self.setMaximumWidth(480)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        head = QHBoxLayout()
        head.setSpacing(10)
        if theme is not None:
            icon_lbl = QLabel()
            ico_color = theme.danger if destructive else theme.accent
            icon_lbl.setPixmap(make_icon("warning", ico_color, 24).pixmap(24, 24))
            head.addWidget(icon_lbl)
        title_lbl = plain_label(title, role="title", word_wrap=True)
        head.addWidget(title_lbl, 1)
        root.addLayout(head)

        body = plain_label(message, role="muted", word_wrap=True)
        body.setStyleSheet("font-size: 13px;")
        root.addWidget(body)

        btns = QHBoxLayout()
        btns.setSpacing(8)
        btns.addStretch(1)

        self.cancel_btn = QPushButton(cancel_label)
        self.cancel_btn.clicked.connect(self.reject)
        btns.addWidget(self.cancel_btn)

        self.alternative_btn: QPushButton | None = None
        if alternative_label:
            self.alternative_btn = QPushButton(alternative_label)
            self.alternative_btn.setProperty("variant", "danger" if destructive else "")
            self.alternative_btn.clicked.connect(self._choose_alternative)
            btns.addWidget(self.alternative_btn)

        self.confirm_btn = QPushButton(confirm_label)
        self.confirm_btn.setProperty("variant", "danger" if destructive else "primary")
        self.confirm_btn.clicked.connect(self.accept)
        btns.addWidget(self.confirm_btn)

        if destructive:
            self.cancel_btn.setDefault(True)
            self.cancel_btn.setAutoDefault(True)
            self.confirm_btn.setDefault(False)
            self.confirm_btn.setAutoDefault(False)
        else:
            self.confirm_btn.setDefault(True)
            self.confirm_btn.setAutoDefault(True)

        root.addLayout(btns)

    def _choose_alternative(self) -> None:
        self.alternative_chosen = True
        self.accept()


class ErrorReportDialog(QDialog):
    """2) 실패·오류창: 무엇이 실패했는지 + 원인 + 다음 행동 + 재시도 + 접히는 기술 상세."""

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
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.setMinimumWidth(480)
        self.setMaximumWidth(620)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        header = QHBoxLayout()
        header.setSpacing(10)
        ico = QLabel()
        ico.setPixmap(make_icon("warning", theme.danger, 26).pixmap(26, 26))
        header.addWidget(ico)
        t_lbl = plain_label(title, role="title", word_wrap=True)
        header.addWidget(t_lbl, 1)
        root.addLayout(header)

        sub = plain_label(summary, role="muted", word_wrap=True)
        sub.setStyleSheet("font-size: 13px;")
        root.addWidget(sub)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        container = QWidget()
        container.setStyleSheet("background: transparent;")
        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(0, 0, 4, 0)
        c_layout.setSpacing(10)

        tech_lines: list[str] = []
        for idx, issue in enumerate(issues, start=1):
            card = QFrame()
            card.setObjectName("InsetCard")
            cl = QVBoxLayout(card)
            cl.setContentsMargins(14, 12, 14, 12)
            cl.setSpacing(5)

            rt = plain_label(issue.reason_title, word_wrap=True)
            rt.setStyleSheet(f"font-size: 13px; font-weight: 700; color: {theme.danger};")
            cl.addWidget(rt)

            cause_lbl = plain_label(f"원인: {issue.cause}", word_wrap=True)
            cause_lbl.setStyleSheet("font-size: 12.5px;")
            cl.addWidget(cause_lbl)

            hint_lbl = plain_label(f"해결 방법: {issue.action_hint}", word_wrap=True)
            hint_lbl.setStyleSheet(f"font-size: 12.5px; color: {theme.muted};")
            cl.addWidget(hint_lbl)

            c_layout.addWidget(card)
            if issue.technical_detail:
                tech_lines.append(f"[{idx}] {issue.app_label}: {issue.technical_detail}")

        scroll.setWidget(container)
        # m2: 빈 여백 없이 내용 높이에 맞춰 min(내용, 240)으로 고정
        container.setFixedWidth(440)
        container.adjustSize()
        content_h = container.sizeHint().height()
        scroll.setFixedHeight(min(max(content_h + 6, 84), 240))
        container.setMinimumWidth(0)
        container.setMaximumWidth(16777215)
        root.addWidget(scroll)

        # 접히는 기술 상세
        self._detail_box = QPlainTextEdit()
        self._detail_box.setReadOnly(True)
        self._detail_box.setMaximumHeight(96)
        self._detail_box.setPlainText("\n".join(tech_lines) or "추가 기술 정보가 없습니다.")
        self._detail_box.setVisible(False)

        toggle_btn = QPushButton("기술 상세 보기")
        toggle_btn.setProperty("variant", "ghost")
        toggle_btn.setStyleSheet(f"color: {theme.muted}; font-size: 12px; text-align: left;")

        def _toggle_details() -> None:
            vis = not self._detail_box.isVisible()
            self._detail_box.setVisible(vis)
            toggle_btn.setText("기술 상세 접기" if vis else "기술 상세 보기")
            self.adjustSize()

        toggle_btn.clicked.connect(_toggle_details)
        root.addWidget(toggle_btn, 0, Qt.AlignmentFlag.AlignLeft)
        root.addWidget(self._detail_box)

        footer = QHBoxLayout()
        footer.addStretch(1)
        if can_retry:
            retry_btn = QPushButton("다시 시도하기")
            retry_btn.setProperty("variant", "primary")
            retry_btn.clicked.connect(self._on_retry)
            footer.addWidget(retry_btn)

        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.accept)
        footer.addWidget(close_btn)
        root.addLayout(footer)

    def _on_retry(self) -> None:
        self.retry_requested.emit()
        self.accept()


class SwitchProgressDialog(QDialog):
    """3) 로딩·진행창: 꺼진 앱 자동 실행 대기 시 진행률(%)·단계·취소 버튼(Esc 연동) 제공."""

    cancel_requested = Signal()

    def __init__(self, slot_label: str, theme: ThemeTokens, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._allow_close = False
        self.setWindowTitle(f"'{slot_label}' 전환 중")
        self.setModal(False)
        self.setWindowFlags(
            Qt.WindowType.Dialog
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.CustomizeWindowHint
            | Qt.WindowType.WindowTitleHint
        )
        self.setFixedWidth(400)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(12)

        top = QHBoxLayout()
        ico = QLabel()
        ico.setPixmap(make_icon("bolt", theme.accent, 22).pixmap(22, 22))
        top.addWidget(ico)
        title = plain_label(f"'{slot_label}' 작업공간으로 전환하는 중…", role="section")
        top.addWidget(title, 1)
        root.addLayout(top)

        self._step_label = plain_label("저장된 앱 창 상태를 확인하고 있습니다…", role="muted", word_wrap=True)
        root.addWidget(self._step_label)

        self._bar = QProgressBar()
        self._bar.setRange(0, 100)
        self._bar.setValue(8)
        self._bar.setFormat("%p%")
        root.addWidget(self._bar)

        row = QHBoxLayout()
        row.addStretch(1)
        self._cancel_btn = QPushButton("전환 중단 (Esc)")
        self._cancel_btn.clicked.connect(self._on_cancel)
        row.addWidget(self._cancel_btn)
        root.addLayout(row)

    def update_progress(self, percent: int, step_text: str) -> None:
        self._bar.setValue(max(0, min(100, percent)))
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
        self._step_label.setText("전환을 안전하게 중단하는 중…")
        self.cancel_requested.emit()


class EmptyStateCard(QFrame):
    """4) 빈 상태(온보딩): 한 줄 설명 + 바로 시작 CTA 버튼."""

    action_clicked = Signal()

    def __init__(
        self,
        title: str,
        description: str,
        action_label: str,
        theme: ThemeTokens,
        icon_name: str = "capture",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("InsetCard")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 24, 24, 24)
        layout.setSpacing(10)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)

        icon_box = QLabel()
        icon_box.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon_box.setFixedSize(48, 48)
        icon_box.setStyleSheet(
            f"background-color: {theme.accent_soft}; border-radius: 14px; border: 1px solid {theme.border};"
        )
        icon_box.setPixmap(make_icon(icon_name, theme.accent, 24).pixmap(24, 24))
        layout.addWidget(icon_box, 0, Qt.AlignmentFlag.AlignCenter)

        t_lbl = plain_label(title, role="section")
        t_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(t_lbl)

        d_lbl = plain_label(description, role="muted", word_wrap=True)
        d_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        d_lbl.setMaximumWidth(420)
        layout.addWidget(d_lbl)

        cta = QPushButton(action_label)
        cta.setProperty("variant", "primary")
        cta.setIcon(make_icon("plus", theme.accent_ink, 16))
        cta.clicked.connect(self.action_clicked.emit)
        layout.addWidget(cta, 0, Qt.AlignmentFlag.AlignCenter)


class ToastOverlay(QFrame):
    """5) 완료 알림: 작업 흐름을 방해하지 않는 가벼운 토스트 배너 (선택적 되돌리기 버튼 지원)."""

    def __init__(self, theme: ThemeTokens, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._theme = theme
        self._undo_cb: Callable[[], None] | None = None
        self.setObjectName("Card")
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(8)

        self._ico = QLabel()
        self._ico.setPixmap(make_icon("check", theme.success, 16).pixmap(16, 16))
        layout.addWidget(self._ico)

        self._text = plain_label("", word_wrap=True)
        self._text.setStyleSheet("font-size: 12px; font-weight: 600;")
        layout.addWidget(self._text, 1)

        self._undo_btn = QPushButton("되돌리기")
        self._undo_btn.setProperty("variant", "ghost")
        self._undo_btn.setStyleSheet(f"color: {theme.accent}; font-size: 12px; font-weight: 700; padding: 3px 8px;")
        self._undo_btn.clicked.connect(self._handle_undo)
        self._undo_btn.hide()
        layout.addWidget(self._undo_btn)

        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.timeout.connect(self._on_timeout)
        self.hide()

    def apply_theme(self, theme: ThemeTokens) -> None:
        self._theme = theme
        self._ico.setPixmap(make_icon("check", theme.success, 16).pixmap(16, 16))
        self._undo_btn.setStyleSheet(f"color: {theme.accent}; font-size: 12px; font-weight: 700; padding: 3px 8px;")

    def show_message(
        self,
        message: str,
        is_warning: bool = False,
        duration_ms: int = 3200,
        undo_callback: Callable[[], None] | None = None,
    ) -> None:
        ico_name = "warning" if is_warning else "check"
        ico_color = self._theme.warning if is_warning else self._theme.success
        self._ico.setPixmap(make_icon(ico_name, ico_color, 16).pixmap(16, 16))
        self._text.setText(message)
        self._undo_cb = undo_callback
        self._undo_btn.setVisible(undo_callback is not None)
        self.show()
        self._timer.start(max(duration_ms, 5000) if undo_callback is not None else duration_ms)

    def _handle_undo(self) -> None:
        cb = self._undo_cb
        self._undo_cb = None
        self._undo_btn.hide()
        self._timer.stop()
        if cb is not None:
            cb()

    def _on_timeout(self) -> None:
        self._undo_cb = None
        self._undo_btn.hide()
        self.hide()


class ExitPromoDialog(QDialog):
    """시작 또는 완전 종료 시 1회 노출되는 가벼운 OFFCUT 이미지 팝업."""

    def __init__(
        self,
        promo: PromoInfo,
        theme: ThemeTokens,
        on_snooze_today: Callable[[], None] | None = None,
        trigger: str = "on_exit",
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._promo = promo
        self._on_snooze_today = on_snooze_today
        is_start = trigger == PROMO_MODE_ON_START
        self.setWindowTitle("싹싹김치 창분할 시작 안내" if is_start else "싹싹김치 창분할 종료 안내")
        self.setModal(True)
        self.setMaximumWidth(500)

        root = QVBoxLayout(self)
        root.setContentsMargins(12, 10, 12, 12)
        root.setSpacing(10)

        badge_row = QHBoxLayout()
        badge = plain_label(FIXED_PROMO_BADGE, role="badge")
        badge_row.addWidget(badge)
        badge_row.addStretch(1)
        free_tag = plain_label("100% 무료 로컬 유틸리티", role="muted")
        badge_row.addWidget(free_tag)
        root.addLayout(badge_row)

        image = self._load_promo_image(is_start)
        if image.isNull():
            self._build_text_card(root, promo, theme)
        else:
            self._build_image_card(root, image)

        open_btn = QPushButton(promo.button or "OFFCUT 살펴보기")
        open_btn.setProperty("variant", "primary")
        open_btn.clicked.connect(self._open_promo)
        root.addWidget(open_btn, 0, Qt.AlignmentFlag.AlignLeft)

        bottom = QHBoxLayout()
        self._snooze_chk = QCheckBox("오늘 하루 보지 않기")
        bottom.addWidget(self._snooze_chk)
        bottom.addStretch(1)

        exit_btn = QPushButton("닫기" if is_start else "종료하기")
        exit_btn.setDefault(True)
        exit_btn.clicked.connect(self._finish)
        bottom.addWidget(exit_btn)
        root.addLayout(bottom)

    def _load_promo_image(self, is_start: bool) -> QPixmap:
        filename = PROMO_START_IMAGE if is_start else PROMO_EXIT_IMAGE
        return QPixmap(asset_path(filename))

    def _build_image_card(self, root: QVBoxLayout, image: QPixmap) -> None:
        screen = self.screen() or QGuiApplication.primaryScreen()
        available = screen.availableGeometry().size() if screen is not None else QSize(1280, 720)
        max_width = min(430, max(220, available.width() - 64))
        max_height = min(322, max(150, available.height() - 190))
        logical_size = image.size().scaled(QSize(max_width, max_height), Qt.KeepAspectRatio)

        dpr = screen.devicePixelRatio() if screen is not None else 1.0
        physical_width = min(image.width(), max(1, round(logical_size.width() * dpr)))
        shown = image.scaledToWidth(physical_width, Qt.SmoothTransformation)
        if logical_size.width() > 0:
            shown.setDevicePixelRatio(physical_width / logical_size.width())

        label = _ClickableLabel()
        label.setObjectName("AdImage")
        label.setPixmap(shown)
        label.setFixedSize(logical_size)
        alt = "광고: OFFCUT 사이트 열기"
        label.setAccessibleName(alt)
        label.setAccessibleDescription(alt)
        label.setToolTip(alt)
        label.setCursor(Qt.PointingHandCursor)
        label.clicked.connect(self._open_promo)
        root.addWidget(label, 0, Qt.AlignmentFlag.AlignHCenter)

    def _build_text_card(self, root: QVBoxLayout, promo: PromoInfo, theme: ThemeTokens) -> None:
        card = QFrame()
        card.setObjectName("InsetCard")
        cl = QVBoxLayout(card)
        cl.setContentsMargins(16, 16, 16, 16)
        cl.setSpacing(8)

        title = plain_label(promo.title)
        title.setStyleSheet(f"font-size: 17px; font-weight: 800; color: {theme.ink};")
        cl.addWidget(title)

        desc = plain_label(promo.desc, word_wrap=True)
        desc.setStyleSheet(f"font-size: 13px; color: {theme.ink_secondary}; line-height: 1.5;")
        cl.addWidget(desc)
        root.addWidget(card)

    def _open_promo(self) -> None:
        open_safe_external_url(DEFAULT_OFFCUT_URL)
        self._finish()

    def _finish(self) -> None:
        if self._snooze_chk.isChecked() and self._on_snooze_today:
            self._on_snooze_today()
        self.accept()


class UpdateDialog(QDialog):
    """공식 GitHub Releases 페이지로만 안내하는 수동 업데이트 창."""

    def __init__(
        self,
        decision: dict | object,
        current_version: str,
        theme: ThemeTokens,
        parent: QWidget | None = None,
        on_snooze: Callable[[], bool] | None = None,
        on_skip: Callable[[str], bool] | None = None,
        prefs: object | dict | None = None,
    ) -> None:
        super().__init__(parent)
        data = self._decision_dict(decision)
        self._on_snooze = on_snooze
        self._on_skip = on_skip
        kind = str(data.get("kind") or "error")
        latest = str(data.get("latest") or "")

        candidate_url = str(data.get("download_url") or data.get("manual_url") or LATEST_RELEASE_URL)
        self._url = candidate_url if is_allowed_release_url(candidate_url) else LATEST_RELEASE_URL
        self.setWindowTitle("업데이트 안내")
        self.setModal(True)
        self.setMinimumWidth(470)
        self.setMaximumWidth(560)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)

        title_text = {
            "new_version": "새 버전이 출시되었습니다",
            "force_update": "중요 업데이트 안내",
            "manual_update": "수동 확인이 필요한 업데이트",
            "killswitch": "사용 중지 안내",
        }.get(kind, "업데이트 확인")
        t_lbl = plain_label(title_text, role="title")
        root.addWidget(t_lbl)

        ver_lbl = plain_label(
            f"현재 버전 v{current_version}" + (f"  →  최신 버전 v{latest}" if latest else ""),
            role="badge",
        )
        root.addWidget(ver_lbl, 0, Qt.AlignmentFlag.AlignLeft)

        notice = format_update_notice(current_version, data, prefs=prefs)
        msg_lbl = plain_label(notice or str(data.get("message") or "업데이트 정보를 확인하지 못했습니다."), word_wrap=True)
        msg_lbl.setStyleSheet("font-size: 13px;")
        root.addWidget(msg_lbl)

        note = plain_label(
            "이 앱은 업데이트 파일을 자동으로 덮어쓰지 않습니다. 공식 GitHub 릴리스 페이지에서 직접 내려받아 설치해 주세요.",
            role="muted",
            word_wrap=True,
        )
        root.addWidget(note)

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addStretch(1)
        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.reject)
        row.addWidget(close_btn)

        if kind in ("new_version", "manual_update") and not bool(data.get("required", False)):
            snooze_btn = QPushButton("7일 동안 안 보기")
            snooze_btn.clicked.connect(self._handle_snooze)
            row.addWidget(snooze_btn)
            if kind == "new_version" and latest:
                skip_btn = QPushButton("이 버전 건너뛰기")
                skip_btn.clicked.connect(lambda: self._handle_skip(latest))
                row.addWidget(skip_btn)

        if kind in ("new_version", "force_update", "manual_update", "killswitch"):
            dl_btn = QPushButton("GitHub 릴리스 페이지 열기")
            dl_btn.setProperty("variant", "primary")
            dl_btn.clicked.connect(self._open_releases)
            row.addWidget(dl_btn)

        root.addLayout(row)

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

    def _handle_snooze(self) -> None:
        if self._on_snooze is None or self._on_snooze():
            self.accept()

    def _handle_skip(self, version: str) -> None:
        if self._on_skip is None or self._on_skip(version):
            self.accept()

    def _open_releases(self) -> None:
        open_safe_external_url(self._url or RELEASES_URL)
        self.accept()
