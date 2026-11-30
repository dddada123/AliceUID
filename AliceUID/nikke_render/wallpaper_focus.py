"""Portrait wallpaper anime/character face focus detector with persistent JSON cache."""
from __future__ import annotations

import json
import os
from pathlib import Path
from threading import Lock
import uuid

_CACHE_LOCK = Lock()
_ONNX_BYTES_CACHE: bytes | None = None
_ONNX_PATH = Path(__file__).resolve().parent.parent / 'data' / 'face_detection_yunet_2023mar.onnx'
_TARGET_Y_RATIO = 0.48


def _onnx_bytes() -> bytes | None:
    global _ONNX_BYTES_CACHE
    if _ONNX_BYTES_CACHE is not None:
        return _ONNX_BYTES_CACHE
    if not _ONNX_PATH.is_file():
        return None
    try:
        _ONNX_BYTES_CACHE = _ONNX_PATH.read_bytes()
    except OSError:
        return None
    return _ONNX_BYTES_CACHE


def _cache_file() -> Path | None:
    try:
        from ..nikke_config.config import MAIN_PATH
        return Path(MAIN_PATH) / 'cache' / 'wallpaper_focus.json'
    except Exception:
        return None


def _read_cache(cache_path: Path | None) -> dict:
    if cache_path is None or not cache_path.is_file():
        return {}
    try:
        data = json.loads(cache_path.read_text(encoding='utf-8'))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write_cache(cache_path: Path | None, data: dict) -> None:
    if cache_path is None:
        return
    try:
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_path.with_name(f'{cache_path.name}.{uuid.uuid4().hex}.tmp')
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        os.replace(tmp, cache_path)
    except OSError:
        pass


def _detect_with_yunet(path: Path) -> dict | None:
    onnx = _onnx_bytes()
    if not onnx:
        return None
    try:
        import cv2
        import numpy as np
    except ImportError:
        return None
    try:
        raw = np.fromfile(str(path), dtype=np.uint8)
        img = cv2.imdecode(raw, cv2.IMREAD_COLOR)
        if img is None or img.size == 0:
            return None
        h, w = img.shape[:2]
        if w <= 0 or h <= 0:
            return None
        det = cv2.FaceDetectorYN_create('onnx', onnx, b'', (w, h), 0.15, 0.3, 5000)
        _, faces = det.detect(img)
    except Exception:
        return None

    if faces is None or len(faces) == 0:
        return {'matched': False, 'face_cy_ratio': None}

    best_score = -1.0
    best_cy = None
    best_box = None
    for f in faces:
        fx, fy, fw, fh, conf = float(f[0]), float(f[1]), float(f[2]), float(f[3]), float(f[14])
        if fw < w * 0.08 or fh < w * 0.08:
            continue
        cy_ratio = (fy + fh * 0.5) / h
        if cy_ratio > 0.68:
            continue
        area_norm = (fw * fh) / (w * h)
        upper_bonus = 1.25 if 0.14 <= cy_ratio <= 0.48 else 0.75
        rank = conf * (area_norm ** 0.35) * upper_bonus
        if rank > best_score:
            best_score = rank
            best_cy = cy_ratio
            best_box = [int(fx), int(fy), int(fw), int(fh)]

    if best_cy is None:
        return {'matched': False, 'face_cy_ratio': None}
    return {'matched': True, 'face_cy_ratio': round(best_cy, 4), 'box': best_box, 'method': 'yunet'}


def detect_portrait_focus_y(path: Path, *, cache_path: Path | None = None) -> float | None:
    """Return primary face center Y ratio (0..1) for portrait wallpaper, or None if not found."""
    try:
        stat = path.stat()
    except OSError:
        return None
    cache_key = f'{path.name}:{stat.st_size}:{stat.st_mtime_ns}'
    target_cache = cache_path if cache_path is not None else _cache_file()

    with _CACHE_LOCK:
        cache = _read_cache(target_cache)
        entry = cache.get(cache_key)
        if isinstance(entry, dict) and 'matched' in entry:
            val = entry.get('face_cy_ratio')
            return float(val) if entry.get('matched') and isinstance(val, (int, float)) else None

    result = _detect_with_yunet(path)
    if result is None:
        return None

    with _CACHE_LOCK:
        cache = _read_cache(target_cache)
        if len(cache) > 256:
            # Keep bounded cache size
            for k in list(cache.keys())[:-192]:
                cache.pop(k, None)
        cache[cache_key] = result
        _write_cache(target_cache, cache)

    val = result.get('face_cy_ratio')
    return float(val) if result.get('matched') and isinstance(val, (int, float)) else None


def smart_crop_top(photo_height: int, needed: float, focus_cy_ratio: float | None) -> float:
    """Compute clamped crop top Y placing face center near _TARGET_Y_RATIO (48%) of card height."""
    if focus_cy_ratio is None or photo_height <= needed:
        return max(0.0, (photo_height - needed) / 2.0)
    raw_top = focus_cy_ratio * photo_height - needed * _TARGET_Y_RATIO
    return max(0.0, min(float(photo_height - needed), raw_top))
