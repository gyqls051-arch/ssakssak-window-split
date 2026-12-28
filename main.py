"""싹싹김치 창분할 (SsakKimchi Window Split) — 메인 진입점 및 컨트롤러."""

from __future__ import annotations

import copy
import os
import sys
import threading
import time
from pathlib import Path

from PySide6.QtCore import QObject, QPoint, QRect, QTimer, Qt, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QDialog

from app import APP_NAME, APP_USER_MODEL_ID, APP_VERSION, IPC_SERVER_NAME, MUTEX_NAME, RELEASES_URL, VERSION_INFO_URL
from app import publisher_update as pu
from app import update_product
from app.autostart import set_autostart_enabled
from app.hotkeys import GlobalHotkeyManager
from app.matcher import is_protected_window
from app.models import (
    PAD_DEFAULT_WIDTH,
    PAD_LAYOUT_GRID,
    PAD_LAYOUT_STRIP,
    PAD_STRIP_WIDTH,
    PAD_STRIP_HEIGHT,
    PAD_DEFAULT_HEIGHT,
    PAD_MODE_PINNED,
    PAD_MODE_POPUP,
    PROMO_MODE_ON_EXIT,
    AppConfig,
    LiveWindow,
    WorkspaceSlot,
)
from app.monitor import monitor_signature, topology_key
from app.promo import should_show_promo, today_iso
from app.snap import AutoPlaceWatcher, MagneticSnapController
from app.storage import default_config_dir, load_config, save_config
from app.switcher import SwitchIssue, SwitchReport, SwitchWorker, WorkspaceSwitcher
from app.ui.capture_dialog import CaptureDialog
from app.ui.dialogs import (
    ConfirmDialog,
    ErrorReportDialog,
    ExitPromoDialog,
    SwitchProgressDialog,
    UpdateDialog,
    open_safe_external_url,
)
from app.ui.icons import make_app_icon
from app.ui.pad import VirtualPadWindow
from app.ui.settings import SettingsWindow
from app.ui.snap_overlay import SnapOverlayWindow
from app.ui.widgets import TextPromptDialog
from app.update_flow import UpdateFlow, default_updater, in_app_update_available, update_cache_dir
from app.ui.theme import asset_path, build_stylesheet, get_theme, init_app_font
from app.ui.tray import TrayController
from app.win32_api import NamedMutex, Win32Backend, set_app_user_model_id, set_dpi_awareness_v2
from ssak_update import (
    check_for_update,
    load_alert_prefs,
    set_auto_check_enabled,
    should_show_update_alert,
    skip_update_version as skip_update_version_file,
    snooze_update_alerts as snooze_update_alerts_file,
)


class _AsyncBridge(QObject):
    """백그라운드 스레드 결과를 Qt 메인 스레드로 안전하게 마샬링."""

    update_ready = Signal(object, bool, bool, bool)  # (result dict, manual, safety_only, scheduled)
    signed_probed = Signal(str, str)  # (새 버전, 앱 안 업데이트를 쓸 수 있는지 본 결과 코드: 'ok' 또는 이유)


def _notify_running_instance() -> bool:
    sock = QLocalSocket()
    sock.connectToServer(IPC_SERVER_NAME)
    if sock.waitForConnected(600):
        try:
            sock.write(b"show_pad")
            sock.flush()
            sock.waitForBytesWritten(600)
        finally:
            sock.disconnectFromServer()
        return True
    return False


def _is_rect_visible_on_screens(rect: QRect, screens) -> bool:
    """창 사각형이 현재 연결된 모니터 중 하나와 최소 40×40px 이상 겹치는지 확인한다."""
    for scr in screens:
        avail = scr.availableGeometry()
        inter = rect.intersected(avail)
        if inter.width() >= 40 and inter.height() >= 40:
            return True
    return False


def _run_self_check() -> int:
    """CI/패키징 검증용 헤드리스 자가 점검 (창 이동·전역 단축키 등록 없음)."""
    for fname in (
        "PretendardVariable.ttf", "app_icon.ico", "character.png", "popup_exit.png",
        "check_white.svg", "check_dark.svg", "chevron_down_dark.svg", "chevron_down_light.svg",
    ):
        p = asset_path(fname)
        if not os.path.isfile(p):
            sys.stderr.write(f"Missing asset: {p}\n")
            return 2
    cfg = AppConfig()
    cfg.ensure_nine_slots()
    rt = AppConfig.from_dict(cfg.to_dict())
    if len(rt.slots) != 9:
        sys.stderr.write("Config slot roundtrip failed\n")
        return 3
    try:  # 앱 안 업데이트의 서명 확인 부품이 이 빌드에 실제로 들어 있고 동작하는지 (설치 직후 검사에서도 쓰인다)
        from cryptography.exceptions import InvalidSignature
        from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

        probe_key = Ed25519PrivateKey.generate()
        probe_sig = probe_key.sign(b"ssak")
        probe_key.public_key().verify(probe_sig, b"ssak")
        try:
            probe_key.public_key().verify(probe_sig, b"ssaK")
        except InvalidSignature:
            pass
        else:
            sys.stderr.write("Signature check accepted a wrong message\n")
            return 5
    except Exception as exc:  # noqa: BLE001
        sys.stderr.write(f"Signature library missing or broken: {exc}\n")
        return 5
    for name, files in (
        ("light", ("check_white.svg", "chevron_down_light.svg")),
        ("dark", ("check_dark.svg", "chevron_down_dark.svg")),
    ):
        qss = build_stylesheet(get_theme(name))
        if any(f not in qss for f in files):
            sys.stderr.write("Stylesheet missing SVG indicators\n")
            return 4
    return 0


# 창 위치·크기·접힘처럼 '지금 화면의 사실'인 값. 저장에 실패해도 되돌리지 않는다(되돌리면 화면과 설정이 어긋난다).
# 다음 저장이 성공할 때 같이 기록되고, 저장이 막혀 있으면 이번 실행에만 적용된다.
_SESSION_ONLY_FIELDS = (
    "pad_position", "pad_size", "pad_collapsed", "pad_mini_position", "settings_geometry", "settings_page",
)

SAVE_LOCKED_NOTICE = (
    "설정 파일을 안전하게 읽지 못해(깨졌거나 다른 프로그램이 쓰는 중) 원본을 지키려고 저장을 막아 두었습니다. "
    "그래서 이번 변경은 적용하지 않고 되돌렸습니다. 창 위치와 접기는 이번 실행에만 적용됩니다. "
    "설정 폴더에 접근할 수 있게 복구한 뒤 앱을 다시 실행하면 저장할 수 있습니다."
)


UPDATE_RECHECK_SECONDS = 24 * 3600  # 켜 둔 채로 새 버전을 다시 확인하는 간격
SIGNED_RESULT_SECONDS = {True: 3600, False: 600}  # 서명 목록 확인 결과를 기억하는 시간(쓸 수 없다는 결과는 짧게)


