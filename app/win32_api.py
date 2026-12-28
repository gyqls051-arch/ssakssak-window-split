"""Windows Win32 / DWM ctypes API 안전 래퍼.

- Per-Monitor DPI Aware V2 설정
- 모든 Win32 API 함수의 명시적 argtypes / restype 선언 (64비트 핸들 안전성)
- EnumDisplayMonitors + GetMonitorInfoW + GetDpiForMonitor
- EnumWindows + DwmGetWindowAttribute + GetWindowPlacement(최소화 복원 좌표) + GW_OWNER + AUMID
- IsHungAppWindow 사전 검사 + ShowWindowAsync / SWP_ASYNCWINDOWPOS 비동기 제어
- 최대화→최소화 이중 복원 + 혼합 DPI 이동 후 1회 재확인
- 단일 인스턴스 Local\\ Named Mutex + 관리자 권한 판별 + 물리 픽셀 오버레이 배치
"""

from __future__ import annotations

import os
import sys
import time
from dataclasses import dataclass
from typing import Protocol

from app.models import LiveWindow, MonitorInfo, PixelRect
from app.monitor import (
    compensate_dwm_rect,
    compute_dwm_border_margins,
    find_monitor_for_rect,
    rects_differ_significantly,
    workspace_rect_to_screen_rect,
)

IS_WINDOWS = sys.platform == "win32"

# Win32 상수
DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
MDT_EFFECTIVE_DPI = 0

GWL_STYLE = -16
GWL_EXSTYLE = -20
WS_VISIBLE = 0x10000000
WS_DISABLED = 0x08000000
WS_CHILD = 0x40000000
WS_THICKFRAME = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000

GW_OWNER = 4
GA_ROOTOWNER = 3

SW_HIDE = 0
SW_SHOWNORMAL = 1
SW_SHOWMINIMIZED = 2
SW_SHOWMAXIMIZED = 3
SW_SHOWNOACTIVATE = 4
SW_MINIMIZE = 6
SW_RESTORE = 9

SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_SHOWWINDOW = 0x0040
SWP_ASYNCWINDOWPOS = 0x4000

HWND_TOP = 0
HWND_TOPMOST = -1

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
ERROR_ACCESS_DENIED = 5
ERROR_INSUFFICIENT_BUFFER = 122
ERROR_ALREADY_EXISTS = 183

MONITORINFOF_PRIMARY = 0x00000001
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
SM_SWAPBUTTON = 23
SM_CXSIZEFRAME = 32
SM_CXPADDEDBORDER = 92
VK_SHIFT = 0x10
VK_ESCAPE = 0x1B


@dataclass
class WindowOpResult:
    """창 이동/복원/최소화 호출 결과."""

    ok: bool
    access_denied: bool = False
    is_hung: bool = False
    focus_failed: bool = False
    error_code: int = 0
    message: str = ""


class WindowBackend(Protocol):
    """단위 테스트에서 모의 구현으로 교체할 수 있는 Win32 백엔드 인터페이스."""

    def get_own_pid(self) -> int: ...
    def enumerate_monitors(self) -> list[MonitorInfo]: ...
    def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]: ...
    def get_window_rects(self, hwnd: int) -> tuple[PixelRect, PixelRect] | None: ...
    def is_window_alive(self, hwnd: int) -> bool: ...
    def is_window_hung(self, hwnd: int) -> bool: ...
    def restore_window(self, hwnd: int) -> WindowOpResult: ...
    def move_and_show_window(
        self,
        hwnd: int,
        target_rect: PixelRect,
        show_state: str,
        bring_to_front: bool = True,
        raise_zorder: bool = True,
    ) -> WindowOpResult: ...
    def minimize_window(self, hwnd: int) -> WindowOpResult: ...


