"""실제 Windows 바탕화면에서 창을 열고 재는 도구 모음 (표준 라이브러리만 쓴다)."""

from __future__ import annotations

import ctypes
import functools
import json
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes as w
from pathlib import Path

HERE = Path(__file__).resolve().parent
u32 = ctypes.WinDLL("user32", use_last_error=True)
k32 = ctypes.WinDLL("kernel32", use_last_error=True)
adv = ctypes.WinDLL("advapi32", use_last_error=True)
dwm = ctypes.WinDLL("dwmapi")
sh32 = ctypes.WinDLL("shell32")

u32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
u32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
WNDENUM = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
for _name in ("GetForegroundWindow", "GetWindow", "WindowFromPoint", "GetAncestor"):
    getattr(u32, _name).restype = w.HWND
u32.WindowFromPoint.argtypes = [w.POINT]
u32.GetWindow.argtypes = [w.HWND, w.UINT]
u32.SetWindowPos.argtypes = [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]
u32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
k32.OpenProcess.restype = w.HANDLE
k32.GetCurrentProcess.restype = w.HANDLE
k32.WaitForSingleObject.argtypes = [w.HANDLE, w.DWORD]
k32.TerminateProcess.argtypes = [w.HANDLE, w.UINT]
k32.GetExitCodeProcess.argtypes = [w.HANDLE, ctypes.POINTER(w.DWORD)]

WM_CLOSE = 0x10
VK = {"ctrl": 0x11, "alt": 0x12, "shift": 0x10, "esc": 0x1B, "enter": 0x0D, "space": 0x20, "tab": 0x09}


# ── 창 재기 ────────────────────────────────────────────────
def visible_rect(hwnd: int) -> tuple[int, int, int, int]:
    """눈에 보이는 테두리(DWM extended frame bounds)."""
    r = w.RECT()
    if dwm.DwmGetWindowAttribute(w.HWND(hwnd), 9, ctypes.byref(r), ctypes.sizeof(r)) != 0:
        return window_rect(hwnd)
    return (r.left, r.top, r.right, r.bottom)


def window_rect(hwnd: int) -> tuple[int, int, int, int]:
    r = w.RECT()
    u32.GetWindowRect(w.HWND(hwnd), ctypes.byref(r))
    return (r.left, r.top, r.right, r.bottom)


def state(hwnd: int) -> str:
    h = w.HWND(hwnd)
    return "min" if u32.IsIconic(h) else "max" if u32.IsZoomed(h) else "normal"


def title(hwnd: int) -> str:
    buf = ctypes.create_unicode_buffer(512)
    u32.InternalGetWindowText(w.HWND(hwnd), buf, 512)
    return buf.value


def pid_of(hwnd: int) -> int:
    p = w.DWORD()
    u32.GetWindowThreadProcessId(w.HWND(hwnd), ctypes.byref(p))
    return p.value


def windows(visible_only: bool = True) -> list[int]:
    out: list[int] = []

    def cb(h, _l):
        if not visible_only or u32.IsWindowVisible(w.HWND(h)):
            out.append(int(h))
        return True

    u32.EnumWindows(WNDENUM(cb), 0)
    return out


def find(text: str = "", pid: int = 0, exact: bool = True) -> int:
    for h in windows():
        t = title(h)
        if (not pid or pid_of(h) == pid) and (t == text if exact else text in t) and t:
            return h
    return 0


def wait(fn, timeout: float = 8.0, step: float = 0.05):
    end = time.monotonic() + timeout
    while True:
        v = fn()
        if v or time.monotonic() >= end:
            return v
        time.sleep(step)


def work_area() -> tuple[int, int, int, int]:
    r = w.RECT()
    u32.SystemParametersInfoW(0x30, 0, ctypes.byref(r), 0)
    return (r.left, r.top, r.right, r.bottom)


def move(hwnd: int, x: int, y: int, cx: int, cy: int) -> None:
    u32.ShowWindow(w.HWND(hwnd), 9)
    u32.ShowWindow(w.HWND(hwnd), 1)
    u32.SetWindowPos(w.HWND(hwnd), None, x, y, cx, cy, 0x14)