class SsakWindowSplitController(QObject):
    """앱 전체 생명주기·UI·전환·단축키·자석 스냅·트레이 조율 컨트롤러."""

    def __init__(self, qt_app: QApplication, start_minimized: bool = False) -> None:
        super().__init__()
        self._app = qt_app
        self._start_minimized = start_minimized
        self._backend = Win32Backend()
        self._switcher = WorkspaceSwitcher(self._backend)
        self._bridge = _AsyncBridge(self)
        self._bridge.update_ready.connect(
            lambda result, manual, safety_only, scheduled: self._on_update_result(
                result, manual, safety_only, scheduled=scheduled
            )
        )
        self._bridge.signed_probed.connect(self._on_signed_probed)

        # 설정 로드 (일시 잠금 시 덮어쓰기 방지, 손상 시 백업 성공 후에만 복구)
        load_res = load_config()
        self._config = load_res.config
        self._save_locked = load_res.save_locked
        # 파일에 쓰기까지 성공해 '확정된' 설정. 쓰기에 실패하면 메모리를 여기로 되돌린다 (타이머 등이 미확정 변경을 쓰지 못하게)
        self._committed = copy.deepcopy(self._config)
        self._ready = False
        self._auto_fail_key: tuple | None = None  # 자동 저장이 마지막으로 알린 실패 (같은 실패가 이어지면 조용히)
        self._auto_pending = False
        self._read_locked_detail = load_res.error_detail if load_res.read_locked else ""
        self._recovered_notice = load_res.backup_path if load_res.recovered_from_corrupt else ""
        self._partial_notice = load_res.backup_path if load_res.partially_recovered else ""
        self._update_prefs_path = default_config_dir() / "update_prefs.json"
        self._update_prefs = load_alert_prefs(self._update_prefs_path)
        self._unfinished_update = ""  # 끝나지 않은 앱 안 업데이트의 버전(받아 둔 설치 파일로 다시 설치할 수 있다)
        self._update_flow_hold = None  # 다시 설치하기로 연 설치 파일의 쓰기 잠금을 앱이 끝날 때까지 쥐는 자리
        self._update_flow: UpdateFlow | None = None  # 앱 안 업데이트(설치판 + 공개키가 있을 때만 만든다)
        # 새 버전 → (서명된 목록이 그 버전을 가리키는지, 본 시각). True 면 앱 안 업데이트, False 면 처음부터 다운로드 페이지 열기.
        # 결과는 오래 기억하지 않는다(SIGNED_RESULT_SECONDS): 서명 목록이 조금 늦게 올라오는 정상 배포 순서를 막지 않게.
        self._signed_ok: dict[str, tuple[bool, float]] = {}
        self._probing: dict[str, list] = {}  # 확인 중인 버전 → 끝나면 이어서 할 일
        self._pending_update: dict | None = None  # 새 버전이 알려져 있으면 그 확인 결과(트레이 메뉴 항목·말풍선용)
        self._announced_version = ""  # 이번 실행에서 이미 알린 새 버전(하루 한 번 확인이 같은 알림을 되풀이하지 않게)
        self._last_auto_check = time.time()

        self._theme = get_theme(self._config.theme)
        init_app_font(self._app)
        self._app.setStyleSheet(build_stylesheet(self._theme))

        self._monitors = self._backend.enumerate_monitors()
        self._topo = topology_key(self._monitors)
        self._active_slot_id = 0
        self._active_worker: SwitchWorker | None = None
        self._progress_dialog: SwitchProgressDialog | None = None
        self._capture_dialog: CaptureDialog | None = None
        self._active_modal: QDialog | None = None
        self._quitting = False
        self._save_error_open = False

        # UI 구성
        self._pad = VirtualPadWindow(self._config, self._theme, self._topo)
        if self._config.pad_position:
            self._pad.move(self._config.pad_position[0], self._config.pad_position[1])
        if self._config.pad_collapsed:  # 접어 둔 채로 껐으면 접힌 채로 (같은 가장자리 자리에서) 다시 켠다
            mini = self._config.pad_mini_position
            self._pad.collapse(QPoint(mini[0], mini[1]) if mini else None, notify=False)
        self._ensure_pad_on_screen()

        self._settings: SettingsWindow | None = None  # 처음 열 때 만든다
        self._snap_overlay = SnapOverlayWindow(self._theme)
        self._tray = TrayController(self)

        # 시스템 서비스 구성
        self._hotkeys = GlobalHotkeyManager(self)
        self._hotkeys.install_filter(self._app)
        self._snap = MagneticSnapController(self._backend, lambda: self._config, self)
        self._auto_place = AutoPlaceWatcher(
            self._backend,
            lambda: self._config,
            self,
            stability_sec=0.8,
        )

        # 단일 인스턴스 IPC 서버
        QLocalServer.removeServer(IPC_SERVER_NAME)
        self._ipc = QLocalServer(self)
        self._ipc.listen(IPC_SERVER_NAME)
        self._ipc.newConnection.connect(self._on_ipc_message)

        self._screens_timer = QTimer(self)
        self._screens_timer.setSingleShot(True)
        self._screens_timer.setInterval(150)
        self._screens_timer.timeout.connect(self._apply_screen_change)

        # 오래 켜 둔 사람도 새 버전을 알 수 있게 하루에 한 번만 조용히 다시 확인한다(1시간마다 경과만 본다)
        self._daily_timer = QTimer(self)
        self._daily_timer.setInterval(3600 * 1000)
        self._daily_timer.timeout.connect(self._daily_update_tick)

        self._wire_signals()
        self._ready = True

    def _wire_signals(self) -> None:
        # 가상 패드
        self._pad.slot_switch_requested.connect(self.switch_slot)
        self._pad.slot_capture_requested.connect(self.open_capture_dialog)
        self._pad.slot_edit_requested.connect(self._open_settings_on_slot)
        self._pad.slot_clear_requested.connect(self._confirm_clear_slot)
        self._pad.slot_rename_requested.connect(self._rename_slot)
        self._pad.batch_finished.connect(self._flush_auto_save)
        self._pad.quit_requested.connect(self.quit_from_pad)
        self._pad.collapsed_changed.connect(self._save_pad_collapsed)
        self._pad.mini_position_changed.connect(self._save_pad_mini_position)
        self._pad.open_settings_requested.connect(self.open_settings)
        self._pad.toggle_layout_requested.connect(self._toggle_pad_layout)
        self._pad.toggle_mode_requested.connect(self._toggle_pad_mode)
        self._pad.hide_requested.connect(self._hide_pad_to_tray)
        self._pad.position_changed.connect(self._save_pad_position)
        self._pad.size_changed.connect(self._save_pad_size)

        # 트레이
        self._tray.toggle_pad_requested.connect(self.toggle_pad)
        self._tray.reset_pad_position_requested.connect(self.reset_pad_position)
        self._tray.open_settings_requested.connect(self.open_settings)
        self._tray.switch_slot_requested.connect(self.switch_slot)
        self._tray.toggle_snap_requested.connect(self._toggle_snap_from_tray)
        self._tray.quit_requested.connect(self.request_quit)
        self._tray.update_requested.connect(self.show_pending_update)

        # 전역 단축키
        self._hotkeys.slot_triggered.connect(self.switch_slot)
        self._hotkeys.popup_triggered.connect(self.toggle_pad)

        # 자석 스냅 & 자동 배치
        self._snap.overlay_update.connect(self._snap_overlay.set_state)
        self._snap.overlay_hide.connect(self._snap_overlay.hide)
        self._snap.snapped_toast.connect(self._notify_toast)
        self._auto_place.auto_placed_toast.connect(self._notify_toast)

        # M17: 모니터 분리 시 화면 밖에 남은 패드를 주 모니터로 복귀
        self._app.screenRemoved.connect(self._on_screens_changed)
        self._app.screenAdded.connect(self._watch_screen)
        self._app.primaryScreenChanged.connect(self._on_screens_changed)
        for screen in self._app.screens():
            self._watch_screen(screen, changed=False)
        self._app.aboutToQuit.connect(self.cleanup_resources)

    def _ensure_settings(self) -> SettingsWindow:
        """설정 창은 처음 열 때 만든다. 패드만 쓰는 동안에는 메모리를 쓰지 않는다."""
        if self._settings is not None:
            return self._settings
        win = SettingsWindow(self._config, self._monitors, self._theme)
        win.set_update_auto_check_enabled(self._update_prefs.auto_check_enabled)
        win.windows_provider = lambda: self._app_windows(False)
        win.config_changed.connect(self._persist_and_refresh)
        win.pad_layout_changed.connect(self._apply_pad_layout)
        # 창 위치·크기 저장은 화면을 다시 그리지 않는다 (입력 중인 글자가 지워지지 않게)
        win.window_state_changed.connect(self._safe_save_config)
        win.topology_check = self._settings_topology_current
        win.capture_slot_requested.connect(self.open_capture_dialog)
        win.slot_clear_requested.connect(self._confirm_clear_slot)
        win.switch_slot_requested.connect(self.switch_slot)
        win.hotkeys_reload_requested.connect(lambda: self._reload_hotkeys(silent=False))
        win.theme_changed.connect(self._apply_theme)
        win.autostart_toggled.connect(self._handle_autostart_toggle)
        win.check_update_requested.connect(lambda: self._check_update(manual=True))
        win.update_auto_check_toggled.connect(self._handle_update_auto_toggle)
        win.open_pad_requested.connect(self.show_pad)
        self._settings = win
        return win

    def _settings_visible(self) -> bool:
        return self._settings is not None and self._settings.isVisible()

    def _app_windows(self, include_tools: bool) -> list[LiveWindow]:
        own_pid = self._backend.get_own_pid()
        return [
            w
            for w in self._backend.enumerate_windows(include_tool_windows=include_tools)
            if not is_protected_window(w, own_pid)
        ]

    def start(self) -> None:
        self._tray.show()
        self._tray.rebuild_menu(self._config, self._topo)
        self._reload_hotkeys(silent=True)
        self._snap.start()
        self._auto_place.start()

        self._check_update(manual=False, safety_only=not self._update_prefs.auto_check_enabled)
        self._daily_timer.start()

        if not self._start_minimized:
            self.show_pad(expand=False)
        self._announce_update_outcome()

        if self._read_locked_detail:
            self._notify_toast(
                "기존 설정 파일을 일시적으로 읽지 못해 덮어쓰기 보호 모드(저장 잠금)로 시작했습니다.",
                is_warning=True,
            )
        elif self._recovered_notice:
            self._notify_toast(
                "손상된 이전 설정을 백업(.bak)하고 기본 설정으로 안전 복구했습니다.",
                is_warning=True,
            )
        elif self._partial_notice:
            self._notify_toast(
                "설정 일부가 깨져 있어 원본을 백업(.bak)하고 읽을 수 있는 작업공간은 모두 살렸습니다.",
                is_warning=True,
            )
        elif self._save_locked:
            self._notify_toast(SAVE_LOCKED_NOTICE, is_warning=True)

    def _on_ipc_message(self) -> None:
        conn = self._ipc.nextPendingConnection()
        if conn is not None:
            conn.waitForReadyRead(300)
            conn.disconnectFromServer()
        self.show_pad()

    def _watch_screen(self, screen, changed: bool = True) -> None:
        """모니터가 꽂히거나 해상도·배율·작업 영역(작업 표시줄)이 바뀌면 화면 구성을 다시 읽는다."""
        for signal in (screen.availableGeometryChanged, screen.geometryChanged):
            signal.connect(self._on_screens_changed)
        if changed:
            self._on_screens_changed()

    def _on_screens_changed(self, *_args) -> None:
        # 연달아 오는 신호를 한 번으로 모은다
        if not self._screens_timer.isActive():
            self._screens_timer.start()

    def _apply_screen_change(self) -> None:
        if self._quitting:  # 종료 중에는 이미 지워진 창을 건드리지 않는다
            return
        self._refresh_monitors()
        if self._ensure_pad_on_screen():
            self._safe_save_config()
        self._refresh_views()  # 패드·트레이뿐 아니라 열려 있는 설정 창도 새 모니터 구성으로 다시 그린다

    def _ensure_pad_on_screen(self, force_center: bool = False) -> bool:
        """M17: 패드가 어느 화면에도 걸치지 않으면 주 모니터 안으로 안전하게 이동한다."""
        screens = QGuiApplication.screens()
        if not screens:
            return False
        if self._pad.is_collapsed():
            if force_center:  # '패드 위치 초기화': 접힌 패드도 펼쳐서 중앙으로 데려온다
                self._pad.expand()
            else:
                moved = self._pad.ensure_chip_visible()
                if moved is not None:
                    self._config.pad_mini_position = [moved.x(), moved.y()]
                return moved is not None
        if self._pad.needs_fit():
            # 작은 화면·큰 배율에서 머리줄의 단추가 화면 밖으로 나가지 않게 이번 화면에만 맞춘다(저장된 크기는 그대로)
            self._pad.fit_on_screen()
        pad_rect = self._pad.frameGeometry()
        if not force_center and _is_rect_visible_on_screens(pad_rect, screens):
            return False

        primary = QGuiApplication.primaryScreen() or screens[0]
        avail = primary.availableGeometry()
        w = max(160, pad_rect.width())
        h = max(120, pad_rect.height())
        nx = avail.left() + max(16, (avail.width() - w) // 2)
        ny = avail.top() + max(16, (avail.height() - h) // 2)
        self._pad.move(nx, ny)
        self._config.pad_position = [nx, ny]
        return True

    def reset_pad_position(self) -> None:
        self._ensure_pad_on_screen(force_center=True)
        self._safe_save_config()
        self.show_pad()
        self._notify_toast("패드를 주 모니터 중앙으로 이동했습니다.")

    def show_pad(self, expand: bool = True) -> None:
        self._refresh_monitors()
        if self._ensure_pad_on_screen():
            self._safe_save_config()
        if self._pad.isMinimized():
            self._pad.showNormal()
        if self._pad.is_collapsed() and expand:
            self._pad.expand()
        self._pad.show()
        self._pad.raise_()
        self._pad.activateWindow()

    def toggle_pad(self) -> None:
        if self._pad.isVisible() and self._pad.is_collapsed():
            self._pad.expand()  # 접어 둔 패드는 단축키·트레이로도 펼친다
            self._pad.raise_()
            self._pad.activateWindow()
        elif self._pad.isVisible() and not self._pad.isMinimized():
            self._pad.hide()
        else:
            self.show_pad()

    def _hide_pad_to_tray(self) -> None:
        self._pad.hide()
        if not self._config.close_to_tray_noticed:
            self._config.close_to_tray_noticed = True
            self._safe_save_config()
            hk = self._config.popup_hotkey or "트레이 아이콘"
            self._tray.show_balloon(
                APP_NAME,
                f"트레이에서 계속 실행 중입니다. {hk} 또는 트레이 아이콘으로 다시 열 수 있습니다.",
            )

    def open_settings(self) -> None:
        self._refresh_monitors()
        win = self._ensure_settings()
        win.refresh_all(self._config, self._monitors, self._theme)
        if win.isMinimized():
            win.showNormal()
        win.show()
        win.raise_()
        win.activateWindow()

    def _open_settings_on_slot(self, slot_id: int) -> None:
        self.open_settings()
        self._settings.select_page(0)
        self._settings.select_slot(slot_id)

    def open_capture_dialog(self, slot_id: int = 1) -> None:
        # m3: 모달 중복 열림 방지 — 이미 열려 있으면 기존 창을 앞으로 올림
        if self._capture_dialog is not None and self._capture_dialog.isVisible():
            self._capture_dialog.raise_()
            self._capture_dialog.activateWindow()
            return

        self._refresh_monitors()
        own_pid = self._backend.get_own_pid()
        modal_parent = self._settings if self._settings_visible() else self._pad
        dlg = CaptureDialog(
            config=self._config,
            monitors=self._monitors,
            windows_provider=self._app_windows,
            theme=self._theme,
            initial_slot_id=slot_id,
            own_pid=own_pid,
            parent=modal_parent,
        )
        self._capture_dialog = dlg
        pad_modal_guard = modal_parent is self._pad
        if pad_modal_guard:
            self._pad.set_modal_child_open(True)
        try:
            if dlg.exec() == QDialog.DialogCode.Accepted:
                # 저장 창을 여는 동안 모니터를 뺐다 꽂았다면, 화면 구성이 달라진 채 이 배치를 다른 구성 칸에
                # 덮어쓰지 않도록 저장을 멈추고 다시 고르게 한다 (확인창은 처음 구성 기준이었다)
                self._refresh_monitors()
                if self._topo != dlg.topology:
                    self._pad.refresh(self._config, self._theme, self._topo, self._active_slot_id)
                    self._notify_toast(
                        f"저장하는 동안 모니터 구성이 {dlg.topology}에서 {self._topo}로 바뀌어 저장하지 않았습니다. "
                        "현재 화면 저장을 다시 눌러 주세요.",
                        is_warning=True,
                    )
                    return
                if monitor_signature(self._monitors) != dlg.monitor_signature:
                    # 대수는 같아도 모니터를 다른 장치로 바꿨다: 미리보기 칸 번호가 다른 장치를 가리킨다
                    self._pad.refresh(self._config, self._theme, self._topo, self._active_slot_id)
                    self._notify_toast(
                        "저장하는 동안 연결된 모니터가 다른 장치로 바뀌어 저장하지 않았습니다. 현재 화면 저장을 다시 눌러 주세요.",
                        is_warning=True,
                    )
                    return

                def _apply(slot: WorkspaceSlot) -> None:
                    slot.name = dlg.result_slot_name
                    slot.icon = dlg.result_icon
                    slot.accent = dlg.result_accent
                    slot.set_rules_for_topology(self._topo, dlg.result_rules)

                self._change_slot(
                    dlg.result_slot_id,
                    _apply,
                    lambda slot: f"{slot.slot_id}번 작업공간('{slot.name}')에 창 {len(dlg.result_rules)}개 배치를 저장했습니다.",
                )
        finally:
            if pad_modal_guard:
                self._pad.set_modal_child_open(False)
            self._capture_dialog = None

    def switch_slot(self, slot_id: int, launch_closed: bool = False) -> None:
        if self._active_worker is not None and self._active_worker.isRunning():
            self._notify_toast("이미 작업공간을 전환하는 중입니다. 잠시만 기다려 주세요.", is_warning=True)
            return

        self._refresh_monitors()
        slot = self._config.get_slot(slot_id)
        if slot.active_rule_count(self._topo) == 0:
            self.open_capture_dialog(slot_id)
            return

        # M15: 전환 중에는 자동 배치 감시를 일시 정지해 충돌 방지
        self._auto_place.set_paused(True)
        worker = SwitchWorker(self._switcher, slot, self._config, launch_closed=launch_closed)
        self._active_worker = worker

        prog = SwitchProgressDialog(slot.name or f"작업공간 {slot_id}", self._theme)
        self._progress_dialog = prog
        prog.cancel_requested.connect(worker.request_cancel)
        worker.progress_changed.connect(prog.update_progress)
        worker.finished_report.connect(self._on_switch_finished)
        prog.show()
        worker.start()

    def _on_switch_finished(self, report: SwitchReport) -> None:
        if self._progress_dialog is not None:
            self._progress_dialog.finish_and_close()
            self._progress_dialog.deleteLater()
            self._progress_dialog = None
        if self._active_worker is not None:
            self._active_worker.wait(1500)
            self._active_worker.deleteLater()
            self._active_worker = None

        # M15: 전환으로 새로 열린 창을 seen에 기록한 뒤 자동 배치 감시 재개
        try:
            current_wins = self._backend.enumerate_windows(include_tool_windows=False)
            self._auto_place.mark_seen([w.hwnd for w in current_wins])
        except Exception:
            pass
        self._auto_place.set_paused(False)

        if not report.cancelled:
            self._active_slot_id = report.slot_id
            self._pad.refresh(self._config, self._theme, self._topo, self._active_slot_id)

        # 재부팅 뒤처럼 앱이 모두 꺼져 있어 하나도 놓지 못했으면, 끝났다고만 하지 않고 켤지 묻는다
        if report.moved_count == 0 and report.launchable_labels and not report.issues and not report.cancelled:
            if self._ask_launch_closed(report):
                self.switch_slot(report.slot_id, launch_closed=True)
                return

        toast_only_issues = bool(report.issues) and all(issue.toast_only for issue in report.issues)
        summary = report.summary_text()
        if toast_only_issues:
            first = report.issues[0]
            if report.skipped_labels:
                names = ", ".join(dict.fromkeys(report.skipped_labels))
                summary += f" — {names}: 설정의 앱별 배치에서 놓을 창을 골라 주세요."
            else:
                # 오류창 없이 이 알림만 뜨므로 원인과 해결법도 여기서 말한다
                detail = " ".join(text.strip() for text in (first.cause, first.action_hint) if text.strip())
                summary += f" — {first.reason_title}. {detail}".rstrip()
            if len(report.issues) > max(1, report.skipped_ambiguous_count):
                summary += f" 외 {len(report.issues) - max(1, report.skipped_ambiguous_count)}건"
        self._notify_toast(summary, is_warning=report.has_issues or report.cancelled)

        if report.has_issues and not report.cancelled and not toast_only_issues:
            err_dlg = ErrorReportDialog(
                title=f"'{report.slot_name}' 전환 중 확인이 필요한 항목",
                summary=report.summary_text(),
                issues=report.issues,
                theme=self._theme,
                can_retry=True,
                parent=self._settings if self._settings_visible() else None,
            )
            err_dlg.retry_requested.connect(lambda sid=report.slot_id: self.switch_slot(sid))
            self._keep_in_sight(err_dlg)
            err_dlg.exec()

    @staticmethod
    def _keep_in_sight(dlg: QDialog) -> None:
        """단축키로 전환했으면 앞에 있는 창은 다른 앱이다. 물어보는 창이 그 뒤에 숨지 않게 늘 위에 띄운다."""
        dlg.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)

    def _ask_launch_closed(self, report: SwitchReport) -> bool:
        """놓을 창이 하나도 없을 때 꺼진 앱을 켤지 묻는다."""
        if self._quitting or self._active_modal is not None or self._capture_dialog is not None:
            return False
        labels = report.launchable_labels
        names = ", ".join(labels[:3]) + (f" 외 {len(labels) - 3}개" if len(labels) > 3 else "")
        dlg = ConfirmDialog(
            title="앱을 켤까요?",
            message=(
                f"'{report.slot_name}'에 저장한 앱이 꺼져 있어 놓을 창이 없습니다.\n"
                f"꺼진 앱을 켜고 저장한 자리에 놓습니다: {names}\n\n"
                "늘 자동으로 켜려면 설정에서 '꺼진 것도 자동 실행'을 골라 주세요."
            ),
            confirm_label="앱 켜기",
            cancel_label="취소",
            theme=self._theme,
            parent=self._settings if self._settings_visible() else None,
        )
        self._keep_in_sight(dlg)
        self._active_modal = dlg
        self._pad.set_modal_child_open(True)
        try:
            return dlg.exec() == QDialog.DialogCode.Accepted and not self._quitting
        finally:
            self._pad.set_modal_child_open(False)
            if self._active_modal is dlg:
                self._active_modal = None

    def _rename_slot(self, slot_id: int) -> None:
        """패드 칸의 이름 바꾸기. 비워 두면 '작업공간 N' 으로 돌아간다."""
        slot = self._config.get_slot(slot_id)
        dlg = TextPromptDialog(
            f"{slot_id}번 이름 바꾸기",
            "패드 칸과 트레이 메뉴에 이 이름이 보입니다. 비우면 '작업공간 %d'로 보입니다." % slot_id,
            slot.name,
            "예: 편집 모드",
            self._theme,
            self._pad,
        )
        dlg.edit.setMaxLength(28)
        self._pad.set_modal_child_open(True)
        try:
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
        finally:
            self._pad.set_modal_child_open(False)
        if not accepted:
            return
        new_name = dlg.text()

        def _apply(target: WorkspaceSlot) -> None:
            target.name = new_name

        self._change_slot(
            slot_id,
            _apply,
            lambda target: f"{slot_id}번 이름을 '{target.name or f'작업공간 {slot_id}'}'(으)로 바꿨습니다.",
        )

    def _confirm_clear_slot(self, slot_id: int) -> None:
        """작업공간 비우기의 유일한 입구 (패드·설정 창 공통). 지금 화면 구성을 다시 읽고, 보이는 배치를 기준으로 묻는다."""
        self._refresh_monitors()  # 모니터를 막 연결·분리했어도 지금 구성을 기준으로 지운다
        slot = self._config.get_slot(slot_id)
        topo = self._topo
        # 현재 구성용 배치가 없으면 가장 가까운 구성의 배치가 대신 쓰인다: 사용자가 보는 것은 그쪽이다
        shown = slot.effective_topology_key(topo)
        if shown is None:
            self._notify_toast(f"{slot_id}번 작업공간에는 지울 배치가 없습니다.")
            return
        slot_label = slot.name or f"작업공간 {slot_id}"
        if shown != topo:
            scope = (
                f"지금 화면 구성({topo})용으로 저장한 배치가 없어 가장 가까운 {shown}용 배치가 쓰이고 있습니다. "
                f"기본은 그 {shown}용 배치만 삭제합니다. 다른 구성용 배치는 그대로 남습니다."
            )
            confirm_label = f"{shown}용 배치만 비우기"  # 버튼에도 실제로 지워지는 구성을 적는다
        else:
            scope = (
                f"기본은 현재 화면 구성({topo})의 배치만 삭제합니다. "
                "다른 모니터 구성용으로 저장한 배치는 그대로 남습니다."
            )
            confirm_label = f"현재 구성({topo})만 비우기"
        parent = self._settings if self._settings_visible() else self._pad
        guard = parent is self._pad
        dlg = ConfirmDialog(
            title=f"{slot_id}번 작업공간 비우기",
            message=f"{slot_id}번 작업공간('{slot_label}')에서 어떤 배치를 삭제할까요?\n\n{scope}",
            confirm_label=confirm_label,
            cancel_label="취소",
            destructive=True,
            theme=self._theme,
            parent=parent,
            alternative_label="모든 화면 구성 비우기",
        )
        if guard:
            self._pad.set_modal_child_open(True)
        try:
            if dlg.exec() != QDialog.DialogCode.Accepted:
                return
            self._refresh_monitors()
            if self._topo != topo:  # 물어보는 사이 모니터 구성이 바뀜: 확인받은 대상이 아니므로 지우지 않는다
                self._refresh_views()
                self._notify_toast(
                    f"묻는 동안 모니터 구성이 {topo}에서 {self._topo}로 바뀌어 지우지 않았습니다. 다시 눌러 주세요.",
                    is_warning=True,
                )
                return

            if dlg.alternative_chosen:
                confirm_all = ConfirmDialog(
                    title=f"{slot_id}번 작업공간 전체 삭제 확인",
                    message=(
                        f"정말 {slot_id}번 작업공간의 모든 모니터 구성 배치를 삭제할까요?\n"
                        "이 동작은 다른 화면 구성용 배치까지 모두 지우며 되돌릴 수 없습니다."
                    ),
                    confirm_label="모든 구성 삭제",
                    cancel_label="취소",
                    destructive=True,
                    theme=self._theme,
                    parent=parent,
                )
                if confirm_all.exec() != QDialog.DialogCode.Accepted:
                    return
                removed_count = len(slot.layouts_by_topology)

                def _clear_all(target: WorkspaceSlot) -> None:
                    target.layouts_by_topology.clear()
                    target.name = ""

                self._change_slot(
                    slot_id, _clear_all,
                    lambda target: f"{slot_id}번 작업공간의 모든 화면 구성 배치({removed_count}개)를 비웠습니다.",
                )
                return
        finally:
            if guard:
                self._pad.set_modal_child_open(False)

        def _clear_shown(target: WorkspaceSlot) -> None:
            target.layouts_by_topology.pop(shown, None)
            if not target.layouts_by_topology:
                target.name = ""

        def _done(target: WorkspaceSlot) -> str:
            message = f"{slot_id}번 작업공간의 {shown}용 배치만 비웠습니다."
            if target.active_rule_count(topo) > 0:  # 다른 구성의 배치가 다시 대신 쓰이게 된다: 숨기지 않고 알린다
                message += " 다른 화면 구성용 배치가 남아 있어 이 칸은 아직 차 있습니다. 모두 지우려면 다시 비우기를 누르세요."
            return message

        self._change_slot(slot_id, _clear_shown, _done)

    def _toggle_pad_layout(self) -> None:
        self._config.pad_layout = (
            PAD_LAYOUT_STRIP if self._config.pad_layout == PAD_LAYOUT_GRID else PAD_LAYOUT_GRID
        )
        self._apply_pad_layout()

    def _apply_pad_layout(self) -> None:
        """고른 패드 모양(3×3 칸·한 줄)에 맞는 크기로 바꾼다 (패드 메뉴와 설정 창 공통)."""
        if self._pad.is_collapsed():
            self._pad.expand()  # 접어 둔 알약에는 크기를 줄 수 없으니 펼쳐서 바뀐 모양을 보여 준다
        # 레이아웃은 창 크기에 따라 자동으로 결정되므로, 패드 크기를
        # 해당 형태에 맞는 표준 크기로 바꿔 자연스럽게 전환되게 한다.
        size = (
            (PAD_STRIP_WIDTH, PAD_STRIP_HEIGHT)
            if self._config.pad_layout == PAD_LAYOUT_STRIP
            else (PAD_DEFAULT_WIDTH, PAD_DEFAULT_HEIGHT)
        )
        if self._pad.resize_fitted(*size):  # 화면 오른쪽 끝에서 한 줄로 바꿔도 접기·끄기가 화면 안에 있게
            self._config.pad_position = [self._pad.x(), self._pad.y()]
        self._save_pad_size(*size)  # 화면에 맞추려고 줄인 크기는 저장하지 않는다
        self._persist_and_refresh()

    def _toggle_pad_mode(self) -> None:
        self._config.pad_mode = (
            PAD_MODE_POPUP if self._config.pad_mode == PAD_MODE_PINNED else PAD_MODE_PINNED
        )
        self._persist_and_refresh()

    def _toggle_snap_from_tray(self, enabled: bool) -> None:
        self._config.snap_enabled = enabled
        if self._persist_and_refresh():  # 저장에 실패했으면 실제 설정은 그대로다: 바뀌었다고 알리지 않는다
            self._notify_toast("자석 스냅을 켰습니다 (Shift+드래그)." if enabled else "자석 스냅을 껐습니다.")

    def _save_pad_position(self, x: int, y: int) -> None:
        if self._pad.is_collapsed():
            return  # 접은 알약의 자리는 따로(pad_mini_position) 기억한다
        self._config.pad_position = [x, y]
        self._auto_save()

    def _save_pad_collapsed(self, collapsed: bool) -> None:
        self._config.pad_collapsed = bool(collapsed)
        self._auto_save()

    def _save_pad_mini_position(self, x: int, y: int) -> None:
        self._config.pad_mini_position = [x, y]
        self._auto_save()

    def _save_pad_size(self, w: int, h: int) -> None:
        if self._pad.isMinimized() or self._pad.is_collapsed():
            return
        self._config.pad_size = [int(w), int(h)]
        self._auto_save()

    def _auto_save(self) -> None:
        """패드의 접기·펼치기처럼 상태 신호를 여러 개 연달아 보내는 동안은 모아 두었다가 한 번만 저장한다."""
        if self._pad.is_batching():
            self._auto_pending = True
            return
        self._safe_save_config()

    def _flush_auto_save(self) -> bool:
        """모아 둔 자동 저장을 지금 쓴다. 쓸 것이 없거나 썼으면 True, 쓰지 못했으면 False."""
        if self._auto_pending:
            self._auto_pending = False
            return self._safe_save_config()
        return True

    def _refresh_monitors(self) -> None:
        self._monitors = self._backend.enumerate_monitors()
        self._topo = topology_key(self._monitors)

    def _safe_save_config(self, manual: bool = False) -> bool:
        """설정을 파일에 쓰는 유일한 함수 (직접 바꾼 설정 · 위치 저장 같은 자동 저장 모두).

        쓰기에 성공해야만 지금 설정이 '확정'된다. 못 쓰면 오류창을 열기 *전에* 메모리를 마지막 확정 상태로 되돌린다.
        그렇지 않으면 오류창이 떠 있는 동안 도는 타이머가 미확정 변경을 파일에 써 버린다.
        manual=True: 사용자가 직접 누른 저장·삭제. 실패하면 그때마다 알린다(오류창).
        manual=False: 위치·크기·접기 같은 자동 저장. 실패는 한 번만 알리고, 같은 실패가 이어지면 조용히 넘어가며
        저장이 성공하면 다시 알릴 수 있게 초기화한다.
        """
        if self._save_locked:
            self._discard_unsaved()
            if manual or self._auto_fail_key != ("locked",):
                self._notify_toast(SAVE_LOCKED_NOTICE, is_warning=True)
            if not manual:
                self._auto_fail_key = ("locked",)
            return False
        try:
            save_config(self._config)
        except OSError as exc:
            self._discard_unsaved()
            if manual:
                self._show_save_error(exc)
            else:
                self._note_auto_save_failure(exc)
            return False
        self._auto_fail_key = None
        self._committed = copy.deepcopy(self._config)
        return True

    def _note_auto_save_failure(self, exc: OSError) -> None:
        key = (type(exc).__name__, getattr(exc, "errno", None))
        if key == self._auto_fail_key:
            return
        self._auto_fail_key = key
        self._notify_toast(
            "설정 파일에 쓰지 못했습니다(디스크 용량이나 폴더 권한 문제일 수 있습니다). "
            "창 위치·크기·접기는 이번 실행에만 적용됩니다. 같은 문제가 이어지는 동안에는 다시 알리지 않습니다.",
            is_warning=True,
        )

    def _discard_unsaved(self) -> None:
        """메모리 설정을 마지막으로 파일에 쓴 상태로 되돌리고 화면을 그 상태로 다시 그린다 (같은 설정 객체를 유지).

        창 위치·접힘 같은 '지금 화면의 사실'은 그대로 둔다: 되돌리면 실제 창과 설정이 어긋난다.
        """
        session = {name: copy.deepcopy(getattr(self._config, name)) for name in _SESSION_ONLY_FIELDS}
        fresh = copy.deepcopy(self._committed)
        vars(self._config).clear()
        vars(self._config).update(vars(fresh))
        for name, value in session.items():
            setattr(self._config, name, value)
        if self._ready:
            self._refresh_views()

    def _show_save_error(self, exc: OSError) -> None:
        if self._save_error_open:  # 오류창이 떠 있는 동안의 또 다른 실패는 겹쳐 띄우지 않는다
            return
        self._save_error_open = True
        try:
            ErrorReportDialog(
                title="설정을 저장하지 못했습니다",
                summary="설정 파일(config.json)을 기록하는 중 오류가 발생했습니다. 이번 변경은 적용하지 않고 이전 상태로 되돌렸습니다.",
                issues=[
                    SwitchIssue(
                        app_label="설정 저장",
                        reason_title="설정 파일 쓰기에 실패했습니다",
                        cause="디스크 용량 부족, 읽기 전용 권한 또는 백신/동기화 프로그램 잠금이 원인일 수 있습니다.",
                        action_hint="%APPDATA%\\SsakKimchi\\WindowSplit 폴더의 쓰기 권한과 남은 용량을 확인한 뒤 다시 시도해 주세요.",
                        technical_detail=f"{type(exc).__name__}: {exc}",
                    )
                ],
                theme=self._theme,
                can_retry=False,
                parent=self._settings if self._settings_visible() else None,
            ).exec()
        finally:
            self._save_error_open = False

    def _refresh_views(self) -> None:
        """설정이 바뀐 뒤 패드·설정 창·트레이·자동 배치를 다시 그린다 (저장은 하지 않는다)."""
        self._auto_place.sync_rules()
        self._pad.refresh(self._config, self._theme, self._topo, self._active_slot_id)
        if self._settings_visible():
            self._settings.refresh_all(self._config, self._monitors, self._theme)
        self._tray.rebuild_menu(self._config, self._topo)

    def _persist_and_refresh(self) -> bool:
        """설정 창 등에서 바꾼 설정을 저장하고 확정된 상태로 화면을 다시 그린다. 못 썼으면 되돌려졌고 False."""
        saved = self._safe_save_config(manual=True)
        if saved:
            self._refresh_views()
        if self._settings is not None:
            self._settings.report_commit_result(saved)  # 설정 창이 성공 알림을 띄울지 알게 한다
        return saved

    def _settings_topology_current(self, shown_topo: str) -> bool:
        """설정 창이 보여 주던 모니터 구성이 지금도 맞는가. 아니면 창을 새 구성으로 다시 그리고 편집을 막는다."""
        self._refresh_monitors()
        if self._topo == shown_topo:
            return True
        self._refresh_views()
        self._notify_toast(
            f"모니터 구성이 {shown_topo}에서 {self._topo}로 바뀌어 목록을 다시 불러왔습니다. 다시 눌러 주세요.",
            is_warning=True,
        )
        return False

    def _change_slot(self, slot_id: int, mutate, done_message) -> bool:
        """작업공간 하나를 고치고 저장한다 (저장 창 · 이름 바꾸기 · 비우기 공통).

        저장하지 못하면 `_safe_save_config` 가 메모리를 확정 상태로 되돌린다. done_message(slot) 은 성공 때만 쓴다.
        """
        slot = self._config.get_slot(slot_id)
        mutate(slot)
        if self._safe_save_config(manual=True):
            self._refresh_views()
            self._notify_toast(done_message(self._config.get_slot(slot_id)))
            return True
        if not self._save_locked:  # 잠금이면 방금 띄운 안내(이유·복구 방법)가 이미 전부 말했다. 덮어쓰지 않는다
            self._notify_toast(
                "설정 파일에 저장하지 못해 이번 변경을 되돌렸습니다. 폴더 권한과 남은 용량을 확인한 뒤 다시 해 주세요.",
                is_warning=True,
            )
        return False

    def _apply_theme(self, theme_name: str) -> None:
        self._theme = get_theme(theme_name)
        self._app.setStyleSheet(build_stylesheet(self._theme))
        self._snap_overlay.apply_theme(self._theme)
        self._pad.refresh(self._config, self._theme, self._topo, self._active_slot_id)
        if self._settings is not None:
            self._settings.refresh_all(self._config, self._monitors, self._theme)

    def _reload_hotkeys(self, silent: bool = False) -> None:
        slot_map = {s.slot_id: s.hotkey for s in self._config.slots}
        conflicts = self._hotkeys.reload(slot_map, self._config.popup_hotkey)
        if not conflicts:
            return
        if silent:
            # m14: 시작 시 충돌을 숨기지 않고 가벼운 안내(토스트/트레이)로 알림
            first = conflicts[0]
            extra = f" 외 {len(conflicts) - 1}건" if len(conflicts) > 1 else ""
            self._notify_toast(
                f"전역 단축키 충돌 감지: {first.target_label}({first.shortcut}){extra} — 설정에서 변경할 수 있습니다.",
                is_warning=True,
            )
            return

        issues = [
            SwitchIssue(
                app_label=c.target_label,
                reason_title=f"{c.target_label} 단축키({c.shortcut}) 등록 실패",
                cause=c.reason,
                action_hint="설정의 '일반'에서 다른 키 조합으로 변경하거나 비워서 끌 수 있습니다.",
                technical_detail=f"shortcut={c.shortcut}",
            )
            for c in conflicts
        ]
        ErrorReportDialog(
            title="전역 단축키 충돌 감지",
            summary="일부 단축키가 다른 프로그램과 겹쳐 등록되지 않았습니다.",
            issues=issues,
            theme=self._theme,
            can_retry=False,
            parent=self._settings if self._settings_visible() else None,
        ).exec()

    def _handle_autostart_toggle(self, enabled: bool) -> None:
        ok, err = set_autostart_enabled(enabled)
        if ok:
            self._config.start_with_windows = enabled
            self._safe_save_config(manual=True)
            self._notify_toast(
                "Windows 로그인 시 자동 실행을 등록했습니다." if enabled else "자동 실행 등록을 해제했습니다."
            )
        else:
            self._settings.refresh_all(self._config, self._monitors, self._theme)
            ErrorReportDialog(
                title="시작 프로그램 설정 실패",
                summary="Windows 자동 실행 레지스트리를 변경하지 못했습니다.",
                issues=[
                    SwitchIssue(
                        app_label="Windows 시작 프로그램",
                        reason_title="자동 실행 설정을 저장하지 못했습니다",
                        cause=err,
                        action_hint="보안 프로그램 차단 여부를 확인한 뒤 다시 시도해 주세요.",
                    )
                ],
                theme=self._theme,
                can_retry=False,
                parent=self._settings,
            ).exec()

    def _show_update_pref_error(self, action: str, detail: str) -> None:
        ErrorReportDialog(
            title="업데이트 알림 설정 저장 실패",
            summary=f"{action} 설정을 저장하지 못했습니다.",
            issues=[
                SwitchIssue(
                    app_label="업데이트 알림 설정",
                    reason_title="설정 파일 쓰기에 실패했습니다",
                    cause=detail or "설정 파일을 기록할 수 없습니다.",
                    action_hint="%APPDATA%\\SsakKimchi\\WindowSplit 폴더의 쓰기 권한을 확인한 뒤 다시 시도해 주세요.",
                )
            ],
            theme=self._theme,
            can_retry=False,
            parent=self._active_modal if self._active_modal is not None else self._settings,
        ).exec()

    def _snooze_update_alerts(self) -> bool:
        try:
            prefs = snooze_update_alerts_file(self._update_prefs_path)
        except (OSError, ValueError) as exc:
            self._show_update_pref_error("7일 동안 보지 않기", str(exc))
            return False
        self._update_prefs = prefs
        self._notify_toast("업데이트 알림을 7일 동안 보지 않습니다.")
        return True

    def _skip_update_version(self, version: str) -> bool:
        try:
            prefs = skip_update_version_file(self._update_prefs_path, version)
        except (OSError, ValueError) as exc:
            self._show_update_pref_error("이 버전 건너뛰기", str(exc))
            return False
        self._update_prefs = prefs
        if self._pending_update is not None and str(self._pending_update.get("latest") or "") == version:
            self._pending_update = None  # 건너뛴 버전은 트레이 메뉴에도 남기지 않는다
            self._tray.set_update_available("")
        self._notify_toast(f"v{version} 업데이트 알림을 건너뜁니다.")
        return True

    def _handle_update_auto_toggle(self, enabled: bool) -> None:
        try:
            prefs = set_auto_check_enabled(self._update_prefs_path, enabled)
        except (OSError, ValueError) as exc:
            self._show_update_pref_error("시작 시 자동 확인", str(exc))
            if self._settings is not None:
                self._settings.set_update_auto_check_enabled(self._update_prefs.auto_check_enabled)
            return
        self._update_prefs = prefs
        if enabled:
            self._notify_toast("시작 시 업데이트 자동 확인을 켰습니다.")
        else:
            self._notify_toast("시작 시 업데이트 자동 확인을 껐습니다. 사용 중지 안내 확인만 유지됩니다.")

    def _check_update(self, manual: bool, safety_only: bool = False, scheduled: bool = False) -> None:
        def _deliver(result: dict) -> None:
            self._bridge.update_ready.emit(result, manual, safety_only, scheduled)

        if safety_only:
            check_for_update(APP_VERSION, VERSION_INFO_URL, _deliver, manual=False)
        else:
            check_for_update(
                APP_VERSION,
                VERSION_INFO_URL,
                _deliver,
                prefs=self._update_prefs,
                manual=manual,
            )

    def _daily_update_tick(self, now: float | None = None) -> None:
        """1시간마다 불린다. 마지막 확인 뒤 하루가 지났을 때만 한 번 확인한다. 인터넷이 없으면 결과가 오류라 조용히 넘어간다."""
        clock = time.time() if now is None else now
        if self._quitting or clock - self._last_auto_check < UPDATE_RECHECK_SECONDS:
            return
        self._last_auto_check = clock
        self._check_update(manual=False, safety_only=not self._update_prefs.auto_check_enabled, scheduled=True)

    def _update_flow_for_dialog(self, latest: str = "") -> UpdateFlow | None:
        """설치판이고 공개키가 있고 서명된 목록이 이 버전을 가리킬 때만 앱 안 업데이트를 쓴다.
        아니면 None → 창은 처음부터 다운로드 페이지 열기로 동작한다(오류를 보이지 않는다)."""
        if not in_app_update_available() or not self._signed_result(latest):
            return None
        if self._update_flow is None:
            self._update_flow = UpdateFlow(parent=self)
            self._update_flow.state_changed.connect(self._on_update_flow_state)
            self._update_flow.precheck = self._save_for_update
        return self._update_flow

    def _on_update_flow_state(self, state: str, info: dict) -> None:
        if state == "handed_off":
            # 창이 먼저 닫히도록 한 박자 뒤에 끝낸다. 설치 프로그램이 앱이 끝나기를 기다리고 있다.
            QTimer.singleShot(0, self._quit_for_update)
        elif state == "failed" and info.get("code") == "changed":
            # 받는 사이 서명된 목록이 바뀌었다: 오래된 안내는 버리고 새 안내를 다시 불러와 보여 준다
            self._signed_ok.clear()
            self._pending_update = None
            self._tray.set_update_available("")
            QTimer.singleShot(0, self._show_fresh_notice)

    def _show_fresh_notice(self) -> None:
        if self._quitting:
            return
        self._close_active_modal()
        self._check_update(manual=True)

    def _save_for_update(self) -> bool:
        """설치 프로그램을 띄우기 전에 작업공간·설정·패드 위치를 저장한다. 하나라도 저장하지 못하면 False (업데이트를 멈추고 앱을 켜 둔다).

        확인할 것: 모아 둔 자동 저장 · 입력 중이던 슬롯 이름(편집 확정) · 마지막 설정 저장. 셋 중 하나만 실패해도 False 다.
        읽기 잠금(_save_locked) 중에는 원본을 지키려고 쓰지 않는다. 이미 미확정 변경을 버린 상태라 잃을 것이 더 없어 통과한다."""
        flushed = self._flush_auto_save()
        committed = self._settings.commit_pending_edits() if self._settings is not None else True
        if self._save_locked:
            return bool(flushed and committed)
        saved = self._safe_save_config(manual=True)
        ok = bool(flushed and committed and saved)
        if not ok:
            self._notify_toast(
                "설정을 저장하지 못해서 업데이트를 멈췄어요. 앱은 그대로 켜 두었어요. 저장 공간을 확인한 뒤 다시 해 주세요.",
                is_warning=True,
            )
        return ok

    def _quit_for_update(self) -> None:
        """설치 프로그램이 떠 있는 것을 확인한 뒤에만 불린다. 설정은 그 전에 저장했으므로 여기서는 종료 안내(홍보 창) 없이 닫기만 한다."""
        if not self._quitting:
            self._quit_immediately()

    def _remember_pending_update(self, result: dict) -> None:
        """새 버전이 알려지면 트레이 메뉴에 '새 버전으로 업데이트' 를 남긴다. 이 버전을 건너뛰기로 했다면 남기지 않는다."""
        latest = str(result.get("latest") or "")
        if self._update_prefs.skipped_version and self._update_prefs.skipped_version == latest and result.get("kind") != "force_update":
            return
        self._pending_update = dict(result)
        self._tray.set_update_available(latest, in_app=bool(in_app_update_available() and self._signed_result(latest)))

    def _signed_result(self, latest: str) -> bool | None:
        """서명된 목록이 이 버전을 가리키는지에 대한 최근 결과. 본 적 없거나 오래됐으면 None (다시 본다)."""
        entry = self._signed_ok.get(latest)
        if entry is None:
            return None
        ok, seen = entry
        if time.time() - seen > SIGNED_RESULT_SECONDS[ok]:
            del self._signed_ok[latest]
            return None
        return ok

    def _probe_signed(self, latest: str, then) -> None:
        """서명된 목록이 이 버전을 가리키는지 조용히 본다(작은 파일 하나). 끝나면 then() 을 화면 스레드에서 부른다."""
        waiting = self._probing.setdefault(latest, [])
        waiting.append(then)
        if len(waiting) > 1:
            return  # 이미 확인 중

        def work() -> None:
            try:
                code = default_updater().probe(latest)
            except Exception:  # noqa: BLE001 - 확인이 어떤 이유로 깨져도 다운로드 페이지 열기로 조용히 넘어간다
                code = "unknown"
            self._bridge.signed_probed.emit(latest, code)

        threading.Thread(target=work, name="ssak-signed-probe", daemon=True).start()

    def _on_signed_probed(self, latest: str, code: str) -> None:
        self._signed_ok[latest] = (code == "ok", time.time())
        callbacks = self._probing.pop(latest, [])
        if self._quitting:
            return
        for callback in callbacks:
            callback()

    def show_pending_update(self) -> None:
        """말풍선·트레이 메뉴에서 업데이트 창을 연다. 서명 확인 결과가 없거나 오래됐으면 누를 때 다시 확인한 뒤 연다."""
        if self._quitting or self._active_modal is not None:
            return
        latest = str((self._pending_update or {}).get("latest") or "")
        if self._unfinished_update and not self._newer_than_unfinished(latest):
            self._show_resume_dialog()
            return
        if self._pending_update is None:
            return
        if latest and in_app_update_available() and self._signed_result(latest) is None:
            if latest in self._probing:
                return  # 확인 중에 또 눌러도 창이 겹쳐 열리지 않게 한다
            self._notify_toast("새 버전을 확인하는 중이에요. 잠시만 기다려 주세요.")
            self._probe_signed(latest, self.show_pending_update)
            return
        self._show_update_dialog(dict(self._pending_update))

    def _show_update_dialog(self, result: dict, manual: bool = False) -> None:
        dlg = UpdateDialog(
            result,
            APP_VERSION,
            self._theme,
            parent=self._settings if self._settings_visible() else None,
            on_snooze=self._snooze_update_alerts,
            on_skip=self._skip_update_version,
            prefs=self._update_prefs,
            flow=self._update_flow_for_dialog(str(result.get("latest") or "")),
            minimized_start=lambda: not self._pad.isVisible() and not self._settings_visible(),
            install_kind=update_product.install_kind(),
        )
        self._active_modal = dlg
        try:
            dlg.exec()
        finally:
            if self._active_modal is dlg:
                self._active_modal = None

    def _announce_update_outcome(self) -> None:
        """지난 앱 안 업데이트 시도의 결과를 한 번 알린다. 앱은 설치 프로그램을 띄우기 직전 state.json 에 'installing: 버전' 만 적어 둔다.

        성공 판정은 버전 숫자가 아니라 설치 프로그램이 맨 끝에 남기는 완료 표시(install-complete.txt)가 지금 버전과 같은지로만 한다.
        표시가 없거나 다르면 받은 설치 파일을 남기고 '다시 설치하기'를 보여 준다. 직접 새로 설치했거나 시도 기록이 없으면 아무것도 하지 않는다."""
        if not getattr(sys, "frozen", False) or update_product.install_kind() != "installed":
            return  # 개발·시험 실행과 무설치판·시험용 빌드는 사용자 설정 폴더의 업데이트 기록을 읽지도 지우지도 않는다
        root = update_cache_dir()
        state = pu.read_state(root)
        outcome = pu.update_outcome(state, APP_VERSION, pu.installed_version(Path(sys.executable).parent))
        if outcome == "none":
            return
        try:
            if outcome == "unfinished":
                self._unfinished_update = str(state["installing"])
                self._tray.set_update_available(self._unfinished_update, in_app=True)
                self._notify_toast(
                    f"업데이트(v{self._unfinished_update})가 끝나지 않았어요. 받아 둔 설치 파일로 다시 설치할 수 있어요.",
                    is_warning=True,
                )
                if self._start_minimized:
                    self._tray.show_balloon(f"{APP_NAME} 업데이트 안내", "업데이트가 끝나지 않았어요. 누르면 다시 설치할 수 있어요.", is_warning=True, is_update=True)
                else:
                    QTimer.singleShot(0, self.show_pending_update)
                return  # 받은 설치 파일과 시도 기록은 그대로 둔다(끝난 뒤에야 지운다)
            if outcome == "done":
                self._notify_toast(f"{APP_NAME}을 v{APP_VERSION}으로 업데이트했어요. 작업공간과 설정은 그대로예요.")
            state.pop("installing", None)
            pu.atomic_json(root / "state.json", state)
            pu.drop_old_downloads(root)  # 끝난 업데이트(또는 더 새 버전을 직접 설치해 필요 없어진 것)의 설치 파일만 지운다
        except OSError:
            pass

    def _newer_than_unfinished(self, latest: str) -> bool:
        """끝나지 않은 업데이트보다 더 새 버전이 나왔는가(그러면 옛 버전을 다시 설치하지 않고 새 버전 안내를 먼저 연다)."""
        try:
            return bool(latest) and pu.version_tuple(latest) > pu.version_tuple(self._unfinished_update)
        except ValueError:
            return False

    def _show_resume_dialog(self) -> None:
        """끝나지 않은 업데이트를, 받아 둔 설치 파일로 다시 설치한다(같은 확인·같은 실행 길이다)."""
        version = self._unfinished_update
        dlg = ConfirmDialog(
            "업데이트가 끝나지 않았어요",
            f"v{version} 설치가 도중에 멈췄어요. 받아 둔 설치 파일로 다시 설치할 수 있어요. "
            "설치하는 동안 앱이 닫혔다가 다시 열려요. 작업공간과 설정은 그대로예요.",
            "다시 설치하기",
            cancel_label="나중에 하기",
            theme=self._theme,
            parent=self._settings if self._settings_visible() else None,
            alternative_label="다운로드 페이지 열기",
        )
        self._active_modal = dlg
        try:
            accepted = dlg.exec() == QDialog.DialogCode.Accepted
        finally:
            if self._active_modal is dlg:
                self._active_modal = None
        if dlg.alternative_chosen:
            open_safe_external_url(RELEASES_URL)
            return
        if accepted:
            self._resume_update(version)

    def _resume_update(self, version: str) -> None:
        updater = default_updater()
        found = updater.pending_setup(version)
        problem = ""
        if found is None:
            problem = "받아 둔 설치 파일을 찾지 못했어요. 다운로드 페이지에서 설치 파일을 받아 실행해 주세요."
        elif not self._save_for_update():
            return  # 저장하지 못했다는 안내는 _save_for_update 가 이미 했다
        else:
            try:
                updater.launch_installer(found[0], found[1], resume=True, relaunch="minimized" if not self._pad.isVisible() else "normal")
            except pu.UpdateError as exc:
                problem = exc.friendly + " 다운로드 페이지에서 설치 파일을 받아 실행해 주세요."
            else:
                self._update_flow_hold = updater  # 설치 파일 쓰기 잠금을 앱이 끝날 때까지 쥔다
                QTimer.singleShot(0, self._quit_for_update)
                return
        self._notify_toast(problem, is_warning=True)

    def _on_update_result(self, result: dict, manual: bool, safety_only: bool, *, scheduled: bool = False) -> None:
        if self._quitting:
            return
        kind = str(result.get("kind") or "error")
        latest = str(result.get("latest") or "")
        if safety_only and kind != "killswitch":
            return

        if kind == "killswitch":
            if scheduled:
                return  # 서명되지 않은 안내 파일(version.json)의 글 하나로, 일하는 중인 앱을 하루 한 번 확인에서 끄지 않는다
            QTimer.singleShot(0, lambda r=dict(result): self._show_killswitch_and_quit(r))
            return

        if kind in ("new_version", "force_update") and latest and in_app_update_available() and self._signed_result(latest) is None:
            # 서명된 목록이 이 버전을 가리키는지 먼저 조용히 본다. 만료·파일 없음이면 처음부터 다운로드 페이지 열기로 바뀐다.
            self._probe_signed(
                latest, lambda r=dict(result): self._on_update_result(r, manual, safety_only, scheduled=scheduled)
            )
            return

        if kind in ("new_version", "force_update"):
            self._remember_pending_update(result)

        # 7일 보류/버전 건너뛰기 억제는 여기서 강제한다 (killswitch·force_update·수동 확인은 항상 통과)
        if not should_show_update_alert(result, self._update_prefs, manual=manual):
            return

        if scheduled and not manual and kind in ("new_version", "force_update"):
            # 하루 한 번 확인: 일하는 중에 창을 띄우지 않는다. 같은 버전은 한 번만 알리고, 말풍선(없으면 알림 줄)을 누르면 창이 열린다.
            if self._announced_version == latest:
                return
            self._announced_version = latest
            self._tray.show_balloon(
                f"{APP_NAME} 업데이트 안내",
                f"새 버전 v{latest}이 나왔어요. 누르면 업데이트할 수 있어요.",
                is_update=True,
            )
            return

        if (
            self._start_minimized
            and not manual
            and kind == "new_version"
            and not self._settings_visible()
            and not self._pad.isVisible()
        ):
            self._announced_version = latest
            self._tray.show_balloon(
                f"{APP_NAME} 업데이트 안내",
                f"새 버전 v{latest}이 나왔어요. 누르면 업데이트할 수 있어요.",
                is_update=True,
            )
            return

        if kind in ("force_update", "new_version", "manual_update") or manual:
            self._show_update_dialog(result, manual=manual)

    def _show_killswitch_and_quit(self, result: dict) -> None:
        if self._quitting:
            return
        self._close_active_modal()
        dlg = UpdateDialog(
            result,
            APP_VERSION,
            self._theme,
            parent=self._settings if self._settings_visible() else None,
            prefs=self._update_prefs,
        )
        self._active_modal = dlg
        try:
            dlg.exec()
        finally:
            if self._active_modal is dlg:
                self._active_modal = None
        self._quit_immediately()

    def _show_promo_dialog(self) -> None:
        def _snooze() -> None:
            self._config.promo_snooze_date = today_iso()
            self._safe_save_config()

        dlg = ExitPromoDialog(
            theme=self._theme,
            on_snooze_today=_snooze,
        )
        self._active_modal = dlg
        try:
            dlg.exec()
        finally:
            if self._active_modal is dlg:
                self._active_modal = None

    def _close_active_modal(self) -> None:
        dlg = self._active_modal
        if dlg is not None:
            try:
                dlg.reject()
            except Exception:
                pass
        active = self._app.activeModalWidget()
        if active is not None and active is not dlg:
            try:
                active.close()
            except Exception:
                pass

    def _notify_toast(self, message: str, is_warning: bool = False) -> None:
        shown = False
        if self._pad.isVisible():
            self._pad.show_toast(message, is_warning=is_warning)
            shown = True
        if self._settings_visible():
            self._settings.show_toast(message, is_warning=is_warning)
            shown = True
        # m14: 패드와 설정창이 모두 닫혀 있을 때는 트레이 알림으로 전달
        if not shown:
            self._tray.show_balloon(APP_NAME, message, is_warning=is_warning)

    def _quit_immediately(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        self._close_active_modal()
        self.cleanup_resources()
        self._app.quit()
        QTimer.singleShot(0, self._app.quit)

    def quit_from_pad(self) -> None:
        """패드·알약 오른쪽 위 X 단추: 지금 상태를 저장하고 트레이 '완전 종료'와 똑같이 끝낸다(종료 안내 규칙 포함)."""
        if self._quitting:
            return
        self._flush_auto_save()  # 접기·펼치기 도중이라면 모아 둔 저장을 먼저 끝낸다
        if not self._save_locked:  # 읽기 잠금 중에는 원본을 지키려고 쓰지 않는다 (안내만 나오고 끝나는 일이 없게)
            self._safe_save_config()
        self.request_quit()

    def request_quit(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        if self._settings is not None:
            self._settings.commit_pending_edits()
        had_modal = self._active_modal is not None
        self._close_active_modal()
        if not had_modal and should_show_promo(self._config, PROMO_MODE_ON_EXIT):
            self._show_promo_dialog()
        self.cleanup_resources()
        self._app.quit()
        QTimer.singleShot(0, self._app.quit)

    def cleanup_resources(self) -> None:
        self._snap.stop()
        self._auto_place.stop()
        self._snap_overlay.hide()
        self._hotkeys.unregister_all()
        self._hotkeys.uninstall_filter(self._app)
        self._tray.hide()
        if self._active_worker is not None and self._active_worker.isRunning():
            self._active_worker.request_cancel()
            self._active_worker.wait(5000)


def main() -> int:
    if "--self-check" in sys.argv:
        return _run_self_check()

    set_dpi_awareness_v2()
    set_app_user_model_id(APP_USER_MODEL_ID)

    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    app.setApplicationVersion(APP_VERSION)
    app.setWindowIcon(make_app_icon())
    app.setQuitOnLastWindowClosed(False)

    # 단일 인스턴스 보장 (Local\ Named Mutex + IPC 기존 창 활성화)
    mutex = NamedMutex(MUTEX_NAME)
    if not mutex.acquire():
        if not _notify_running_instance():
            # m11: 기존 인스턴스와 통신할 수 없을 때 무반응 종료 대신 안내창 표시
            init_app_font(app)
            theme = get_theme("light")
            app.setStyleSheet(build_stylesheet(theme))
            ConfirmDialog(
                title=f"{APP_NAME}이 이미 켜져 있습니다",
                message=(
                    "작업 표시줄 오른쪽 트레이에서 아이콘을 눌러 주세요. "
                    "아이콘이 없거나 응답이 없다면 작업 관리자에서 끝낸 뒤 다시 켜 주세요."
                ),
                confirm_label="확인",
                cancel_label="",
                theme=theme,
            ).exec()
        return 0

    try:
        start_minimized = "--minimized" in sys.argv
        controller = SsakWindowSplitController(app, start_minimized=start_minimized)
        controller.start()
        if controller._quitting:
            return 0
        return app.exec()
    finally:
        mutex.release()


if __name__ == "__main__":
    sys.exit(main())
