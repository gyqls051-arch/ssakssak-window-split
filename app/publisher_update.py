"""게시자 서명으로 확인하는 앱 안 업데이트의 공용 부분 (싹싹다운로더 v1.12.0 publisher_update.py 방식을 이식).

이 파일은 앱마다 같다. 앱마다 다른 값(이름·저장소·파일 이름·공개키)은 app/update_product.py 한 곳에만 있다.

무엇을 믿는가
  - 앱 안에 박아 둔 Ed25519 공개키(PUBLIC_KEY)로 서명한 매니페스트만 믿는다.
    매니페스트 = 제품 이름·버전·발급·만료·크기·SHA256·소스 커밋. 인증서(코드 서명)는 쓰지 않는다.
  - 매니페스트는 릴리스할 때 오너 PC 에서 한 번 서명하고 유효기간은 1년이다. 만료됐거나 서명 파일이 없으면
    오류를 보이지 않고 처음부터 '다운로드 페이지 열기'로 바뀐다(UpdateFlow.probe).
  - 받은 설치 파일은 매니페스트의 크기·SHA256 과 같아야 하고, 실행하는 순간에도 쓰기 잠금을 잡은 채 다시 확인한다.
  - 받는 주소는 코드가 정한 공식 GitHub 주소 하나뿐이다(매니페스트는 주소를 담지 않는다). 설치 파일 이름은 고정이다.
  - 이미 본 서명 버전보다 낮은 매니페스트는 거부한다(되돌리기 거부).
  - 설치 도우미도 일을 바꾸기 직전에 스스로 다시 확인한다(서명·되돌리기용 복사본·경로). 하나라도 어긋나면 아무것도 바꾸지 않는다.
  - 이전 버전 복사본이 확인되기 전에는 설치된 파일을 하나도 지우지 않는다.

PUBLIC_KEY 가 비어 있으면 이 기능 전체가 꺼지고, 앱은 기존처럼 다운로드 페이지만 연다.
Qt 를 쓰지 않는다(화면은 app/update_flow.py·app/ui/dialogs.py).
"""
from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from app.update_product import (  # noqa: F401  (앱마다 다른 값은 모두 여기서 온다)
    APP_VERSION,
    ASSET_NAME,
    CHANNEL_URL,
    EXE_NAME,
    PRODUCT,
    PUBLIC_KEY,
    REPOSITORY,
    TRIAL,
)

MANIFEST_LIMIT = 16384
MIN_SIZE = 5 * 1024 * 1024
MAX_SIZE = 200 * 1024 * 1024
MAX_LIFETIME = 366 * 86400  # 릴리스할 때 한 번 서명하고 1년 동안 쓴다(매일 다시 서명하지 않는다)
DOWNLOAD_SECONDS = 600
SPACE_MARGIN = 64 * 1024 * 1024
OFFICIAL_HOSTS = frozenset({
    "github.com",
    "raw.githubusercontent.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
})
TRANSIENT_CODES = frozenset({"offline", "timeout"})  # 인터넷 문제처럼 곧 달라질 수 있는 이유
SETUP_ARGS = ("/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/CLOSEAPPLICATIONS")

FRIENDLY = {
    "no_key": "이 버전은 앱 안 업데이트를 쓰지 않아요.",
    "not_installed": "설치판이 아니라서 앱 안에서 바꿀 수 없어요.",
    "offline": "인터넷에 연결하지 못했어요.",
    "no_channel": "자동 업데이트 파일이 아직 준비되지 않았어요.",
    "bad_signature": "업데이트 파일의 서명을 확인하지 못해 쓰지 않았어요.",
    "expired": "앱 안 업데이트 기간이 지났어요.",
    "not_newer": "이미 가장 새 버전이에요.",
    "not_ready": "새 버전 파일을 아직 준비하는 중이에요. 잠시 뒤에 다시 해 보거나 다운로드 페이지에서 받아 주세요.",
    "replay": "더 낮은 버전의 업데이트 정보라서 쓰지 않았어요.",
    "bad_manifest": "업데이트 정보를 읽지 못했어요.",
    "bad_size": "업데이트 파일의 크기가 달라서 쓰지 않았어요.",
    "bad_digest": "받은 파일이 공식 파일과 달라서 쓰지 않았어요.",
    "bad_file": "받은 파일을 확인하지 못해 쓰지 않았어요.",
    "official_url": "공식 주소가 아니라서 받지 않았어요.",
    "cancelled": "업데이트를 취소했어요.",
    "timeout": "내려받는 데 너무 오래 걸려 멈췄어요.",
    "disk_full": "저장 공간이 부족해요.",
    "busy": "이미 업데이트를 진행하고 있어요.",
    "failed_before": "이 버전은 앞서 자동 설치에 실패했어요.",
    "unsafe_install": "설치 폴더를 안전하게 확인하지 못했어요.",
    "backup_bad": "이전 버전 복사본을 확인하지 못해 업데이트를 멈췄어요.",
    "save_failed": "설정을 저장하지 못해서 업데이트를 멈췄어요. 앱은 그대로 켜 두었어요.",
    "start_failed": "새 버전이 제대로 켜지지 않았어요.",
    "helper": "설치 도우미를 시작하지 못했어요.",
    "unknown": "업데이트를 마치지 못했어요.",
}


