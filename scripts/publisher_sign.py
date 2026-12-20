"""앱 안 업데이트 서명 도구 (창분할 전용 열쇠). 개인키는 화면에도 파일에도 평문으로 남기지 않는다.

  keygen   새 열쇠를 만들어 개인키를 GitHub 비밀값(SSAK_SPLIT_UPDATE_KEY)으로 바로 넣고, 공개키만 보여 준다.
           --patch 로 app/publisher_update.py 의 PUBLIC_KEY 를 채우고, --backup 으로 이 Windows 계정에서만 풀 수 있는
           (DPAPI) 복구본을 만든다.
  sign     받은 설치 파일(크기·SHA256)을 서명한 목록(updates/stable.json)을 만든다. 열쇠는 환경변수 SSAK_SPLIT_UPDATE_KEY.
  verify   목록이 공개키로 확인되는지 본다(키·버전·만료를 보여 줄 뿐 개인키는 필요 없다).

시험용 임시 열쇠로 쓰려면 import 해서 make_manifest()/new_keypair() 를 직접 부른다(tests/test_publisher_sign.py 참고).
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app import publisher_update as pu  # noqa: E402

SECRET_NAME = "SSAK_SPLIT_UPDATE_KEY"
LIFETIME = 7 * 86400  # 앱은 발급 후 8일까지만 받아들인다. 매일 다시 서명하므로 7일로 둔다.


def new_keypair():
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    key = Ed25519PrivateKey.generate()
    return key, key.public_key().public_bytes_raw().hex()


def private_b64(key) -> str:
    return base64.b64encode(key.private_bytes_raw()).decode("ascii")


def load_key(value: str):
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    return Ed25519PrivateKey.from_private_bytes(base64.b64decode(value, validate=True))


def make_manifest(setup: Path, version: str, source: str, key, *, now: int | None = None, public_key: str | None = None) -> bytes:
    """설치 파일 바이트를 읽어 크기·SHA256 을 적은 서명 목록을 만들고, 앱과 같은 검증 함수로 한 번 더 확인한다."""
    setup = Path(setup)
    pu.version_tuple(version)
    if re.fullmatch("[a-f0-9]{40}", source) is None:
        raise ValueError("source 는 40자리 소문자 git 커밋이어야 합니다")
    data = setup.read_bytes()
    if data[:2] != b"MZ":
        raise ValueError("설치 파일이 아닙니다")
    clock = int(time.time()) if now is None else now
    body = {"schema": 1, "product": pu.PRODUCT, "version": version, "issued": clock, "expires": clock + LIFETIME,
            "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "source": source}
    manifest = pu.sign_manifest(body, key)
    pub = key.public_key().public_bytes_raw().hex() if public_key is None else public_key
    pu.verify_manifest(manifest, "0.0.0", public_key=pub, now=clock)
    return manifest


# ---- Windows DPAPI 복구본 (같은 계정에서만 풀린다)
def _dpapi_protect(data: bytes) -> bytes:
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    buf = ctypes.create_string_buffer(data, len(data))
    src, out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(src), "ssak-split-update-key", None, None, None, 0, ctypes.byref(out)):
        raise OSError("DPAPI 보호 실패")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def cmd_keygen(args) -> int:
    key, public_hex = new_keypair()
    secret = private_b64(key)
    if args.backup:
        backup = Path(args.backup)
        backup.parent.mkdir(parents=True, exist_ok=True)
        backup.write_bytes(_dpapi_protect(secret.encode("ascii")))
    if args.repo:
        # 개인키는 표준입력으로만 넘긴다(명령줄·화면·파일에 남지 않는다)
        done = subprocess.run(["gh", "secret", "set", SECRET_NAME, "--repo", args.repo], input=secret.encode("ascii"), check=False)
        if done.returncode != 0:
            print("GitHub 비밀값 등록에 실패했습니다. 열쇠를 버립니다(아무것도 바뀌지 않았습니다).", file=sys.stderr)
            return 1
    if args.patch:
        path = Path(args.patch)
        text = path.read_text(encoding="utf-8")
        if not re.search(r'^PUBLIC_KEY = ""$', text, re.M):
            print("PUBLIC_KEY 가 이미 채워져 있거나 줄을 찾지 못해 파일을 고치지 않았습니다.", file=sys.stderr)
            return 1
        path.write_text(re.sub(r'^PUBLIC_KEY = ""$', f'PUBLIC_KEY = "{public_hex}"', text, count=1, flags=re.M), encoding="utf-8")
    print("공개키:", public_hex)
    return 0


def cmd_sign(args) -> int:
    key = load_key(os.environ[SECRET_NAME])
    manifest = make_manifest(Path(args.setup), args.version, args.source, key)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    pu.atomic_json(out, json.loads(manifest))
    body = json.loads(manifest)["payload"]
    print(f"서명 완료: v{body['version']} {body['size']}바이트 sha256={body['sha256'][:12]}… 만료 {body['expires']}")
    return 0


def cmd_verify(args) -> int:
    raw = Path(args.manifest).read_bytes()
    release = pu.verify_manifest(pu.canonical(json.loads(raw)), args.current, public_key=args.public_key or pu.PUBLIC_KEY)
    print(f"확인됨: v{release.version} {release.size}바이트 sha256={release.sha256[:12]}…")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    k = sub.add_parser("keygen")
    k.add_argument("--repo", help="개인키를 비밀값으로 넣을 저장소 (예: gyqls051-arch/ssakssak-window-split)")
    k.add_argument("--patch", help="PUBLIC_KEY 를 채울 파일 (app/publisher_update.py)")
    k.add_argument("--backup", help="DPAPI 로 감싼 복구본을 둘 경로")
    k.set_defaults(func=cmd_keygen)
    s = sub.add_parser("sign")
    s.add_argument("--setup", required=True)
    s.add_argument("--version", required=True)
    s.add_argument("--source", required=True, help="이 설치 파일을 만든 git 커밋(40자리)")
    s.add_argument("--out", default="updates/stable.json")
    s.set_defaults(func=cmd_sign)
    v = sub.add_parser("verify")
    v.add_argument("--manifest", default="updates/stable.json")
    v.add_argument("--current", default="0.0.0")
    v.add_argument("--public-key")
    v.set_defaults(func=cmd_verify)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
