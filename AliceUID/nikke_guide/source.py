"""Anonymous public Blablalink guide fetching, image downloading, and HTML-to-text/Takumi prep."""
from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from html import escape, unescape
from html.parser import HTMLParser
import io
import re
import time
from urllib.parse import urlsplit

import httpx
from PIL import Image

from .registry import GuideAuthor

LIST_URL = 'https://api.blablalink.com/api/ugc/direct/standalonesite/Dynamics/GetUserPostList'
POST_DETAIL_URL = 'https://api.blablalink.com/api/ugc/direct/standalonesite/Dynamics/GetPost'
POST_URL = 'https://www.blablalink.com/post/detail?post_uuid='
MAX_IMAGE_BYTES = 8 * 1024 * 1024
MAX_LIST_BYTES = 4 * 1024 * 1024

_ALLOWED_HOSTS = {
    'sg-cdn.blablalink.com': ('/standalonesite/ugc/public/image/', '/cms/nrft/feeds/pic/'),
    'truth.bahamut.com.tw': ('/s01/',),
    'i.ytimg.com': ('/vi/',),
    'img.youtube.com': ('/vi/',),
}

_ALLOWED_VIDEO_HOSTS = {
    'sg-cdn.blablalink.com': ('/standalonesite/ugc/public/video/', '/cms/nrft/feeds/'),
}


class GuideError(Exception):
    pass


class PostNotFoundError(GuideError):
    """Raised when a post is confirmed unavailable/deleted on Blablalink."""


def validate_image_url(value: str) -> str:
    parsed = urlsplit(str(value or '').strip())
    if (parsed.scheme != 'https' or parsed.username or parsed.password
            or parsed.port not in (None, 443)):
        raise GuideError('攻略图片来源异常。')
    prefixes = _ALLOWED_HOSTS.get(parsed.hostname or '')
    if not prefixes or not any(parsed.path.startswith(p) for p in prefixes):
        raise GuideError('攻略图片来源域名不受信任。')
    return value


def validate_image_bytes(data: bytes, *, max_bytes: int = MAX_IMAGE_BYTES) -> bytes:
    if not data or len(data) > max_bytes:
        raise GuideError('攻略图片超出发送限制。')
    with Image.open(io.BytesIO(data)) as im:
        if (im.format not in ('JPEG', 'PNG', 'WEBP', 'GIF')
                or im.width < 16 or im.height < 16
                or im.width * im.height > 64_000_000):
            raise GuideError('攻略图片尺寸或格式异常。')
        im.verify()
    return data


def extract_image_urls(content_html: str) -> list[str]:
    urls: list[str] = []
    for raw in re.findall(r'<img\b[^>]*src=["\']([^"\']+)["\']', str(content_html or ''), re.I):
        url = unescape(raw).strip()
        if url and url not in urls:
            urls.append(url)
    return urls


def _youtube_thumb_url(url: str) -> str | None:
    parsed = urlsplit(str(url or '').strip())
    host = (parsed.hostname or '').lower()
    if host not in ('www.youtube.com', 'youtube.com', 'm.youtube.com', 'youtu.be', 'www.youtube-nocookie.com'):
        return None
    vid = ''
    if host == 'youtu.be':
        vid = parsed.path.lstrip('/').split('/')[0]
    elif '/embed/' in parsed.path:
        vid = parsed.path.split('/embed/', 1)[1].split('/')[0]
    elif '/shorts/' in parsed.path:
        vid = parsed.path.split('/shorts/', 1)[1].split('/')[0]
    elif 'v=' in parsed.query:
        for part in parsed.query.split('&'):
            if part.startswith('v='):
                vid = part[2:]
                break
    if re.fullmatch(r'[A-Za-z0-9_-]{6,20}', vid):
        return f'https://i.ytimg.com/vi/{vid}/hqdefault.jpg'
    return None


