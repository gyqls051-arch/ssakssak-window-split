"""실제 창으로 하는 기능 점검. 화면과 마우스를 쓰므로 평소 테스트(pytest)로는 모으지 않는다.

    python tests/windows/features.py <앱 실행 명령...>

앱은 보통 사용자 권한으로 켜고, 이 스크립트가 키보드·마우스로 누른 뒤 창 좌표를 직접 잰다.
"""

from __future__ import annotations

import ctypes
import json
import os
import subprocess
import sys
import time
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import winlib as wl  # noqa: E402

CMD = sys.argv[1:]
TMP = wl.scratch()
APPS = TMP / "시험 앱"
APPDATA = TMP / "설정 폴더"
TRACE = TMP / "trace.txt"
CONFIG = APPDATA / "SsakKimchi" / "WindowSplit" / "config.json"
R = wl.Report()
app: wl.Proc | None = None
opened: list[wl.Proc] = []

FULL = (0.0, 0.0, 1.0, 1.0)
LEFT, RIGHT = (0.0, 0.0, 0.5, 1.0), (0.5, 0.0, 0.5, 1.0)
TEMPLATES = {
    "split_2": [LEFT, RIGHT],
    "split_3": [(0.0, 0.0, 0.3333, 1.0), (0.3333, 0.0, 0.3334, 1.0), (0.6667, 0.0, 0.3333, 1.0)],
    "split_4": [(0.0, 0.0, 0.5, 0.5), (0.5, 0.0, 0.5, 0.5), (0.0, 0.5, 0.5, 0.5), (0.5, 0.5, 0.5, 0.5)],
    "split_70_30": [(0.0, 0.0, 0.7, 1.0), (0.7, 0.0, 0.3, 1.0)],
    "split_top_bottom": [(0.0, 0.0, 1.0, 0.5), (0.0, 0.5, 1.0, 0.5)],
}


# ── 도우미 ─────────────────────────────────────────────────
def expect(zone) -> tuple[int, int, int, int]:
    """칸이 화면에서 차지해야 하는 픽셀. 앱 코드를 쓰지 않고 따로 계산한다."""
    l, t, r, b = wl.work_area()
    x, y, w, h = zone
    return (l + round(x * (r - l)), t + round(y * (b - t)), l + round((x + w) * (r - l)), t + round((y + h) * (b - t)))


def off(hwnd: int, want) -> int:
    """보이는 테두리가 목표에서 벗어난 최대 픽셀."""
    return max(abs(a - b) for a, b in zip(wl.visible_rect(hwnd), want))


def settled(pairs, limit: int = 0, timeout: float = 6.0) -> int:
    """모든 창이 목표에 올 때까지 기다린 뒤 가장 크게 벗어난 픽셀 수."""
    wl.wait(lambda: all(off(h, want) <= limit for h, want in pairs), timeout)
    time.sleep(0.5)
    return max(off(h, want) for h, want in pairs)


def rule(exe: Path | str, zone, **extra) -> dict:
    p = Path(exe)
    x, y, w, h = zone
    return dict({"app_label": p.stem, "exe_name": p.name, "exe_path": str(p),
                 "rect": {"x": x, "y": y, "w": w, "h": h}}, **extra)


def slot(n: int, rules: list[dict], **extra) -> dict:
    return dict({"slot_id": n, "name": f"작업 {n}", "layouts_by_topology": {"1모니터": rules}}, **extra)


def start_app(slots=None, show: bool = False, keep: bool = False, admin: bool = False, **cfg) -> None:
    global app
    stop_app()
    if not keep:
        data = {"schema_version": 1, "promo_mode": "off", "close_to_tray_noticed": True, "slots": slots or []}
        data.update(cfg)
        wl.write_json(CONFIG, data)
    app = wl.start(CMD + ([] if show else ["--minimized"]), {"APPDATA": str(APPDATA), "WS_TRACE": str(TRACE)}, str(TMP), admin)
    # 단축키가 등록되면(=우리가 같은 조합을 못 잡으면) 준비된 것이다
    free_first = cfg.get("popup_hotkey", "Ctrl+Alt+Space") == ""
    ready = wl.wait(lambda: free_first or not can_register(0x3, 0x20), 25, 0.2)
    time.sleep(1.0)
    if not ready or not app.alive():
        raise RuntimeError(f"앱이 준비되지 않음 alive={app.alive()} code={app.exit_code():#x} windows={app_windows()}")


def where_stuck() -> None:
    """추적용으로 켠 앱이면(traced_main.py) 마지막으로 적힌 스레드 자리를 보여 준다."""
    if TRACE.exists():
        print("TRACE", TRACE.read_text("utf-8", "replace")[-3500:], flush=True)


def stop_app() -> None:
    global app
    if app is not None:
        app.kill()
        app = None
        time.sleep(0.3)


def can_register(mods: int, vk: int) -> bool:
    ok = bool(wl.u32.RegisterHotKey(None, 77, mods, vk))
    if ok:
        wl.u32.UnregisterHotKey(None, 77)
    return ok


def app_windows() -> list[str]:
    return [f"{wl.title(h)!r}{wl.visible_rect(h)}" for h in wl.windows() if app and wl.pid_of(h) == app.pid and wl.title(h)]


def app_window(text: str) -> int:
    return wl.find(text, app.pid, exact=False)


def open_app(exe: Path, *args: str, title: str = "", admin: bool = False, timeout: float = 10) -> int:
    p = wl.start([str(exe), *args], admin=admin)
    opened.append(p)
    h = wl.wait(lambda: wl.find(title or exe.stem, p.pid), timeout)
    if not h:
        raise RuntimeError(f"시험 창이 열리지 않음: {exe.name} alive={p.alive()} code={p.exit_code():#x}")
    time.sleep(0.25)
    return h


