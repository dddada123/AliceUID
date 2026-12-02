"""Announcement video cover: metadata parsing, egress selection, disk cache, and fallback.

Serves official announcements (nikke_news) only; guide and character card pipelines stay untouched.
"""
from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
import time
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx

from ..nikke_guide.source import (
    MAX_IMAGE_BYTES,
    bytes_to_data_uri,
    encode_static_image,
    validate_image_bytes,
)
from ..nikke_resource.cache import atomic_write

PLATFORMS = {'youtube', 'youtubeshort'}
MODES = ('auto', 'proxy_first', 'proxy_only', 'direct_only')

PROXY_HOSTS = {
    'i.ytimg.com', 'i3.ytimg.com', 'img.youtube.com',
    'www.youtube.com', 'youtube.com', 'm.youtube.com', 'youtu.be',
    'sg-cdn.blablalink.com',
}
NEVER_PROXY_HOSTS = {'api.blablalink.com'}

COVER_TIMEOUT = 12.0
COVER_MAX_BYTES = 12 * 1024 * 1024
COVER_MAX_WIDTH = 920
CACHE_TTL_SECONDS = 14 * 24 * 3600

_VID_RE = re.compile(r'[A-Za-z0-9_-]{6,20}\Z')
_UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/122.0.0.0 Safari/537.36'
)
_EGRESS_HINT: dict[str, tuple[str, float]] = {}
_HINT_TTL = 600.0


@dataclass(frozen=True)
class VideoRef:
    post_uuid: str
    platform: str
    video_id: str
    cover_url: str
    page_url: str

    @property
    def portrait(self) -> bool:
        return self.platform == 'youtubeshort'


@dataclass(frozen=True)
class VideoCover:
    url: str
    data_uri: str
    source: str       # cache | direct | proxy
    raw_bytes: int


def parse_video_meta(post_uuid: str, ext_info) -> VideoRef | None:
    """Extract the first valid YouTube/Shorts item from ext_info."""
    raw = ext_info
    if isinstance(raw, str):
        try:
            raw = json.loads(raw or '[]')
        except (TypeError, ValueError):
            return None
    if not isinstance(raw, list):
        return None
    for item in raw:
        if not isinstance(item, dict):
            continue
        platform = str(item.get('platform') or '').strip().lower()
        vid = str(item.get('video_id') or '').strip()
        if platform not in PLATFORMS or not _VID_RE.fullmatch(vid):
            continue
        cover = str(item.get('video_cover') or '').strip()
        page = str(item.get('video_url') or '').strip()
        if not page:
            page = (f'https://www.youtube.com/shorts/{vid}'
                    if platform == 'youtubeshort'
                    else f'https://www.youtube.com/watch?v={vid}')
        return VideoRef(str(post_uuid), platform, vid, cover, page)
    return None


def _host(url: str) -> str:
    try:
        return (urlsplit(url).hostname or '').lower()
    except ValueError:
        return ''


def _is_allowed_cover_url(url: str) -> bool:
    return url.startswith('https://') and _host(url) in PROXY_HOSTS


def poster_key(ref: VideoRef) -> str:
    """Canonical URL shared between <video poster> and image_seed."""
    cover = (ref.cover_url or '').strip()
    if _is_allowed_cover_url(cover):
        return cover
    return f'https://i.ytimg.com/vi/{ref.video_id}/maxresdefault.jpg'


def candidate_cover_urls(ref: VideoRef) -> list[str]:
    urls: list[str] = []
    cover = (ref.cover_url or '').strip()
    if _is_allowed_cover_url(cover):
        urls.append(cover)
    base = f'https://i.ytimg.com/vi/{ref.video_id}'
    names = (['maxresdefault', 'oar2', 'hqdefault'] if ref.portrait
             else ['maxresdefault', 'sddefault', 'hqdefault'])
    urls.extend(f'{base}/{name}.jpg' for name in names)
    return urls


def egress_order(url: str, mode: str, proxy: str | None) -> list[str | None]:
    """Return ordered egress options; None means direct (may still use OS env proxy)."""
    host = _host(url)
    if not proxy or host in NEVER_PROXY_HOSTS or host not in PROXY_HOSTS:
        return [None]
    if mode == 'direct_only':
        return [None]
    if mode == 'proxy_only':
        return [proxy]
    if mode == 'proxy_first':
        return [proxy, None]
    return [None, proxy]


def _remember(host: str, egress: str | None) -> None:
    _EGRESS_HINT[host] = ('proxy' if egress else 'direct', time.time() + _HINT_TTL)


def _preferred(host: str) -> str | None:
    hit = _EGRESS_HINT.get(host)
    if not hit:
        return None
    name, expire = hit
    if time.time() >= expire:
        _EGRESS_HINT.pop(host, None)
        return None
    return name


def _reorder(url: str, order: list[str | None]) -> list[str | None]:
    want = _preferred(_host(url))
    if not want:
        return order
    head = [e for e in order if ('proxy' if e else 'direct') == want]
    tail = [e for e in order if e not in head]
    return head + tail


def cache_path(root: Path, ref: VideoRef) -> Path:
    return Path(root) / f'{ref.video_id}.jpg'


def read_cache(root: Path, ref: VideoRef) -> bytes | None:
    path = cache_path(root, ref)
    try:
        if not path.is_file():
            return None
        if time.time() - path.stat().st_mtime > CACHE_TTL_SECONDS:
            return None
        raw = path.read_bytes()
    except OSError:
        return None
    return raw or None


