"""설치 파일을 로컬에서 만든다. 기본값은 '시험용'이다.

  python scripts/build_setup.py             시험용: 다른 AppId·이름·설치 폴더·설정 폴더·실행 잠금·자동 실행 값.
                                            dist/SsakKimchiWindowSplit-TRIAL-Setup.exe 가 나온다.
  python scripts/build_setup.py --release   공개용: 깨끗한 작업 폴더에서, 현재 커밋이 v<버전> 태그일 때만 만든다.
                                            (공개 설치 파일은 보통 GitHub Actions 의 release.yml 이 만든다.)

왜 이렇게 막아 두는가: 공개용과 같은 AppId 로 이 PC 에 시험 설치·제거를 돌리면, 실제로 쓰는 설치본의
시작 메뉴 바로가기·바탕화면 바로가기·앱 목록 등록·자동 실행 값이 덮어써졌다가 지워진다(2026-12-19 사고).
시험 설치 파일을 직접 설치하는 일은 이 PC 에서 하지 않는다. 깨끗한 계정이나 가상 PC 에서 docs/INSTALL-TESTING.md 순서로 한다.
"""
from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FLAVOR_FILE = ROOT / "app" / "_flavor.py"
PUBLIC_APP_ID = "8F54A3E1-9F67-4B8D-A90E-7D6C4A19E3B2"


def run(cmd, **kw):
    print("+", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], cwd=ROOT, check=True, **kw)


def git(*args) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, check=True, capture_output=True, text=True).stdout.strip()


def find_iscc() -> Path:
    local = os.environ.get("LOCALAPPDATA", "")
    candidates = [
        Path(local) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles(x86)", "C:/Program Files (x86)")) / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Inno Setup 6" / "ISCC.exe",
    ]
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise SystemExit("ISCC.exe(Inno Setup 6)를 찾지 못했습니다.")


def app_version() -> str:
    return re.search(r'APP_VERSION\s*=\s*"([^"]+)"', (ROOT / "app" / "__init__.py").read_text(encoding="utf-8")).group(1)


def check_release_allowed() -> None:
    version = app_version()
    problems = []
    if FLAVOR_FILE.exists():
        problems.append("app/_flavor.py(시험용 표식)가 남아 있습니다. 지우고 다시 하세요.")
    if git("status", "--porcelain"):
        problems.append("작업 폴더에 커밋하지 않은 변경이 있습니다.")
    try:
        tag_commit = git("rev-list", "-n", "1", f"v{version}")
    except subprocess.CalledProcessError:
        tag_commit = ""
    if not tag_commit or tag_commit != git("rev-parse", "HEAD"):
        problems.append(f"현재 커밋이 태그 v{version} 이(가) 아닙니다.")
    if problems:
        raise SystemExit("공개용 빌드를 거부합니다:\n- " + "\n- ".join(problems) + "\n시험이 목적이면 --release 없이(시험용으로) 만드세요.")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", action="store_true", help="공개용(공개 AppId). 태그된 깨끗한 커밋에서만 허용")
    ap.add_argument("--skip-pyinstaller", action="store_true", help="dist/ 에 이미 있는 PyInstaller 결과를 쓴다")
    args = ap.parse_args(argv)

    if args.release and args.skip_pyinstaller:
        # 남아 있는 dist/ 는 시험용(다른 AppId) 결과일 수 있다. 그대로 공개용 설치 파일에 담으면 공개 AppId 로 등록된다.
        raise SystemExit("--release 와 --skip-pyinstaller 는 함께 쓸 수 없습니다. 공개용은 항상 PyInstaller 부터 새로 만듭니다.")
    if args.release:
        check_release_allowed()
    try:
        if not args.release:
            FLAVOR_FILE.write_text('FLAVOR = "trial"\n', encoding="utf-8")
        elif FLAVOR_FILE.exists():
            raise SystemExit("app/_flavor.py 가 있습니다.")
        if not args.skip_pyinstaller:
            shutil.rmtree(ROOT / "dist" / "SsakKimchiWindowSplit", ignore_errors=True)
            run([sys.executable, "-m", "PyInstaller", "--noconfirm", "build.spec"])
    finally:
        FLAVOR_FILE.unlink(missing_ok=True)  # 표식이 다음 공개용 빌드에 새어 들어가지 않게 항상 지운다

    run([sys.executable, "scripts/make_keep_list.py"])  # 업데이트 설치가 옛 파일만 정리하는 데 쓰는 목록
    iscc = [find_iscc(), "installer.iss"]
    if not args.release:
        iscc.insert(1, "/DTRIAL=1")
    run(iscc)
    out = ROOT / "dist" / ("SsakKimchiWindowSplit-Setup.exe" if args.release else "SsakKimchiWindowSplit-TRIAL-Setup.exe")
    print("만들었습니다:", out)
    if not args.release:
        print("시험용입니다. 이 PC 에 설치하지 마세요(깨끗한 계정/가상 PC 에서만). docs/INSTALL-TESTING.md 참고.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