def extract_video_preview_targets(content_html: str) -> tuple[list[str], list[tuple[str, str]]]:
    """Return (image_preview_urls, direct_video_targets[(key_url, video_url)]) from <video>/<iframe>."""
    image_urls: list[str] = []
    video_targets: list[tuple[str, str]] = []
    html_text = str(content_html or '')

    for tag_body in re.findall(r'<video\b([^>]*)>(.*?)</video>', html_text, re.I | re.S):
        attrs_raw, inner = tag_body
        poster_m = re.search(r'poster=["\']([^"\']+)["\']', attrs_raw, re.I)
        src_m = re.search(r'src=["\']([^"\']+)["\']', attrs_raw, re.I) or re.search(r'<source\b[^>]*src=["\']([^"\']+)["\']', inner, re.I)
        poster = unescape(poster_m.group(1)).strip() if poster_m else ''
        vsrc = unescape(src_m.group(1)).strip() if src_m else ''
        if poster:
            if poster not in image_urls:
                image_urls.append(poster)
        elif vsrc and (vsrc, vsrc) not in video_targets:
            video_targets.append((vsrc, vsrc))

    for raw in re.findall(r'<iframe\b[^>]*src=["\']([^"\']+)["\']', html_text, re.I):
        src = unescape(raw).strip()
        thumb = _youtube_thumb_url(src)
        if thumb and thumb not in image_urls:
            image_urls.append(thumb)

    return image_urls, video_targets


def extract_lead_image_url(content_html: str, *, category: str = 'character') -> str | None:
    """Return the first valid static cover image URL if present."""
    urls = extract_image_urls(content_html)
    if not urls:
        return None
    first = urls[0]
    try:
        validate_image_url(first)
    except GuideError:
        return None
    if category == 'character':
        return first
    # For non-character posts, treat first image as lead only when it appears at the top.
    idx = str(content_html or '').lower().find('<img')
    prefix = re.sub(r'<[^>]+>', '', str(content_html or '')[:max(0, idx)]).strip()
    return first if len(prefix) <= 40 else None


async def fetch_author_posts(
    author: GuideAuthor,
    *,
    known_modified: dict[str, int] | None = None,
    full_backfill: bool = False,
    max_pages: int = 40,
    http=None,
) -> tuple[list[dict], bool]:
    """Fetch posts for an author anonymously; stops early on incremental sync when caught up."""
    headers = {
        'Origin': 'https://www.blablalink.com',
        'Referer': author.homepage_url,
        'x-language': 'zh-tw',
        'x-channel-type': '2',
    }
    collected: list[dict] = []
    seen_uuids: set[str] = set()
    seen_cursors: set[str] = set()
    cursor = ''
    reached_end = False

    async def _run(client: httpx.AsyncClient):
        nonlocal cursor, reached_end
        for _ in range(max_pages):
            body: dict = {
                'plate_id': 0,
                'order_by': 1,
                'limit': '10',
                'intl_openid': author.intl_openid,
                'page_type': 0,
            }
            if cursor:
                body['next_page_cursor'] = cursor
            resp = await client.post(LIST_URL, json=body)
            resp.raise_for_status()
            if len(resp.content) > MAX_LIST_BYTES:
                raise GuideError('作者帖子列表超出读取限制。')
            payload = resp.json()
            if payload.get('code') != 0:
                raise GuideError('作者主页暂不可用，请稍后再试。')
            data = payload.get('data') or {}
            rows = data.get('list')
            info = data.get('page_info') or {}
            if not isinstance(rows, list) or not isinstance(info, dict):
                raise GuideError('作者主页数据结构已变化。')

            page_all_known = bool(rows) and not full_backfill and known_modified is not None
            for row in rows:
                uid = str(row.get('post_uuid') or '').strip()
                if not re.fullmatch(r'\d{1,30}', uid) or uid in seen_uuids:
                    continue
                seen_uuids.add(uid)
                collected.append(row)
                if page_all_known:
                    mod = int(row.get('modified_on') or row.get('created_on') or 0)
                    if known_modified.get(uid) != mod:
                        page_all_known = False

            next_cursor = str(info.get('next_page_cursor') or '')
            if not rows or info.get('is_finish') or not next_cursor or next_cursor in seen_cursors:
                reached_end = True
                break
            if page_all_known:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
            await asyncio.sleep(0.25)

    if http is not None:
        await _run(http)
    else:
        async with httpx.AsyncClient(timeout=25, follow_redirects=False, headers=headers) as client:
            await _run(client)
    return collected, reached_end


