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
        from .media import external_resource_root
        root = external_resource_root()
        if root is None:
            return None
        base = root / 'aliceuid_pic' / 'sp' / 'characters'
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
        from .media import external_resource_root
        root = external_resource_root()
        if root is None:
            return {}
        cache_path = root / 'pic_manifest.cache.json'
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
    """Read SP asset as (data_uri, content_hash, framing, alpha_bounds), matching official embed_size & trim_alpha."""
    entry = get_special_art(kind, resource_id, skin_index)
    if entry is None:
        return None
    try:
        raw = entry.path.read_bytes()
    except OSError:
        invalidate_special_art(kind, resource_id, skin_index)
        return None

    bounds = None
    try:
        from PIL import Image
        import io
        from .cache import RESOURCE_TYPES, image_data_uri
        if kind == 'full':
            with Image.open(io.BytesIO(raw)) as original:
                if original.width * original.height <= 24_000_000:
                    bounds = original.convert('RGBA').getchannel('A').getbbox()
            if bounds is not None:
                tw, th = bounds[2] - bounds[0], bounds[3] - bounds[1]
                # Keep native trimmed pixels up to 2400px side and <=7.5M px (below upper_body_placement's 8M cap).
                max_side = 2400
                if tw * th > 7_500_000:
                    scale = (7_500_000 / (tw * th)) ** 0.5
                    embed_size = (max(1, int(tw * scale)), max(1, int(th * scale)))
                else:
                    embed_size = (min(max_side, tw), min(max_side, th))
            else:
                embed_size = RESOURCE_TYPES[kind].embed_size if kind in RESOURCE_TYPES else (2400, 2400)
        else:
            embed_size = RESOURCE_TYPES[kind].embed_size if kind in RESOURCE_TYPES else (600, 900)
        uri = image_data_uri(raw, embed_size, trim_alpha=(kind == 'full'))
    except Exception:
        mime = 'image/webp' if entry.path.suffix.lower() == '.webp' else 'image/png'
        uri = f'data:{mime};base64,' + base64.b64encode(raw).decode('ascii')
    return uri, entry.sha256, entry.framing, bounds


def detect_sp_anchor(data_uri: str) -> dict:
    """Detect head center/top ratios on trimmed SP full art using built-in YuNet ONNX."""
    if not data_uri or ';base64,' not in data_uri:
        return {'matched': False}
    try:
        import cv2
        import numpy as np
        from ..nikke_render.wallpaper_focus import _onnx_bytes
        onnx = _onnx_bytes()
        if not onnx:
            return {'matched': False}
        raw = base64.b64decode(data_uri.split(';base64,', 1)[1], validate=True)
        arr = np.frombuffer(raw, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None or img.size == 0:
            return {'matched': False}
        h, w = img.shape[:2]
        if w <= 0 or h <= 0:
            return {'matched': False}
        det = cv2.FaceDetectorYN_create('onnx', onnx, b'', (w, h), 0.15, 0.3, 5000)
        _, faces = det.detect(img)
        if faces is None or len(faces) == 0:
            return {'matched': False}
        best = None
        best_score = -1.0
        for f in faces:
            fx, fy, fw, fh, conf = float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[14])
            cy = (fy + fh * 0.5) / h
            if cy > 0.65:
                continue
            score = conf * ((fw * fh) / (w * h)) ** 0.35 * (1.3 if cy <= 0.45 else 0.8)
            if score > best_score:
                best_score = score
                best = (fx, fy, fw, fh)
        if best is None:
            return {'matched': False}
        fx, fy, fw, fh = best
        return {
            'matched': True,
            'x': round((fx + fw * 0.5) / w, 4),
            'y': round((fy + fh * 0.5) / h, 4),
            'head_top': round(max(0.0, fy - fh * 0.35) / h, 4),
        }
    except Exception:
        return {'matched': False}


def special_art_cache_token(resource_id: int | None, skin_index: int | None = 0) -> tuple[bool, str, str, str]:
    """Return stable cache token (enabled, full_sha, portrait_sha, framing_json) for render cache keys."""
    if not use_special_art_enabled():
        return (False, '', '', '')
    if resource_id is None:
        return (True, '', '', '')
    try:
        rid = int(resource_id)
        skin = int(skin_index or 0)
    except (TypeError, ValueError):
        return (True, '', '', '')
    full_entry = get_special_art('full', rid, skin)
    port_entry = get_special_art('portraits', rid, skin)
    framing_sig = json.dumps(full_entry.framing, ensure_ascii=False, sort_keys=True) if full_entry and full_entry.framing else ''
    return (
        True,
        full_entry.sha256 if full_entry else '',
        port_entry.sha256 if port_entry else '',
        framing_sig,
    )


def apply_sp_framing(placement: str, framing: dict | None) -> str:
    """Apply SP framing (scale, offset_x, offset_y) onto an existing px placement string."""
    if not placement or not isinstance(framing, dict) or not framing:
        return placement
    vals = {k: float(v) for k, v in re.findall(r'(width|height|left|top):(-?[0-9.]+)px', placement)}
    if set(vals) != {'width', 'height', 'left', 'top'}:
        return placement
    try:
        scale = max(0.5, min(2.0, float(framing.get('scale', 1.0))))
    except (TypeError, ValueError):
        scale = 1.0
    try:
        offset_x = max(-300.0, min(300.0, float(framing.get('offset_x', 0.0))))
    except (TypeError, ValueError):
        offset_x = 0.0
    try:
        offset_y = max(-300.0, min(300.0, float(framing.get('offset_y', 0.0))))
    except (TypeError, ValueError):
        offset_y = 0.0
    if abs(scale - 1.0) > 1e-6:
        cx = vals['left'] + vals['width'] / 2.0
        cy = vals['top'] + vals['height'] / 2.0
        vals['width'] *= scale
        vals['height'] *= scale
        vals['left'] = cx - vals['width'] / 2.0
        vals['top'] = cy - vals['height'] / 2.0
    vals['left'] += offset_x
    vals['top'] += offset_y
    return f"width:{vals['width']:.2f}px;height:{vals['height']:.2f}px;left:{vals['left']:.2f}px;top:{vals['top']:.2f}px"
