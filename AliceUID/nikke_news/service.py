"""Official NIKKE news sync, search, long-image rendering, and delivery formatting."""
from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
import time

try:
    from gsuid_core.logger import logger
except ImportError:
    import logging
    logger = logging.getLogger('AliceUID')
from ..nikke_guide.draw import render_post_long_image_with_meta
from ..nikke_guide.matcher import norm_key
from ..nikke_guide.source import (
    POST_URL,
    extract_image_urls,
    html_to_plain_text,
    split_text_chunks,
)
from ..nikke_render.language import get_card_language
from ..nikke_render.theme import get_card_theme
from .classifier import CATEGORY_LABELS, resolve_category_token, should_extract_standalone_images
from .source import (
    OFFICIAL_DISPLAY_NAME,
    extract_official_lead_image,
    fetch_official_detail,
    fetch_official_posts,
)
from .store import NewsPost, NewsStore
from .video import (
    MISSING_VIDEO_TAG,
    MODES,
    VideoRef,
    fetch_cover,
    fetch_original_images,
    parse_video_meta,
    video_block_html,
)

_MODE_LABELS = {'自动': 'auto', '代理优先': 'proxy_first', '仅代理': 'proxy_only', '仅直连': 'direct_only'}


def media_config() -> tuple[str, str]:
    """Return validated (proxy_url, mode) for news video cover fetching; never raises."""
    try:
        from ..nikke_config.config import AliceUIDConfig

        def _get(key: str, default: str = '') -> str:
            return str(AliceUIDConfig.get_config(key).data or default).strip()

        raw_proxy = _get('AliceUID_MediaProxy') or _get('AliceUID_Proxy')
        mode = _MODE_LABELS.get(_get('AliceUID_MediaProxyMode', '自动'), 'auto')
    except Exception:
        return '', 'auto'
    proxy = ''
    if raw_proxy:
        try:
            from ..nikke_proxy.provider import ProxyEndpoint
            proxy = ProxyEndpoint(raw_proxy).httpx_proxy()
        except Exception:
            logger.warning('[AliceUID] 媒体代理配置格式无效，已降级为直连')
            proxy = ''
    return proxy, (mode if mode in MODES else 'auto')

_BJ_TZ = timezone(timedelta(hours=8))
_SYNC_LOCK = asyncio.Lock()
_SERVICE: 'NewsService | None' = None


@lru_cache(maxsize=2)
def _converter(mode: str):
    from opencc import OpenCC
    return OpenCC(mode)


def to_sc(text: str) -> str:
    try:
        return _converter('tw2s').convert(text)
    except Exception:
        return text


_TAG_TAIL_RE = re.compile(r'#\s*NIKKE\b', re.I)
_TRAILING_JUNK_RE = re.compile(r'(?is)(?:\s|<br\s*/?>|</?p[^>]*>|</?div[^>]*>|[-—–|·])+$')


def trim_social_tail(content_html: str) -> str:
    """Drop the boilerplate footer that follows every official post.

    官方帖从「#NIKKE #勝利女神妮姬 …」起是固定的话题标签 + 游戏简介，
    与当期公告无关，却常常占掉长图一半以上篇幅。按标签特征识别后整段丢弃。
    命中点过于靠前（正文不足 40 字）时不裁，避免把整条公告裁空。
    尾部若含正文配图（如【桌布發布】的壁纸、【頭像發放】的头像），
    图片本身是内容，只丢标签、把图片接到正文末尾。
    """
    text = str(content_html or '')
    match = _TAG_TAIL_RE.search(text)
    if not match:
        return text
    line_start = text.rfind('\n', 0, match.start())
    cut = line_start if line_start > 0 else match.start()
    head, tail = text[:cut], text[cut:]
    if len(re.sub(r'<[^>]+>', '', head).strip()) < 40:
        return text
    head = _TRAILING_JUNK_RE.sub('', head)
    images = re.findall(r'<img\b[^>]*>', tail, re.I)
    return head + ''.join(images) if images else head


def display_title(post: NewsPost) -> str:
    lang = get_card_language()
    return post.title if lang == 'zh-TW' else (post.title_sc or to_sc(post.title))


def display_plain(text: str) -> str:
    return text if get_card_language() == 'zh-TW' else to_sc(text)