def close_opened() -> None:
    for p in opened:
        p.kill()
    opened.clear()
    names = {f.name.lower() for f in APPS.glob("*.exe")} if APPS.exists() else set()
    for name in names:
        subprocess.run(["taskkill", "/f", "/im", name], capture_output=True)
    time.sleep(0.2)


def pad_spots() -> dict[int, tuple[int, int]]:
    """패드 번호 단추의 가운데 점. 창이 멈춘 뒤에는 UI Automation 도 멈출 수 있어 미리 읽어 둔다."""
    return {int(n[0]): ((q[0] + q[2]) // 2, (q[1] + q[3]) // 2)
            for k, n, q in wl.ui_items(app.pid) if k == "Button" and n[:1].isdigit() and n[1:2] == " "}


def go(n: int) -> None:
    wl.press("ctrl", "alt", str(n))


A = wl.build_test_app(APPS, "가나편집기", title="가나편집기", x=60, y=60)
B = wl.build_test_app(APPS, "둘째탐색", title="둘째탐색", x=160, y=120)
C = wl.build_test_app(APPS, "셋째메모", title="셋째메모", x=260, y=160)
D = wl.build_test_app(APPS, "넷째음악", title="넷째음악", x=320, y=200)


# ── 점검 ───────────────────────────────────────────────────
def test_layouts() -> None:
    exes = [A, B, C, D]
    slots = [slot(i, [rule(exes[k], z) for k, z in enumerate(zones)]) for i, zones in enumerate(TEMPLATES.values(), 1)]
    start_app(slots)
    hs = [open_app(e) for e in exes]
    for i, (name, zones) in enumerate(TEMPLATES.items(), 1):
        go(i)
        pairs = list(zip(hs, map(expect, zones)))
        worst = settled(pairs)
        seen = [wl.visible_rect(h) for h, _ in pairs]
        gaps = [b[0] - a[2] for a in seen for b in seen if a[1] == b[1] and 0 < b[0] - a[0] and abs(b[0] - a[2]) < 60]
        R.add(f"배치 {name}: {len(zones)}칸", worst == 0, f"최대 {worst}px 벗어남, 옆 칸 사이 {gaps}px, 창 {seen}")


def test_capture_and_restore() -> None:
    start_app([])
    pad = "현재 화면 배치 저장"
    note = wl.start(["notepad.exe"])
    opened.append(note)
    hn = wl.wait(lambda: next((h for h in wl.windows() if wl.pid_of(h) == note.pid and wl.title(h)), 0), 10)
    hs = {"메모장": hn, "가나편집기": open_app(A), "둘째탐색": open_app(B), "셋째메모": open_app(C)}
    l, t, r, b = wl.work_area()
    wl.move(hs["메모장"], l + 13, t + 17, 411, 333)
    wl.move(hs["가나편집기"], l + 437, t + 21, 377, 291)
    wl.move(hs["둘째탐색"], l + 29, t + 371, 503, 257)
    wl.show(hs["셋째메모"], 3)
    time.sleep(0.6)
    for k in ("메모장", "가나편집기", "둘째탐색"):  # 최대화한 창에 가려지지 않게 앞으로
        wl.u32.SetWindowPos(wl.w.HWND(hs[k]), None, 0, 0, 0, 0, 0x13 & ~0x4)
    time.sleep(0.3)
    before = {k: (wl.visible_rect(h), wl.state(h)) for k, h in hs.items()}
    go(1)
    dlg = wl.wait(lambda: app_window(pad), 8)
    R.add("빈 번호를 누르면 저장 창이 열림", bool(dlg), f"창 {app_windows()}")
    if not dlg:
        return
    items = wl.ui_items(app.pid)
    boxes = [n for k, n, _ in items if k == "CheckBox"]
    if any(n == "전체 선택" for _, n, _ in items):
        wl.click_item(app.pid, "전체 선택")
        time.sleep(0.3)
    saved = wl.click_item(app.pid, "1번에 저장")
    wl.wait(lambda: not app_window(pad), 5)
    time.sleep(0.5)
    data = json.loads(CONFIG.read_text(encoding="utf-8"))
    rules = data["slots"][0]["layouts_by_topology"].get("1모니터", [])
    names = sorted(x["exe_name"] for x in rules)
    R.add("저장 창에서 저장", saved and len(rules) >= 4, f"설정 파일에 {names}, 목록 {boxes}")

    def scramble() -> None:
        wl.move(hs["메모장"], l + 200, t + 200, 500, 200)
        wl.show(hs["메모장"], 6)
        wl.move(hs["가나편집기"], l + 5, t + 5, 300, 200)
        wl.show(hs["가나편집기"], 3)
        wl.show(hs["셋째메모"], 1)
        wl.move(hs["셋째메모"], l + 90, t + 90, 300, 220)
        wl.move(hs["둘째탐색"], l + 300, t + 30, 300, 220)
        time.sleep(0.5)

    def check(name: str) -> None:
        normal = [(hs[k], before[k][0]) for k in ("메모장", "가나편집기", "둘째탐색")]
        worst = settled(normal, 1)
        states = {k: wl.state(h) for k, h in hs.items()}
        R.add(name, worst <= 1 and states["셋째메모"] == "max",
              f"최대 {worst}px 차이, 상태 {states}, 저장 때 {before}, 지금 { {k: wl.visible_rect(h) for k, h in hs.items()} }")

    scramble()
    go(1)
    check("흩어 놓고(최소화·최대화 포함) 번호를 누르면 돌아옴")
    # 앱을 껐다 켜고, 창도 새로 열어도 돌아오는지
    start_app(keep=True)
    for k, exe in (("가나편집기", A), ("둘째탐색", B)):
        opened_pid = wl.pid_of(hs[k])
        next(p for p in opened if p.pid == opened_pid).kill()
        hs[k] = open_app(exe)
    scramble()
    go(1)
    check("앱을 다시 켜고 창을 새로 열어도 돌아옴")


def test_minimized_capture() -> None:
    """최소화한 창을 저장하면 최소화하기 전 자리로 돌아오는지."""
    start_app([])
    h = open_app(A)
    l, t, r, b = wl.work_area()
    wl.move(h, l + 101, t + 83, 451, 351)
    time.sleep(0.4)
    want = wl.visible_rect(h)
    wl.show(h, 6)
    time.sleep(0.5)
    go(1)
    if not wl.wait(lambda: app_window("현재 화면 배치 저장"), 8):
        raise RuntimeError("저장 창이 열리지 않음")
    if not wl.click_item(app.pid, "전체 선택"):
        wl.click_item(app.pid, "가나편집기", "CheckBox")
    time.sleep(0.3)
    wl.click_item(app.pid, "1번에 저장")
    time.sleep(0.8)
    go(1)
    worst = settled([(h, want)], 1, 4)
    R.add("최소화한 창을 저장하면 원래 자리로 돌아옴", worst <= 1, f"{worst}px 차이, 원래 {want}, 지금 {wl.visible_rect(h)}")


def test_switching() -> None:
    start_app([slot(1, [rule(A, LEFT), rule(B, RIGHT)]), slot(2, [rule(B, LEFT), rule(A, RIGHT)]),
               slot(3, [rule(C, FULL)]), slot(4, [rule(C, FULL, show_state="maximized")])])
    a, b, c = open_app(A), open_app(B), open_app(C)
    times = []
    for n in (1, 2, 1, 2, 1):
        t0 = time.monotonic()
        go(n)
        first, second = (a, b) if n == 1 else (b, a)
        pairs = [(first, expect(LEFT)), (second, expect(RIGHT))]
        wl.wait(lambda: all(off(h, x) == 0 for h, x in pairs), 5)
        times.append(round(time.monotonic() - t0, 2))
        time.sleep(0.6)
    worst = max(off(h, x) for h, x in pairs)
    R.add("1번과 2번을 오가면 두 창 자리가 서로 바뀜", worst == 0, f"다섯 번 뒤 {worst}px 차이, 걸린 시간 {times}초")
    R.add("전환하면 첫 창이 맨 앞에 옴", wl.fg() == a, f"맨 앞 창 {wl.title(wl.fg())!r}")
    go(3)
    worst = settled([(c, expect(FULL))])
    R.add("다른 작업공간 창이 앞으로 나옴", worst == 0 and wl.fg() == c, f"{worst}px 차이, 맨 앞 {wl.title(wl.fg())!r}")
    go(4)
    ok = wl.wait(lambda: wl.state(c) == "max", 4)
    R.add("최대화로 저장한 창은 최대화됨", bool(ok), wl.state(c))
    go(1)
    worst = settled(pairs)
    R.add("다시 1번을 누르면 원래 창들이 앞으로 옴", worst == 0 and wl.fg() == a, f"{worst}px 차이, 맨 앞 {wl.title(wl.fg())!r}")


def test_odd_windows() -> None:
    big = wl.build_test_app(APPS, "큰최소창", title="큰최소창", minw=900, minh=420, w=900, h=440)
    flag = TMP / "hang.flag"
    hang = wl.build_test_app(APPS, "멈추는앱", title="멈추는앱", hangflag=str(flag), x=333, y=222)
    third = TEMPLATES["split_3"]
    start_app([slot(1, [rule(big, third[0]), rule(A, third[1])]), slot(2, [rule(hang, LEFT), rule(A, RIGHT)]),
               slot(3, [rule(big, third[2])])], show=True, pad_position=[wl.work_area()[2] - 430, wl.work_area()[3] - 460])
    spots = pad_spots()
    g, a = open_app(big), open_app(A)
    go(1)
    worst = settled([(a, expect(third[1]))])
    R.add("최소 크기가 칸보다 큰 창이 있어도 나머지는 제자리", worst == 0,
          f"나머지 {worst}px 차이, 큰 창 {wl.visible_rect(g)} 칸 {expect(third[0])}")
    go(3)
    time.sleep(1.5)
    v, wa = wl.visible_rect(g), wl.work_area()
    R.add("최소 크기가 큰 창을 오른쪽 칸에 놓을 때", None, f"창 {v}, 화면 {wa}, 화면 밖 {max(0, v[2] - wa[2])}px")

    h = open_app(hang)
    at = wl.visible_rect(h)
    flag.write_text("x")
    wl.wait(lambda: wl.u32.IsHungAppWindow(wl.w.HWND(h)), 12, 0.2)
    wl.move(a, 50, 50, 300, 200)
    t0 = time.monotonic()
    wl.click(*spots[2])
    dlg = wl.wait(lambda: app_window("전환 중 확인이 필요한 항목"), 12)
    took = time.monotonic() - t0
    worst = off(a, expect(RIGHT))
    text = wl.title(dlg)
    if dlg:
        R.add("실패 안내 창이 다른 창에 가려지지 않음", not wl.on_top(dlg), f"가린 창 {wl.on_top(dlg)!r}, 맨 앞 {wl.title(wl.fg())!r}")
    good = bool(dlg) and worst == 0 and wl.visible_rect(h) == at
    R.add("응답 없는 창은 건너뛰고 알려 줌", good or (False if wl.hotkey_reaches_us() else None),
          f"{took:.1f}초, 나머지 창 {worst}px 차이, 안내 {text}")
    if dlg:
        wl.close(dlg)
    else:
        print("앞 창", wl.title(wl.fg()), "앱 창", app_windows(), flush=True)
        where_stuck()
    flag.unlink()
    wl.wait(lambda: not wl.u32.IsHungAppWindow(wl.w.HWND(h)), 5)
    time.sleep(0.5)
    go(2)
    worst = settled([(h, expect(LEFT)), (a, expect(RIGHT))])
    R.add("다시 응답하면 제자리에 놓임", worst == 0, f"{worst}px 차이")


def test_hung_foreground() -> None:
    flag = TMP / "hang2.flag"
    hang = wl.build_test_app(APPS, "앞에서멈춤", title="앞에서멈춤", hangflag=str(flag))
    l, t, r, b = wl.work_area()
    start_app([slot(1, [rule(A, LEFT), rule(B, RIGHT)])], show=True, pad_position=[r - 430, b - 460])
    spots = pad_spots()
    a, b = open_app(A), open_app(B)
    h = open_app(hang)
    wl.click(*[(p + q) // 2 for p, q in zip(wl.visible_rect(h)[:2], wl.visible_rect(h)[2:])])
    flag.write_text("x")
    wl.wait(lambda: wl.u32.IsHungAppWindow(wl.w.HWND(h)), 12, 0.2)
    front = wl.title(wl.fg())
    ours = wl.hotkey_reaches_us()
    print("KEYS 멈춘 창이 앞일 때 이 스크립트의 단축키가 오는지:", ours, flush=True)
    t0 = time.monotonic()
    wl.click(*spots[1])  # 멈춘 창이 앞이면 이 환경에서는 어떤 프로그램의 단축키도 오지 않아 패드로 누른다
    pairs = [(a, expect(LEFT)), (b, expect(RIGHT))]
    wl.wait(lambda: all(off(x, y) == 0 for x, y in pairs), 15)
    took = time.monotonic() - t0
    if took > 5:
        where_stuck()
    good = took < 5 and off(a, expect(LEFT)) == 0
    R.add("맨 앞 창이 멈춰 있어도 전환됨", good or (False if ours else None), f"이 환경에 입력이 오는지 {ours}, 맨 앞 {front!r}, {took:.1f}초")
    flag.unlink()


def test_hung_engine() -> None:
    """멈춘 창이 있을 때 전환 엔진(진짜 Win32 백엔드)을 직접 부른다. 이 러너에서는 그때 단축키와 클릭이 어느 앱에도 오지 않는다."""
    if not CMD[-1].endswith(".py"):
        R.add("멈춘 창이 있을 때의 전환 엔진", None, "설치한 앱에서는 엔진을 따로 부를 수 없어 확인하지 못함")
        return
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    from app.models import AppConfig
    from app.switcher import WorkspaceSwitcher
    from app.win32_api import Win32Backend

    flag = TMP / "hang3.flag"
    hang = wl.build_test_app(APPS, "또멈춤", title="또멈춤", hangflag=str(flag), x=333, y=222)
    cfg = AppConfig.from_dict({"slots": [slot(1, [rule(hang, LEFT), rule(A, RIGHT)]), slot(2, [rule(A, LEFT), rule(B, RIGHT)])]})
    engine = WorkspaceSwitcher(Win32Backend())
    a, b, h = open_app(A), open_app(B), open_app(hang)
    v = wl.visible_rect(h)
    wl.click((v[0] + v[2]) // 2, (v[1] + v[3]) // 2)
    flag.write_text("x")
    hung = wl.wait(lambda: wl.u32.IsHungAppWindow(wl.w.HWND(h)), 12, 0.2)
    for n, pairs in ((1, [(a, expect(RIGHT))]), (2, [(a, expect(LEFT)), (b, expect(RIGHT))])):
        front, t0 = wl.title(wl.fg()), time.monotonic()
        report = engine.switch_slot(cfg.get_slot(n), cfg)
        took = time.monotonic() - t0
        worst = settled(pairs, 0, 3)
        said = [i.reason_title for i in report.issues]
        R.add("멈춘 창은 건너뛰고 이유를 알림" if n == 1 else "맨 앞 창이 멈춰 있어도 나머지를 놓음",
              bool(hung) and worst == 0 and took < 3 and any("응답하지" in x for x in said) == (n == 1),
              f"{took:.2f}초, {worst}px 차이, 맨 앞 {front!r}, 안내 {said}")
    flag.unlink()


def test_admin_window() -> None:
    adm = wl.build_test_app(APPS, "관리자앱", title="관리자앱", x=210, y=130)
    start_app([slot(1, [rule(adm, LEFT), rule(A, RIGHT)])])
    a, h = open_app(A), open_app(adm, admin=True)
    at = wl.visible_rect(h)
    for name, prep in (("보통", lambda: None), ("최소화한", lambda: wl.show(h, 6)), ("최대화한", lambda: wl.show(h, 3))):
        prep()
        time.sleep(0.4)
        t0 = time.monotonic()
        go(1)
        dlg = wl.wait(lambda: app_window("전환 중 확인이 필요한 항목"), 6)
        took = time.monotonic() - t0
        text = [n for k, n, _ in wl.ui_items(app.pid) if "관리자" in n or "제한 시간" in n][:2] if dlg else []
        if dlg and name == "보통":
            cover = wl.on_top(dlg)
            R.add("실패 안내 창이 다른 창에 가려지지 않음", not cover, f"가린 창 {cover!r}, 맨 앞 {wl.title(wl.fg())!r}")
        if dlg:
            wl.close(dlg)
            wl.wait(lambda: not app_window("전환 중 확인이 필요한 항목"), 3)
        elif off(h, expect(LEFT)) == 0:
            R.add(f"관리자 권한 창({name})", None, "이 러너에서는 권한 차단(UIPI)이 꺼져 있어 창이 그대로 옮겨짐")
            continue
        R.add(f"관리자 권한 창({name})은 이유를 알려 주고 나머지는 놓음",
              bool(dlg) and off(a, expect(RIGHT)) == 0 and any("관리자" in x for x in text),
              f"{took:.1f}초, 안내 {text}, 관리자 창 {at} → {wl.visible_rect(h)}")
        wl.show(h, 1)


def test_launch() -> None:
    slow = wl.build_test_app(APPS, "느린앱", title="느린앱", delay=2500)
    login = wl.build_test_app(APPS, "로그인앱", title="로그인앱", login=1500)
    heavy = wl.build_test_app(APPS, "무거운앱", title="무거운앱", loadhang=7000)
    start_app([slot(1, [rule(A, LEFT), rule(B, RIGHT)]), slot(2, [rule(slow, LEFT), rule(A, RIGHT)]),
               slot(3, [rule(heavy, RIGHT)]), slot(4, [rule(C, LEFT, launch_policy="running_only"), rule(A, RIGHT)]),
               slot(5, [rule(login, LEFT)])],
              global_launch_policy="auto_launch", launch_timeout_sec=20)

    def run(n: int, wants: list[tuple[Path, tuple]], label: str, timeout: float = 15) -> None:
        count = [wl.starts(e) for e, _ in wants]
        go(n)
        hs = wl.wait(lambda: (lambda f: f if all(f) else None)([wl.find(e.stem) for e, _ in wants]), timeout) or []
        if len(hs) != len(wants):
            R.add(label, False, f"열리지 않음, 앱 창 {app_windows()}")
            return
        worst = settled([(h, expect(z)) for h, (_, z) in zip(hs, wants)], 0, timeout)
        new = [wl.starts(e) - c for (e, _), c in zip(wants, count)]
        R.add(label, worst == 0 and max(new) <= 1, f"{worst}px 차이, 새로 켠 횟수 {new}")
        time.sleep(1)

    run(1, [(A, LEFT), (B, RIGHT)], "꺼진 앱 둘을 켜서 제자리에 놓음")
    run(1, [(A, LEFT), (B, RIGHT)], "이미 켜져 있으면 또 켜지 않음")
    run(2, [(slow, LEFT), (A, RIGHT)], "2.5초 늦게 뜨는 앱도 기다렸다 놓음")
    run(3, [(heavy, RIGHT)], "뜬 뒤 7초 멈추는 앱도 놓음", 18)
    before = wl.starts(C)
    go(4)
    time.sleep(3)
    R.add("앱별 '켜진 것만'으로 정한 앱은 켜지 않음", wl.starts(C) == before, f"켠 횟수 {wl.starts(C) - before}")
    go(5)
    time.sleep(7)
    main = wl.find(login.stem)
    R.add("로그인 창을 먼저 띄우는 앱의 본 창", None, f"본 창 {off(main, expect(LEFT)) if main else '없음'}px 차이")
    close_opened()

    start_app([slot(1, [rule(A, LEFT), rule(B, RIGHT)])])
    n = wl.starts(A)
    b = open_app(B)
    go(1)
    worst = settled([(b, expect(RIGHT))])
    R.add("'켜진 것만'이 기본: 켜진 창만 옮기고 꺼진 앱은 그대로", worst == 0 and wl.starts(A) == n, f"{worst}px 차이, 켠 횟수 {wl.starts(A) - n}")
    close_opened()
    go(1)
    ask = wl.wait(lambda: app_window("앱을 켤까요?"), 4)
    if ask:
        time.sleep(0.5)
        items = [i for i in wl.ui_items(app.pid) if i[0] == "Button"]
        cover, front = wl.on_top(ask), wl.title(wl.fg())
        R.add("켤지 묻는 창이 다른 창에 가려지지 않음", not cover, f"가린 창 {cover!r}, 맨 앞 {front!r}")
        if cover:
            wl.u32.SetWindowPos(wl.w.HWND(ask), wl.w.HWND(-1), 0, 0, 0, 0, 0x13)
        hit = wl.click_item(app.pid, "앱 켜기")
        time.sleep(1)
        after = app_windows()
        hs = wl.wait(lambda: (lambda f: f if all(f) else None)([wl.find(A.stem), wl.find(B.stem)]), 10)
        worst = settled(list(zip(hs, (expect(LEFT), expect(RIGHT))))) if hs else -1
        R.add("앱이 모두 꺼져 있으면 켤지 묻고 놓음", worst == 0, f"{worst}px 차이, 눌림 {hit}, 단추 {items}, 누른 뒤 {after}")
    else:
        R.add("앱이 모두 꺼져 있으면 켤지 묻고 놓음", False, f"묻는 창 없음, 앱 창 {app_windows()}")


def test_same_app() -> None:
    q = TEMPLATES["split_4"]
    names = ["견적서 1", "견적서 2", "회의록"]
    start_app([slot(1, [rule(D, q[i], title_hint=t, same_app_count=3, order_index=i) for i, t in enumerate(names)])])
    hs = {t: open_app(D, f"title={t}", f"x={50 + 30 * i}", title=t) for i, t in enumerate(reversed(names))}
    go(1)
    worst = settled([(hs[t], expect(q[i])) for i, t in enumerate(names)])
    R.add("같은 앱의 창 셋을 제목으로 구분해 각자 자리에 놓음", worst == 0, f"{worst}px 차이, 창 { {t: wl.visible_rect(h) for t, h in hs.items()} }")


def test_minimize_others() -> None:
    start_app([slot(1, [rule(A, LEFT)])], minimize_others_on_switch=True)
    a, b, c = open_app(A), open_app(B), open_app(C)
    go(1)
    settled([(a, expect(LEFT))])
    wl.wait(lambda: wl.state(b) == wl.state(c) == "min", 4)
    R.add("'다른 창 최소화'를 켜면 나머지 창만 내려감", (wl.state(a), wl.state(b), wl.state(c)) == ("normal", "min", "min"),
          f"{wl.state(a)}/{wl.state(b)}/{wl.state(c)}")


def test_auto_place() -> None:
    login = wl.build_test_app(APPS, "로그인앱", title="로그인앱", login=2500)
    rules = [{"rule_id": f"r{i}", "app_label": e.stem, "exe_name": e.name, "monitor_index": 0, "enabled": True,
              "rect": dict(zip("xywh", z))} for i, (e, z) in enumerate(((A, LEFT), (login, RIGHT)))]
    old = open_app(A)
    was = wl.visible_rect(old)
    start_app([], auto_place_rules=rules, auto_place_enabled=True)
    time.sleep(2)
    R.add("이미 열려 있던 창은 자동 배치하지 않음", wl.visible_rect(old) == was, f"{was} → {wl.visible_rect(old)}")
    opened[-1].kill()
    time.sleep(1.8)
    h = open_app(A)
    worst = settled([(h, expect(LEFT))])
    R.add("정해 둔 앱을 켜면 자리를 잡아 줌", worst == 0, f"{worst}px 차이")
    wl.move(h, 77, 66, 400, 300)
    time.sleep(2.5)
    R.add("한 번 놓은 뒤 직접 옮긴 창은 건드리지 않음", off(h, expect(LEFT)) > 10, f"{wl.visible_rect(h)}")
    h2 = open_app(A, "title=두번째 창", title="두번째 창")
    was = wl.visible_rect(h2)
    time.sleep(3)
    R.add("같은 앱을 켜 둔 동안 새로 연 창은 그대로 둠(한 번만)", wl.visible_rect(h2) == was, f"{was} → {wl.visible_rect(h2)}")
    p = wl.start([str(login)])
    opened.append(p)
    main = wl.wait(lambda: wl.find(login.stem, p.pid), 10)
    worst = settled([(main, expect(RIGHT))], 0, 6)
    R.add("로그인 창 뒤에 뜬 본 창에도 자리를 잡아 줌", worst == 0, f"{worst}px 차이")


def test_snap() -> None:
    custom = {"template_id": "my", "name": "내 칸", "is_custom": True, "zones": [
        {"label": "가", "rect": {"x": 0.1, "y": 0.2, "w": 0.4, "h": 0.5}}, {"label": "나", "rect": {"x": 0.6, "y": 0.2, "w": 0.3, "h": 0.7}}]}
    zones_of = dict(TEMPLATES, my=[tuple(z["rect"].values()) for z in custom["zones"]])
    l, t, r, b = wl.work_area()
    overlay: list = []

    def grab(h: int) -> tuple[int, int]:
        v = wl.visible_rect(h)
        return v[0] + 150, v[1] + 14

    def look() -> None:
        overlay[:] = [wl.visible_rect(x) for x in wl.windows() if wl.pid_of(x) == app.pid]

    # '끄는 동안 창 내용 표시'가 꺼져 있으면 놓을 때까지 창 좌표가 그대로다 (Windows 10/11 기본값은 켜짐, 이 러너는 꺼짐)
    wl.u32.SystemParametersInfoW(0x25, 0, None, 0)
    start_app([], snap_enabled=True, snap_template_id="split_2")
    h = open_app(A)
    wl.move(h, l + 600, t + 300, 420, 300)
    time.sleep(0.6)
    wl.drag(*grab(h), l + 300, t + 500, shift=True)
    R.add("'끄는 동안 창 내용 표시'를 꺼 둔 PC의 자석 스냅", None, f"왼쪽 칸에서 {settled([(h, expect(LEFT))], 0, 2)}px (0이면 붙음)")
    wl.u32.SystemParametersInfoW(0x25, 1, None, 0)
    close_opened()

    for name, zones in zones_of.items():
        start_app([], snap_enabled=True, snap_template_id=name, custom_snap_templates=[custom])
        h = open_app(A)
        out = []
        for z in zones:
            wl.move(h, l + (r - l) // 3, t + (b - t) // 3, 420, 300)
            time.sleep(0.3)
            wl.show(h, 5)
            x0, y0 = grab(h)
            wl.click(x0, y0)
            time.sleep(0.6)
            e = expect(z)
            wl.drag(x0, y0, (e[0] + e[2]) // 2 + 7, (e[1] + e[3]) // 2 + 9, shift=True, before_drop=look)
            out.append(settled([(h, e)], 0, 3))
        shown = any(o[2] - o[0] >= (r - l) * 0.9 for o in overlay)
        R.add(f"자석 스냅 {name}: {len(zones)}칸", max(out) == 0 and shown, f"칸마다 벗어난 px {out}, 칸 안내 화면 {overlay[:2]}")
        if max(out) or not shown:
            where_stuck()
        close_opened()

    start_app([], snap_enabled=True, snap_template_id="split_2")
    h = open_app(A)

    def tap_esc() -> None:
        wl.key(wl.VK["esc"])
        time.sleep(0.08)  # 사람이 톡 누르는 길이. 앱은 0.04초마다 보므로 그보다 짧으면 놓칠 수 있다
        wl.key(wl.VK["esc"], True)

    def once(label: str, shift: bool, esc: bool, want_snap: bool, prep=None) -> None:
        wl.move(h, l + 300, t + 200, 420, 300)
        if prep:
            prep()
        time.sleep(0.7)
        x0, y0 = grab(h)
        wl.click(x0, y0)
        time.sleep(0.7)
        e = expect(LEFT)
        wl.drag(x0, y0, (e[0] + e[2]) // 2, (e[1] + e[3]) // 2, shift=shift, before_drop=tap_esc if esc else None)
        time.sleep(1.2)
        d = off(h, e)
        R.add(label, (d == 0) == want_snap, f"왼쪽 칸에서 {d}px, 창 {wl.visible_rect(h)}")

    once("Shift 없이 끌면 붙지 않음", False, False, False)
    once("끌다가 Esc 를 누르면 붙지 않음", True, True, False)
    once("최대화한 창을 Shift 로 끌어도 붙음", True, False, True, lambda: wl.show(h, 3))
    v = wl.visible_rect(h)
    wl.move(h, l + 300, t + 200, 420, 300)
    time.sleep(0.7)
    v = wl.visible_rect(h)
    wl.drag(v[2] - 1, (v[1] + v[3]) // 2, v[2] + 90, (v[1] + v[3]) // 2, shift=True)
    time.sleep(1)
    n = wl.visible_rect(h)
    R.add("Shift 로 크기를 조절할 때는 붙지 않음", n[0] == v[0] and off(h, expect(LEFT)) > 5 and off(h, expect(RIGHT)) > 5, f"{v} → {n}")


def test_pad() -> None:
    l, t, r, b = wl.work_area()
    pad_name = "창분할 패드"
    start_app([slot(1, [rule(A, LEFT)]), slot(2, [rule(A, RIGHT)])], show=True, pad_position=[l + 400, t + 100])
    a = open_app(A)
    pad = wl.wait(lambda: app_window(pad_name), 6)
    if not pad:
        R.add("켜면 패드가 뜸", False, f"{app_windows()}")
        return

    def keys() -> list:
        return [(n, q) for k, n, q in wl.ui_items(app.pid) if k == "Button" and n[:1].isdigit() and n[1:2] == " "]

    got = keys()
    cols, rows = len({q[0] for _, q in got}), len({q[1] for _, q in got})
    top = bool(wl.u32.GetWindowLongW(wl.w.HWND(pad), -20) & 8)
    R.add("패드가 3×3, 항상 위로 뜸", (len(got), cols, rows, top) == (9, 3, 3, True), f"단추 {len(got)}개 {cols}×{rows}, 크기 {wl.visible_rect(pad)}, 항상 위 {top}")
    for n, z in ((2, RIGHT), (1, LEFT)):
        q = next(q for name, q in got if name.startswith(str(n)))
        wl.click((q[0] + q[2]) // 2, (q[1] + q[3]) // 2)
        worst = settled([(a, expect(z))])
        R.add(f"패드 {n}번 단추를 누르면 전환됨", worst == 0, f"{worst}px 차이")

    def resize(cx: int, cy: int) -> tuple:
        # 모서리는 둥글어 비어 있으므로 오른쪽 변과 아래 변을 차례로 끈다
        v = wl.window_rect(pad)
        wl.drag(v[2] - 3, (v[1] + v[3]) // 2, v[0] + cx - 3, (v[1] + v[3]) // 2)
        time.sleep(0.4)
        v = wl.window_rect(pad)
        wl.drag((v[0] + v[2]) // 2, v[3] - 3, (v[0] + v[2]) // 2, v[1] + cy - 3)
        time.sleep(0.6)
        v = wl.window_rect(pad)
        return v[2] - v[0], v[3] - v[1]

    v = wl.window_rect(pad)
    wl.drag(v[2] - 8, v[3] - 8, v[2] + 60, v[3] + 40)
    time.sleep(0.5)
    n = wl.window_rect(pad)
    R.add("패드의 둥근 모서리를 끌면 대각선으로 커짐", n[:2] == v[:2] and n[2] > v[2] + 40 and n[3] > v[3] + 20, f"{v} → {n}")
    size = resize(600, 110)
    got = keys()
    R.add("옆으로 길게 줄이면 한 줄이 됨", len(got) == 9 and len({q[1] for _, q in got}) == 1, f"크기 {size}, 단추 {len(got)}개, 줄 {len({q[1] for _, q in got})}")
    size = resize(64, 64)
    names = [n for k, n, _ in wl.ui_items(app.pid) if k == "Button"]
    R.add("가장 작게 줄이면 아이콘 하나", size == (64, 64) and names == ["패드 펼치기"], f"크기 {size}, 단추 {names}")
    wl.click_item(app.pid, "패드 펼치기")
    time.sleep(0.6)
    R.add("아이콘을 누르면 펼쳐짐", len(keys()) == 9, f"단추 {len(keys())}개, 크기 {wl.window_rect(pad)}")
    wl.click_item(app.pid, "작게 접기")
    time.sleep(0.6)
    v = wl.window_rect(pad)
    edge = min(v[0] - l, v[1] - t, r - v[2], b - v[3])
    R.add("작게 접기: 가장자리의 작은 단추", (v[2] - v[0], v[3] - v[1], edge) == (176, 44, 8), f"{v}, 가장자리에서 {edge}px")
    start_app(keep=True, show=True)
    pad = wl.wait(lambda: app_window(pad_name), 6)
    R.add("다시 켜도 접힌 자리 그대로", wl.window_rect(pad) == v, f"{v} → {wl.window_rect(pad)}")
    wl.press("ctrl", "alt", "space")
    time.sleep(0.8)
    R.add("Ctrl+Alt+Space 로 펼침", len(keys()) == 9, f"{wl.window_rect(pad)}")
    wl.press("ctrl", "alt", "space")
    hidden = wl.wait(lambda: not app_window(pad_name), 3)
    wl.press("ctrl", "alt", "space")
    back = wl.wait(lambda: app_window(pad_name), 3)
    R.add("Ctrl+Alt+Space 로 숨기고 다시 부름", bool(hidden and back), f"숨김 {bool(hidden)}, 다시 {bool(back)}")

    second = wl.start(CMD, {"APPDATA": str(APPDATA), "WS_TRACE": str(TMP / "second.txt")}, str(TMP))
    done = second.wait_exit(15)
    R.add("두 번 켜면 하나만 남음", done and app.alive(), f"둘째 종료 {done}, 첫째 살아 있음 {app.alive()}")
    second.kill()
    pid = app.pid
    wl.click_item(pid, "끄기")
    ended = app.wait_exit(10)
    freed = can_register(0x3, 0x31)
    R.add("X 를 누르면 완전히 꺼지고 단축키를 돌려줌", ended and app.exit_code() == 0 and freed, f"종료 {ended}, 코드 {app.exit_code()}, 단축키 반납 {freed}")

    start_app([slot(1, [rule(A, LEFT)])], pad_mode="popup", pad_position=[l + 400, t + 100])
    wl.press("ctrl", "alt", "space")
    pad = wl.wait(lambda: app_window(pad_name), 4)
    q = next((q for n, q in keys() if n.startswith("1")), None)
    if q:
        wl.click((q[0] + q[2]) // 2, (q[1] + q[3]) // 2)
    worst = settled([(a, expect(LEFT))])
    gone = wl.wait(lambda: not app_window(pad_name), 3)
    R.add("불러 쓰기 방식: 번호를 누르면 전환되고 패드는 숨음", bool(pad) and worst == 0 and bool(gone), f"{worst}px 차이, 숨음 {bool(gone)}")


def test_hotkeys() -> None:
    start_app([slot(1, [rule(A, LEFT)], hotkey="Ctrl+Shift+F9"), slot(2, [rule(A, RIGHT)], hotkey=""), slot(3, [rule(A, FULL)])])
    a = open_app(A)
    wl.press("ctrl", "shift", "f9")
    w1 = settled([(a, expect(LEFT))])
    go(2)
    time.sleep(1)
    stay = off(a, expect(LEFT))
    free = (can_register(0x3, 0x31), can_register(0x3, 0x32), can_register(0x3, 0x33))
    R.add("단축키를 바꾸거나 끌 수 있음", w1 == 0 and stay == 0 and free == (True, True, False),
          f"바꾼 조합 {w1}px 차이, 끈 번호는 그대로({stay}px), 1·2·3번 기본 조합이 비었는지 {free}")
    stop_app()
    slots = [slot(n, [rule(A, (0.05 * n, 0.04 * n, 0.5, 0.5))]) for n in range(1, 10)]
    start_app(slots)
    out = []
    for n in range(1, 10):
        go(n)
        out.append(settled([(a, expect((0.05 * n, 0.04 * n, 0.5, 0.5)))], 0, 3))
    R.add("Ctrl+Alt+1~9 가 모두 자기 배치로", max(out) == 0, f"번호별 차이 {out}px")


def test_resolution() -> None:
    size = (wl.u32.GetSystemMetrics(0), wl.u32.GetSystemMetrics(1))
    start_app([slot(1, [rule(A, LEFT), rule(B, (0.5, 0.0, 0.5, 0.5)), rule(C, (0.5, 0.5, 0.5, 0.5))])])
    hs = [open_app(e) for e in (A, B, C)]
    for want in ((1280, 720), (1366, 768), (1600, 900)):
        if not wl.set_resolution(*want):
            R.add(f"해상도 {want}", None, "이 러너가 지원하지 않음")
            continue
        go(1)
        worst = settled([(h, expect(z)) for h, z in zip(hs, (LEFT, (0.5, 0.0, 0.5, 0.5), (0.5, 0.5, 0.5, 0.5)))])
        R.add(f"해상도를 {want[0]}×{want[1]}로 바꿔도 비율대로", worst == 0, f"{worst}px 차이, 작업 영역 {wl.work_area()}")
    wl.set_resolution(*size)


def main() -> int:
    wl.set_resolution(1920, 1080)
    print("ENV", wl.environment_line(), "CMD", CMD, flush=True)
    only = os.environ.get("ONLY", "").split()  # 예: ONLY="snap pad"
    tests = [v for k, v in globals().items() if k.startswith("test_") and (not only or k[5:] in only)]
    for fn in tests:
        print(f"\n-- {fn.__name__}", flush=True)
        try:
            fn()
        except Exception as exc:  # noqa: BLE001 - 하나가 깨져도 나머지는 점검한다
            traceback.print_exc()
            R.add(fn.__name__, False, f"점검 중단: {type(exc).__name__}: {exc}")
        finally:
            for name in ("shift", "ctrl", "alt"):
                wl.key(wl.VK[name], True)
            wl.u32.mouse_event(4, 0, 0, 0, 0)
            stop_app()
            close_opened()
    return R.finish()


if __name__ == "__main__":
    ctypes.windll.kernel32.SetConsoleOutputCP(65001)
    sys.exit(main())
