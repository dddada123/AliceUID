"""Group subscription management and official announcement query commands."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import re
import time

from gsuid_core.sv import SV

from ..nikke_commands import command_prefix
from ..nikke_commands.selection import dispatch_selection, register_selection
from ..nikke_user.service import is_master
from .classifier import CATEGORY_LABELS, format_scope_label, parse_subscription_scope
from .service import display_title, get_news_service

sv_news = SV('妮姬官方公告', pm=6, priority=3)
_BJ_TZ = timezone(timedelta(hours=8))
_LAST_MANUAL_REFRESH = 0.0
SELECTION_TTL_SECONDS = 120


def _can_manage_subscription(ev) -> bool:
    return getattr(ev, 'user_pm', 6) <= 3 or is_master(getattr(ev, 'user_id', ''))


async def _send_news_delivery(bot, ev, post, service) -> None:
    from gsuid_core.segment import MessageSegment
    from ..nikke_message import send_with_forward
    delivery = await service.build_delivery(post)
    payload = [
        m if isinstance(m, str) else MessageSegment.image(m)
        for m in delivery.forward_messages()
    ]
    await send_with_forward(
        bot,
        ev,
        payload,
        config_key='AliceUID_NewsForward',
        title=f'[AliceUID·官方公告] {delivery.title}',
        at_sender=False,
        preserve_order=True,
    )


@sv_news.on_command('订阅公告', block=True)
async def subscribe_news_cmd(bot, ev):
    group_id = getattr(ev, 'group_id', None)
    if not group_id:
        await bot.send('公告订阅仅支持在群聊中使用。')
        return
    if not _can_manage_subscription(ev):
        await bot.send('仅群主、群管理员或Bot主可以管理本群公告订阅。')
        return
    from ..nikke_config.config import AliceUIDConfig
    default_scope = str(AliceUIDConfig.get_config('AliceUID_NewsDefaultScope').data or '全部公告')
    scope = parse_subscription_scope(getattr(ev, 'text', ''), default_scope=default_scope)
    service = get_news_service()
    sub = service.store.set_subscription(
        bot_id=str(getattr(ev, 'bot_id', '') or ''),
        bot_self_id=str(getattr(ev, 'bot_self_id', '') or ''),
        ws_bot_id=str(getattr(ev, 'WS_BOT_ID', '') or getattr(ev, 'bot_id', '') or ''),
        group_id=str(group_id),
        enabled=True,
        categories=scope,
        updated_by=str(getattr(ev, 'user_id', '') or ''),
    )
    await bot.send(f'已为本群开启 NIKKE 官方公告推送（范围：{format_scope_label(sub.categories)}）。', at_sender=False)


@sv_news.on_command('取消订阅公告', block=True)
async def unsubscribe_news_cmd(bot, ev):
    group_id = getattr(ev, 'group_id', None)
    if not group_id:
        await bot.send('公告订阅仅支持在群聊中使用。')
        return
    if not _can_manage_subscription(ev):
        await bot.send('仅群主、群管理员或Bot主可以管理本群公告订阅。')
        return
    service = get_news_service()
    service.store.set_subscription(
        bot_id=str(getattr(ev, 'bot_id', '') or ''),
        bot_self_id=str(getattr(ev, 'bot_self_id', '') or ''),
        ws_bot_id=str(getattr(ev, 'WS_BOT_ID', '') or getattr(ev, 'bot_id', '') or ''),
        group_id=str(group_id),
        enabled=False,
        categories=('all',),
        updated_by=str(getattr(ev, 'user_id', '') or ''),
    )
    await bot.send('已关闭本群 NIKKE 官方公告自动推送。', at_sender=False)


@sv_news.on_command('公告订阅状态', block=True)
async def news_status_cmd(bot, ev):
    service = get_news_service()
    total = service.store.count_posts()
    last_ts = int(service.store.get_meta('last_poll_at', '0') or 0)
    last_str = datetime.fromtimestamp(last_ts, _BJ_TZ).strftime('%Y-%m-%d %H:%M') if last_ts else '尚未轮询'
    group_id = getattr(ev, 'group_id', None)
    if not group_id:
        await bot.send(f'[AliceUID·官方公告状态]\n• 收录公告：{total} 篇\n• 最近轮询：{last_str}', at_sender=False)
        return
    sub = service.store.get_subscription(
        bot_id=str(getattr(ev, 'bot_id', '') or ''),
        bot_self_id=str(getattr(ev, 'bot_self_id', '') or ''),
        group_id=str(group_id),
    )
    state = f'已开启（{format_scope_label(sub.categories)}）' if (sub and sub.enabled) else '未订阅'
    await bot.send(
        f'[AliceUID·本群公告订阅状态]\n• 订阅状态：{state}\n• 收录公告：{total} 篇\n• 最近轮询：{last_str}',
        at_sender=False,
    )


@sv_news.on_command('刷新公告', block=True)
async def refresh_news_cmd(bot, ev):
    global _LAST_MANUAL_REFRESH
    if getattr(ev, 'user_pm', 6) != 0 and not is_master(ev.user_id):
        await bot.send('仅Bot主可以手动刷新官方公告。')
        return
    now = time.monotonic()
    if now - _LAST_MANUAL_REFRESH < 60:
        await bot.send(f'官方公告刚刷新过，请 {int(60 - (now - _LAST_MANUAL_REFRESH))} 秒后再试。')
        return
    _LAST_MANUAL_REFRESH = now
    service = get_news_service()
    fresh = await service.sync_latest()
    await bot.send(f'官方公告刷新完成：新增 {len(fresh)} 篇，当前共收录 {service.store.count_posts()} 篇。', at_sender=False)


def _use_news_forward_list(ev) -> bool:
    try:
        from ..nikke_config.config import AliceUIDConfig
        if not bool(AliceUIDConfig.get_config('AliceUID_NewsForward').data):
            return False
    except Exception:
        return True
    if getattr(ev, 'bot_id', '') == 'onebot' and not getattr(ev, 'group_id', None):
        return False
    return True


def _format_news_list_chunks(posts, raw: str, *, dual_bubble: bool) -> list[str]:
    prefix = command_prefix()
    header = f'[AliceUID·NIKKE官方公告]（120秒内发送 {prefix}公告1~{len(posts)} 查看详情）'
    if raw:
        header = f'[AliceUID·NIKKE官方公告] 关键词「{raw}」（120秒内发送 {prefix}公告1~{len(posts)} 查看详情）'
    lines = []
    for i, p in enumerate(posts, 1):
        cat_label = CATEGORY_LABELS.get(p.category, '其他')
        dt = datetime.fromtimestamp(p.created_on, _BJ_TZ).strftime('%m-%d') if p.created_on else '--'
        lines.append(f'{i}. [{cat_label}] {display_title(p)}（{dt}）')
    if not dual_bubble or len(lines) <= 10:
        return [header + '\n' + '\n'.join(lines)]
    mid = (len(lines) + 1) // 2
    return [header + '\n' + '\n'.join(lines[:mid]), '\n'.join(lines[mid:])]


@sv_news.on_command('公告', block=True)
async def query_news_cmd(bot, ev):
    raw = str(getattr(ev, 'text', '') or '').strip()
    service = get_news_service()
    if service.store.count_posts() == 0:
        try:
            await service.sync_latest()
        except Exception:
            pass

    if re.fullmatch(r'\d{1,2}', raw):
        if await dispatch_selection(bot, ev, int(raw)):
            return

    forward_mode = _use_news_forward_list(ev)
    limit = 20 if forward_mode else 10
    posts = service.query(raw, limit=limit)
    if not posts:
        await bot.send(f'未找到匹配「{raw}」的官方公告；可发送 {command_prefix()}公告 查看最新公告。', at_sender=False)
        return

    if len(posts) == 1 and raw:
        await _send_news_delivery(bot, ev, posts[0], service)
        return

    async def _pick(b, e, idx: int):
        if 1 <= idx <= len(posts):
            await _send_news_delivery(b, e, posts[idx - 1], service)

    register_selection(ev, _pick, ttl=SELECTION_TTL_SECONDS)
    chunks = _format_news_list_chunks(posts, raw, dual_bubble=forward_mode)
    from ..nikke_message import send_with_forward
    await send_with_forward(
        bot,
        ev,
        chunks,
        config_key='AliceUID_NewsForward',
        title='[AliceUID·NIKKE官方公告]',
        at_sender=False,
        preserve_order=True,
    )