@dataclass(frozen=True)
class NewsDelivery:
    post: NewsPost
    title: str
    long_image: bytes | None
    plain_text: str
    standalone_images: tuple[bytes, ...] = ()

    def header_text(self) -> str:
        cat_label = CATEGORY_LABELS.get(self.post.category, '其他动态')
        pub = datetime.fromtimestamp(self.post.created_on, _BJ_TZ).strftime('%Y-%m-%d %H:%M') if self.post.created_on else '未知'
        lines = [
            f'[AliceUID·官方公告 | {cat_label}] {self.title}',
            f'发布时间：{pub}（北京时间）',
            f'原帖链接：{self.post.post_url}',
        ]
        if self.standalone_images:
            lines.append(f'已附带 {len(self.standalone_images)} 张高清原图（下方可单独保存）')
        if self.long_image is None:
            lines.append('※ 公告长图生成超时，已降级发送链接与纯文字正文')
        return '\n'.join(lines)

    def forward_messages(self) -> list[str | bytes]:
        msgs: list[str | bytes] = [self.header_text()]
        msgs.extend(self.standalone_images)
        if self.long_image is not None:
            msgs.append(self.long_image)
        msgs.extend(split_text_chunks(self.plain_text, footer=f'—— 官方来源：{self.post.post_url}', limit=2800))
        return msgs


