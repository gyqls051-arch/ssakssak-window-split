"""보통 권한 프로세스에서 단추·Shift 상태가 보이는지 5초 동안 적는다: python key_probe.py <결과 파일>"""

import ctypes
import sys
import time

u = ctypes.windll.user32
seen = []
end = time.time() + 5
while time.time() < end:
    now = (bool(u.GetAsyncKeyState(1) & 0x8000), bool(u.GetAsyncKeyState(0x10) & 0x8000), u.GetForegroundWindow())
    if not seen or seen[-1][1:] != now:
        seen.append((round(time.time() % 100, 2), *now))
    time.sleep(0.04)
open(sys.argv[1], "w").write(repr(seen))
