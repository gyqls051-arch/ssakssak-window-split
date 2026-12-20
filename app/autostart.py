"""Windows 시작 시 자동 실행(HKCU Run 레지스트리) 관리."""

from __future__ import annotations

import os
import sys

IS_WINDOWS = sys.platform == "win32"
RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
from app import AUTOSTART_VALUE_NAME as VALUE_NAME  # noqa: E402  (시험용 빌드는 다른 값 이름)


def build_startup_command() -> str:
    """현재 실행 환경(PyInstaller exe vs Python 스크립트)에 맞는 안전한 시작 명령 문자열 생성."""
    if getattr(sys, "frozen", False):
        return f'"{os.path.abspath(sys.executable)}" --minimized'
    script = os.path.abspath(sys.argv[0])
    python_exe = os.path.abspath(sys.executable)
    return f'"{python_exe}" "{script}" --minimized'


def is_autostart_enabled() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, VALUE_NAME)
            return bool(str(val).strip())
    except FileNotFoundError:
        return False
    except OSError:
        return False


def set_autostart_enabled(enabled: bool) -> tuple[bool, str]:
    """Windows 로그인 시 자동 실행 등록/해제."""
    if not IS_WINDOWS:
        return False, "Windows 환경에서만 자동 실행 등록을 지원합니다."
    import winreg

    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY_PATH,
            0,
            winreg.KEY_SET_VALUE,
        ) as key:
            if enabled:
                winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ, build_startup_command())
            else:
                try:
                    winreg.DeleteValue(key, VALUE_NAME)
                except FileNotFoundError:
                    pass
        return True, ""
    except OSError as exc:
        return False, f"시작 프로그램 설정을 변경하지 못했습니다: {exc}"