if IS_WINDOWS:
    import ctypes
    from ctypes import wintypes

    class _RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class _MONITORINFOEXW(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", _RECT),
            ("rcWork", _RECT),
            ("dwFlags", wintypes.DWORD),
            ("szDevice", wintypes.WCHAR * 32),
        ]

    class _WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.UINT),
            ("flags", wintypes.UINT),
            ("showCmd", wintypes.UINT),
            ("ptMinPosition", _POINT),
            ("ptMaxPosition", _POINT),
            ("rcNormalPosition", _RECT),
        ]

    _MONITORENUMPROC = ctypes.WINFUNCTYPE(
        wintypes.BOOL,
        wintypes.HMONITOR,
        wintypes.HDC,
        ctypes.POINTER(_RECT),
        wintypes.LPARAM,
    )
    _WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi", use_last_error=True)
    try:
        _shcore = ctypes.WinDLL("shcore", use_last_error=True)
    except OSError:
        _shcore = None
    try:
        _shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    except OSError:
        _shell32 = None

    # ── 명시적 Win32 함수 시그니처 선언 (64비트 핸들/반환값 안전성) ──
    if hasattr(_user32, "SetProcessDpiAwarenessContext"):
        _user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        _user32.SetProcessDpiAwarenessContext.restype = wintypes.BOOL

    _user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
    _user32.GetAsyncKeyState.restype = ctypes.c_short

    _user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    _user32.GetSystemMetrics.restype = ctypes.c_int

    _user32.GetCursorPos.argtypes = [ctypes.POINTER(_POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL

    _user32.GetForegroundWindow.argtypes = []
    _user32.GetForegroundWindow.restype = wintypes.HWND

    _user32.EnumDisplayMonitors.argtypes = [
        wintypes.HDC,
        ctypes.POINTER(_RECT),
        _MONITORENUMPROC,
        wintypes.LPARAM,
    ]
    _user32.EnumDisplayMonitors.restype = wintypes.BOOL

    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFOEXW)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL

    _user32.EnumWindows.argtypes = [_WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumWindows.restype = wintypes.BOOL

    _user32.EnumChildWindows.argtypes = [wintypes.HWND, _WNDENUMPROC, wintypes.LPARAM]
    _user32.EnumChildWindows.restype = wintypes.BOOL

    _user32.IsWindow.argtypes = [wintypes.HWND]
    _user32.IsWindow.restype = wintypes.BOOL

    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsWindowVisible.restype = wintypes.BOOL

    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.IsIconic.restype = wintypes.BOOL

    _user32.IsZoomed.argtypes = [wintypes.HWND]
    _user32.IsZoomed.restype = wintypes.BOOL

    _user32.IsHungAppWindow.argtypes = [wintypes.HWND]
    _user32.IsHungAppWindow.restype = wintypes.BOOL

    _user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.GetWindowLongW.restype = wintypes.LONG

    _user32.GetWindowTextLengthW.argtypes = [wintypes.HWND]
    _user32.GetWindowTextLengthW.restype = ctypes.c_int

    _user32.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetWindowTextW.restype = ctypes.c_int

    _user32.GetClassNameW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
    _user32.GetClassNameW.restype = ctypes.c_int

    _user32.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(_RECT)]
    _user32.GetWindowRect.restype = wintypes.BOOL

    _user32.GetWindowPlacement.argtypes = [wintypes.HWND, ctypes.POINTER(_WINDOWPLACEMENT)]
    _user32.GetWindowPlacement.restype = wintypes.BOOL

    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.GetWindowThreadProcessId.restype = wintypes.DWORD

    _user32.GetWindow.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetWindow.restype = wintypes.HWND

    _user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    _user32.GetAncestor.restype = wintypes.HWND

    _user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    _user32.AttachThreadInput.restype = wintypes.BOOL

    _user32.BringWindowToTop.argtypes = [wintypes.HWND]
    _user32.BringWindowToTop.restype = wintypes.BOOL

    _user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    _user32.SetForegroundWindow.restype = wintypes.BOOL

    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindow.restype = wintypes.BOOL

    _user32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.ShowWindowAsync.restype = wintypes.BOOL

    _user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]
    _user32.SetWindowPos.restype = wintypes.BOOL

    _user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    _user32.RegisterHotKey.restype = wintypes.BOOL

    _user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    _user32.UnregisterHotKey.restype = wintypes.BOOL

    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
    _kernel32.CreateMutexW.restype = wintypes.HANDLE

    _kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    _kernel32.CloseHandle.restype = wintypes.BOOL

    _kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    _kernel32.OpenProcess.restype = wintypes.HANDLE

    _kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE,
        wintypes.DWORD,
        wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD),
    ]
    _kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL

    _kernel32.GetCurrentThreadId.argtypes = []
    _kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    if hasattr(_kernel32, "GetDllDirectoryW"):
        _kernel32.GetDllDirectoryW.argtypes = [wintypes.DWORD, wintypes.LPWSTR]
        _kernel32.GetDllDirectoryW.restype = wintypes.DWORD

    if hasattr(_kernel32, "SetDllDirectoryW"):
        _kernel32.SetDllDirectoryW.argtypes = [wintypes.LPCWSTR]
        _kernel32.SetDllDirectoryW.restype = wintypes.BOOL

    if hasattr(_kernel32, "GetApplicationUserModelId"):
        _kernel32.GetApplicationUserModelId.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(wintypes.UINT),
            wintypes.LPWSTR,
        ]
        _kernel32.GetApplicationUserModelId.restype = wintypes.LONG

    _dwmapi.DwmGetWindowAttribute.argtypes = [
        wintypes.HWND,
        wintypes.DWORD,
        ctypes.c_void_p,
        wintypes.DWORD,
    ]
    _dwmapi.DwmGetWindowAttribute.restype = ctypes.c_long

    if _shcore is not None:
        if hasattr(_shcore, "SetProcessDpiAwareness"):
            _shcore.SetProcessDpiAwareness.argtypes = [ctypes.c_int]
            _shcore.SetProcessDpiAwareness.restype = ctypes.c_long
        if hasattr(_shcore, "GetDpiForMonitor"):
            _shcore.GetDpiForMonitor.argtypes = [
                wintypes.HMONITOR,
                ctypes.c_int,
                ctypes.POINTER(wintypes.UINT),
                ctypes.POINTER(wintypes.UINT),
            ]
            _shcore.GetDpiForMonitor.restype = ctypes.c_long

    if _shell32 is not None and hasattr(_shell32, "IsUserAnAdmin"):
        _shell32.IsUserAnAdmin.argtypes = []
        _shell32.IsUserAnAdmin.restype = wintypes.BOOL