async def fetch_post_detail(
    post_uuid: str,
    *,
    target_lang: str = 'zh',
    referer: str | None = None,
    http=None,
) -> dict | None:
    """Fetch post detail anonymously with Blablalink auto-translation (`zh` / `zh-TW`)."""
    lang_header = 'zh-TW' if target_lang == 'zh-TW' else 'zh'
    headers = {
        'Origin': 'https://www.blablalink.com',
        'Referer': referer or f'{POST_URL}{post_uuid}',
        'x-language': lang_header,
        'x-channel-type': '2',
    }
    body = {'post_uuid': str(post_uuid), 'browse_post': 2, 'original_content': 0}

    async def _run(client: httpx.AsyncClient):
        resp = await client.post(POST_DETAIL_URL, json=body, headers=headers)
        if resp.status_code in (404, 410):
            raise PostNotFoundError('攻略原帖不可访问或已下架。')
        resp.raise_for_status()
        payload = resp.json()
        if payload.get('code') != 0:
            return None
        data = payload.get('data')
        return data if isinstance(data, dict) and data.get('content') else None

    if http is not None:
        return await _run(http)
    async with httpx.AsyncClient(timeout=20, follow_redirects=False, headers=headers) as client:
        return await _run(client)


async def download_image_bytes(
    url: str,
    *,
    referer: str = 'https://www.blablalink.com/',
    max_bytes: int = MAX_IMAGE_BYTES,
    client: httpx.AsyncClient | None = None,
) -> bytes:
    clean_url = validate_image_url(url)

    async def _get(c: httpx.AsyncClient) -> bytes:
        async with c.stream('GET', clean_url, headers={'Referer': referer}) as resp:
            resp.raise_for_status()
            chunks, size = [], 0
            async for chunk in resp.aiter_bytes():
                size += len(chunk)
                if size > max_bytes:
                    raise GuideError('攻略图片体积超出限制。')
                chunks.append(chunk)
        return validate_image_bytes(b''.join(chunks), max_bytes=max_bytes)

    if client is not None:
        return await _get(client)
    async with httpx.AsyncClient(timeout=25, follow_redirects=False) as c:
        return await _get(c)


def _try_extract_gif_first_frame(buf: bytes) -> bytes | None:
    """Try decoding frame 0 from a partial GIF byte stream (appending ';' trailer)."""
    if not (buf.startswith(b'GIF87a') or buf.startswith(b'GIF89a')):
        return None
    candidate = buf if buf.endswith(b';') else (buf + b';')
    try:
        with Image.open(io.BytesIO(candidate)) as im:
            if im.width < 16 or im.height < 16 or im.width * im.height > 64_000_000:
                return None
            im.seek(0)
            im.load()
        return candidate
    except Exception:
        return None


class NonRetryableImageError(GuideError):
    """403/404/oversize/invalid-domain errors that should skip immediately without retry."""


class RateLimitedImageError(GuideError):
    """429/403/503 CDN throttling or overload signal triggering pacer downgrade."""


_DEFAULT_UA = (
    'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
    '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36'
)

# (max_concurrency, spacing_seconds)
_PACER_TIERS: tuple[tuple[int, float], ...] = (
    (5, 0.0),    # Tier 0: Normal
    (3, 0.15),   # Tier 1: Mild congestion downgrade
    (2, 0.40),   # Tier 2: Heavy throttle downgrade
    (1, 0.80),   # Tier 3: Conservative serial protection
)


