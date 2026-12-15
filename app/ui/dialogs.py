"""5대 필수 UI 상태창(확인·실패·로딩/진행·빈 상태·완료 토스트) 및 OFFCUT 1회 팝업 / 업데이트 안내창."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QDesktopServices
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

from app import RELEASES_URL
from app.models import PROMO_MODE_ON_START
from app.promo import FIXED_PROMO_BADGE, PromoInfo
from app.storage import is_safe_https_url
from app.switcher import SwitchIssue
from app.ui.icons import make_icon
from app.ui.theme import ThemeTokens, plain_label
from app.updater import UpdateDecision


def open_safe_external_url(url: str) -> bool:
    """https:// 프로토콜을 검증한 뒤에만 외부 브라우저를 연다."""
    if not is_safe_https_url(url):
        return False
    return QDesktopServices.openUrl(QUrl(url))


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
    ) -> None:
        super().__init__(parent)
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
    """시작 또는 완전 종료 시 1회 노출되는 가벼운 OFFCUT 안내 팝업 (배지 '추천 도구 · AD' 고정)."""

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
        self.setFixedWidth(430)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(14)

        badge_row = QHBoxLayout()
        # B3: 원격 subtitle 무시, 항상 '추천 도구 · AD' 고정
        badge = plain_label(FIXED_PROMO_BADGE, role="badge")
        badge_row.addWidget(badge)
        badge_row.addStretch(1)
        free_tag = plain_label("100% 무료 로컬 유틸리티", role="muted")
        badge_row.addWidget(free_tag)
        root.addLayout(badge_row)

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

        open_btn = QPushButton(promo.button or "OFFCUT 살펴보기")
        open_btn.setProperty("variant", "primary")
        open_btn.clicked.connect(self._open_promo)
        cl.addWidget(open_btn, 0, Qt.AlignmentFlag.AlignLeft)
        root.addWidget(card)

        bottom = QHBoxLayout()
        self._snooze_chk = QCheckBox("오늘 하루 보지 않기")
        bottom.addWidget(self._snooze_chk)
        bottom.addStretch(1)

        exit_btn = QPushButton("닫기" if is_start else "종료하기")
        exit_btn.setDefault(True)
        exit_btn.clicked.connect(self._finish)
        bottom.addWidget(exit_btn)
        root.addLayout(bottom)

    def _open_promo(self) -> None:
        open_safe_external_url(self._promo.url)
        self._finish()

    def _finish(self) -> None:
        if self._snooze_chk.isChecked() and self._on_snooze_today:
            self._on_snooze_today()
        self.accept()


class UpdateDialog(QDialog):
    """미서명 환경에서도 안전하게 공식 GitHub Releases 페이지로 안내하는 업데이트 창."""

    def __init__(
        self,
        decision: UpdateDecision,
        current_version: str,
        theme: ThemeTokens,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self._url = decision.download_url or RELEASES_URL
        self.setWindowTitle("업데이트 안내")
        self.setModal(True)
        self.setMinimumWidth(430)

        root = QVBoxLayout(self)
        root.setContentsMargins(22, 20, 22, 18)
        root.setSpacing(12)

        title_text = (
            "새 버전이 출시되었습니다"
            if decision.kind in ("new_version", "force_update")
            else ("사용 중지 안내" if decision.kind == "killswitch" else "업데이트 확인")
        )
        t_lbl = plain_label(title_text, role="title")
        root.addWidget(t_lbl)

        ver_lbl = plain_label(
            f"현재 버전 v{current_version}"
            + (f"  →  최신 버전 v{decision.latest}" if decision.latest else ""),
            role="badge",
        )
        root.addWidget(ver_lbl, 0, Qt.AlignmentFlag.AlignLeft)

        msg_lbl = plain_label(decision.message, word_wrap=True)
        msg_lbl.setStyleSheet("font-size: 13px;")
        root.addWidget(msg_lbl)

        if decision.release_notes and decision.kind != "error":
            notes = plain_label(f"변경 사항: {decision.release_notes}", role="muted", word_wrap=True)
            root.addWidget(notes)

        note = plain_label(
            "안전한 배포를 위해 앱 내부 자동 덮어쓰기 대신 공식 GitHub 릴리스 페이지에서 설치 파일을 내려받도록 안내합니다.",
            role="muted",
            word_wrap=True,
        )
        root.addWidget(note)

        row = QHBoxLayout()
        row.addStretch(1)
        close_btn = QPushButton("닫기")
        close_btn.clicked.connect(self.reject)
        row.addWidget(close_btn)

        if decision.kind in ("new_version", "force_update", "killswitch"):
            dl_btn = QPushButton("GitHub 릴리스 페이지 열기")
            dl_btn.setProperty("variant", "primary")
            dl_btn.clicked.connect(self._open_releases)
            row.addWidget(dl_btn)

        root.addLayout(row)

    def _open_releases(self) -> None:
        open_safe_external_url(self._url)
        self.accept()