def set_dpi_awareness_v2() -> bool:
    """앱 시작 직후 Per-Monitor DPI Aware V2를 활성화한다."""
    if not IS_WINDOWS:
        return False
    try:
        if hasattr(_user32, "SetProcessDpiAwarenessContext"):
            if _user32.SetProcessDpiAwarenessContext(
                ctypes.c_void_p(DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2)
            ):
                return True
    except Exception:
        pass
    try:
        if _shcore is not None and hasattr(_shcore, "SetProcessDpiAwareness"):
            _shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
            return True
    except Exception:
        pass
    return False


def is_process_elevated() -> bool:
    """현재 프로세스가 관리자 권한(UAC 상승)으로 실행 중인지 확인한다."""
    if not IS_WINDOWS or _shell32 is None or not hasattr(_shell32, "IsUserAnAdmin"):
        return False
    try:
        return bool(_shell32.IsUserAnAdmin())
    except Exception:
        return False


def set_window_physical_rect(hwnd: int, rect: PixelRect, topmost: bool = True) -> bool:
    """Win32 SetWindowPos로 창을 물리 픽셀 좌표에 직접 배치한다 (DPI 배율 125%/150% 정확 일치)."""
    if not IS_WINDOWS or not hwnd:
        return False
    insert_after = wintypes.HWND(HWND_TOPMOST if topmost else HWND_TOP)
    flags = SWP_NOACTIVATE | SWP_SHOWWINDOW
    return bool(
        _user32.SetWindowPos(
            wintypes.HWND(hwnd),
            insert_after,
            int(rect.left),
            int(rect.top),
            max(1, int(rect.width)),
            max(1, int(rect.height)),
            flags,
        )
    )


def get_window_physical_rect(hwnd: int) -> PixelRect | None:
    """Win32 GetWindowRect로 창의 현재 물리 픽셀 좌표를 읽는다."""
    if not IS_WINDOWS or not hwnd:
        return None
    wr = _RECT()
    if not _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wr)):
        return None
    return _rect_to_pixel(wr)


def set_app_user_model_id(app_id: str) -> None:
    """작업 표시줄이 이 앱을 자기 이름과 아이콘으로 묶게 한다 (python.exe 로 묶이지 않게)."""
    if not IS_WINDOWS:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(ctypes.c_wchar_p(app_id))
    except (AttributeError, OSError):
        pass


def round_window_corners(hwnd: int) -> None:
    """Windows 11 에서 테두리 없는 창에 둥근 모서리와 그림자를 준다 (지원하지 않으면 그대로)."""
    if not IS_WINDOWS:
        return
    try:
        value = ctypes.c_int(2)  # DWMWCP_ROUND
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(hwnd), 33, ctypes.byref(value), ctypes.sizeof(value)
        )
    except (AttributeError, OSError):
        pass


def get_dll_directory() -> str | None:
    """현재 프로세스의 SetDllDirectory 설정 값을 읽는다."""
    if not IS_WINDOWS or not hasattr(_kernel32, "GetDllDirectoryW"):
        return None
    try:
        buf = ctypes.create_unicode_buffer(1024)
        length = _kernel32.GetDllDirectoryW(len(buf), buf)
        if length > 0:
            return buf.value
    except Exception:
        pass
    return None


def set_dll_directory(path: str | None) -> bool:
    """SetDllDirectoryW 래퍼 (자식 프로세스 실행 전후 PyInstaller DLL 경로 격리용)."""
    if not IS_WINDOWS or not hasattr(_kernel32, "SetDllDirectoryW"):
        return False
    try:
        return bool(_kernel32.SetDllDirectoryW(path))
    except Exception:
        return False