def show(hwnd: int, cmd: int) -> None:
    u32.ShowWindow(w.HWND(hwnd), cmd)


def on_top(hwnd: int, x: int = 0, y: int = 0) -> str:
    """그 점(없으면 창 한가운데)을 눌렀을 때 실제로 눌리는 창의 제목. 그 창 자신이면 빈 글."""
    v = visible_rect(hwnd)
    hit = u32.WindowFromPoint(w.POINT(x or (v[0] + v[2]) // 2, y or (v[1] + v[3]) // 2))
    root = u32.GetAncestor(w.HWND(hit), 2)
    return "" if root == hwnd else title(root) or f"제목 없는 창 {root}"


def hotkey_reaches_us(sec: float = 2.0) -> bool:
    """이 스크립트가 등록한 Ctrl+Alt+F8 이 지금 이 상태에서 오는지 (앱이 아니라 환경의 한계인지 가려낸다)."""
    if not u32.RegisterHotKey(None, 78, 0x3, 0x77):
        return False
    press("ctrl", "alt", "f8")
    msg, end, got = w.MSG(), time.monotonic() + sec, False
    while time.monotonic() < end and not got:
        got = bool(u32.PeekMessageW(ctypes.byref(msg), None, 0x312, 0x312, 1))
        time.sleep(0.02)
    u32.UnregisterHotKey(None, 78)
    return got


def close(hwnd: int) -> None:
    u32.PostMessageW(w.HWND(hwnd), WM_CLOSE, 0, 0)


def fg() -> int:
    return int(u32.GetForegroundWindow() or 0)


def set_resolution(cx: int, cy: int) -> bool:
    class DEVMODE(ctypes.Structure):
        _fields_ = [("dmDeviceName", w.WCHAR * 32), ("dmSpecVersion", w.WORD), ("dmDriverVersion", w.WORD),
                    ("dmSize", w.WORD), ("dmDriverExtra", w.WORD), ("dmFields", w.DWORD), ("pad1", ctypes.c_byte * 16),
                    ("dmColor", ctypes.c_short * 5), ("dmFormName", w.WCHAR * 32), ("dmLogPixels", w.WORD),
                    ("dmBitsPerPel", w.DWORD), ("dmPelsWidth", w.DWORD), ("dmPelsHeight", w.DWORD),
                    ("pad2", w.DWORD * 10)]

    dm = DEVMODE()
    dm.dmSize = ctypes.sizeof(DEVMODE)
    if not u32.EnumDisplaySettingsW(None, -1, ctypes.byref(dm)):
        return False
    dm.dmPelsWidth, dm.dmPelsHeight, dm.dmFields = cx, cy, 0x180000
    ok = u32.ChangeDisplaySettingsW(ctypes.byref(dm), 0) == 0
    time.sleep(1.5)
    return ok


# ── 입력 ───────────────────────────────────────────────────
def key(vk: int, up: bool = False) -> None:
    u32.keybd_event(vk, u32.MapVirtualKeyW(vk, 0), 2 if up else 0, 0)
    time.sleep(0.02)


def press(*names: str) -> None:
    codes = [VK.get(n) or (0x70 + int(n[1:]) - 1 if n[0] == "f" and len(n) > 1 else ord(n.upper())) for n in names]
    for c in codes:
        key(c)
    for c in reversed(codes):
        key(c, True)


def mouse_to(x: int, y: int) -> None:
    u32.SetCursorPos(int(x), int(y))
    u32.mouse_event(1, 0, 0, 0, 0)
    time.sleep(0.03)


def button(down: bool) -> None:
    u32.mouse_event(2 if down else 4, 0, 0, 0, 0)
    time.sleep(0.05)


def click(x: int, y: int) -> None:
    mouse_to(x, y)
    button(True)
    button(False)


def drag(x0: int, y0: int, x1: int, y1: int, shift: bool = False, before_drop=None, steps: int = 12) -> None:
    mouse_to(x0, y0)
    if shift:
        key(VK["shift"])
    button(True)
    for i in range(1, steps + 1):
        mouse_to(x0 + (x1 - x0) * i // steps, y0 + (y1 - y0) * i // steps)
        time.sleep(0.03)
    time.sleep(0.25)
    if before_drop:
        before_drop()
    button(False)
    if shift:
        key(VK["shift"], True)


# ── 프로세스 ────────────────────────────────────────────────
class Proc:
    def __init__(self, handle: int, pid: int) -> None:
        self.handle, self.pid = handle, pid

    def alive(self) -> bool:
        return k32.WaitForSingleObject(self.handle, 0) == 0x102

    def wait_exit(self, sec: float) -> bool:
        return k32.WaitForSingleObject(self.handle, int(sec * 1000)) == 0

    def exit_code(self) -> int:
        c = w.DWORD()
        k32.GetExitCodeProcess(self.handle, ctypes.byref(c))
        return c.value

    def kill(self) -> None:
        if self.alive():
            k32.TerminateProcess(self.handle, 1)
            self.wait_exit(5)


class _SI(ctypes.Structure):
    _fields_ = [("cb", w.DWORD), ("r", w.LPWSTR), ("desktop", w.LPWSTR), ("title", w.LPWSTR)] + [
        (f"n{i}", w.DWORD) for i in range(8)] + [("show", w.WORD), ("cb2", w.WORD), ("r2", ctypes.c_void_p),
                                                 ("i", w.HANDLE), ("o", w.HANDLE), ("e", w.HANDLE)]


class _PI(ctypes.Structure):
    _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("pid", w.DWORD), ("tid", w.DWORD)]


@functools.cache
def _user_token() -> w.HANDLE:
    """보통 사용자 권한(관리자 그룹 꺼짐, 중간 무결성) 토큰. 러너 계정은 관리자라 앱을 평소처럼 켜려면 낮춰야 한다."""

    class LABEL(ctypes.Structure):
        _fields_ = [("sid", ctypes.c_void_p), ("attr", w.DWORD)]

    level, tok, sid = w.HANDLE(), w.HANDLE(), ctypes.c_void_p()
    if not adv.SaferCreateLevel(2, 0x20000, 1, ctypes.byref(level), None):
        raise ctypes.WinError(ctypes.get_last_error())
    if not adv.SaferComputeTokenFromLevel(level, None, ctypes.byref(tok), 0, None):
        raise ctypes.WinError(ctypes.get_last_error())
    adv.ConvertStringSidToSidW("S-1-16-8192", ctypes.byref(sid))
    label = LABEL(sid, 0x20)
    if not adv.SetTokenInformation(tok, 25, ctypes.byref(label), ctypes.sizeof(label) + adv.GetLengthSid(sid)):
        raise ctypes.WinError(ctypes.get_last_error())
    return tok


def start(cmd: list[str], env: dict[str, str] | None = None, cwd: str | None = None, admin: bool = False) -> Proc:
    e = dict(os.environ, **(env or {}))
    if admin:
        p = subprocess.Popen(cmd, env=e, cwd=cwd)
        return Proc(k32.OpenProcess(0x1F0FFF, False, p.pid), p.pid)
    block = ctypes.create_unicode_buffer("".join(f"{k}={v}\0" for k, v in sorted(e.items())) + "\0")
    si, pi = _SI(), _PI()
    si.cb = ctypes.sizeof(si)
    line = ctypes.create_unicode_buffer(subprocess.list2cmdline(cmd))
    tok = _user_token()
    adv.CreateProcessAsUserW.argtypes = [w.HANDLE, w.LPCWSTR, w.LPWSTR, ctypes.c_void_p, ctypes.c_void_p, w.BOOL,
                                         w.DWORD, ctypes.c_void_p, w.LPCWSTR, ctypes.c_void_p, ctypes.c_void_p]
    if not adv.CreateProcessAsUserW(tok, None, line, None, None, False, 0x400, block, cwd, ctypes.byref(si),
                                    ctypes.byref(pi)):
        raise ctypes.WinError(ctypes.get_last_error())
    k32.CloseHandle(w.HANDLE(pi.hThread))
    return Proc(pi.hProcess, pi.pid)


def ui_items(pid: int) -> list[tuple[str, str, tuple[int, int, int, int]]]:
    """그 프로그램의 창에 보이는 단추·글을 UI Automation 으로 읽는다: (종류, 이름, 사각형)."""
    script = (
        "[Console]::OutputEncoding=[Text.Encoding]::UTF8;Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes;"
        "$c=New-Object Windows.Automation.PropertyCondition([Windows.Automation.AutomationElement]::ProcessIdProperty,"
        f"{pid});$r=[Windows.Automation.AutomationElement]::RootElement;"
        "foreach($t in $r.FindAll('Children',$c)){foreach($e in $t.FindAll('Subtree',"
        "[Windows.Automation.Condition]::TrueCondition)){$i=$e.Current;$b=$i.BoundingRectangle;"
        "if(-not $i.IsOffscreen -and $i.Name){'{0}|{1}|{2}|{3}|{4}|{5}' -f $i.ControlType.ProgrammaticName,"
        "($i.Name -replace '[\\r\\n|]',' '),[int]$b.Left,[int]$b.Top,[int]$b.Right,[int]$b.Bottom}}}"
    )
    out = subprocess.run(["powershell", "-NoProfile", "-Command", script], capture_output=True, timeout=60)
    items = []
    for line in out.stdout.decode("utf-8", "replace").splitlines():
        p = line.split("|")
        if len(p) == 6:
            items.append((p[0].replace("ControlType.", ""), p[1], tuple(int(v) for v in p[2:])))
    return items


def click_item(pid: int, name: str, kind: str = "Button") -> bool:
    for k, n, r in ui_items(pid):
        if k == kind and name in n:
            click((r[0] + r[2]) // 2, (r[1] + r[3]) // 2)
            return True
    return False


# ── 시험용 창 ───────────────────────────────────────────────
def build_test_app(folder: Path, name: str, **opts) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    exe = folder / f"{name}.exe"
    if not exe.exists():
        base = folder.parent / "base.exe"
        if not base.exists():
            csc = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"
            r = subprocess.run([str(csc), "/nologo", "/target:winexe", "/codepage:65001", f"/out:{base}",
                                str(HERE / "TestWindow.cs")], capture_output=True)
            if r.returncode:
                raise SystemExit(r.stdout.decode("utf-8", "replace"))
        exe.write_bytes(base.read_bytes())
    exe.with_suffix(".ini").write_text("".join(f"{k}={v}\n" for k, v in opts.items()), encoding="utf-8")
    return exe


def starts(exe: Path) -> int:
    f = exe.with_suffix(".starts")
    return len(f.read_text().splitlines()) if f.exists() else 0


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str]] = []

    def add(self, name: str, ok: bool | None, proof: str) -> None:
        mark = "PASS" if ok else "INFO" if ok is None else "FAIL"
        self.rows.append((mark, name, proof))
        print(f"{mark} | {name} | {proof}", flush=True)

    def finish(self) -> int:
        fails = [r for r in self.rows if r[0] == "FAIL"]
        print("\n==== SUMMARY ====")
        for r in self.rows:
            print(" | ".join(r))
        print(f"==== {len(self.rows) - len(fails)} ok/info, {len(fails)} failed ====", flush=True)
        return 1 if fails else 0


def environment_line() -> str:
    lua = subprocess.run(
        ["reg", "query", r"HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Policies\System", "/v", "EnableLUA"],
        capture_output=True, text=True).stdout.split()[-1:]
    v = sys.getwindowsversion()
    return (f"build={v.build} screen={u32.GetSystemMetrics(0)}x{u32.GetSystemMetrics(1)} work={work_area()} "
            f"monitors={u32.GetSystemMetrics(80)} dpi={u32.GetDpiForSystem()} admin={bool(sh32.IsUserAnAdmin())} EnableLUA={lua}")


def scratch() -> Path:
    # mkdtemp 는 관리자만 여는 폴더를 만들어, 보통 권한으로 켠 앱이 쓰지 못한다
    folder = Path(tempfile.gettempdir()) / f"ws_check_{os.getpid()}"
    os.mkdir(folder)
    return folder


def write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
