"""공용 테스트 픽스처 (실제 사용자 데스크톱 창을 절대 건드리지 않는 순수 Mock 환경)."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
