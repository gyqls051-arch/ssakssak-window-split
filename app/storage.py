"""설정 JSON 영속화(%APPDATA%\\SsakKimchi\\WindowSplit\\config.json), 잠금 보호/손상 백업 복구, 경로·AUMID·URL 검증."""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from app import CONFIG_FOLDER_NAME
from app.models import AppConfig, AutoPlaceRule, WindowRule, _safe_int

ALLOWED_EXE_EXTENSIONS = frozenset({".exe"})
WINDOWS_RESERVED_NAMES = frozenset(
    {
        "CON", "PRN", "AUX", "NUL",
        *(f"COM{i}" for i in range(1, 10)),
        *(f"LPT{i}" for i in range(1, 10)),
    }
)
_AUMID_RE = re.compile(r"^[A-Za-z0-9._-]+![A-Za-z0-9._-]+$")


@dataclass
class LoadResult:
    """설정 로드 결과 (일시 잠금 보호 및 손상 복구 여부 포함)."""

    config: AppConfig
    recovered_from_corrupt: bool = False
    partially_recovered: bool = False  # 일부만 깨져 원본을 백업하고 나머지를 모두 살림
    read_locked: bool = False
    save_locked: bool = False
    backup_path: str = ""
    error_detail: str = ""


def default_config_dir() -> Path:
    """%APPDATA%\\SsakKimchi\\WindowSplit 경로 반환."""
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / "SsakKimchi" / CONFIG_FOLDER_NAME
    return Path.home() / ".ssakkimchi" / CONFIG_FOLDER_NAME


def default_config_path() -> Path:
    return default_config_dir() / "config.json"


def is_safe_https_url(url: object) -> bool:
    """외부로 열 수 있는 안전한 https:// URL인지 엄격 검증한다."""
    if not isinstance(url, str):
        return False
    cleaned = url.strip()
    if not cleaned or len(cleaned) > 2048:
        return False
    if any(c.isspace() or ord(c) < 32 for c in cleaned):
        return False
    try:
        parsed = urlparse(cleaned)
    except ValueError:
        return False
    if parsed.scheme != "https":
        return False
    if not parsed.hostname:
        return False
    if parsed.username or parsed.password:
        return False
    return True


def validate_aumid(aumid: object) -> bool:
    """Microsoft Store / MSIX AppUserModelID 형식을 엄격 정규식으로 검증한다."""
    if not isinstance(aumid, str):
        return False
    raw = aumid.strip()
    if not raw or len(raw) > 256:
        return False
    if ".." in raw or any(ord(c) < 32 for c in raw):
        return False
    return bool(_AUMID_RE.match(raw))


def is_existing_file(path: Path) -> bool:
    """읽을 수 있는 파일인지. 끊긴 네트워크 드라이브나 권한 없는 폴더는 예외 대신 '없음'으로 본다."""
    try:
        return path.is_file()
    except OSError:
        return False


def validate_executable_path(exe_path: str) -> tuple[bool, str]:
    """자동 실행할 exe_path의 실존 여부, 확장자(.exe), 경로 안전성(UNC/\\\\?\\ 차단)을 검증한다."""
    if not exe_path or not isinstance(exe_path, str):
        return False, "실행 파일 경로가 비어 있습니다."
    raw = exe_path.strip()
    if "\x00" in raw or any(ord(c) < 32 for c in raw):
        return False, "실행 파일 경로에 허용되지 않는 제어 문자가 있습니다."

    # UNC 경로(\\server\share, //server/share) 및 장치/확장 경로(\\?\, \\.\) 차단
    if raw.startswith("\\\\") or raw.startswith("//"):
        return False, "네트워크(UNC) 또는 장치 경로(\\\\?\\)는 보안상 자동 실행할 수 없습니다."

    try:
        p = Path(raw)
    except (ValueError, OSError) as exc:
        return False, f"실행 파일 경로 형식이 올바르지 않습니다: {exc}"

    if not p.is_absolute():
        return False, "절대 경로로 지정된 실행 파일만 실행할 수 있습니다."

    if ".." in p.parts:
        return False, "상위 경로 이동(..)이 포함된 경로는 허용되지 않습니다."

    stem_upper = p.stem.upper()
    if stem_upper in WINDOWS_RESERVED_NAMES:
        return False, "Windows 예약 장치 이름은 실행 파일로 사용할 수 없습니다."

    if p.suffix.lower() not in ALLOWED_EXE_EXTENSIONS:
        return False, "보안을 위해 .exe 실행 파일만 자동 실행할 수 있습니다."

    if not is_existing_file(p):
        return False, f"실행 파일을 찾을 수 없습니다: {p.name}"

    return True, ""