class UpdateError(Exception):
    """사람이 읽을 수 있는 코드(code)가 붙은 업데이트 실패."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(detail or code)
        self.code = code if code in FRIENDLY else "unknown"
        self.detail = detail

    @property
    def friendly(self) -> str:
        return FRIENDLY[self.code]


class VerifyError(UpdateError, ValueError):
    """서명·필드·크기·해시 확인 실패(ValueError 로도 잡힌다)."""


def canonical(body) -> bytes:
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")


def sign_manifest(body, key) -> bytes:
    signature = base64.b64encode(key.sign(canonical(body))).decode("ascii")
    return canonical({"payload": body, "signature": signature})


def _unique(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("Duplicate manifest field")
        result[name] = value
    return result


def version_tuple(value) -> tuple[int, int, int]:
    if not isinstance(value, str) or re.fullmatch(r"(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){2}", value) is None:
        raise VerifyError("bad_manifest", "Invalid version")
    a, b, c = (int(n) for n in value.split("."))
    return a, b, c


@dataclass(frozen=True)
class VerifiedRelease:
    version: str
    size: int
    sha256: str
    raw: bytes
    issued: int

    @property
    def name(self) -> str:
        return ASSET_NAME

    @property
    def url(self) -> str:
        return f"https://github.com/{REPOSITORY}/releases/download/v{self.version}/{ASSET_NAME}"


def verify_manifest(raw, current, *, minimum=None, public_key=None, now=None) -> VerifiedRelease:
    from cryptography.exceptions import InvalidSignature
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

    key_hex = PUBLIC_KEY if public_key is None else public_key
    if not key_hex:
        raise VerifyError("no_key", "No publisher key configured")
    if not isinstance(raw, bytes) or len(raw) > MANIFEST_LIMIT:
        raise VerifyError("bad_manifest", "Manifest too large")
    try:
        envelope = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
        if not isinstance(envelope, dict) or set(envelope) != {"payload", "signature"}:
            raise ValueError("Invalid envelope")
        body = envelope["payload"]
        signature = base64.b64decode(envelope["signature"], validate=True)
        Ed25519PublicKey.from_public_bytes(bytes.fromhex(key_hex)).verify(signature, canonical(body))
    except InvalidSignature as exc:
        raise VerifyError("bad_signature", "Publisher signature rejected") from exc
    except (TypeError, KeyError, UnicodeError, ValueError) as exc:
        raise VerifyError("bad_manifest", "Manifest unreadable: " + type(exc).__name__) from exc
    if not isinstance(body, dict) or set(body) != {"schema", "product", "version", "issued", "expires", "size", "sha256", "source"}:
        raise VerifyError("bad_manifest", "Invalid manifest fields")
    clock = int(time.time()) if now is None else now
    if type(body["schema"]) is not int or body["schema"] != 1 or body["product"] != PRODUCT:
        raise VerifyError("bad_manifest", "Wrong update product/schema")
    issued, expires = body["issued"], body["expires"]
    if type(issued) is not int or type(expires) is not int or not issued <= clock + 300 or not clock < expires <= issued + MAX_LIFETIME:
        raise VerifyError("expired", "Expired or future manifest")
    version = body["version"]
    if version_tuple(version) <= version_tuple(current):
        raise VerifyError("not_newer", "Update is not newer")
    if minimum and version_tuple(version) < version_tuple(minimum):
        raise VerifyError("replay", "Update replay rejected")
    size = body["size"]
    if type(size) is not int or not MIN_SIZE <= size <= MAX_SIZE:
        raise VerifyError("bad_size", "Invalid update size")
    if not isinstance(body["sha256"], str) or re.fullmatch("[a-f0-9]{64}", body["sha256"]) is None:
        raise VerifyError("bad_digest", "Invalid update digest")
    if not isinstance(body["source"], str) or re.fullmatch("[a-f0-9]{40}", body["source"]) is None:
        raise VerifyError("bad_manifest", "Invalid source revision")
    return VerifiedRelease(version, size, body["sha256"], raw, issued)


def is_reparse(path) -> bool:
    path = Path(path)
    try:
        return path.is_symlink() or bool(getattr(path.stat(), "st_file_attributes", 0) & 1024)
    except OSError:
        return True


def verify_file(path, release: VerifiedRelease) -> None:
    path = Path(path)
    if path.name != ASSET_NAME:
        raise VerifyError("bad_file", "Unexpected update file name")
    if path.is_symlink() or not path.is_file() or path.stat().st_size != release.size:
        raise VerifyError("bad_size", "Update size/path mismatch")
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        if stream.read(2) != b"MZ":
            raise VerifyError("bad_file", "Update is not a PE file")
        stream.seek(0)
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != release.sha256:
        raise VerifyError("bad_digest", "Update digest mismatch")


def atomic_json(path, value) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix=".state-", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(value))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


# ---------------------------------------------------------------- 공식 주소만 여는 네트워크

def is_official_url(url, hosts=OFFICIAL_HOSTS) -> bool:
    if not isinstance(url, str) or len(url) > 2048 or any(c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:
        return False
    return (
        parts.scheme == "https"
        and (parts.hostname or "").lower() in hosts
        and port in (None, 443)
        and not parts.username
        and not parts.password
    )


class _OfficialRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not is_official_url(newurl):
            raise UpdateError("official_url", "Redirect to a non-official address")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def open_official(url: str, timeout: float = 15.0):
    """공식 GitHub 주소(와 그 주소가 넘겨 주는 공식 파일 서버)만 연다. 인증서 검사는 기본값 그대로."""
    if not is_official_url(url):
        raise UpdateError("official_url", "Not an official address")
    opener = urllib.request.build_opener(_OfficialRedirect)
    request = urllib.request.Request(url, headers={"User-Agent": f"{PRODUCT}-updater"})
    try:
        response = opener.open(request, timeout=timeout)
    except urllib.error.HTTPError as exc:
        raise UpdateError("no_channel" if exc.code in (403, 404) else "offline", f"HTTP {exc.code}") from exc
    except UpdateError:
        raise
    except (urllib.error.URLError, OSError, TimeoutError, ValueError) as exc:
        raise UpdateError("offline", type(exc).__name__) from exc
    if not is_official_url(response.geturl()):
        response.close()
        raise UpdateError("official_url", "Final address is not official")
    return response


# ---------------------------------------------------------------- 설치판 판별

def _uninstaller_pair(folder: Path) -> bool:
    """Inno Setup 은 제거 프로그램을 unins000, unins001 … 처럼 번호를 붙여 둔다. 번호가 달라도 짝(.exe + .dat)이 있으면 설치판이다."""
    try:
        for exe in folder.glob("unins[0-9][0-9][0-9].exe"):
            if exe.with_suffix(".dat").is_file():
                return True
    except OSError:
        return False
    return False


def install_kind() -> str:
    """'installed'(설치판) · 'trial'(시험용 빌드) · 'portable'(무설치 ZIP) · 'dev'(소스 실행)."""
    if TRIAL:
        return "trial"  # 시험용 빌드가 공개용 설치 파일을 받아 덮어쓰면 공개용 AppId 로 등록돼 버린다
    if os.name != "nt" or not getattr(sys, "frozen", False):
        return "dev"
    try:
        exe = Path(sys.executable).resolve(strict=True)
    except OSError:
        return "dev"
    if exe.name != EXE_NAME:
        return "dev"
    return "installed" if _uninstaller_pair(exe.parent) else "portable"


def installed_executable() -> Path | None:
    """설치판(제거 프로그램 파일이 옆에 있는 앱 실행 파일)으로 실행 중일 때만 그 경로. 무설치판·개발 실행·시험용은 None."""
    if install_kind() != "installed":
        return None
    return Path(sys.executable).resolve(strict=True)


def tree_size(root) -> int:
    total = 0
    for base, _dirs, files in os.walk(root):
        for name in files:
            with contextlib.suppress(OSError):
                total += os.path.getsize(os.path.join(base, name))
    return total


def _reject_reparse_tree(root: Path) -> None:
    for base, dirs, files in os.walk(root):
        for name in [*dirs, *files]:
            if is_reparse(Path(base) / name):
                raise UpdateError("unsafe_install", "Reparse point in installed payload")


def _guard_paths(install: Path, directory: Path, root: Path) -> None:
    """설치 폴더·그 위 폴더·받은 파일 폴더·캐시 폴더가 바로가기(심볼릭 링크·정션)로 바뀌어 있으면 거부한다."""
    for path in (install, install.parent, directory, root):
        if is_reparse(path):
            raise UpdateError("unsafe_install", "Reparse point in the update path: " + path.name)


def _file_fingerprint(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
            size += len(chunk)
    return size, digest.hexdigest()


def tree_listing(root) -> dict:
    """폴더 안 모든 파일의 {상대경로: [크기, sha256]}. 바로가기가 하나라도 있으면 거부한다(되돌리기용 복사본의 기준표)."""
    root = Path(root)
    _reject_reparse_tree(root)
    listing = {}
    for base, _dirs, files in os.walk(root):
        for name in files:
            path = Path(base) / name
            size, digest = _file_fingerprint(path)
            listing[path.relative_to(root).as_posix()] = [size, digest]
    return listing


def verify_tree(root, listing: dict) -> None:
    """기준표의 파일이 전부 있고 크기·SHA256 이 같은지 본다. 하나라도 어긋나면 UpdateError('backup_bad')."""
    root = Path(root)
    if not isinstance(listing, dict) or EXE_NAME not in listing:
        raise UpdateError("backup_bad", "Backup listing is missing the application")
    if not root.is_dir() or is_reparse(root):
        raise UpdateError("backup_bad", "Backup folder is missing")
    _reject_reparse_tree(root)
    for rel, (size, digest) in listing.items():
        path = root / rel
        try:
            ok = path.is_file() and _file_fingerprint(path) == (size, digest)
        except OSError:
            ok = False
        if not ok:
            raise UpdateError("backup_bad", "Backup differs from the installation: " + rel)


# ---------------------------------------------------------------- 쓰기 잠금

@contextlib.contextmanager
def deny_write_lock(path):
    """확인한 설치 파일을 Windows 가 실행 파일로 열기 전까지 바꿔치기하지 못하게 막는다."""
    if os.name != "nt":
        with Path(path).open("rb"):
            yield
        return
    import ctypes
    from ctypes import wintypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateFileW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
    kernel.CreateFileW.restype = wintypes.HANDLE
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    handle = kernel.CreateFileW(str(Path(path).resolve()), 0x80000000, 1, None, 3, 0x200000, None)
    if handle == wintypes.HANDLE(-1).value:
        raise OSError("Cannot lock verified update")
    try:
        yield
    finally:
        kernel.CloseHandle(handle)


# ---------------------------------------------------------------- 확인·내려받기·설치 준비

def read_state(root) -> dict:
    try:
        value = json.loads((Path(root) / "state.json").read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def drop_old_backups(root) -> None:
    """설치가 끝난 뒤 남은 되돌리기용 복사본을 지운다(도우미가 끝난 다음 앱을 켤 때 부른다)."""
    root = Path(root)
    if not root.is_dir() or is_reparse(root):
        return
    for directory in root.glob("verified-*"):
        backup = directory / "previous"
        if backup.is_dir() and not is_reparse(backup):
            shutil.rmtree(backup, ignore_errors=True)


class PublisherUpdater:
    def __init__(self, current, root, open_url=open_official, *, public_key=None, free_space=None):
        self.current = current
        self.root = Path(root)
        self.open_url = open_url
        self.public_key = PUBLIC_KEY if public_key is None else public_key
        self._free_space = free_space or (lambda path: shutil.disk_usage(path).free)

    def state(self) -> dict:
        return read_state(self.root)

    def enabled(self) -> bool:
        return bool(self.public_key)

    def check(self) -> VerifiedRelease:
        """서명된 새 버전이 있으면 돌려주고, 없거나 믿을 수 없으면 UpdateError."""
        if not self.public_key:
            raise UpdateError("no_key")
        with self.open_url(CHANNEL_URL) as response:
            raw = response.read(MANIFEST_LIMIT + 1)
        release = verify_manifest(raw, self.current, minimum=self.state().get("highest"), public_key=self.public_key)
        state = self.state()
        if state.get("failed") == release.version:
            raise UpdateError("failed_before", release.version)
        state["highest"] = release.version
        atomic_json(self.root / "state.json", state)
        return release

    def probe(self, expected: str | None = None) -> str:
        """앱 안 업데이트를 쓸 수 있는지 조용히 본다. 예외를 던지지 않고 'ok' 또는 쓸 수 없는 이유 코드를 돌려준다.

        서명 파일이 없거나(no_channel) 만료됐거나(expired) 아직 새 버전 서명이 안 올라왔으면(not_ready·not_newer)
        화면은 오류를 보이지 않고 처음부터 '다운로드 페이지 열기'로 바뀐다."""
        try:
            release = self.check()
        except UpdateError as exc:
            return exc.code
        except (OSError, ValueError):
            return "offline"
        if expected and release.version != expected:
            return "not_ready"  # 안내에 적힌 버전과 서명된 버전이 다르면 앱 안에서 설치하지 않는다
        return "ok"

    def _guard_root(self) -> None:
        self.root.mkdir(parents=True, exist_ok=True)
        if is_reparse(self.root):
            raise UpdateError("unsafe_install", "Reparse update cache")

    def _volume(self, path) -> str:
        return os.path.splitdrive(os.path.abspath(path))[0].lower()

    def _check_room(self, cache_need: int, install_need: int, cache_dir, install_dir) -> None:
        """받는 파일·되돌리기용 복사본은 캐시 쪽 디스크에, 새 버전을 푸는 데는 설치 폴더 쪽 디스크에 자리가 있어야 한다."""
        if install_dir is None:
            if self._free_space(cache_dir) < cache_need:
                raise UpdateError("disk_full", f"need {cache_need}")
            return
        if self._volume(cache_dir) == self._volume(install_dir):
            if self._free_space(cache_dir) < cache_need + install_need:
                raise UpdateError("disk_full", f"need {cache_need + install_need}")
            return
        if self._free_space(cache_dir) < cache_need:
            raise UpdateError("disk_full", f"need {cache_need} on the update cache volume")
        if self._free_space(install_dir) < install_need:
            raise UpdateError("disk_full", f"need {install_need} on the install volume")

    def ensure_space(self, release: VerifiedRelease, install_dir=None) -> None:
        """내려받을 파일 + 되돌리기용 복사본 + 여유 공간이 있는지 본다(설치 폴더가 다른 디스크면 거기도 본다)."""
        installed = tree_size(install_dir) if install_dir is not None else 0
        self._check_room(release.size + installed + SPACE_MARGIN, installed + SPACE_MARGIN, self.root, install_dir)

    def download(self, release: VerifiedRelease, cancelled=lambda: False, on_progress=None, install_dir=None) -> Path:
        self._guard_root()
        self.prune_cache()
        self.ensure_space(release, install_dir)
        if not is_official_url(release.url):
            raise UpdateError("official_url", release.url)
        directory = Path(tempfile.mkdtemp(prefix="verified-", dir=self.root))
        target = directory / release.name
        started = time.monotonic()
        try:
            with self.open_url(release.url) as response, target.open("xb") as output:
                total = 0
                while True:
                    if cancelled():
                        raise UpdateError("cancelled")
                    if time.monotonic() - started > DOWNLOAD_SECONDS:
                        raise UpdateError("timeout")
                    try:
                        chunk = response.read(256 * 1024)
                    except (OSError, TimeoutError, ValueError) as exc:
                        raise UpdateError("offline", "Download interrupted: " + type(exc).__name__) from exc
                    if not chunk:
                        break
                    total += len(chunk)
                    if total > release.size:
                        raise VerifyError("bad_size", "Oversized update")
                    try:
                        output.write(chunk)
                    except OSError as exc:
                        raise UpdateError("disk_full", str(exc)) from exc
                    if on_progress is not None:
                        on_progress(total, release.size)
                output.flush()
                os.fsync(output.fileno())
            verify_file(target, release)
            atomic_json(directory / "manifest.json", json.loads(release.raw))
            return target
        except BaseException:
            shutil.rmtree(directory, ignore_errors=True)
            raise

    def prune_cache(self) -> None:
        """서명이 확인된 캐시 두 개만 남기고, 내 것이 아닌 폴더는 건드리지 않는다."""
        if not self.root.is_dir():
            return
        if is_reparse(self.root):
            raise UpdateError("unsafe_install", "Reparse update cache")
        owned = []
        for directory in self.root.glob("verified-*"):
            if not directory.is_dir() or is_reparse(directory):
                continue
            try:
                raw = (directory / "manifest.json").read_bytes()
                body = json.loads(raw)["payload"]
                verify_manifest(raw, "0.0.0", public_key=self.public_key, now=body["issued"])
                if any(is_reparse(p) for p in directory.rglob("*")):
                    continue
                if directory.resolve().parent != self.root.resolve():
                    continue
                owned.append(directory)
            except (OSError, ValueError, KeyError, TypeError):
                continue
        for directory in sorted(owned, key=lambda p: p.stat().st_mtime, reverse=True)[2:]:
            shutil.rmtree(directory, ignore_errors=True)

    def drop_old_backups(self) -> None:
        drop_old_backups(self.root)

    def launch_helper(self, setup, release: VerifiedRelease, executable, *, minimized=False, popen=subprocess.Popen):
        """확인을 다시 하고, 지금 설치본을 통째로 복사해 두고(복사본도 확인), 그 복사본을 도우미로 띄운다. 도우미 프로세스를 돌려준다.

        앱은 이 함수가 돌아온 뒤에 종료한다. 여기서 실패하면 앱은 그대로 켜져 있고 설치된 파일은 하나도 바뀌지 않는다.
        """
        release = verify_manifest(release.raw, self.current, minimum=self.state().get("highest"), public_key=self.public_key)
        setup = Path(setup)
        verify_file(setup, release)
        executable = Path(executable).resolve(strict=True)
        if executable.name != EXE_NAME:
            raise UpdateError("unsafe_install", "Unexpected installed executable")
        install = executable.parent
        directory = setup.parent
        _guard_paths(install, directory, self.root)
        listing = tree_listing(install)  # 바로가기가 섞여 있으면 여기서 거부
        installed = sum(size for size, _digest in listing.values())
        self._check_room(installed + SPACE_MARGIN, installed + SPACE_MARGIN, directory, install)
        backup = directory / "previous"
        shutil.rmtree(backup, ignore_errors=True)
        try:
            shutil.copytree(install, backup)
            verify_tree(backup, listing)  # 복사본이 설치본과 같다는 것을 확인하기 전에는 도우미를 띄우지 않는다
        except UpdateError:
            shutil.rmtree(backup, ignore_errors=True)
            raise
        except OSError as exc:
            shutil.rmtree(backup, ignore_errors=True)
            raise UpdateError("disk_full" if getattr(exc, "errno", 0) == 28 else "helper", "Backup failed: " + str(exc)[:200]) from exc
        atomic_json(directory / "backup.json", {"exe": EXE_NAME, "files": listing})
        helper = backup / EXE_NAME
        ticket = directory / "ticket.json"
        # 도우미는 '지금 버전'과 '이미 본 가장 높은 버전'을 이 표가 아니라 자기 자신과 state.json 에서 읽는다
        atomic_json(ticket, {"manifest": json.loads(release.raw), "install": str(install),
                             "parent": os.getpid(), "minimized": bool(minimized)})
        (directory / "ready").unlink(missing_ok=True)
        env = os.environ.copy()
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
        try:
            with deny_write_lock(helper):  # 방금 확인한 복사본을 실행하기 전까지 바꿔치기하지 못하게 한다
                verify_tree(backup, listing)
                process = popen([str(helper), "--apply-publisher-update", str(ticket)], env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), close_fds=True)
        except UpdateError:
            raise
        except OSError as exc:
            raise UpdateError("helper", "Update helper could not be started: " + type(exc).__name__) from exc
        deadline = time.monotonic() + 25
        while time.monotonic() < deadline:
            if (directory / "ready").is_file():
                return process
            if process.poll() is not None:
                raise UpdateError("helper", "Update helper could not start")
            time.sleep(0.1)
        process.terminate()
        raise UpdateError("helper", "Update helper readiness timed out")


# ---------------------------------------------------------------- 도우미(앱이 끝난 뒤 설치·검사·되돌리기·다시 켜기)

ACK_SECONDS = 90  # 새 앱이 '정상으로 켜졌다'는 신호를 보낼 때까지 기다리는 시간


def _wait_for_parent(ticket: dict, ticket_path: Path, exe: Path) -> None:
    import ctypes

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = ctypes.c_void_p
    parent = kernel.OpenProcess(0x100000 | 0x1000, False, int(ticket["parent"]))
    if not parent:
        raise UpdateError("helper", "Update parent is unavailable")
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    try:
        size = ctypes.c_ulong(32768)
        image = ctypes.create_unicode_buffer(size.value)
        kernel.QueryFullProcessImageNameW.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_ulong)]
        if not kernel.QueryFullProcessImageNameW(parent, 0, image, ctypes.byref(size)) or Path(image.value).resolve() != exe.resolve():
            raise UpdateError("helper", "Update parent does not own this installation")
        (ticket_path.parent / "ready").write_text("ready", encoding="ascii")
        kernel.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
        if kernel.WaitForSingleObject(parent, 30000) != 0:
            raise UpdateError("helper", "Application did not exit")
    finally:
        kernel.CloseHandle(parent)


def _self_check(directory: Path) -> None:
    """도우미는 되돌리기용 복사본 폴더의 실행 파일이어야 한다. 다른 파일이 도우미 노릇을 하지 못하게 한다."""
    if not getattr(sys, "frozen", False):
        return
    if Path(sys.executable).resolve() != (directory / "previous" / EXE_NAME).resolve():
        raise UpdateError("helper", "Update helper is not the verified copy")


def _run_setup(setup: Path, install: Path, log: Path) -> int:
    args = [str(setup), *SETUP_ARGS, "/DIR=" + str(install), "/LOG=" + str(log)]
    return subprocess.run(args, timeout=300).returncode


def _probe(exe: Path, health: Path, env) -> int:
    return subprocess.run([str(exe), "--self-test", str(health)], env=env, timeout=45).returncode


def _relaunch(exe: Path, minimized: bool, env, ack: Path | None = None):
    args = [str(exe)] + (["--minimized"] if minimized else []) + (["--update-ack", str(ack)] if ack else [])
    return subprocess.Popen(args, env=env, close_fds=True, cwd=str(exe.parent))


def _wait_ack(process, ack: Path, version: str, timeout: float = ACK_SECONDS) -> bool:
    """새 앱이 실제로 켜져 '시작했어요' 파일(버전이 같은)을 남길 때까지 기다린다. 먼저 꺼지거나 시간이 지나면 False."""
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            if json.loads(Path(ack).read_text(encoding="utf-8")).get("version") == version:
                return True
        except (OSError, ValueError, AttributeError):
            pass
        time.sleep(0.25)
    return False


def _stop(process) -> None:
    process.terminate()
    try:
        process.wait(10)
    except Exception:  # noqa: BLE001
        process.kill()


@dataclass
class ApplyHooks:
    wait_parent: Callable = _wait_for_parent
    run_setup: Callable = _run_setup
    probe: Callable = _probe
    relaunch: Callable = _relaunch
    wait_ack: Callable = _wait_ack
    stop: Callable = _stop
    self_check: Callable = _self_check


def _replace_with_retry(source: Path, target: Path) -> None:
    for attempt in range(6):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == 5:
                raise
            time.sleep(0.5)  # 끝나는 중인 프로세스가 파일을 잡고 있을 수 있다


def _restore(backup: Path, install: Path, listing: dict) -> None:
    """확인된 복사본으로 설치 폴더를 되돌린다.

    ① 복사본을 먼저 확인한다 — 어긋나면 설치 폴더의 파일을 하나도 지우지 않고 UpdateError.
    ② 파일은 지우고 복사하지 않는다: 옆에 복사해 확인한 뒤 같은 이름 위에 바꿔치운다(실행 파일도 마찬가지).
    ③ 새 버전이 더한 파일은 모든 파일이 제자리에 놓인 다음에만 치운다.
    """
    verify_tree(backup, listing)
    for rel, (size, digest) in listing.items():
        source, target = backup / rel, install / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        staging = target.with_name(target.name + ".ssak-restore")
        shutil.copy2(source, staging)
        try:
            if _file_fingerprint(staging) != (size, digest):
                raise UpdateError("backup_bad", "Copy differs from the backup: " + rel)
            _replace_with_retry(staging, target)
        finally:
            staging.unlink(missing_ok=True)
    verify_tree(install, listing)  # 되돌린 결과가 기준표와 같은지(없는 파일·다른 내용이 없는지)
    for base, dirs, files in os.walk(install, topdown=False):
        for name in files:
            path = Path(base) / name
            if path.relative_to(install).as_posix() not in listing and not is_reparse(path):
                with contextlib.suppress(OSError):
                    path.unlink()
        for name in dirs:
            path = Path(base) / name
            if not is_reparse(path):
                with contextlib.suppress(OSError):
                    path.rmdir()  # 비어 있을 때만 지워진다


def _read_backup_listing(path: Path) -> dict:
    try:
        value = json.loads(Path(path).read_text(encoding="utf-8"))
        listing = value["files"]
        if value.get("exe") != EXE_NAME or not isinstance(listing, dict):
            raise ValueError("bad listing")
        return {str(rel): [int(item[0]), str(item[1])] for rel, item in listing.items()}
    except (OSError, ValueError, KeyError, TypeError, IndexError) as exc:
        raise UpdateError("backup_bad", "Backup listing is unreadable") from exc


def apply_ticket(ticket_path, *, public_key=None, hooks: ApplyHooks | None = None, current=None) -> str:
    """도우미: 스스로 확인하고, 앱이 끝나길 기다리고, 한 번 더 확인한 뒤 설치하고, 새 앱을 검사하고, 진짜로 켜 보고,
    어디서든 실패하면 확인된 복사본으로 되돌리고 이전 앱을 다시 켠다.

    '지금 버전'은 이 도우미(= 이전 앱의 복사본) 자신의 버전이고, '이미 본 가장 높은 버전'은 state.json 에서 읽는다.
    표(ticket)에 적힌 값은 믿지 않는다.

    돌려주는 값:
      'installed'      새 버전이 정상으로 켜졌다
      'unchanged'      설치를 시작하기 전에 멈췄다(설치 폴더는 그대로, 이전 앱을 다시 켰다)
      'rolled_back'    설치를 시작한 뒤 실패해 이전 버전으로 되돌렸다
      'restore_failed' 되돌리기까지 실패했다(복사본이 어긋나면 설치 폴더의 파일을 지우지 않는다)
    """
    hooks = hooks or ApplyHooks()
    ticket_path = Path(ticket_path).resolve(strict=True)
    ticket = json.loads(ticket_path.read_text(encoding="utf-8"))
    key = PUBLIC_KEY if public_key is None else public_key
    own_version = APP_VERSION if current is None else current
    directory = ticket_path.parent
    root = directory.parent
    state_path = root / "state.json"
    highest = read_state(root).get("highest")
    release = verify_manifest(canonical(ticket["manifest"]), own_version, minimum=highest, public_key=key)
    install = Path(ticket["install"])
    if not install.is_absolute():
        raise UpdateError("unsafe_install", "Invalid install directory")
    _guard_paths(install, directory, root)
    exe = install / EXE_NAME
    if not exe.is_file() or is_reparse(exe):
        raise UpdateError("unsafe_install", "Missing original application")
    setup = directory / release.name
    backup = directory / "previous"
    ack = directory / "started.json"
    minimized = bool(ticket.get("minimized"))
    hooks.self_check(directory)
    hooks.wait_parent(ticket, ticket_path, exe)  # 앱이 끝나지 않으면 여기서 예외 → 아무것도 바꾸지 않고 끝낸다
    env = os.environ.copy()
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    changed = False
    listing: dict = {}
    process = None
    try:
        # 설치 폴더를 건드리기 전에 모두 통과해야 하는 확인들
        listing = _read_backup_listing(directory / "backup.json")
        verify_tree(backup, listing)
        with deny_write_lock(setup):
            release = verify_manifest(release.raw, own_version, minimum=highest, public_key=key)
            verify_file(setup, release)
            changed = True  # 이 줄부터는 설치 폴더가 바뀔 수 있다
            code = hooks.run_setup(setup, install, directory / "setup.log")
        if code != 0:
            raise RuntimeError("Installer failed: " + str(code))
        health = directory / "health.json"
        health.unlink(missing_ok=True)
        probe_code = hooks.probe(exe, health, env)
        if probe_code != 0 or not health.is_file() or json.loads(health.read_text(encoding="utf-8")).get("version") != release.version:
            raise RuntimeError("Updated application failed its startup probe")
        atomic_json(state_path, {"highest": release.version, "installed": release.version, "notice": "installed"})
        ack.unlink(missing_ok=True)
        process = hooks.relaunch(exe, minimized, env, ack)
        if not hooks.wait_ack(process, ack, release.version):
            raise UpdateError("start_failed", "The new application did not start normally")
        return "installed"
    except Exception as exc:  # noqa: BLE001 - 어떤 실패든 아래에서 이전 앱을 다시 켠다
        error = str(exc)[:300]
        if process is not None:
            with contextlib.suppress(Exception):
                hooks.stop(process)
        outcome = "rolled_back" if changed else "unchanged"
        if changed:
            try:
                _restore(backup, install, listing)
            except Exception as restore_exc:  # noqa: BLE001
                outcome = "restore_failed"
                error = (error + " / restore: " + str(restore_exc))[:300]
        state = {"highest": release.version, "error": error, "notice": "failed"}
        if changed:
            state["failed"] = release.version  # 설치를 시작했다가 실패한 버전은 같은 버전으로 자동 재시도하지 않는다
        with contextlib.suppress(OSError):
            atomic_json(state_path, state)
        with contextlib.suppress(Exception):
            hooks.relaunch(exe, minimized, env, None)
        return outcome


# ---------------------------------------------------------------- 화면 없는 진행 관리(중복 클릭·취소·단계)

class UpdateSession:
    """확인 → 받기 → 준비됨 → 설치 시작. 같은 시간에 하나만 돈다(중복 클릭은 무시).

    on_event(state, info) 는 일하는 스레드에서 불린다. state:
      checking · downloading(info: done,total) · ready(info: version) · installing · failed(info: code,message) · cancelled
      blocked(info: code,message — 설치를 시작하지 못했지만 상태는 ready 그대로) · handed_off
    last_info 는 마지막 상태의 정보다(창을 다시 열 때 지금 상태를 그려 주는 데 쓴다).
    """

    BUSY = ("checking", "downloading", "installing")

    def __init__(self, updater: PublisherUpdater, install_exe, on_event, *, run_async=True):
        self.updater = updater
        self.install_exe = install_exe
        self.on_event = on_event
        self.run_async = run_async
        self.state = "idle"
        self.last_info: dict = {}
        self.release: VerifiedRelease | None = None
        self.setup: Path | None = None
        self.helper = None
        self._lock = threading.Lock()
        self._cancel = threading.Event()
        self._thread: threading.Thread | None = None

    def _emit(self, state, info=None):
        self.last_info = dict(info or {})
        self.on_event(state, dict(self.last_info))

    def _set(self, state, **info):
        self.state = state
        self._emit(state, info)

    def _spawn(self, target):
        if self.run_async:
            self._thread = threading.Thread(target=target, name="ssak-update", daemon=True)
            self._thread.start()
        else:
            target()

    def start(self) -> bool:
        with self._lock:
            if self.state in self.BUSY or self.state == "ready":
                return False
            if self.install_exe is None:
                self.state = "failed"
            else:
                self.state = "checking"
                self._cancel.clear()
        if self.state == "failed":
            self._emit("failed", {"code": "not_installed", "message": FRIENDLY["not_installed"]})
            return True
        self._emit("checking")
        self._spawn(self._download_job)
        return True

    def _fail(self, exc: BaseException) -> None:
        if isinstance(exc, UpdateError):
            # 새 버전 안내는 있는데 서명된 파일 목록은 아직 그 버전이 아닐 때(공개 직후 서명이 올라오기 전)
            code = "not_ready" if exc.code == "not_newer" else exc.code
        elif isinstance(exc, (OSError, TimeoutError)):
            code = "offline"
        else:
            code = "unknown"
        if code == "cancelled":
            self._set("cancelled")
        else:
            self._set("failed", code=code, message=FRIENDLY[code], detail=str(exc)[:300])

    def _download_job(self) -> None:
        try:
            release = self.updater.check()
            if self._cancel.is_set():
                raise UpdateError("cancelled")
            self._set("downloading", done=0, total=release.size)
            install_dir = Path(self.install_exe).parent
            setup = self.updater.download(
                release,
                cancelled=self._cancel.is_set,
                on_progress=lambda done, total: self._emit("downloading", {"done": done, "total": total}),
                install_dir=install_dir,
            )
        except BaseException as exc:  # noqa: BLE001
            self._fail(exc)
            return
        # 마지막 확인이 끝나는 순간과 취소가 겹쳐도 한쪽으로만 끝난다(잠금 안에서 취소 표시를 보고 ready 로 넘긴다)
        with self._lock:
            cancelled = self._cancel.is_set()
            if not cancelled:
                self.release, self.setup = release, setup
                self.state = "ready"
        if cancelled:
            shutil.rmtree(setup.parent, ignore_errors=True)
            self._set("cancelled")
            return
        self._emit("ready", {"version": release.version})

    def cancel(self) -> None:
        with self._lock:
            self._cancel.set()
            was_ready = self.state == "ready"
            if was_ready:
                self.state = "cancelled"
        if was_ready:
            self._emit("cancelled")

    def confirm_install(self, minimized: bool = False, precheck: Callable[[], bool] | None = None) -> bool:
        """precheck 는 앱을 닫기 전에 해야 할 일(설정 저장 등)이다. False 면 설치를 시작하지 않고 앱을 그대로 둔다."""
        with self._lock:
            if self.state != "ready" or self.release is None or self.setup is None:
                return False
        if precheck is not None and not precheck():
            self._emit("blocked", {"code": "save_failed", "message": FRIENDLY["save_failed"], "version": self.release.version})
            return False
        with self._lock:
            if self.state != "ready":
                return False
            self.state = "installing"
        self._emit("installing")

        def job():
            try:
                self.helper = self.updater.launch_helper(self.setup, self.release, self.install_exe, minimized=minimized)
            except BaseException as exc:  # noqa: BLE001
                self._fail(exc)
                return
            self._emit("handed_off", {"version": self.release.version})

        self._spawn(job)
        return True

    def abort_handoff(self, code: str = "save_failed") -> None:
        """도우미를 넘긴 뒤 앱을 닫을 수 없게 되면(설정 저장 실패 등) 도우미를 멈추고 앱을 그대로 둔다.
        도우미는 앱이 끝나길 기다리는 동안 아무것도 바꾸지 않으므로 멈춰도 안전하다."""
        helper, self.helper = self.helper, None
        if helper is not None:
            with contextlib.suppress(Exception):
                helper.terminate()
        with self._lock:
            self.state = "ready" if self.release is not None and self.setup is not None else "idle"
        self._emit("blocked", {"code": code, "message": FRIENDLY.get(code, FRIENDLY["unknown"]),
                               "version": self.release.version if self.release else ""})
