"""Anonymous public Blablalink official NIKKE post fetching (zh-TW)."""
from __future__ import annotations

import asyncio
import re

import httpx

from ..nikke_guide.source import (
    LIST_URL,
    MAX_LIST_BYTES,
    POST_DETAIL_URL,
    POST_URL,
    GuideError,
    extract_lead_image_url,
)

OFFICIAL_INTL_OPENID = '29080-8468458281233829111'
OFFICIAL_HOMEPAGE_URL = 'https://www.blablalink.com/user?openid=MjkwODAtODQ2ODQ1ODI4MTIzMzgyOTExMQ=='
OFFICIAL_DISPLAY_NAME = '勝利女神：妮姬官方'


def _official_headers() -> dict[str, str]:
    return {
        'Origin': 'https://www.blablalink.com',
        'Referer': OFFICIAL_HOMEPAGE_URL,
        'x-language': 'zh-TW',
        'x-channel-type': '2',
    }


async def fetch_official_posts(
    *,
    known_modified: dict[str, int] | None = None,
    max_pages: int = 3,
    http=None,
) -> list[dict]:
    """Fetch official zh-TW posts anonymously; stops early on incremental sync."""
    collected: list[dict] = []
    seen_uuids: set[str] = set()
    seen_cursors: set[str] = set()
    cursor = ''

    async def _run(client: httpx.AsyncClient):
        nonlocal cursor
        for _ in range(max_pages):
            body: dict = {
                'plate_id': 0,
                'order_by': 1,
                'limit': '10',
                'intl_openid': OFFICIAL_INTL_OPENID,
                'page_type': 0,
            }
            if cursor:
                body['next_page_cursor'] = cursor
            resp = await client.post(LIST_URL, json=body)
            resp.raise_for_status()
            if len(resp.content) > MAX_LIST_BYTES:
                raise GuideError('官方公告列表超出读取限制。')
            payload = resp.json()
            if payload.get('code') != 0:
                raise GuideError('官方主页暂不可用，请稍后再试。')
            data = payload.get('data') or {}
            rows = data.get('list')
            info = data.get('page_info') or {}
            if not isinstance(rows, list) or not isinstance(info, dict):
                raise GuideError('官方主页数据结构已变化。')

            page_all_known = bool(rows) and known_modified is not None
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
            if not rows or info.get('is_finish') or not next_cursor or next_cursor in seen_cursors or page_all_known:
                break
            seen_cursors.add(next_cursor)
            cursor = next_cursor
            await asyncio.sleep(0.25)

    if http is not None:
        await _run(http)
    else:
        async with httpx.AsyncClient(timeout=15, headers=_official_headers(), follow_redirects=False, trust_env=False) as client:
            await _run(client)
    return collected


async def fetch_official_detail(post_uuid: str, *, http=None) -> dict:
    """Fetch full official post detail using zh-TW headers."""
    async def _run(client: httpx.AsyncClient) -> dict:
        resp = await client.post(POST_DETAIL_URL, json={'post_uuid': post_uuid})
        resp.raise_for_status()
        payload = resp.json()
        if payload.get('code') != 0:
            raise GuideError('官方公告详情暂不可用。')
        return payload.get('data') or {}

    if http is not None:
        return await _run(http)
    async with httpx.AsyncClient(timeout=15, headers=_official_headers(), follow_redirects=False, trust_env=False) as client:
        return await _run(client)


def extract_official_lead_image(content_html: str) -> str | None:
    return extract_lead_image_url(content_html, category='topic')
