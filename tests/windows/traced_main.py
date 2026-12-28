"""앱을 그대로 켜되 3초마다 모든 스레드가 어디에 있는지 파일(WS_TRACE)에 적는다. 멈춘 자리를 찾을 때만 쓴다."""

import faulthandler
import os
import runpy
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
log = open(os.environ["WS_TRACE"], "w", encoding="utf-8")  # noqa: SIM115 - 앱이 끝날 때까지 열어 둔다
faulthandler.dump_traceback_later(3, repeat=True, file=log)
sys.stderr = sys.stdout = log
sys.path.insert(0, str(ROOT))
sys.argv[0] = str(ROOT / "main.py")

from app import snap  # noqa: E402

_tick, _last = snap.MagneticSnapController._tick, []


def _logged_tick(self) -> None:
    """자석 스냅 감지기가 본 단추·키·앞 창과 그 뒤의 상태. 바뀔 때만 적는다."""
    keys = [snap.is_key_down(k) for k in (snap.VK_LBUTTON, snap.VK_SHIFT, snap.VK_ESCAPE)]
    t0 = time.monotonic()
    _tick(self)
    now = [*keys, snap.get_foreground_hwnd(), self._dragging_hwnd, self._rejected_hwnd, self._drag_cancelled,
           self._overlay_visible, self._last_zone_idx, self._get_config().snap_enabled]
    if now != _last[:]:
        _last[:] = now
        print(f"TICK {t0:.2f} +{time.monotonic() - t0:.3f}", now, flush=True)


snap.MagneticSnapController._tick = _logged_tick
runpy.run_path(sys.argv[0], run_name="__main__")
