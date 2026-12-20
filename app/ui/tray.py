"""시스템 트레이 아이콘 및 빠른 전환 메뉴."""

from __future__ import annotations

from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QAction
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from app import APP_NAME
from app.models import AppConfig
from app.ui.icons import make_app_icon


class TrayController(QObject):
    """시스템 트레이 상주 컨트롤러."""

    toggle_pad_requested = Signal()
    reset_pad_position_requested = Signal()
    open_settings_requested = Signal()
    switch_slot_requested = Signal(int)
    toggle_snap_requested = Signal(bool)
    quit_requested = Signal()
    update_requested = Signal()  # 메뉴의 '새 버전으로 업데이트' 또는 업데이트 말풍선을 눌렀을 때

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(make_app_icon(), self)
        self._tray.setToolTip(APP_NAME)
        self._menu = QMenu()
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)
        self._tray.messageClicked.connect(self._on_message_clicked)
        self._update_version = ""  # 새 버전이 알려져 있으면 메뉴에 항목을 남긴다
        self._update_in_app = True
        self._last_balloon_is_update = False
        self._last_config: AppConfig | None = None
        self._last_topology = ""

    def show(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def set_update_available(self, version: str, in_app: bool = True) -> None:
        """새 버전 번호를 알려 주면 트레이 메뉴 맨 위에 '새 버전으로 업데이트' 를 둔다(빈 문자열이면 뺀다).

        앱 안에서 바꿀 수 없는 설치(무설치판 등)에서는 눌러서 하는 일이 다운로드 페이지 열기이므로 이름도 그렇게 쓴다."""
        self._update_version = version
        self._update_in_app = in_app
        if self._last_config is not None:
            self.rebuild_menu(self._last_config, self._last_topology)

    def show_balloon(self, title: str, message: str, is_warning: bool = False, is_update: bool = False) -> None:
        self._last_balloon_is_update = is_update
        if QSystemTrayIcon.isSystemTrayAvailable() and self._tray.isVisible():
            # 알림에도 Windows 기본 그림 대신 앱 아이콘을 쓴다
            self._tray.showMessage(title, message, make_app_icon(), 3500)

    def rebuild_menu(self, config: AppConfig, topology_key: str) -> None:
        self._menu.clear()
        self._last_config, self._last_topology = config, topology_key

        if self._update_version:
            label = "새 버전으로 업데이트" if self._update_in_app else "새 버전 받기"
            act_update = QAction(f"{label} (v{self._update_version})", self._menu)
            act_update.triggered.connect(self.update_requested.emit)
            self._menu.addAction(act_update)
            self._menu.addSeparator()

        act_pad = QAction("패드 열기 / 숨기기", self._menu)
        act_pad.triggered.connect(self.toggle_pad_requested.emit)
        self._menu.addAction(act_pad)

        act_reset_pos = QAction("패드 위치 초기화", self._menu)
        act_reset_pos.triggered.connect(self.reset_pad_position_requested.emit)
        self._menu.addAction(act_reset_pos)

        act_settings = QAction("작업공간과 설정", self._menu)
        act_settings.triggered.connect(self.open_settings_requested.emit)
        self._menu.addAction(act_settings)

        self._menu.addSeparator()

        quick_menu = QMenu("작업공간 전환", self._menu)
        for slot in config.slots:
            count = slot.active_rule_count(topology_key)
            name = slot.name or (f"작업공간 {slot.slot_id}" if count > 0 else "빈 공간")
            suffix = f" (앱 {count}개)" if count > 0 else ""
            act = QAction(f"{slot.slot_id}  {name}{suffix}", quick_menu)
            act.setEnabled(count > 0)
            sid = slot.slot_id
            act.triggered.connect(lambda _checked=False, s=sid: self.switch_slot_requested.emit(s))
            quick_menu.addAction(act)
        self._menu.addMenu(quick_menu)

        act_snap = QAction("자석 스냅 (Shift를 누르고 끌기)", self._menu)
        act_snap.setCheckable(True)
        act_snap.setChecked(config.snap_enabled)
        act_snap.triggered.connect(self.toggle_snap_requested.emit)
        self._menu.addAction(act_snap)

        self._menu.addSeparator()

        act_quit = QAction("완전 종료", self._menu)
        act_quit.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(act_quit)

    def _on_message_clicked(self) -> None:
        # 가장 최근에 띄운 말풍선이 업데이트 안내일 때만 업데이트 창을 연다
        if self._last_balloon_is_update:
            self._last_balloon_is_update = False
            self.update_requested.emit()

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_pad_requested.emit()