class GuideImagePacer:
    """Global shared adaptive concurrency pool for Blablalink guide image downloads."""

    def __init__(self, *, clock=time.monotonic, recovery_cooldown: float = 600.0, recovery_streak: int = 8):
        self.clock = clock
        self.recovery_cooldown = recovery_cooldown
        self.recovery_streak = recovery_streak
        self.tier = 0
        self.active = 0
        self.clean_streak = 0
        self.cooldown_until = 0.0
        self._last_launch = 0.0
        self._cond: asyncio.Condition | None = None
        self._cond_loop = None

    def _condition(self) -> asyncio.Condition:
        loop = asyncio.get_running_loop()
        if self._cond is None or self._cond_loop is not loop:
            self._cond = asyncio.Condition()
            self._cond_loop = loop
        return self._cond

    @property
    def max_concurrency(self) -> int:
        return _PACER_TIERS[self.tier][0]

    @property
    def spacing_seconds(self) -> float:
        return _PACER_TIERS[self.tier][1]

    @asynccontextmanager
    async def slot(self):
        cond = self._condition()
        async with cond:
            await cond.wait_for(lambda: self.active < self.max_concurrency)
            spacing = self.spacing_seconds
            if spacing > 0:
                now = self.clock()
                wait = (self._last_launch + spacing) - now
                if wait > 0:
                    await asyncio.sleep(wait)
            self._last_launch = self.clock()
            self.active += 1
        try:
            yield
        finally:
            async with cond:
                self.active = max(0, self.active - 1)
                cond.notify_all()

    def record_success(self):
        self.clean_streak += 1
        if self.tier > 0 and self.clock() >= self.cooldown_until and self.clean_streak >= self.recovery_streak:
            self.tier -= 1
            self.clean_streak = 0
            self.cooldown_until = self.clock() + self.recovery_cooldown

    def record_congestion(self):
        self.clean_streak = 0
        if self.tier < len(_PACER_TIERS) - 1:
            self.tier += 1
        self.cooldown_until = self.clock() + self.recovery_cooldown

    def record_throttle(self):
        self.clean_streak = 0
        if self.tier < 2:
            self.tier = 2
        else:
            self.tier = 3
        self.cooldown_until = self.clock() + self.recovery_cooldown


_GLOBAL_PACER: GuideImagePacer | None = None


def get_image_pacer() -> GuideImagePacer:
    global _GLOBAL_PACER
    if _GLOBAL_PACER is None:
        _GLOBAL_PACER = GuideImagePacer()
    return _GLOBAL_PACER


async def download_image_for_guide(
    url: str,
    *,
    referer: str = 'https://www.blablalink.com/',
    timeout: float = 25.0,
    max_bytes: int = 20 * 1024 * 1024,
    gif_max_bytes: int = 8 * 1024 * 1024,
    client: httpx.AsyncClient | None = None,
) -> tuple[bytes, bool]:
    """Download image with stagnation timeout, non-retryable guards, and GIF frame-0 early stop.

    Returns (image_bytes, gif_early_stopped).
    """
    clean_url = validate_image_url(url)

    async def _get(c: httpx.AsyncClient) -> tuple[bytes, bool]:
        req_timeout = httpx.Timeout(timeout, connect=8.0, read=10.0)
        headers = {'Referer': referer, 'User-Agent': _DEFAULT_UA}
        async with c.stream('GET', clean_url, headers=headers, timeout=req_timeout) as resp:
            status = resp.status_code
            if status in (429, 503):
                raise RateLimitedImageError(f'HTTP_{status}')
            if status == 403:
                raise RateLimitedImageError('HTTP_403')
            if status in (404, 410):
                raise NonRetryableImageError(f'HTTP_{status}')
            resp.raise_for_status()

            ctype = (resp.headers.get('content-type') or '').lower()
            clen = resp.headers.get('content-length')
            is_gif_hint = 'gif' in ctype or clean_url.lower().endswith('.gif')
            if clen and clen.isdigit() and not is_gif_hint and int(clen) > max_bytes:
                raise NonRetryableImageError('OVERSIZE_HEADER')

            chunks: list[bytes] = []
            size = 0
            is_gif = False
            next_probe = 128 * 1024

            async for chunk in resp.aiter_bytes():
                if not chunk:
                    continue
                chunks.append(chunk)
                size += len(chunk)
                if not is_gif and size >= 6:
                    head = chunks[0][:6] if len(chunks[0]) >= 6 else b''.join(chunks)[:6]
                    is_gif = head in (b'GIF87a', b'GIF89a')

                if is_gif:
                    if size >= next_probe:
                        merged = b''.join(chunks)
                        extracted = await asyncio.to_thread(_try_extract_gif_first_frame, merged)
                        if extracted is not None:
                            return extracted, True
                        next_probe = size + 256 * 1024
                    if size >= gif_max_bytes:
                        merged = b''.join(chunks)
                        extracted = await asyncio.to_thread(_try_extract_gif_first_frame, merged)
                        if extracted is not None:
                            return extracted, True
                        raise NonRetryableImageError('GIF_FRAME0_OVERSIZE')
                elif size > max_bytes:
                    raise NonRetryableImageError('OVERSIZE_STREAM')

            data = b''.join(chunks)
            if is_gif:
                extracted = await asyncio.to_thread(_try_extract_gif_first_frame, data)
                if extracted is not None:
                    return extracted, False
            validated = await asyncio.to_thread(validate_image_bytes, data, max_bytes=max_bytes)
            return validated, False

    async def _run() -> tuple[bytes, bool]:
        if client is not None:
            return await _get(client)
        limits = httpx.Limits(max_connections=10, max_keepalive_connections=6)
        async with httpx.AsyncClient(timeout=timeout, limits=limits, follow_redirects=False) as c:
            return await _get(c)

    return await asyncio.wait_for(_run(), timeout=timeout)