class NamedMutex:
    """Windows Named Mutex 기반 단일 인스턴스 잠금."""

    def __init__(self, name: str) -> None:
        self._name = name
        self._handle = None
        self.already_exists = False

    def acquire(self) -> bool:
        """잠금을 획득하면 True, 이미 다른 인스턴스가 실행 중이면 False."""
        if not IS_WINDOWS:
            return True
        ctypes.set_last_error(0)
        handle = _kernel32.CreateMutexW(None, False, self._name)
        err = ctypes.get_last_error()
        self._handle = handle
        if err == ERROR_ALREADY_EXISTS:
            self.already_exists = True
            return False
        return bool(handle)

    def release(self) -> None:
        if not IS_WINDOWS or not self._handle:
            return
        try:
            _kernel32.CloseHandle(self._handle)
        except Exception:
            pass
        self._handle = None


def _rect_to_pixel(rc) -> PixelRect:
    return PixelRect(int(rc.left), int(rc.top), int(rc.right), int(rc.bottom))


def is_key_down(vk_code: int) -> bool:
    """가상 키가 현재 눌려 있는지 확인 (Shift/마우스 버튼/Esc 판별)."""
    if not IS_WINDOWS:
        return False
    # GetAsyncKeyState 는 물리 단추를 본다. 왼손용으로 단추를 바꾼 마우스는 오른쪽 단추로 창을 끈다
    if vk_code == VK_LBUTTON and _user32.GetSystemMetrics(SM_SWAPBUTTON):
        vk_code = VK_RBUTTON
    return bool(_user32.GetAsyncKeyState(vk_code) & 0x8000)


def get_cursor_pos() -> tuple[int, int]:
    """현재 마우스 커서의 물리 화면 좌표(px) 반환."""
    if not IS_WINDOWS:
        return (0, 0)
    pt = _POINT()
    if _user32.GetCursorPos(ctypes.byref(pt)):
        return (int(pt.x), int(pt.y))
    return (0, 0)


def get_foreground_hwnd() -> int:
    if not IS_WINDOWS:
        return 0
    return int(_user32.GetForegroundWindow() or 0)


