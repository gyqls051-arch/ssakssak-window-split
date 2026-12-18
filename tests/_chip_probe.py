"""접은 패드(알약)를 배율 환경에서 그려 보고 잘림이 없는지 JSON 으로 알려 주는 보조 프로그램.

tests/test_split_v2.py 가 QT_SCALE_FACTOR 를 100/125/150% 로 바꿔 가며 따로 실행한다
(배율은 프로세스를 시작할 때만 정해지기 때문). 실제 창이나 모니터를 건드리지 않는다.
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PySide6.QtWidgets import QApplication  # noqa: E402

from app.models import PAD_CHIP_HEIGHT, PAD_CHIP_WIDTH, AppConfig  # noqa: E402
from app.ui.pad import VirtualPadWindow  # noqa: E402
from app.ui.theme import get_theme, init_app_font  # noqa: E402


def main() -> None:
    app = QApplication([])
    init_app_font(app)
    out = {}
    for name in ("light", "dark"):
        theme = get_theme(name)
        cfg = AppConfig()
        cfg.ensure_nine_slots()
        pad = VirtualPadWindow(cfg, theme, "1모니터")
        pad.show()
        pad.collapse(notify=False)
        app.processEvents()
        img = pad.grab().toImage()
        dpr = img.devicePixelRatio()
        w, h = img.width(), img.height()
        edge = theme.pad_edge.lower()
        # 네 변의 가운데 점에 테두리 색이 있어야 잘리지 않은 것이다
        mids = {
            "top": img.pixelColor(w // 2, 0).name(),
            "bottom": img.pixelColor(w // 2, h - 1).name(),
            "left": img.pixelColor(0, h // 2).name(),
            "right": img.pixelColor(w - 1, h // 2).name(),
        }
        # 글자·아이콘이 놓인 범위. 둥근 모서리 호가 섞이지 않게 가운데 띠에서만 잰다
        inset = int(3 * max(1.0, dpr))
        bg = img.pixelColor(inset + 1, h // 2).name()  # 테두리 안쪽의 빈 바탕

        def painted(x: int, y: int) -> bool:
            c = img.pixelColor(x, y)
            return c.alpha() > 0 and c.name() != bg

        band_y = range(int(h * 0.3), int(h * 0.7))
        band_x = range(int(w * 0.3), int(w * 0.7))
        xs = [x for y in band_y for x in range(inset, w - inset) if painted(x, y)]
        ys = [y for x in band_x for y in range(inset, h - inset) if painted(x, y)]
        out[name] = {
            "dpr": dpr,
            "size": [w, h],
            "expected": [round(PAD_CHIP_WIDTH * dpr), round(PAD_CHIP_HEIGHT * dpr)],
            "mids_ok": all(v == edge for v in mids.values()),
            "mids": mids,
            "corner_alpha": img.pixelColor(0, 0).alpha(),
            "content_box": [min(xs), min(ys), max(xs), max(ys)] if xs and ys else None,
            "inset": inset,
            "logical": [pad.width(), pad.height()],
        }
        pad.close()
    print(json.dumps(out))


if __name__ == "__main__":
    main()
