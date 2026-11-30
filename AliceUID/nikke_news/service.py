"""Official NIKKE news sync, search, long-image rendering, and delivery formatting."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
import time

from ..nikke_guide.draw import render_post_long_image_with_meta
from ..nikke_guide.matcher import norm_key
from ..nikke_guide.registry import GuideAuthor
from ..nikke_guide.source import (
    POST_URL,
    download_image_bytes,
    extract_image_urls,
    html_to_plain_text,
    split_text_chunks,
)
from ..nikke_render.language import get_card_language
from ..nikke_render.theme import get_card_theme
from .classifier import CATEGORY_LABELS, resolve_category_token
from .source import (
    OFFICIAL_DISPLAY_NAME,
    OFFICIAL_HOMEPAGE_URL,
    OFFICIAL_INTL_OPENID,
    extract_official_lead_image,
    fetch_official_detail,
    fetch_official_posts,
)
from .store import NewsPost, NewsStore

_BJ_TZ = timezone(timedelta(hours=8))
_SYNC_LOCK = asyncio.Lock()
_SERVICE: 'NewsService | None' = None

_OFFICIAL_GUIDE_AUTHOR = GuideAuthor(
    author_id='nikke_official',
    intl_openid=OFFICIAL_INTL_OPENID,
    display_name=OFFICIAL_DISPLAY_NAME,
    homepage_url=OFFICIAL_HOMEPAGE_URL,
    language_preference=('zh-TW', 'zh-CN'),
)


@lru_cache(maxsize=2)
def _converter(mode: str):
    from opencc import OpenCC
    return OpenCC(mode)


def to_sc(text: str) -> str:
    try:
        return _converter('tw2s').convert(text)
    except Exception:
        return text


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

    def header_text(self) -> str:
        cat_label = CATEGORY_LABELS.get(self.post.category, '其他动态')
        pub = datetime.fromtimestamp(self.post.created_on, _BJ_TZ).strftime('%Y-%m-%d %H:%M') if self.post.created_on else '未知'
        lines = [
            f'[AliceUID·官方公告 | {cat_label}] {self.title}',
            f'发布时间：{pub}（北京时间）',
            f'原帖链接：{self.post.post_url}',
        ]
        if self.long_image is None:
            lines.append('※ 公告长图生成超时，已降级发送链接与纯文字正文')
        return '\n'.join(lines)

    def forward_messages(self) -> list[str | bytes]:
        msgs: list[str | bytes] = [self.header_text()]
        if self.long_image is not None:
            msgs.append(self.long_image)
        msgs.extend(split_text_chunks(self.plain_text, footer=f'—— 官方来源：{self.post.post_url}', limit=2800))
        return msgs


class NewsService:
    def __init__(self, root: Path, *, clock=time.time):
        self.store = NewsStore(root, clock=clock)
        self.clock = clock
        self.last_poll_at = 0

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
                current = self.store.get_post(current.post_uuid) or current
            except Exception:
                pass

        title = display_title(current)
        plain = display_plain(html_to_plain_text(current.content_html))
        urls = extract_image_urls(current.content_html)[:20]
        images_by_url: dict[str, bytes] = {}
        if urls:
            sem = asyncio.Semaphore(4)
            async def _dl(u: str):
                async with sem:
                    try:
                        images_by_url[u] = await download_image_bytes(u)
                    except Exception:
                        pass
            await asyncio.gather(*(_dl(u) for u in urls))

        long_image = None
        try:
            theme = get_card_theme(default='light')
            from ..nikke_guide.store import IndexedPost
            pseudo_post = IndexedPost(
                post_uuid=current.post_uuid,
                author_id=_OFFICIAL_GUIDE_AUTHOR.author_id,
                title=title,
                title_norm=current.title_norm,
                language=get_card_language(),
                original_language='zh-TW',
                plate_id=43,
                tags=(CATEGORY_LABELS.get(current.category, '公告'),),
                category='topic',
                subject=CATEGORY_LABELS.get(current.category, '官方公告'),
                name_code=None,
                post_url=current.post_url,
                lead_image_url=current.lead_image_url,
                created_on=current.created_on,
                modified_on=current.modified_on,
                content_html=current.content_html,
                indexed_at=current.fetched_at,
            )
            long_image, _ = await render_post_long_image_with_meta(
                pseudo_post,
                _OFFICIAL_GUIDE_AUTHOR,
                display_title=title,
                content_html=current.content_html,
                images_by_url=images_by_url,
                theme=theme,
            )
        except Exception:
            long_image = None

        return NewsDelivery(post=current, title=title, long_image=long_image, plain_text=plain)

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
