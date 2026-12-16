"""Win32 RegisterHotKey 기반 전역 단축키 관리 (종료 시 반드시 전체 해제 보장)."""

from __future__ import annotations

import sys
from dataclasses import dataclass

from PySide6.QtCore import QAbstractNativeEventFilter, QObject, Signal

IS_WINDOWS = sys.platform == "win32"

WM_HOTKEY = 0x0312
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

HOTKEY_ID_POPUP = 9001

_KEY_MAP: dict[str, int] = {
    "SPACE": 0x20,
    "TAB": 0x09,
    "RETURN": 0x0D,
    "ENTER": 0x0D,
    "ESC": 0x1B,
    "ESCAPE": 0x1B,
    "BACKSPACE": 0x08,
    "`": 0xC0,
    "GRAVE": 0xC0,
}
for _d in range(0, 10):
    _KEY_MAP[str(_d)] = 0x30 + _d
for _i, _ch in enumerate("ABCDEFGHIJKLMNOPQRSTUVWXYZ"):
    _KEY_MAP[_ch] = 0x41 + _i
for _f in range(1, 13):
    _KEY_MAP[f"F{_f}"] = 0x70 + (_f - 1)


@dataclass
class HotkeyConflict:
    """단축키 등록 실패(다른 프로그램과 충돌 등) 정보."""

    target_label: str
    shortcut: str
    reason: str


def parse_hotkey_string(shortcut: str) -> tuple[int, int] | None:
    """'Ctrl+Alt+1', 'Ctrl+Alt+Space' 등을 (modifiers, vk_code) 튜플로 변환한다."""
    if not shortcut or not isinstance(shortcut, str):
        return None
    parts = [p.strip() for p in shortcut.split("+") if p.strip()]
    if len(parts) < 2:
        return None

    mods = 0
    vk = 0
    for token in parts:
        upper = token.upper()
        if upper in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif upper == "ALT":
            mods |= MOD_ALT
        elif upper == "SHIFT":
            mods |= MOD_SHIFT
        elif upper in ("WIN", "META", "SUPER"):
            mods |= MOD_WIN
        else:
            if vk != 0:
                return None
            vk = _KEY_MAP.get(upper, 0)
            if vk == 0:
                return None

    if mods == 0 or vk == 0:
        return None
    return (mods | MOD_NOREPEAT, vk)


class _HotkeyEventFilter(QAbstractNativeEventFilter):
    """Windows WM_HOTKEY 네이티브 이벤트를 감지해 콜백을 실행한다."""

    def __init__(self, on_hotkey_id) -> None:
        super().__init__()
        self._on_hotkey_id = on_hotkey_id

    def nativeEventFilter(self, event_type, message):
        if IS_WINDOWS and event_type in (b"windows_generic_MSG", b"windows_dispatcher_MSG"):
            from ctypes import wintypes

            try:
                msg = wintypes.MSG.from_address(int(message))
                if msg.message == WM_HOTKEY:
                    self._on_hotkey_id(int(msg.wParam))
                    return True, 0
            except Exception:
                pass
        return False, 0


class GlobalHotkeyManager(QObject):
    """슬롯 1~9 및 가상 패드 팝업 전역 단축키를 관리한다."""

    slot_triggered = Signal(int)
    popup_triggered = Signal()

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._registered_ids: set[int] = set()
        self._filter = _HotkeyEventFilter(self._dispatch_hotkey_id)
        self._installed = False

    def install_filter(self, app) -> None:
        if not self._installed and app is not None:
            app.installNativeEventFilter(self._filter)
            self._installed = True

    def uninstall_filter(self, app) -> None:
        if self._installed and app is not None:
            app.removeNativeEventFilter(self._filter)
            self._installed = False

    def _dispatch_hotkey_id(self, hotkey_id: int) -> None:
        if hotkey_id == HOTKEY_ID_POPUP:
            self.popup_triggered.emit()
        elif 1 <= hotkey_id <= 9:
            self.slot_triggered.emit(hotkey_id)

    def _register_one(self, hotkey_id: int, shortcut: str, label: str) -> HotkeyConflict | None:
        parsed = parse_hotkey_string(shortcut)
        if parsed is None:
            return HotkeyConflict(
                target_label=label,
                shortcut=shortcut,
                reason="단축키 형식이 올바르지 않습니다 (예: Ctrl+Alt+1).",
            )
        if not IS_WINDOWS:
            return None

        import ctypes
        from app.win32_api import _user32

        mods, vk = parsed
        ctypes.set_last_error(0)
        ok = bool(_user32.RegisterHotKey(None, hotkey_id, mods, vk))
        if ok:
            self._registered_ids.add(hotkey_id)
            return None
        return HotkeyConflict(
            target_label=label,
            shortcut=shortcut,
            reason="다른 프로그램이 이미 같은 전역 단축키를 사용 중입니다.",
        )

    def reload(
        self,
        slot_hotkeys: dict[int, str],
        popup_hotkey: str,
    ) -> list[HotkeyConflict]:
        """기존 전역 단축키를 모두 해제한 뒤 새 설정으로 재등록한다."""
        self.unregister_all()
        conflicts: list[HotkeyConflict] = []

        if popup_hotkey.strip():
            c = self._register_one(HOTKEY_ID_POPUP, popup_hotkey.strip(), "패드 열기")
            if c:
                conflicts.append(c)

        for slot_id in range(1, 10):
            hk = (slot_hotkeys.get(slot_id) or "").strip()
            if not hk:
                continue
            c = self._register_one(slot_id, hk, f"{slot_id}번 작업공간")
            if c:
                conflicts.append(c)

        return conflicts

    def unregister_all(self) -> None:
        """등록된 모든 전역 단축키를 해제한다 (종료 시 반드시 호출)."""
        if not IS_WINDOWS:
            self._registered_ids.clear()
            return
        from app.win32_api import _user32

        for hk_id in list(self._registered_ids):
            try:
                _user32.UnregisterHotKey(None, hk_id)
            except Exception:
                pass
        self._registered_ids.clear()