def load_config(
    config_path: Path | None = None,
    *,
    retries: int = 3,
    retry_delay: float = 0.05,
) -> LoadResult:
    """설정 JSON을 로드한다.

    - OSError(백신/동기화 일시 잠금 등)는 손상으로 보지 않고 재시도한 뒤, 끝내 실패하면
      기존 파일을 절대 덮어쓰지 않고 save_locked=True 상태로 안전하게 반환한다.
    - 실제 JSON 문법 손상 시에는 .bak 백업이 성공한 경우에만 기본 설정으로 교체한다.
    - JSON 루트가 유효한 객체이면 개별 슬롯·규칙 단위로 복구하여 정상 데이터는 최대한 유지한다.
    """
    path = config_path or default_config_path()
    try:
        exists = path.exists()
    except OSError as exc:
        cfg = AppConfig()
        cfg.ensure_nine_slots()
        return LoadResult(
            config=cfg,
            read_locked=True,
            save_locked=True,
            error_detail=str(exc),
        )

    if not exists:
        cfg = AppConfig()
        cfg.ensure_nine_slots()
        return LoadResult(config=cfg)

    raw_text: str | None = None
    last_os_err: OSError | None = None
    attempts = max(1, retries)
    for attempt in range(attempts):
        try:
            raw_text = path.read_text(encoding="utf-8-sig")  # 메모장 등이 붙인 BOM 은 손상이 아니다
            last_os_err = None
            break
        except UnicodeDecodeError as exc:
            # 인코딩 손상 -> JSON 손상 분기로 처리
            return _recover_corrupt_file(path, exc)
        except OSError as exc:
            last_os_err = exc
            if attempt + 1 < attempts and retry_delay > 0:
                time.sleep(retry_delay * (attempt + 1))

    if last_os_err is not None or raw_text is None:
        cfg = AppConfig()
        cfg.ensure_nine_slots()
        return LoadResult(
            config=cfg,
            read_locked=True,
            save_locked=True,
            error_detail=str(last_os_err or "설정 파일을 읽을 수 없습니다."),
        )

    try:
        parsed = json.loads(raw_text)
        if not isinstance(parsed, dict):
            raise ValueError("설정 루트가 JSON 객체가 아닙니다.")
        cfg = AppConfig.from_dict(parsed)
    except (ValueError, OverflowError, RecursionError) as exc:  # 너무 큰 수나 끝없이 겹친 괄호도 손상이다
        return _recover_corrupt_file(path, exc)

    # n10: JSON 문법은 유효하지만 일부 손상된 규칙/슬롯을 버리고 로드한 경우,
    # 다음 저장으로 영구 유실되기 전에 원본을 먼저 .bak 백업한다.
    dropped_count = _count_dropped_corrupt_entries(parsed)
    if dropped_count > 0:
        backup_str, backup_ok = _backup_config_file(path)
        if backup_ok:
            try:
                save_config(cfg, path)  # 고친 내용을 바로 남겨 다음 실행 때 백업이 또 쌓이지 않게 한다
            except OSError:
                pass
        return LoadResult(
            config=cfg,
            partially_recovered=backup_ok,
            save_locked=not backup_ok,
            backup_path=backup_str,
            error_detail=(
                "" if backup_ok else "일부 손상된 설정 항목이 제외되었으나 백업 생성에 실패했습니다."
            ),
        )

    return LoadResult(config=cfg)


