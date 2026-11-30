"""SP character art differential index: O(1) lookup, mtime-aware refresh, safe fallback."""
from __future__ import annotations

import base64
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
from threading import RLock

_SP_NAME_RE = re.compile(r'^c(\d{3,5})_(\d{2})$', re.I)
_ALLOWED_EXTS = ('.webp', '.png')

_LOCK = RLock()
_INDEX: dict[tuple[str, int, int], 'SpecialArtEntry'] = {}
_INITIALIZED = False
_LAST_MTIMES: tuple[int, int] = (-1, -1)


@dataclass(frozen=True)
class SpecialArtEntry:
    kind: str
    resource_id: int
    skin_index: int
    path: Path
    sha256: str
    framing: dict


def use_special_art_enabled() -> bool:
    try:
        from ..nikke_config.config import AliceUIDConfig
        val = AliceUIDConfig.get_config('AliceUID_UseSpecialArt').data
        return True if val is None else bool(val)
    except Exception:
        return True


def _sp_dirs() -> tuple[Path, Path] | None:
    try:
        from .media import resource_dir
        base = resource_dir('aliceuid_pic', 'sp', 'characters')
        return base / 'full', base / 'portraits'
    except Exception:
        return None


def _dir_mtimes(dirs: tuple[Path, Path]) -> tuple[int, int]:
    out = []
    for d in dirs:
        try:
            out.append(d.stat().st_mtime_ns if d.is_dir() else 0)
        except OSError:
            out.append(0)
    return out[0], out[1]


def _manifest_framing_map() -> dict[str, dict]:
    try:
        from .media import resource_dir
        cache_path = resource_dir('pic_manifest.cache.json')
        if not cache_path.is_file():
            return {}
        data = json.loads(cache_path.read_text('utf-8'))
        out: dict[str, dict] = {}
        for item in data.get('assets') or []:
            if isinstance(item, dict) and isinstance(item.get('framing'), dict) and item.get('repo_path'):
                out[str(item['repo_path'])] = item['framing']
        return out
    except Exception:
        return {}


def refresh_special_art_index(*, dirs: tuple[Path, Path] | None = None) -> int:
    """Scan sp/characters/{full,portraits} once and rebuild the in-memory index."""
    global _INDEX, _INITIALIZED, _LAST_MTIMES
    target_dirs = dirs or _sp_dirs()
    if target_dirs is None:
        with _LOCK:
            _INDEX = {}
            _INITIALIZED = True
            _LAST_MTIMES = (0, 0)
        return 0

    framing_map = _manifest_framing_map()
    new_index: dict[tuple[str, int, int], SpecialArtEntry] = {}
    for kind, folder in (('full', target_dirs[0]), ('portraits', target_dirs[1])):
        if not folder.is_dir():
            continue
        # Prefer .webp over .png when both exist
        candidates: dict[tuple[int, int], Path] = {}
        for p in sorted(folder.iterdir()):
            if not p.is_file() or p.suffix.lower() not in _ALLOWED_EXTS:
                continue
            m = _SP_NAME_RE.match(p.stem)
            if not m:
                continue
            key = (int(m.group(1)), int(m.group(2)))
            prev = candidates.get(key)
            if prev is None or (prev.suffix.lower() != '.webp' and p.suffix.lower() == '.webp'):
                candidates[key] = p

        for (rid, skin), path in candidates.items():
            try:
                data = path.read_bytes()
            except OSError:
                continue
            sha = hashlib.sha256(data).hexdigest()
            repo_rel = f'aliceuid_pic/sp/characters/{kind}/{path.name}'
            new_index[(kind, rid, skin)] = SpecialArtEntry(
                kind=kind,
                resource_id=rid,
                skin_index=skin,
                path=path,
                sha256=sha,
                framing=dict(framing_map.get(repo_rel) or {}),
            )

    mtimes = _dir_mtimes(target_dirs)
    with _LOCK:
        _INDEX = new_index
        _INITIALIZED = True
        _LAST_MTIMES = mtimes
    return len(new_index)


def get_special_art(kind: str, resource_id: int, skin_index: int = 0) -> SpecialArtEntry | None:
    """O(1) lookup of an SP differential asset; zero directory scans unless folder mtime changed."""
    if not use_special_art_enabled():
        return None
    dirs = _sp_dirs()
    with _LOCK:
        need_refresh = not _INITIALIZED
        if not need_refresh and dirs is not None and _dir_mtimes(dirs) != _LAST_MTIMES:
            need_refresh = True
    if need_refresh:
        refresh_special_art_index(dirs=dirs)
    with _LOCK:
        return _INDEX.get((kind, int(resource_id), int(skin_index)))


def invalidate_special_art(kind: str, resource_id: int, skin_index: int = 0) -> None:
    """Remove a stale entry if a user manually deleted the file on disk."""
    with _LOCK:
        _INDEX.pop((kind, int(resource_id), int(skin_index)), None)


def load_special_art_payload(kind: str, resource_id: int, skin_index: int = 0) -> tuple[str, str, dict, tuple[int, int, int, int] | None] | None:
    """Read SP asset as (data_uri, content_hash, framing, alpha_bounds); returns None on missing/error."""
    entry = get_special_art(kind, resource_id, skin_index)
    if entry is None:
        return None
    try:
        raw = entry.path.read_bytes()
    except OSError:
        invalidate_special_art(kind, resource_id, skin_index)
        return None

    mime = 'image/webp' if entry.path.suffix.lower() == '.webp' else 'image/png'
    uri = f'data:{mime};base64,' + base64.b64encode(raw).decode('ascii')
    bounds = None
    if kind == 'full':
        try:
            from PIL import Image
            with Image.open(entry.path) as original:
                if original.width * original.height <= 24_000_000:
                    bounds = original.convert('RGBA').getchannel('A').getbbox()
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    return uri, entry.sha256, entry.framing, bounds
