"""PyInstaller 결과의 _internal 안 파일 목록(keep-list.txt)을 만든다. 빌드 결과 점검용이며 설치 중 사용자 파일 삭제에 쓰지 않는다.

  python scripts/make_keep_list.py [dist/SsakKimchiWindowSplit]

목록은 설치 폴더의 keep-list.txt 로 같이 설치된다. 한 줄에 _internal 기준 상대 경로 하나, 소문자, 역슬래시.
"""
from __future__ import annotations

import sys
from pathlib import Path
import hashlib

ROOT = Path(__file__).resolve().parent.parent
MIN_ENTRIES = 50  # 설치 프로그램도 같은 값으로 점검한다. 이보다 짧은 목록은 잘못 만들어진 것이라 정리를 건너뛴다


def make_keep_list(app_dir: Path) -> Path:
    internal = app_dir / "_internal"
    files = sorted(
        str(p.relative_to(internal)).replace("/", "\\").lower() for p in internal.rglob("*") if p.is_file()
    )
    if len(files) < MIN_ENTRIES:
        raise SystemExit(f"{internal} 안 파일이 {len(files)}개뿐입니다. PyInstaller 결과가 맞는지 확인하세요.")
    out = app_dir / "keep-list.txt"
    out.write_text("\n".join(files) + "\n", encoding="utf-8")
    return out


def _extra_package_files():
    files = [
        (ROOT / "FREEWARE_LICENSE.txt", "FREEWARE_LICENSE.txt"),
        (ROOT / "THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md"),
    ]
    for p in sorted((ROOT / "LICENSES").rglob("*")):
        if p.is_file():
            files.append((p, "LICENSES\\" + str(p.relative_to(ROOT / "LICENSES")).replace("/", "\\")))
    return files


PACKAGE_MANIFEST_NAME = ".ssak-package-files.txt"
PACKAGE_HEADER = "# ssak-package-v1-utf8"
PACKAGE_SKIP = {PACKAGE_MANIFEST_NAME.lower(), ".ssak-owned-files.txt", "install-complete.txt"}


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _add_package_entry(entries, src: Path, dest: str) -> None:
    rel = dest.replace("/", "\\")
    if rel.startswith("\\") or ":" in rel or ".." in rel.split("\\"):
        raise SystemExit(f"배포 목록 경로가 안전하지 않습니다: {dest}")
    if rel.lower() in PACKAGE_SKIP:
        return
    if not src.is_file():
        raise SystemExit(f"배포 파일이 없습니다: {src}")
    entries[rel.lower()] = (rel, _sha256(src))


def make_package_manifest(app_dir: Path) -> Path:
    """설치 프로그램이 소유권을 판단할 신뢰 배포 목록(경로+예상 SHA-256)을 UTF-8 BOM으로 만든다."""
    app_dir = Path(app_dir)
    entries = {}
    for p in sorted(app_dir.rglob("*")):
        if p.is_file():
            _add_package_entry(entries, p, str(p.relative_to(app_dir)))
    for src, dest in _extra_package_files():
        _add_package_entry(entries, src, dest)
    if not entries:
        raise SystemExit("배포 파일 목록이 비어 있습니다.")
    out = app_dir / PACKAGE_MANIFEST_NAME
    lines = [PACKAGE_HEADER] + [f"{rel}\t{digest}" for rel, digest in sorted(entries.values(), key=lambda item: item[0].lower())]
    out.write_bytes(b"\xef\xbb\xbf" + ("\r\n".join(lines) + "\r\n").encode("utf-8"))
    return out


def main(argv=None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    app_dir = Path(args[0]) if args else ROOT / "dist" / "SsakKimchiWindowSplit"
    print("목록을 만들었습니다:", make_keep_list(app_dir))
    print("배포 파일 목록을 만들었습니다:", make_package_manifest(app_dir))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