def _count_dropped_corrupt_entries(parsed: dict) -> int:
    """AppConfig.from_dict 로드 시 버려질 손상된 슬롯·규칙·템플릿 개수를 계산한다."""
    dropped = 0

    raw_slots = parsed.get("slots")
    if raw_slots is not None:
        if not isinstance(raw_slots, list):
            dropped += 1
        else:
            seen_ids: set[int] = set()
            for position, slot_item in enumerate(raw_slots, start=1):
                if not isinstance(slot_item, dict):
                    dropped += 1
                    continue
                # 번호가 겹치거나 1~9를 벗어나면 다른 자리로 옮겨지므로 원본을 남겨야 한다
                slot_id = _safe_int(slot_item.get("slot_id"), position)
                if not 1 <= slot_id <= 9 or slot_id in seen_ids:
                    dropped += 1
                seen_ids.add(slot_id)
                raw_layouts = slot_item.get("layouts_by_topology")
                if raw_layouts is None:
                    continue
                if not isinstance(raw_layouts, dict):
                    dropped += 1
                    continue
                for rules_list in raw_layouts.values():
                    if not isinstance(rules_list, list):
                        dropped += 1
                        continue
                    for rule_item in rules_list:
                        if not isinstance(rule_item, dict):
                            dropped += 1
                            continue
                        try:
                            WindowRule.from_dict(rule_item)
                        except Exception:
                            dropped += 1

    raw_snaps = parsed.get("custom_snap_templates")
    if raw_snaps is not None:
        if not isinstance(raw_snaps, list):
            dropped += 1
        else:
            for tpl_item in raw_snaps:
                if not isinstance(tpl_item, dict):
                    dropped += 1
                    continue
                raw_zones = tpl_item.get("zones", [])
                if not isinstance(raw_zones, list):
                    dropped += 1
                    continue
                bad_zones = sum(1 for z in raw_zones if not isinstance(z, dict))
                dropped += bad_zones
                if len(raw_zones) - bad_zones == 0:
                    dropped += 1

    raw_auto = parsed.get("auto_place_rules")
    if raw_auto is not None:
        if not isinstance(raw_auto, list):
            dropped += 1
        else:
            for r in raw_auto:
                if not isinstance(r, dict):
                    dropped += 1
                    continue
                try:
                    AutoPlaceRule.from_dict(r)
                except Exception:
                    dropped += 1

    return dropped


def _backup_config_file(path: Path) -> tuple[str, bool]:
    """기존 설정 파일을 타임스탬프 .bak 파일로 백업한다."""
    try:
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        backup_path = path.with_name(f"{path.name}.{stamp}.bak")
        if backup_path.exists():
            for idx in range(1, 100):
                candidate = path.with_name(f"{path.name}.{stamp}_{idx}.bak")
                if not candidate.exists():
                    backup_path = candidate
                    break
        shutil.copy2(path, backup_path)
        return str(backup_path), True
    except OSError:
        return "", False


def _recover_corrupt_file(path: Path, exc: Exception) -> LoadResult:
    """실제 파일 손상 시 .bak 백업이 성공한 경우에만 기본 설정으로 덮어쓴다."""
    backup_str, backup_ok = _backup_config_file(path)

    cfg = AppConfig()
    cfg.ensure_nine_slots()

    save_locked = not backup_ok
    if backup_ok:
        try:
            save_config(cfg, path)
        except OSError:
            save_locked = True

    return LoadResult(
        config=cfg,
        recovered_from_corrupt=backup_ok,
        read_locked=not backup_ok,
        save_locked=save_locked,
        backup_path=backup_str,
        error_detail=str(exc),
    )


def save_config(config: AppConfig, config_path: Path | None = None) -> Path:
    """설정을 임시 파일에 먼저 기록한 뒤 원자적으로 교체 저장한다."""
    path = config_path or default_config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2)
    try:
        payload.encode("utf-8")
    except UnicodeEncodeError:  # 창 제목이 이모지 중간에서 잘려 반쪽 글자가 남은 경우: \ud83d 꼴로 적으면 그대로 되읽힌다
        payload = json.dumps(config.to_dict(), ensure_ascii=True, indent=2)

    fd, tmp_name = tempfile.mkstemp(
        prefix=".config_", suffix=".tmp", dir=str(path.parent)
    )
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(payload)
            fh.flush()
            os.fsync(fh.fileno())
        for wait in (0.05, 0.1, None):
            try:
                os.replace(tmp_path, path)
                break
            except PermissionError:  # 백신·동기화 프로그램이 잠깐 열어 둔 경우. 읽을 때처럼 조금 기다려 다시 한다
                if wait is None:
                    raise
                time.sleep(wait)
    except Exception:
        try:
            tmp_path.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    return path