async def _download_one(url: str, *, proxy: str | None, timeout: float) -> bytes:
    limits = httpx.Limits(max_connections=4, max_keepalive_connections=2)
    current = url
    async with httpx.AsyncClient(
        proxy=proxy,
        timeout=httpx.Timeout(timeout, connect=min(8.0, timeout)),
        follow_redirects=False,
        limits=limits,
        headers={'User-Agent': _UA, 'Referer': 'https://www.blablalink.com/'},
    ) as client:
        for _ in range(4):
            if not _is_allowed_cover_url(current):
                raise RuntimeError('BLOCKED_HOST')
            async with client.stream('GET', current) as resp:
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get('location') or ''
                    if not loc:
                        raise RuntimeError('BAD_REDIRECT')
                    current = urljoin(current, loc)
                    continue
                if resp.status_code != 200:
                    raise RuntimeError(f'HTTP_{resp.status_code}')
                ctype = (resp.headers.get('content-type') or '').lower()
                if not ctype.startswith('image/'):
                    raise RuntimeError('NOT_IMAGE')
                chunks: list[bytes] = []
                size = 0
                async for chunk in resp.aiter_bytes():
                    size += len(chunk)
                    if size > COVER_MAX_BYTES:
                        raise RuntimeError('OVERSIZE')
                    chunks.append(chunk)
                return b''.join(chunks)
    raise RuntimeError('TOO_MANY_REDIRECTS')


async def fetch_cover(
    ref: VideoRef,
    *,
    cache_root: Path,
    proxy: str | None = None,
    mode: str = 'auto',
    timeout: float = COVER_TIMEOUT,
) -> VideoCover | None:
    """Fetch cover via candidate chain × egress chain; never raises."""
    key = poster_key(ref)
    cached = read_cache(cache_root, ref)
    if cached:
        _log_cover('HIT_CACHE', 'cache', len(cached))
        return VideoCover(key, bytes_to_data_uri(cached), 'cache', len(cached))

    deadline = time.monotonic() + timeout
    for url in candidate_cover_urls(ref):
        for egress in _reorder(url, egress_order(url, mode, proxy)):
            remain = deadline - time.monotonic()
            if remain <= 1.0:
                _log_cover('FAIL', 'TIMEOUT_BUDGET')
                return None
            try:
                raw = await _download_one(url, proxy=egress, timeout=min(remain, timeout))
                data, mime = await asyncio.to_thread(
                    encode_static_image, raw, max_width=COVER_MAX_WIDTH, quality=86
                )
            except Exception as exc:
                _log_cover('RETRY', type(exc).__name__)
                continue
            try:
                cache_root.mkdir(parents=True, exist_ok=True)
                atomic_write(cache_path(cache_root, ref), data)
            except OSError:
                pass
            _remember(_host(url), egress)
            _log_cover('OK', 'proxy' if egress else 'direct', len(raw))
            return VideoCover(key, bytes_to_data_uri(data, mime),
                              'proxy' if egress else 'direct', len(raw))
    _log_cover('FAIL', 'NO_CANDIDATE')
    return None


def video_block_html(url: str) -> str:
    return f'<p><video poster="{html.escape(url, quote=True)}"></video></p>'


MISSING_VIDEO_TAG = '<p><video data-missing="1"></video></p>'


def _log_cover(result: str, reason: str, raw_bytes: int = 0) -> None:
    """Log whitelisted telemetry fields only; never log proxy URLs."""
    try:
        from ..nikke_logs.store import event
        event('公告封面', 'FETCH_COVER', result,
              bytes=raw_bytes, reason=reason, policy='media')
    except Exception:
        pass


async def fetch_original_images(
    urls: list[str],
    *,
    cache_root: Path,
    proxy: str | None = None,
    mode: str = 'auto',
    limit: int = 9,
    timeout: float = 20.0,
) -> tuple[list[bytes], dict[str, str]]:
    """Fetch original HD images once for standalone bubbles + downsampled image_seed reuse."""
    originals: list[bytes] = []
    seed: dict[str, str] = {}
    targets = [u for u in urls if _is_allowed_cover_url(u)][:max(0, int(limit))]
    if not targets:
        return originals, seed

    deadline = time.monotonic() + timeout
    for url in targets:
        key_hash = hashlib.sha256(url.encode('utf-8')).hexdigest()
        cpath = Path(cache_root) / f'{key_hash}.img'
        raw: bytes | None = None
        try:
            if cpath.is_file() and (time.time() - cpath.stat().st_mtime <= CACHE_TTL_SECONDS):
                raw = cpath.read_bytes() or None
        except OSError:
            raw = None

        if raw is None:
            for egress in _reorder(url, egress_order(url, mode, proxy)):
                remain = deadline - time.monotonic()
                if remain <= 1.0:
                    break
                try:
                    dl = await _download_one(url, proxy=egress, timeout=min(remain, 12.0))
                    raw = validate_image_bytes(dl, max_bytes=MAX_IMAGE_BYTES)
                    _remember(_host(url), egress)
                    try:
                        cache_root.mkdir(parents=True, exist_ok=True)
                        atomic_write(cpath, raw)
                    except OSError:
                        pass
                    break
                except Exception:
                    raw = None
                    continue

        if raw is None:
            continue
        try:
            validate_image_bytes(raw, max_bytes=MAX_IMAGE_BYTES)
            originals.append(raw)
            static_bytes, mime = await asyncio.to_thread(
                encode_static_image, raw, max_width=COVER_MAX_WIDTH, quality=82
            )
            seed[url] = bytes_to_data_uri(static_bytes, mime)
        except Exception:
            continue

    return originals, seed
