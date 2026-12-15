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

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._tray = QSystemTrayIcon(make_app_icon(64), self)
        self._tray.setToolTip(f"{APP_NAME} — 작업공간 즉시 전환")
        self._menu = QMenu()
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_activated)

    def show(self) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable():
            self._tray.show()

    def hide(self) -> None:
        self._tray.hide()

    def show_balloon(self, title: str, message: str, is_warning: bool = False) -> None:
        if QSystemTrayIcon.isSystemTrayAvailable() and self._tray.isVisible():
            icon = (
                QSystemTrayIcon.MessageIcon.Warning
                if is_warning
                else QSystemTrayIcon.MessageIcon.Information
            )
            self._tray.showMessage(title, message, icon, 3500)

    def rebuild_menu(self, config: AppConfig, topology_key: str) -> None:
        self._menu.clear()

        act_pad = QAction("가상 패드 열기 / 숨기기", self._menu)
        act_pad.triggered.connect(self.toggle_pad_requested.emit)
        self._menu.addAction(act_pad)

        act_reset_pos = QAction("가상 패드 위치 초기화", self._menu)
        act_reset_pos.triggered.connect(self.reset_pad_position_requested.emit)
        self._menu.addAction(act_reset_pos)

        act_settings = QAction("설정 및 작업공간 관리…", self._menu)
        act_settings.triggered.connect(self.open_settings_requested.emit)
        self._menu.addAction(act_settings)

        self._menu.addSeparator()

        quick_menu = QMenu("빠른 작업공간 전환 (1~9)", self._menu)
        for slot in config.slots:
            count = slot.active_rule_count(topology_key)
            name = slot.name or f"빈 슬롯 {slot.slot_id}"
            suffix = f" (앱 {count}개)" if count > 0 else " (비어 있음)"
            act = QAction(f"{slot.slot_id}. {name}{suffix}", quick_menu)
            act.setEnabled(count > 0)
            sid = slot.slot_id
            act.triggered.connect(lambda _checked=False, s=sid: self.switch_slot_requested.emit(s))
            quick_menu.addAction(act)
        self._menu.addMenu(quick_menu)

        act_snap = QAction("자석 스냅 (Shift + 드래그)", self._menu)
        act_snap.setCheckable(True)
        act_snap.setChecked(config.snap_enabled)
        act_snap.triggered.connect(self.toggle_snap_requested.emit)
        self._menu.addAction(act_snap)

        self._menu.addSeparator()

        act_quit = QAction("완전 종료", self._menu)
        act_quit.triggered.connect(self.quit_requested.emit)
        self._menu.addAction(act_quit)

    def _on_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.DoubleClick,
        ):
            self.toggle_pad_requested.emit()
