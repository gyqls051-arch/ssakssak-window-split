"""설치 프로그램 점검: 조용히 설치 → 켜기 20초 → 끄기 → 다시 켜기 → 덮어 설치 → 제거 → 다시 설치.

    python tests/windows/install_check.py <Setup.exe> [예전 Setup.exe]

예전 설치 파일을 주면 그 위에 새 버전을 덮어 설치하고 제거까지 해 본다.
"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys
import time
import winreg
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import winlib as wl  # noqa: E402

SETUP = Path(sys.argv[1]).resolve()
HOME = Path(os.environ["LOCALAPPDATA"]) / "SsakKimchi" / "WindowSplit"
EXE = HOME / "SsakKimchiWindowSplit.exe"
TMP = wl.scratch()
R = wl.Report()


def dialogs(pid: int) -> list[str]:
    return [t for h in wl.windows() if wl.pid_of(h) == pid and (t := wl.title(h))]


def run(cmd: list[str], sec: int = 240) -> tuple[bool, int, str]:
    p = wl.start(cmd, cwd=str(TMP))
    done = p.wait_exit(sec)
    note = "" if done else f"멈춤, 열린 창 {[wl.title(h) for h in wl.windows() if wl.title(h)]}"
    code = p.exit_code()
    p.kill()
    return done, code, note


def install(label: str, setup: Path = SETUP) -> None:
    log = TMP / f"{label}.log"
    done, code, note = run([str(setup), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log}"])
    files = sum(1 for f in HOME.rglob("*") if f.is_file()) if HOME.exists() else 0
    R.add(label, done and code == 0 and EXE.exists(), f"종료 코드 {code}, 파일 {files}개 {note}")
    if code or not done:
        print(log.read_text("utf-8", "replace")[-3000:] if log.exists() else "로그 없음")


def records() -> None:
    """제거 때 무엇을 지울지 정하는 기록 파일들을 보여 준다."""
    for f in sorted(HOME.glob(".ssak*")) + [HOME / "install-complete.txt"]:
        text = f.read_text("utf-8-sig", "replace") if f.exists() else "(없음)"
        print(f"RECORD {f.name}: {len(text.splitlines())}줄 {text[:160]!r}", flush=True)


def launch(label: str) -> None:
    p = wl.start([str(EXE)], cwd=str(HOME))
    pad = wl.wait(lambda: wl.find("창분할 패드", p.pid, exact=False), 30)
    time.sleep(20)
    seen = dialogs(p.pid)
    alive = p.alive()
    crash = [wl.title(h) for h in wl.windows() if "Unhandled" in wl.title(h) or "오류" in wl.title(h)]
    wl.click_item(p.pid, "끄기")
    time.sleep(1.5)
    promo = [t for t in dialogs(p.pid) if "패드" not in t]
    if promo:  # 종료 안내 창: 닫으면 앱이 끝나야 한다
        h = next(h for h in wl.windows() if wl.pid_of(h) == p.pid and wl.title(h) == promo[0])
        wl.close(h)
    ended = p.wait_exit(10)
    R.add(label, bool(pad) and alive and len(seen) == 1 and not crash and ended and p.exit_code() == 0,
          f"패드 {bool(pad)}, 20초 뒤 켜짐 {alive}, 창 {seen}, 종료 안내 {promo}, 정상 종료 {ended} 코드 {p.exit_code()}")
    p.kill()


def uninstall_entry() -> tuple[str, str]:
    root = r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, root) as k:
        for i in range(winreg.QueryInfoKey(k)[0]):
            with winreg.OpenKey(k, winreg.EnumKey(k, i)) as s:
                try:
                    if winreg.QueryValueEx(s, "DisplayName")[0].startswith("싹싹창분할"):
                        return winreg.QueryValueEx(s, "DisplayVersion")[0], winreg.QueryValueEx(s, "UninstallString")[0]
                except OSError:
                    pass
    return "", ""


def uninstall(label: str, settings: bool = True) -> None:
    command = uninstall_entry()[1]
    log = TMP / "uninstall.log"
    done, code, note = run([command.strip('"'), "/VERYSILENT", "/SUPPRESSMSGBOXES", "/NORESTART", f"/LOG={log}"], 120)
    wl.wait(lambda: not EXE.exists(), 20)
    t0 = time.monotonic()
    wl.wait(lambda: not list(HOME.glob("unins*")), 30, 0.1)  # 제거 프로그램은 자기 파일을 맨 나중에 지운다
    tail = time.monotonic() - t0
    left = [str(f.relative_to(HOME)) for f in HOME.rglob("*") if f.is_file()] if HOME.exists() else []
    R.add(label, done and code == 0 and not EXE.exists() and not uninstall_entry()[1],
          f"코드 {code}, 남은 파일 {len(left)}개 {left[:8]} (제거 프로그램 파일은 {tail:.1f}초 뒤), 설정 파일은 남음 {settings} {note}")
    if left:
        text = log.read_text("utf-8-sig", "replace") if log.exists() else "로그 없음"
        print("UNINSTALL LOG", text[:2500], "\n...\n", text[-2500:], flush=True)


def main() -> int:
    wl.set_resolution(1920, 1080)
    print("ENV", wl.environment_line(), "SETUP", SETUP, SETUP.stat().st_size, flush=True)
    install("첫 설치")
    if not EXE.exists():
        return R.finish()
    launch("설치한 앱 켜기 1")
    launch("설치한 앱 켜기 2")
    conf = Path(os.environ["APPDATA"]) / "SsakKimchi" / "WindowSplit" / "config.json"
    kept = conf.read_bytes() if conf.exists() else b""
    install("덮어 설치")
    records()
    version, command = uninstall_entry()
    R.add("프로그램 목록에 등록", bool(command), f"버전 {version}")
    launch("덮어 설치 뒤 켜기")
    uninstall("제거", conf.exists() and bool(kept))
    install("제거 뒤 다시 설치")
    launch("다시 설치한 앱 켜기")
    if len(sys.argv) > 2 and EXE.exists():
        uninstall("다시 제거")
        install("예전 버전 설치", Path(sys.argv[2]).resolve())
        records()
        install("예전 버전 위에 새 버전 설치")
        records()
        launch("올린 앱 켜기")
        uninstall("올린 뒤 제거")
        install("올린 뒤 제거하고 다시 설치")
    return R.finish()


if __name__ == "__main__":
    ctypes.windll.kernel32.SetConsoleOutputCP(65001)
    sys.exit(main())