def encode_static_image(raw: bytes, *, max_width: int = 920, quality: int = 82) -> tuple[bytes, str]:
    """Convert PNG/JPEG/WEBP/GIF (frame 0) to compact static image bytes + mime type."""
    with Image.open(io.BytesIO(raw)) as im:
        has_alpha = 'A' in im.getbands() and im.convert('RGBA').getchannel('A').getextrema()[0] < 255
        if getattr(im, 'is_animated', False) or im.format == 'GIF':
            im.seek(0)
        frame = im.convert('RGBA' if has_alpha else 'RGB')
        if frame.width > max_width:
            new_h = max(1, round(frame.height * max_width / frame.width))
            frame = frame.resize((max_width, new_h), Image.Resampling.LANCZOS)
        buf = io.BytesIO()
        if has_alpha:
            frame.save(buf, format='PNG')
            return buf.getvalue(), 'image/png'
        frame.save(buf, format='JPEG', quality=quality, subsampling=0)
        return buf.getvalue(), 'image/jpeg'


def bytes_to_data_uri(data: bytes, mime: str | None = None) -> str:
    if not mime:
        mime = 'image/png' if data.startswith(b'\x89PNG') else 'image/jpeg'
    return f'data:{mime};base64,' + base64.b64encode(data).decode('ascii')


def to_static_data_uri(raw: bytes, *, max_width: int = 920) -> str:
    """Convert PNG/JPEG/WEBP/GIF (frame 0) to compact static PNG/JPEG data URI for pytakumi."""
    data, mime = encode_static_image(raw, max_width=max_width)
    return bytes_to_data_uri(data, mime)


