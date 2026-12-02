"""20-minute official announcement polling and rate-limited multi-group push on GsCore scheduler."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from .classifier import scope_matches
from .service import NewsDelivery, get_news_service

POLL_JOB_ID = 'aliceuid-news-poll'
MAX_PUSH_PER_GROUP_PER_ROUND = 5
GROUP_SEND_INTERVAL_SECONDS = 2.0


def _news_config(key: str, default):
    try:
        from ..nikke_config.config import AliceUIDConfig
        val = AliceUIDConfig.get_config(key).data
        return default if val is None else val
    except Exception:
        return default


async def _push_to_group(sub, delivery: NewsDelivery, *, prefer_forward: bool) -> bool:
    from gsuid_core.gss import gss
    from gsuid_core.segment import MessageSegment

    transport = gss.active_bot.get(sub.ws_bot_id)
    if transport is None:
        return False

    msgs = delivery.forward_messages()
    if prefer_forward:
        try:
            content = [
                MessageSegment.text(m) if isinstance(m, str) else MessageSegment.image(m)
                for m in msgs
            ]
            node = MessageSegment.node(content)
            res = await transport.target_send(node, 'group', sub.group_id, sub.bot_id, sub.bot_self_id, at_sender=False)
            if res is not False:
                return True
        except Exception:
            pass

    # Fallback: title + url + standalone_images + long_image
    fallback = [MessageSegment.text(delivery.header_text())]
    for img in delivery.standalone_images:
        fallback.append(MessageSegment.image(img))
    if delivery.long_image is not None:
        fallback.append(MessageSegment.image(delivery.long_image))
    res = await transport.target_send(fallback, 'group', sub.group_id, sub.bot_id, sub.bot_self_id, at_sender=False)
    return res is not False


async def news_poll_tick(service_factory=get_news_service) -> int:
    if not bool(_news_config('AliceUID_NewsPushEnabled', True)):
        return 0
    service = service_factory()
    try:
        fresh_posts = await service.sync_latest()
    except Exception as exc:
        try:
            from ..nikke_logs.store import record_failure
            record_failure('官方公告', 'POLL', exc)
        except Exception:
            pass
        return 0

    try:
        await service.backfill_videos(limit=3)
    except Exception:
        pass

    if not fresh_posts:
        return 0

    subs = service.store.list_enabled_subscriptions()
    if not subs:
        return 0

    try:
        from ..nikke_permissions.runtime import get_policy
        policy = get_policy()
    except Exception:
        policy = None

    prefer_forward = bool(_news_config('AliceUID_NewsForward', True))
    deliveries: dict[str, NewsDelivery] = {}
    sent_count = 0

    for sub in subs:
        if policy is not None and not await policy.query_allowed(sub.group_id):
            continue
        group_sent = 0
        for post in fresh_posts:
            if group_sent >= MAX_PUSH_PER_GROUP_PER_ROUND:
                break
            if not scope_matches(sub.categories, post.category):
                continue
            if service.store.is_pushed(sub.group_id, post.post_uuid):
                continue
            if post.post_uuid not in deliveries:
                deliveries[post.post_uuid] = await service.build_delivery(post)
            try:
                ok = await _push_to_group(sub, deliveries[post.post_uuid], prefer_forward=prefer_forward)
                if ok:
                    service.store.mark_pushed(sub.group_id, post.post_uuid)
                    sent_count += 1
                    group_sent += 1
                    await asyncio.sleep(GROUP_SEND_INTERVAL_SECONDS)
            except Exception as exc:
                try:
                    from ..nikke_logs.store import record_failure
                    record_failure('官方公告', 'PUSH', exc)
                except Exception:
                    pass
    return sent_count


def setup(scheduler=None, *, service_factory=get_news_service):
    if scheduler is None:
        from gsuid_core.aps import scheduler
    try:
        minutes = max(10, min(120, int(_news_config('AliceUID_NewsPollMinutes', 20))))
    except (TypeError, ValueError):
        minutes = 20
    scheduler.add_job(
        news_poll_tick,
        'interval',
        args=(service_factory,),
        minutes=minutes,
        jitter=30,
        next_run_time=datetime.now(timezone.utc) + timedelta(seconds=15),
        id=POLL_JOB_ID,
        name='AliceUID官方公告20分钟轮询推送',
        replace_existing=True,
        max_instances=1,
        coalesce=True,
    )