class NewsService:
    def __init__(self, root: Path, *, clock=time.time):
        self.store = NewsStore(root, clock=clock)
        self.clock = clock
        self.last_poll_at = 0
        if not self.store.get_meta('reclassify_v1416'):
            try:
                self.store.reclassify_other_posts()
                self.store.set_meta('reclassify_v1416', '1')
            except Exception:
                pass

    async def sync_latest(self, *, max_pages: int = 2, http=None) -> list[NewsPost]:
        """Incremental sync; returns newly discovered posts above cold-start baseline."""
        async with _SYNC_LOCK:
            baseline_raw = self.store.get_meta('baseline_created_on', '')
            is_cold_start = not baseline_raw and self.store.count_posts() == 0
            known = None if is_cold_start else self.store.known_modified_map()
            rows = await fetch_official_posts(known_modified=known, max_pages=max_pages if is_cold_start else 1, http=http)
            self.last_poll_at = int(self.clock())
            self.store.set_meta('last_poll_at', str(self.last_poll_at))
            added = self.store.upsert_posts(
                rows,
                post_url_prefix=POST_URL,
                sc_fn=to_sc,
                norm_fn=norm_key,
                lead_img_fn=extract_official_lead_image,
            )
            video_rows = []
            for row in rows:
                uid = str(row.get('post_uuid') or '')
                if not uid:
                    continue
                ref = parse_video_meta(uid, row.get('ext_info'))
                video_rows.append(
                    {'post_uuid': ref.post_uuid, 'platform': ref.platform,
                     'video_id': ref.video_id, 'cover_url': ref.cover_url,
                     'page_url': ref.page_url}
                    if ref else {'post_uuid': uid}
                )
            self.store.upsert_videos(video_rows)
            if is_cold_start:
                max_ts = max((int(r.get('created_on') or 0) for r in rows), default=int(self.clock()))
                self.store.set_meta('baseline_created_on', str(max_ts))
                return []
            baseline = int(baseline_raw or 0)
            if not baseline_raw and rows:
                baseline = max((int(r.get('created_on') or 0) for r in rows), default=0)
                self.store.set_meta('baseline_created_on', str(baseline))
                return []
            fresh = [p for p in added if p.created_on > baseline]
            if fresh:
                self.store.set_meta('baseline_created_on', str(max(baseline, max(p.created_on for p in fresh))))
            return sorted(fresh, key=lambda p: p.created_on)

    async def backfill_videos(self, *, limit: int = 3, http=None) -> int:
        """Backfill video metadata for recent historical posts (10-min throttled)."""
        last = int(self.store.get_meta('video_scan_at', '0') or 0)
        if self.clock() - last < 600:
            return 0
        self.store.set_meta('video_scan_at', str(int(self.clock())))
        since = int(self.clock()) - 180 * 24 * 3600
        targets = self.store.list_video_scan_targets(limit=limit, since=since)
        for uid in targets:
            try:
                detail = await fetch_official_detail(uid, http=http)
            except Exception:
                continue
            ref = parse_video_meta(uid, detail.get('ext_info'))
            payload = (
                {'post_uuid': ref.post_uuid, 'platform': ref.platform,
                 'video_id': ref.video_id, 'cover_url': ref.cover_url,
                 'page_url': ref.page_url}
                if ref else {'post_uuid': uid}
            )
            self.store.upsert_videos([payload])
            await asyncio.sleep(0.15)
        return len(targets)

    async def build_delivery(self, post: NewsPost, *, http=None) -> NewsDelivery:
        current = post
        if not current.content_html:
            try:
                detail = await fetch_official_detail(current.post_uuid, http=http)
                self.store.upsert_posts(
                    [detail],
                    post_url_prefix=POST_URL,
                    sc_fn=to_sc,
                    norm_fn=norm_key,
                    lead_img_fn=extract_official_lead_image,
                )
                ref = parse_video_meta(current.post_uuid, detail.get('ext_info'))
                self.store.upsert_videos([
                    {'post_uuid': ref.post_uuid, 'platform': ref.platform,
                     'video_id': ref.video_id, 'cover_url': ref.cover_url,
                     'page_url': ref.page_url}
                    if ref else {'post_uuid': current.post_uuid}
                ])
                current = self.store.get_post(current.post_uuid) or current
            except Exception as exc:
                logger.warning(f'[AliceUID] 公告正文拉取失败 post={current.post_uuid} error_type={type(exc).__name__}')
        elif not self.store.has_video_record(current.post_uuid):
            try:
                detail = await fetch_official_detail(current.post_uuid, http=http)
                ref = parse_video_meta(current.post_uuid, detail.get('ext_info'))
                self.store.upsert_videos([
                    {'post_uuid': ref.post_uuid, 'platform': ref.platform,
                     'video_id': ref.video_id, 'cover_url': ref.cover_url,
                     'page_url': ref.page_url}
                    if ref else {'post_uuid': current.post_uuid}
                ])
            except Exception:
                pass

        title = display_title(current)
        content_html = trim_social_tail(current.content_html)
        plain = display_plain(html_to_plain_text(content_html))

        image_seed: dict[str, str] = {}
        standalone_images: list[bytes] = []
        proxy, mode = media_config()
        if should_extract_standalone_images(current.title):
            img_urls = extract_image_urls(content_html)
            if img_urls:
                try:
                    standalone_images, img_seed = await fetch_original_images(
                        img_urls,
                        cache_root=self.store.original_cache_dir(),
                        proxy=proxy or None,
                        mode=mode,
                        limit=9,
                    )
                    image_seed.update(img_seed)
                except Exception as exc:
                    logger.warning(f'[AliceUID] 公告高清原图提取异常 post={current.post_uuid} error_type={type(exc).__name__}')

        video_row = self.store.get_video(current.post_uuid)
        if video_row:
            cover = None
            try:
                cover = await fetch_cover(
                    VideoRef(**video_row),
                    cache_root=self.store.video_cache_dir(),
                    proxy=proxy or None,
                    mode=mode,
                )
            except Exception as exc:
                logger.warning(f'[AliceUID] 公告封面获取异常 post={current.post_uuid} error_type={type(exc).__name__}')
            if cover is not None:
                content_html = video_block_html(cover.url) + content_html
                image_seed[cover.url] = cover.data_uri
            else:
                content_html = MISSING_VIDEO_TAG + content_html
            if video_row.get('page_url'):
                plain = f'视频：{video_row["page_url"]}\n{plain}'

        long_image = None
        try:
            payload = {
                'post_uuid': current.post_uuid,
                'title': title,
                'content': content_html,
                'created_on': current.created_on,
            }
            long_image, _ = await render_post_long_image_with_meta(
                payload,
                author_name=OFFICIAL_DISPLAY_NAME,
                category_label=CATEGORY_LABELS.get(current.category, '公告'),
                post_url=current.post_url,
                quality=95,
                theme=get_card_theme(default='light'),
                language=get_card_language(),
                image_seed=image_seed or None,
            )
        except Exception as exc:
            logger.warning(
                f'[AliceUID] 公告长图渲染失败，降级纯文字 post={current.post_uuid} '
                f'error_type={type(exc).__name__} detail={exc}'
            )
            long_image = None

        return NewsDelivery(
            post=current,
            title=title,
            long_image=long_image,
            plain_text=plain,
            standalone_images=tuple(standalone_images),
        )

    def query(self, raw_query: str = '', *, limit: int = 10) -> list[NewsPost]:
        q = str(raw_query or '').strip()
        if not q:
            return self.store.list_recent(limit=limit)
        cat = resolve_category_token(q)
        if cat:
            return self.store.list_recent(category=cat, limit=limit)
        return self.store.search_posts(norm_key(q), limit=limit)


def get_news_service() -> NewsService:
    global _SERVICE
    if _SERVICE is None:
        from ..nikke_config.config import MAIN_PATH
        _SERVICE = NewsService(MAIN_PATH / 'news')
    return _SERVICE