class _PlainTextParser(HTMLParser):
    """Deterministic HTML-to-plaintext extractor marking 【镇楼图】 and 【图1】【图2】."""

    def __init__(self, *, has_lead_image: bool = False):
        super().__init__(convert_charrefs=True)
        self.has_lead_image = has_lead_image
        self.img_index = 0
        self.parts: list[str] = []
        self._skip_ql_ui = 0
        self._list_stack: list[tuple[str, int]] = []

    def _ensure_newline(self):
        if self.parts and not self.parts[-1].endswith('\n'):
            self.parts.append('\n')

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attr_map = dict(attrs)
        cls = attr_map.get('class', '')
        if self._skip_ql_ui > 0:
            self._skip_ql_ui += 1
            return
        if tag == 'span' and 'ql-ui' in cls:
            self._skip_ql_ui = 1
            return
        if tag == 'br':
            self.parts.append('\n')
        elif tag in ('ol', 'ul'):
            self._list_stack.append((tag, 0))
            self._ensure_newline()
        elif tag == 'li':
            self._ensure_newline()
            if attr_map.get('data-list') == 'bullet' or (self._list_stack and self._list_stack[-1][0] == 'ul'):
                self.parts.append('• ')
            elif self._list_stack:
                kind, count = self._list_stack[-1]
                count += 1
                self._list_stack[-1] = (kind, count)
                self.parts.append(f'{count}. ')
            else:
                self.parts.append('• ')
        elif tag in ('div', 'p', 'h1', 'h2', 'h3', 'h4', 'tr'):
            self._ensure_newline()
        elif tag == 'img':
            self._ensure_newline()
            self.img_index += 1
            if self.has_lead_image and self.img_index == 1:
                label = '【镇楼图】'
            else:
                num = self.img_index - (1 if self.has_lead_image else 0)
                label = f'【图{num}】'
            self.parts.append(f'{label}\n')

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._skip_ql_ui > 0:
            self._skip_ql_ui -= 1
            return
        if tag in ('ol', 'ul') and self._list_stack:
            self._list_stack.pop()
            self._ensure_newline()
        elif tag in ('div', 'p', 'h1', 'h2', 'h3', 'h4', 'li', 'tr'):
            self._ensure_newline()

    def handle_data(self, data):
        if self._skip_ql_ui > 0:
            return
        text = data.replace('\xa0', ' ')
        if text:
            self.parts.append(text)


def html_to_plain_text(content_html: str, *, has_lead_image: bool = False) -> str:
    parser = _PlainTextParser(has_lead_image=has_lead_image)
    parser.feed(str(content_html or ''))
    parser.close()
    raw = ''.join(parser.parts)
    lines = [line.rstrip() for line in raw.splitlines()]
    cleaned = '\n'.join(lines)
    cleaned = re.sub(r'\n{3,}', '\n\n', cleaned)
    return cleaned.strip()


def split_text_chunks(text: str, *, footer: str = '', limit: int = 2800) -> list[str]:
    """Split long plain text on paragraph/line boundaries so QQ forward nodes stay intact."""
    full = f'{text}\n\n{footer}'.strip() if footer else text.strip()
    if not full:
        return []
    if len(full) <= limit:
        return [full]
    chunks: list[str] = []
    current = ''
    for para in full.split('\n'):
        candidate = f'{current}\n{para}' if current else para
        if len(candidate) <= limit:
            current = candidate
        else:
            if current:
                chunks.append(current.strip())
                current = ''
            while len(para) > limit:
                chunks.append(para[:limit])
                para = para[limit:]
            current = para
    if current.strip():
        chunks.append(current.strip())
    return chunks


def _data_uri_size(uri: str) -> tuple[int, int] | None:
    """Return (width, height) of an embedded data-URI image, or None when unreadable."""
    try:
        import base64 as _b64
        import io as _io
        from PIL import Image as _Image
        head, _, payload = str(uri).partition(',')
        if 'base64' not in head or not payload:
            return None
        with _Image.open(_io.BytesIO(_b64.b64decode(payload))) as im:
            return im.size
    except Exception:
        return None


PORTRAIT_COVER_WIDTH = 760  # 竖版封面宽（正文约 1012px 的 76%），高度按原图比例算


def _video_block(resolved: str) -> str:
    """按封面真实长宽比选择视频区块尺寸。

    竖版：只占 PORTRAIT_COVER_WIDTH 宽并居中，高度按原图比例给出，contain 正好铺满、无黑边。
    横版：保持整宽 + 固定 520px 高（样式在 guide_post_v2.css 的 .post-video-frame）。
    """
    size = _data_uri_size(resolved)
    portrait = bool(size and size[1] > size[0] * 1.1)
    style = f'background-image:url(&quot;{escape(resolved, quote=True)}&quot;)'
    if portrait:
        height = max(240, round(PORTRAIT_COVER_WIDTH * size[1] / size[0]))
        style += f';height:{height}px'
    return (f'<div class="post-video-wrap{" portrait" if portrait else ""}">'
            f'<div class="post-video-frame" style="{style}">'
            '<div class="post-video-badge"><span class="pv-play"></span>视频预览</div>'
            '</div></div>')