class Win32Backend:
    """실제 Windows Win32/DWM API 호출 백엔드."""

    def get_own_pid(self) -> int:
        return os.getpid()

    def is_window_alive(self, hwnd: int) -> bool:
        if not IS_WINDOWS or not hwnd:
            return False
        return bool(_user32.IsWindow(wintypes.HWND(hwnd)))

    def is_window_shown(self, hwnd: int) -> bool:
        """숨기지 않은 창인지. 최소화했거나 다른 가상 데스크톱에 있는 창도 숨긴 창은 아니다."""
        if not IS_WINDOWS or not hwnd:
            return False
        return bool(_user32.IsWindowVisible(wintypes.HWND(hwnd)))

    def is_window_hung(self, hwnd: int) -> bool:
        if not IS_WINDOWS or not hwnd:
            return False
        return bool(_user32.IsHungAppWindow(wintypes.HWND(hwnd)))

    def enumerate_monitors(self) -> list[MonitorInfo]:
        if not IS_WINDOWS:
            return []

        raw_monitors: list[MonitorInfo] = []

        def _callback(hmon, _hdc, _lprc, _data) -> bool:
            info = _MONITORINFOEXW()
            info.cbSize = ctypes.sizeof(_MONITORINFOEXW)
            if _user32.GetMonitorInfoW(hmon, ctypes.byref(info)):
                dpi_x = wintypes.UINT(96)
                dpi_y = wintypes.UINT(96)
                if _shcore is not None and hasattr(_shcore, "GetDpiForMonitor"):
                    try:
                        res = _shcore.GetDpiForMonitor(
                            hmon,
                            MDT_EFFECTIVE_DPI,
                            ctypes.byref(dpi_x),
                            ctypes.byref(dpi_y),
                        )
                        if res != 0:
                            dpi_x.value = 96
                            dpi_y.value = 96
                    except Exception:
                        dpi_x.value = 96
                        dpi_y.value = 96
                raw_monitors.append(
                    MonitorInfo(
                        index=0,
                        device_name=str(info.szDevice),
                        is_primary=bool(info.dwFlags & MONITORINFOF_PRIMARY),
                        work_rect=_rect_to_pixel(info.rcWork),
                        monitor_rect=_rect_to_pixel(info.rcMonitor),
                        dpi_x=int(dpi_x.value or 96),
                        dpi_y=int(dpi_y.value or 96),
                    )
                )
            return True

        cb = _MONITORENUMPROC(_callback)
        _user32.EnumDisplayMonitors(None, None, cb, 0)

        # 왼쪽 -> 오른쪽, 위 -> 아래 순으로 안정 정렬
        raw_monitors.sort(key=lambda m: (m.monitor_rect.left, m.monitor_rect.top, not m.is_primary))
        for idx, mon in enumerate(raw_monitors):
            mon.index = idx
        return raw_monitors

    def _query_process_info(self, pid: int) -> tuple[str, str]:
        """프로세스의 (exe_path, aumid)를 조회한다."""
        if not IS_WINDOWS or pid <= 0:
            return "", ""
        handle = _kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return "", ""
        try:
            exe_path = ""
            buf_len = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(buf_len.value)
            if _kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(buf_len)):
                exe_path = buf.value

            aumid = ""
            if hasattr(_kernel32, "GetApplicationUserModelId"):
                aumid_len = wintypes.UINT(260)
                aumid_buf = ctypes.create_unicode_buffer(aumid_len.value)
                rc = _kernel32.GetApplicationUserModelId(
                    handle, ctypes.byref(aumid_len), aumid_buf
                )
                if rc == ERROR_INSUFFICIENT_BUFFER and 0 < aumid_len.value <= 512:
                    aumid_buf = ctypes.create_unicode_buffer(aumid_len.value)
                    rc = _kernel32.GetApplicationUserModelId(
                        handle, ctypes.byref(aumid_len), aumid_buf
                    )
                if rc == 0:
                    aumid = aumid_buf.value.strip()
            return exe_path, aumid
        finally:
            _kernel32.CloseHandle(handle)

    def _find_uwp_child_pid(self, hwnd: int, host_pid: int) -> int | None:
        """ApplicationFrameHost.exe 창 내부의 자식 CoreWindow PID를 찾아 실제 UWP 앱을 식별한다."""
        if not IS_WINDOWS or not hwnd:
            return None
        found_pid: list[int] = []

        def _child_cb(child_hwnd, _lparam) -> bool:
            c_pid = wintypes.DWORD(0)
            _user32.GetWindowThreadProcessId(child_hwnd, ctypes.byref(c_pid))
            if c_pid.value and int(c_pid.value) != host_pid:
                cls_buf = ctypes.create_unicode_buffer(128)
                _user32.GetClassNameW(child_hwnd, cls_buf, len(cls_buf))
                if cls_buf.value == "Windows.UI.Core.CoreWindow" or not found_pid:
                    found_pid.insert(0, int(c_pid.value))
                    if cls_buf.value == "Windows.UI.Core.CoreWindow":
                        return False
            return True

        cb = _WNDENUMPROC(_child_cb)
        _user32.EnumChildWindows(wintypes.HWND(hwnd), cb, 0)
        return found_pid[0] if found_pid else None

    def _is_cloaked(self, hwnd: int) -> bool:
        if not IS_WINDOWS:
            return False
        cloaked = wintypes.DWORD(0)
        hr = _dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_CLOAKED,
            ctypes.byref(cloaked),
            ctypes.sizeof(cloaked),
        )
        return hr == 0 and cloaked.value != 0

    def get_window_rects(self, hwnd: int) -> tuple[PixelRect, PixelRect] | None:
        if not IS_WINDOWS or not hwnd or not _user32.IsWindow(wintypes.HWND(hwnd)):
            return None
        wr = _RECT()
        if not _user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(wr)):
            return None
        win_rect = _rect_to_pixel(wr)

        ext = _RECT()
        hr = _dwmapi.DwmGetWindowAttribute(
            wintypes.HWND(hwnd),
            DWMWA_EXTENDED_FRAME_BOUNDS,
            ctypes.byref(ext),
            ctypes.sizeof(ext),
        )
        ext_rect = _rect_to_pixel(ext) if hr == 0 else win_rect
        return (win_rect, ext_rect)

    def _get_normal_rect(self, hwnd: int, monitors: list[MonitorInfo]) -> PixelRect | None:
        wp = _WINDOWPLACEMENT()
        wp.length = ctypes.sizeof(_WINDOWPLACEMENT)
        if not _user32.GetWindowPlacement(wintypes.HWND(hwnd), ctypes.byref(wp)):
            return None
        raw_normal = _rect_to_pixel(wp.rcNormalPosition)
        if raw_normal.width < 40 or raw_normal.height < 40:
            return None
        screen = workspace_rect_to_screen_rect(raw_normal, monitors)
        # rcNormalPosition 은 좌·우·아래의 보이지 않는 테두리까지 센 값이다. 저장은 눈에 보이는 크기로 하므로 그만큼 뺀다
        b = self._invisible_border(hwnd, find_monitor_for_rect(monitors, screen).dpi_x)
        return PixelRect(screen.left + b, screen.top, screen.right - b, screen.bottom - b)

    def _invisible_border(self, hwnd: int, dpi: int) -> int:
        """최소화된 창은 DWM 이 보이는 테두리를 알려 주지 않아, 크기를 바꿀 수 있는 창의 투명 테두리 폭을 계산한다."""
        if not _user32.GetWindowLongW(wintypes.HWND(hwnd), GWL_STYLE) & WS_THICKFRAME:
            return 0
        frame = _user32.GetSystemMetrics(SM_CXSIZEFRAME) + _user32.GetSystemMetrics(SM_CXPADDEDBORDER)
        if hasattr(_user32, "GetSystemMetricsForDpi"):
            frame = _user32.GetSystemMetricsForDpi(SM_CXSIZEFRAME, dpi) + _user32.GetSystemMetricsForDpi(SM_CXPADDEDBORDER, dpi)
        return max(0, frame - 1)  # 마지막 1px 은 눈에 보이는 테두리다

    def _get_show_state(self, hwnd: int) -> str:
        h = wintypes.HWND(hwnd)
        if _user32.IsIconic(h):
            return "minimized"
        if _user32.IsZoomed(h):
            return "maximized"
        return "normal"

    def inspect_window(
        self,
        hwnd: int,
        monitors: list[MonitorInfo],
        include_tool_windows: bool = False,
    ) -> LiveWindow | None:
        """단일 HWND를 검사해 일반 창(또는 opt-in 툴윈도우)이면 LiveWindow로 반환."""
        h = wintypes.HWND(hwnd)
        if not IS_WINDOWS or not hwnd or not _user32.IsWindow(h):
            return None
        if not _user32.IsWindowVisible(h):
            return None

        # n8: 배경 스레드가 자체 창 제목(GetWindowTextW -> WM_GETTEXT)을 읽으며 UI 스레드를 기다리지 않도록 먼저 제외
        pid = wintypes.DWORD(0)
        _user32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        effective_pid = int(pid.value)
        if effective_pid == self.get_own_pid():
            return None

        style = _user32.GetWindowLongW(h, GWL_STYLE)
        ex_style = _user32.GetWindowLongW(h, GWL_EXSTYLE)
        if style & WS_CHILD:
            return None
        if ex_style & WS_EX_NOACTIVATE:
            return None

        is_tool = bool(ex_style & WS_EX_TOOLWINDOW)
        if is_tool and not include_tool_windows:
            return None

        if self._is_cloaked(hwnd):
            return None

        title_len = _user32.GetWindowTextLengthW(h)
        title_buf = ctypes.create_unicode_buffer(max(1, title_len + 1))
        _user32.GetWindowTextW(h, title_buf, len(title_buf))
        title = title_buf.value.strip()

        cls_buf = ctypes.create_unicode_buffer(256)
        _user32.GetClassNameW(h, cls_buf, len(cls_buf))
        class_name = cls_buf.value.strip()

        if not title and not is_tool:
            return None

        rects = self.get_window_rects(hwnd)
        if rects is None:
            return None
        win_rect, ext_rect = rects

        show_state = self._get_show_state(hwnd)
        if show_state != "minimized" and (ext_rect.width < 80 or ext_rect.height < 40):
            return None

        normal_rect: PixelRect | None = None
        if show_state == "minimized":
            normal_rect = self._get_normal_rect(hwnd, monitors)

        exe_path, aumid = self._query_process_info(effective_pid)
        exe_name = os.path.basename(exe_path) if exe_path else ""

        # UWP 프레임 창(ApplicationFrameHost.exe)은 자식 CoreWindow 프로세스로 실제 앱 식별
        if exe_name.lower() == "applicationframehost.exe":
            child_pid = self._find_uwp_child_pid(hwnd, effective_pid)
            if child_pid:
                c_path, c_aumid = self._query_process_info(child_pid)
                if c_path:
                    exe_path = c_path
                    exe_name = os.path.basename(c_path)
                if c_aumid:
                    aumid = c_aumid

        if not exe_name:
            return None

        owner_hwnd = int(_user32.GetWindow(h, GW_OWNER) or 0)
        ref_rect = normal_rect if (show_state == "minimized" and normal_rect is not None) else ext_rect
        mon = find_monitor_for_rect(monitors, ref_rect)
        return LiveWindow(
            hwnd=int(hwnd),
            pid=effective_pid,
            exe_name=exe_name,
            exe_path=exe_path,
            class_name=class_name,
            title=title or exe_name,
            rect=win_rect,
            extended_rect=ext_rect,
            monitor_index=mon.index,
            show_state=show_state,
            is_tool_window=is_tool,
            owner_hwnd=owner_hwnd,
            aumid=aumid,
            normal_rect=normal_rect,
        )

    def enumerate_windows(self, include_tool_windows: bool = False) -> list[LiveWindow]:
        if not IS_WINDOWS:
            return []
        monitors = self.enumerate_monitors()
        found: list[LiveWindow] = []

        def _cb(hwnd, _lparam) -> bool:
            try:
                lw = self.inspect_window(int(hwnd), monitors, include_tool_windows=include_tool_windows)
                if lw is not None:
                    found.append(lw)
            except Exception:
                pass
            return True

        cb = _WNDENUMPROC(_cb)
        _user32.EnumWindows(cb, 0)
        return found

    @staticmethod
    def _show_async_denied(h, command: int) -> bool:
        """ShowWindowAsync 를 부르고, 관리자 권한 창이라 거부됐는지 돌려준다."""
        ctypes.set_last_error(0)
        return not _user32.ShowWindowAsync(h, command) and ctypes.get_last_error() == ERROR_ACCESS_DENIED

    @staticmethod
    def _restore_denied() -> WindowOpResult:
        return WindowOpResult(
            ok=False,
            access_denied=True,
            error_code=ERROR_ACCESS_DENIED,
            message="관리자 권한으로 실행된 프로그램이라 이동할 수 없습니다.",
        )

    def restore_window(self, hwnd: int) -> WindowOpResult:
        """최소화 또는 최대화 상태의 창을 일반(normal) 상태로 안전하게 비동기 복원한다.

        최대화 → 최소화되었던 창은 SW_RESTORE 1회 후 최대화로 복귀하므로,
        IsZoomed 상태를 재확인하여 필요 시 한 번 더 SW_RESTORE를 수행한다.
        """
        if not IS_WINDOWS:
            return WindowOpResult(ok=False, message="Windows 환경에서만 창 복원이 지원됩니다.")
        h = wintypes.HWND(hwnd)
        if not _user32.IsWindow(h):
            return WindowOpResult(ok=False, message="대상 창이 이미 닫혔습니다.")
        if _user32.IsHungAppWindow(h):
            return WindowOpResult(
                ok=False,
                is_hung=True,
                message="대상 프로그램이 현재 응답하지 않아 복원을 건너뛰었습니다.",
            )

        if _user32.IsIconic(h):
            if self._show_async_denied(h, SW_RESTORE):
                return self._restore_denied()
            deadline = time.monotonic() + 1.2
            while _user32.IsIconic(h) and time.monotonic() < deadline:
                if not _user32.IsWindow(h):
                    return WindowOpResult(ok=False, message="대상 창이 이미 닫혔습니다.")
                if _user32.IsHungAppWindow(h):
                    return WindowOpResult(
                        ok=False,
                        is_hung=True,
                        message="대상 프로그램이 현재 응답하지 않아 복원을 건너뛰었습니다.",
                    )
                time.sleep(0.02)

        if _user32.IsZoomed(h):
            if self._show_async_denied(h, SW_RESTORE):
                return self._restore_denied()
            deadline = time.monotonic() + 1.2
            while _user32.IsZoomed(h) and time.monotonic() < deadline:
                if not _user32.IsWindow(h):
                    return WindowOpResult(ok=False, message="대상 창이 이미 닫혔습니다.")
                if _user32.IsHungAppWindow(h):
                    return WindowOpResult(
                        ok=False,
                        is_hung=True,
                        message="대상 프로그램이 현재 응답하지 않아 복원을 건너뛰었습니다.",
                    )
                time.sleep(0.02)

        if _user32.IsIconic(h) or _user32.IsZoomed(h):
            return WindowOpResult(
                ok=False,
                message="창이 제한 시간 내에 일반 상태로 복원되지 않았습니다.",
            )

        return WindowOpResult(ok=True)

    def _safe_bring_to_front(self, hwnd: int) -> bool:
        """포커스 복귀 시도 — 반환값을 확인하고 포그라운드 잠금 시 HWND_TOP z-order를 별도 적용."""
        if not IS_WINDOWS:
            return False
        h = wintypes.HWND(hwnd)
        try:
            fg = _user32.GetForegroundWindow()
            if fg == hwnd:
                return True
            fg_tid = _user32.GetWindowThreadProcessId(fg, None) if fg else 0
            cur_tid = _kernel32.GetCurrentThreadId()
            attached = False
            # 응답 없는 창의 스레드에 입력을 묶으면 이 스레드도 그 창이 풀릴 때까지 같이 멈춘다
            if fg_tid and fg_tid != cur_tid and not _user32.IsHungAppWindow(fg):
                attached = bool(_user32.AttachThreadInput(cur_tid, fg_tid, True))
            try:
                _user32.BringWindowToTop(h)
                ok = bool(_user32.SetForegroundWindow(h))
            finally:
                if attached:
                    _user32.AttachThreadInput(cur_tid, fg_tid, False)
            if not ok:
                # 포그라운드 잠금으로 활성화만 거부된 경우에도 z-order를 맨 앞으로 올려 시각적 순서 유지
                _user32.SetWindowPos(
                    h,
                    wintypes.HWND(HWND_TOP),
                    0,
                    0,
                    0,
                    0,
                    SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_ASYNCWINDOWPOS,
                )
            return ok
        except Exception:
            return False

    def move_and_show_window(
        self,
        hwnd: int,
        target_rect: PixelRect,
        show_state: str,
        bring_to_front: bool = True,
        raise_zorder: bool = True,
    ) -> WindowOpResult:
        if not IS_WINDOWS:
            return WindowOpResult(ok=False, message="Windows 환경에서만 창 이동이 지원됩니다.")
        h = wintypes.HWND(hwnd)
        if not _user32.IsWindow(h):
            return WindowOpResult(ok=False, message="대상 창이 이미 닫혔습니다.")
        if _user32.IsHungAppWindow(h):
            return WindowOpResult(
                ok=False,
                is_hung=True,
                message="대상 프로그램이 현재 응답하지 않아 이동을 건너뛰었습니다.",
            )

        # 최소화/최대화 상태가 남아 있다면 먼저 일반 상태로 복원
        if _user32.IsIconic(h) or _user32.IsZoomed(h):
            restored = self.restore_window(hwnd)
            if not restored.ok:
                return restored

        # 이동 전 DWM 테두리 여백을 기록해 이동 후 여백 변화(복원 지연·혼합 DPI) 재측정 보정에 활용
        pre_desired_visual: PixelRect | None = None
        if show_state == "normal":
            pre_rects = self.get_window_rects(hwnd)
            if pre_rects is not None:
                ml, mt, mr, mb = compute_dwm_border_margins(pre_rects[0], pre_rects[1])
                pre_desired_visual = PixelRect(
                    left=target_rect.left + ml,
                    top=target_rect.top + mt,
                    right=target_rect.right - mr,
                    bottom=target_rect.bottom - mb,
                )

        flags = SWP_SHOWWINDOW | SWP_ASYNCWINDOWPOS
        if not raise_zorder:
            flags |= SWP_NOZORDER
        if not bring_to_front:
            flags |= SWP_NOACTIVATE

        ctypes.set_last_error(0)
        ok = bool(
            _user32.SetWindowPos(
                h,
                wintypes.HWND(HWND_TOP),
                int(target_rect.left),
                int(target_rect.top),
                max(1, int(target_rect.width)),
                max(1, int(target_rect.height)),
                flags,
            )
        )
        err = ctypes.get_last_error()
        if not ok:
            if err == ERROR_ACCESS_DENIED:
                return WindowOpResult(
                    ok=False,
                    access_denied=True,
                    error_code=err,
                    message="관리자 권한으로 실행된 프로그램이라 이동할 수 없습니다.",
                )
            return WindowOpResult(
                ok=False,
                error_code=err,
                message=f"창 위치를 변경하지 못했습니다 (Win32 오류 {err}).",
            )

        # 혼합 DPI(WM_DPICHANGED) 또는 복원 직후 여백 변화: 이동 후 실제 사각형·DWM 여백 재측정 및 1회 보정
        if show_state == "normal":
            time.sleep(0.05)
            after = self.get_window_rects(hwnd)
            if after is not None:
                actual_win_rect, actual_ext_rect = after
                retarget = (
                    compensate_dwm_rect(pre_desired_visual, actual_win_rect, actual_ext_rect)
                    if pre_desired_visual is not None
                    else target_rect
                )
                if rects_differ_significantly(retarget, actual_win_rect, tolerance=4):
                    _user32.SetWindowPos(
                        h,
                        wintypes.HWND(HWND_TOP),
                        int(retarget.left),
                        int(retarget.top),
                        max(1, int(retarget.width)),
                        max(1, int(retarget.height)),
                        flags,
                    )

        if show_state == "maximized":
            _user32.ShowWindowAsync(h, SW_SHOWMAXIMIZED)

        focus_failed = False
        if bring_to_front:
            if not self._safe_bring_to_front(hwnd):
                focus_failed = True
        return WindowOpResult(ok=True, focus_failed=focus_failed)

    def minimize_window(self, hwnd: int) -> WindowOpResult:
        if not IS_WINDOWS:
            return WindowOpResult(ok=False, message="Windows 전용 기능입니다.")
        h = wintypes.HWND(hwnd)
        if not _user32.IsWindow(h):
            return WindowOpResult(ok=True)
        if _user32.IsHungAppWindow(h):
            return WindowOpResult(
                ok=False,
                is_hung=True,
                message="응답 없는 창은 최소화하지 않고 건너뛰었습니다.",
            )
        ctypes.set_last_error(0)
        ok = bool(_user32.ShowWindowAsync(h, SW_MINIMIZE))
        err = ctypes.get_last_error()
        if not ok and err == ERROR_ACCESS_DENIED:
            return WindowOpResult(
                ok=False,
                access_denied=True,
                error_code=err,
                message="관리자 권한 창은 최소화할 수 없습니다.",
            )
        return WindowOpResult(ok=True)
