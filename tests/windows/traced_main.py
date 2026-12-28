"""앱을 그대로 켜되 3초마다 모든 스레드가 어디에 있는지 파일(WS_TRACE)에 적는다. 멈춘 자리를 찾을 때만 쓴다."""

import faulthandler
import os
import runpy
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
log = open(os.environ["WS_TRACE"], "w", encoding="utf-8")  # noqa: SIM115 - 앱이 끝날 때까지 열어 둔다
faulthandler.dump_traceback_later(3, repeat=True, file=log)
sys.stderr = sys.stdout = log
sys.path.insert(0, str(ROOT))
sys.argv[0] = str(ROOT / "main.py")
runpy.run_path(sys.argv[0], run_name="__main__")