class _TakumiHtmlSanitizer(HTMLParser):
    """Rewrite Blablalink Quill HTML into clean takumi-safe markup with local image data URIs."""

    _SAFE_STYLE_PROPS = {'color', 'background-color', 'font-weight', 'text-align'}

    def __init__(self, image_map: dict[str, str]):
        super().__init__(convert_charrefs=False)
        self.image_map = image_map
        self.parts: list[str] = []
        self._skip_ql_ui = 0
        self._list_stack: list[tuple[str, int]] = []

    def _clean_style(self, raw_style: str) -> str:
        kept = []
        for item in raw_style.split(';'):
            if ':' not in item:
                continue
            prop, val = item.split(':', 1)
            p = prop.strip().lower()
            v = val.strip()
            if p in self._SAFE_STYLE_PROPS and v and 'url(' not in v.lower():
                # Strip pure white background-color from Quill spans so dark/light paper stays clean
                if p == 'background-color' and v.replace(' ', '') in ('rgb(255,255,255)', '#ffffff', 'white'):
                    continue
                kept.append(f'{p}: {v}')
        return '; '.join(kept)

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        attr_map = dict(attrs)
        if self._skip_ql_ui > 0:
            self._skip_ql_ui += 1
            return
        if tag == 'span' and 'ql-ui' in attr_map.get('class', ''):
            self._skip_ql_ui = 1
            return
        if tag in ('script', 'style'):
            self._skip_ql_ui = 1
            return
        if tag == 'video':
            poster = unescape(attr_map.get('poster', '')).strip()
            src = unescape(attr_map.get('src', '')).strip()
            resolved = self.image_map.get(poster) or self.image_map.get(src)
            if resolved:
                self.parts.append(
                    _video_block(resolved)
                )
            else:
                self.parts.append('<div class="post-video-missing"><span class="pv-play pv-play-dark"></span>内含视频内容，请扫码查看原帖</div>')
            self._skip_ql_ui = 1
            return
        if tag == 'iframe':
            src = unescape(attr_map.get('src', '')).strip()
            thumb = _youtube_thumb_url(src) or ''
            resolved = self.image_map.get(thumb) or self.image_map.get(src)
            if resolved:
                self.parts.append(
                    _video_block(resolved)
                )
            else:
                self.parts.append('<div class="post-video-missing"><span class="pv-play pv-play-dark"></span>内含视频内容，请扫码查看原帖</div>')
            self._skip_ql_ui = 1
            return
        if tag == 'img':
            src = unescape(attr_map.get('src', '')).strip()
            resolved = self.image_map.get(src)
            if resolved:
                self.parts.append(f'<div class="post-img-wrap"><img class="post-img" src="{escape(resolved, quote=True)}" /></div>')
            else:
                self.parts.append('<div class="post-img-missing">[图片加载失败]</div>')
            return
        if tag in ('ol', 'ul'):
            self._list_stack.append((tag, 0))
            self.parts.append('<div class="post-list">')
            return
        if tag == 'li':
            is_bullet = attr_map.get('data-list') == 'bullet' or (self._list_stack and self._list_stack[-1][0] == 'ul')
            if is_bullet:
                prefix = '•'
            elif self._list_stack:
                kind, idx = self._list_stack[-1]
                idx += 1
                self._list_stack[-1] = (kind, idx)
                prefix = f'{idx}.'
            else:
                prefix = '•'
            self.parts.append(f'<div class="post-li"><span class="post-li-mark">{prefix}</span><div class="post-li-body">')
            return
        if tag == 'br':
            self.parts.append('<br />')
            return
        allowed_tags = {'div', 'p', 'span', 'strong', 'b', 'em', 'i', 'h1', 'h2', 'h3', 'h4', 'a', 'table', 'tbody', 'thead', 'tr', 'td', 'th'}
        if tag not in allowed_tags:
            return
        style = self._clean_style(attr_map.get('style', ''))
        style_attr = f' style="{escape(style, quote=True)}"' if style else ''
        self.parts.append(f'<{tag}{style_attr}>')

    def handle_endtag(self, tag):
        tag = tag.lower()
        if self._skip_ql_ui > 0:
            self._skip_ql_ui -= 1
            return
        if tag in ('ol', 'ul'):
            if self._list_stack:
                self._list_stack.pop()
            self.parts.append('</div>')
        elif tag == 'li':
            self.parts.append('</div></div>')
        elif tag in {'div', 'p', 'span', 'strong', 'b', 'em', 'i', 'h1', 'h2', 'h3', 'h4', 'a', 'table', 'tbody', 'thead', 'tr', 'td', 'th'}:
            self.parts.append(f'</{tag}>')

    def handle_data(self, data):
        if self._skip_ql_ui > 0:
            return
        text = str(data or '').replace('\r\n', '\n').replace('\r', '\n')
        if not text:
            return
        if '\n' not in text:
            self.parts.append(escape(text, quote=False))
            return
        # Ignore pure indentation whitespace between block tags while preserving real line breaks.
        if not text.strip():
            return
        for part in re.split(r'(\n+)', text):
            if not part:
                continue
            if part.startswith('\n'):
                self.parts.append('<div class="post-gap"></div>' if len(part) >= 2 else '<br />')
            else:
                self.parts.append(escape(part, quote=False))

    def handle_entityref(self, name):
        if self._skip_ql_ui <= 0:
            self.parts.append(f'&{name};')

    def handle_charref(self, name):
        if self._skip_ql_ui <= 0:
            self.parts.append(f'&#{name};')


_EMPTY_BLOCK_RE = re.compile(
    r'<(?:div|p)(?:\s+style="[^"]*")?\s*>\s*'
    r'(?:(?:<br\s*/?>|&nbsp;|\u00a0|\s|<span(?:\s+style="[^"]*")?\s*>\s*(?:<br\s*/?>|&nbsp;|\u00a0|\s)*</span>)+)\s*'
    r'</(?:div|p)>',
    re.IGNORECASE,
)
_MULTI_BR_RE = re.compile(r'(?:<br\s*/?>\s*){2,}', re.IGNORECASE)
_MULTI_GAP_RE = re.compile(
    r'(?:<div class="post-gap"></div>\s*(?:<br\s*/?>\s*)*){2,}',
    re.IGNORECASE,
)
_EDGE_GAP_RE = re.compile(
    r'^(?:\s*(?:<div class="post-gap"></div>|<br\s*/?>)\s*)+|(?:\s*(?:<div class="post-gap"></div>|<br\s*/?>)\s*)+$',
    re.IGNORECASE,
)


def _normalize_takumi_gaps(html: str) -> str:
    """Collapse empty Quill blocks (e.g. <div><br/></div>) into single fixed-height .post-gap spacers.

    pytakumi renders an empty <div><br/></div> as ~2 line-heights, causing double/quadruple blank
    gaps when official posts insert empty spacer blocks. Normalizing them to .post-gap keeps
    paragraph spacing faithful to the official Blablalink page and avoids bloated tall images.
    """
    out = _EMPTY_BLOCK_RE.sub('<div class="post-gap"></div>', html)
    out = _MULTI_BR_RE.sub('<div class="post-gap"></div>', out)
    out = _MULTI_GAP_RE.sub('<div class="post-gap"></div>', out)
    # Remove redundant trailing/leading <br/> directly adjacent to a .post-gap
    out = re.sub(r'(?:<br\s*/?>\s*)+<div class="post-gap"></div>', '<div class="post-gap"></div>', out, flags=re.IGNORECASE)
    out = re.sub(r'<div class="post-gap"></div>(?:\s*<br\s*/?>)+', '<div class="post-gap"></div>', out, flags=re.IGNORECASE)
    out = _EDGE_GAP_RE.sub('', out)
    return out


def sanitize_html_for_takumi(content_html: str, image_map: dict[str, str]) -> str:
    parser = _TakumiHtmlSanitizer(image_map)
    parser.feed(str(content_html or ''))
    parser.close()
    html = _normalize_takumi_gaps(''.join(parser.parts))
    try:
        from gsuid_core.utils.html_render.table_rewrite import rewrite_tables_for_takumi
        if '<table' in html.lower():
            html = rewrite_tables_for_takumi(html)
    except Exception:
        pass
    return html
