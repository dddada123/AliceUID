"""nk 信息：个人名片查询与渲染。"""
from __future__ import annotations
from ..nikke_commands import command_prefix
from ..nikke_ai import query as ai_query, summary as ai_summary, description as ai_description

import asyncio
from functools import wraps
import time

from gsuid_core.bot import Bot
from gsuid_core.logger import logger
from gsuid_core.models import Event
from gsuid_core.segment import MessageSegment
from gsuid_core.sv import SV

from ..nikke_api.client import NikkeApiError, NikkeLoginRequired
from ..nikke_api.parser import StaticData
from ..nikke_config.config import MAIN_PATH, AliceUIDConfig
from ..nikke_permissions.runtime import get_policy
from ..nikke_resource.service import get_resources
from ..nikke_user.models import AliceBind
from ..nikke_user.service import load_client
from ..nikke_user.auth_state import RELOGIN, is_login_error, unavailable_message
from ..nikke_user.service import binding_lock
from .builder import build_profile_context
from .draw import draw_profile

sv_profile = SV("妮姬个人信息", priority=3)

_cache: dict[str, tuple[float, dict]] = {}
_fetch_locks: dict[str, asyncio.Lock] = {}
_last_fetch: dict[str, float] = {}


def profile_errors(func):
    @wraps(func)
    async def guarded(bot, ev):
        try:
            return await func(bot, ev)
        except Exception as exc:
            logger.error(f"[AliceUID] 资料命令失败 command={func.__name__} error_type={type(exc).__name__}")
            from ..nikke_message.persona import send_reply
            await send_reply(bot, ev, "查询操作失败，请稍后重试。", at_sender=True)
    return guarded


def _account_key(bind) -> str:
    return f'{bind.game_id}:{bind.intl_open_id}:{bind.area_id}'


async def _clear_profile_cache(bind) -> None:
    # Wait for an in-flight fetch to publish before invalidating. Otherwise its
    # old result can refill the cache after the refresh command reports success.
    async with _fetch_locks.setdefault(_account_key(bind), asyncio.Lock()):
        _cache.pop(_cache_key(bind), None)


class ProfileCooldown(Exception):
    pass


async def _profile_data(client, bind) -> dict:
    from ..nikke_user.panel_refresh import ensure_profile
    return await ensure_profile(client, bind)


def _get_static() -> StaticData:
    return get_resources().load_static()


def _cache_key(bind: AliceBind) -> str:
    from ..nikke_community.runtime import binding_revision
    return f"{bind.game_id}:{bind.intl_open_id}:{bind.area_id}:{binding_revision(bind)}"


def _cache_ttl() -> int:
    try:
        return int(AliceUIDConfig.get_config("AliceUID_CacheTTL").data or 600)
    except Exception:
        return 600


async def _fetch(client) -> dict:
    basic = await client.get_basic_info()
    outpost = await client.get_outpost_info()
    chars = await client.get_characters()

    try:
        saved = await client.get_saved_role_info()
        from ..nikke_login.regions import saved_role_matches
        if not saved_role_matches(saved, client.region):
            saved = {}
    except NikkeLoginRequired:
        raise
    except NikkeApiError as exc:
        if exc.code in (401, 403, 429, 300001):
            raise
        saved = {}
    except Exception:  # Optional endpoint failure must not disclose response text.
        saved = {}

    try:
        player = await client.get_game_player_info()
        if str(player.get('area_id', '')) != str(client.region.area_id):
            player = {}
    except NikkeLoginRequired:
        raise
    except NikkeApiError as exc:
        if exc.code in (401, 403, 429, 300001):
            raise
        player = {}
    except Exception:
        player = {}

    return {"basic": basic, "outpost": outpost, "chars": chars, "saved": saved, "player": player}


async def send_profile_image(bot, ev, client, bind, data, *, policy=None, theme: str | None = None):
    from ..nikke_roster.commands import allowed
    policy = policy or get_policy()
    from ..nikke_character.service import character_queries
    epoch = character_queries._epochs.get(character_queries._account(bind), 0)
    if not await allowed(policy, ev):
        return False

    context = build_profile_context(
        data["basic"],
        data["outpost"],
        data["chars"],
        _get_static(),
        saved_role=data["saved"],
        player_info=data["player"],
        area_label=client.region.label,
    )
    from ..nikke_character.cache import panel_identity
    async def still_current():
        from ..nikke_user.panel_refresh import cached_profile
        current = await AliceBind.get_bind(ev.user_id, ev.bot_id)
        latest = cached_profile(bind)
        source_current = (not data.get('_checked_at') or
                          latest is not None and latest.get('_checked_at') == data['_checked_at'])
        return (current is not None and _cache_key(current) == _cache_key(bind)
                and source_current
                and epoch == character_queries._epochs.get(character_queries._account(bind), 0)
                and await allowed(policy, ev))
    context.update(_cache_scope=panel_identity(bind), _current=still_current)
    ai_summary("profile", context)
    png = await draw_profile(context, theme=theme)
    async with binding_lock(ev.user_id,ev.bot_id):
        current=await AliceBind.get_bind(ev.user_id,ev.bot_id)
        if (current is not None and _cache_key(current)==_cache_key(bind) and
                epoch == character_queries._epochs.get(character_queries._account(bind), 0) and
                await allowed(policy, ev) and await still_current()):
            from datetime import datetime
            from ..nikke_cdk.models import SHANGHAI
            from ..nikke_message.persona import send_reply
            stamp = data.get('_checked_at')
            is_group = bool(getattr(ev, 'group_id', None))
            if stamp:
                ts = datetime.fromtimestamp(stamp, SHANGHAI).strftime('%Y-%m-%d %H:%M:%S')
                caption = f'资料最近核对：{ts}（北京时间）{"；" if is_group else "。"}'
            else:
                caption = '图片显示所用资料快照，最新资料请手动刷新' + ('；' if is_group else '。')
            await send_reply(bot, ev, [MessageSegment.image(png), caption], at_sender=True, sep='')
            return True
    return False


def _parse_profile_args(text: str) -> tuple[bool, str | None, bool]:
    from ..nikke_render.theme import parse_theme_token
    refresh = False
    theme = None
    for tok in str(text or '').strip().split():
        if tok == '刷新':
            refresh = True
        else:
            parsed = parse_theme_token(tok)
            if parsed is not None and theme is None:
                theme = parsed
            else:
                return False, None, False
    return refresh, theme, True


@sv_profile.on_command(("信息", "名片", "个人资料"),
    to_ai=ai_description("""查询当前用户本人绑定的妮姬个人资料，复用插件缓存；不接受他人UID或账号。
    当用户询问我的指挥官等级、推图进度、同步等级时调用。
    Args:
        text: 无需参数，留空。例“查看我的妮姬资料”“我的同步等级是多少”。
    """), covers=['妮姬个人资料', 'NIKKE指挥官等级', '妮姬推图进度'],
    aliases=['妮姬·我的资料', '妮姬·我的同步等级'])
@ai_query(sv_profile, no_args=True)
@profile_errors
async def nikke_profile_cmd(bot: Bot, ev: Event):
    from ..nikke_message.persona import send_reply
    refresh, theme, valid = _parse_profile_args(ev.text or '')
    if not valid:
        await send_reply(bot, ev, f'用法：{command_prefix()}信息 [官方/亮色/暗色] [刷新] / {command_prefix()}刷新信息', at_sender=True)
        return
    if refresh:
        await nikke_profile_refresh_cmd(bot, ev, theme=theme)
        return
    if not await get_policy().query_allowed(ev.group_id):
        await send_reply(bot, ev, '本群未开放妮姬查询，请联系群管理员或 Bot 主。', at_sender=True)
        return
    client, bind = await load_client(ev.user_id, ev.bot_id)
    if client is None:
        await send_reply(bot, ev, unavailable_message(bind), at_sender=True)
        return

    try:
        data = await _profile_data(client, bind)
        await send_profile_image(bot, ev, client, bind, data, theme=theme)
    except ProfileCooldown:
        await send_reply(bot, ev, '资料刷新较频繁，请至少等待5秒后再查询。', at_sender=True)
    except NikkeLoginRequired:
        _cache.pop(_cache_key(bind), None)
        await send_reply(bot, ev, RELOGIN, at_sender=True)
    except NikkeApiError as exc:
        logger.warning(f"[AliceUID] {command_prefix()} 信息查询失败 code={exc.code}")
        await send_reply(bot, ev, RELOGIN if is_login_error(exc) else f"查询失败，请稍后重试（{exc.code}）。", at_sender=True)
    except Exception as exc:  # noqa: BLE001
        logger.error(f"[AliceUID] {command_prefix()} 信息异常 error_type={type(exc).__name__}")
        await send_reply(bot, ev, "查询失败，请稍后重试。", at_sender=True)
    finally:
        try:
            await client.close()
        except Exception as exc:
            logger.error(f"[AliceUID] 客户端关闭失败 error_type={type(exc).__name__}")


@sv_profile.on_fullmatch(('刷新信息', '信息刷新'))
@profile_errors
async def nikke_profile_refresh_cmd(bot: Bot, ev: Event, *, theme: str | None = None):
    from ..nikke_user.panel_refresh import ensure_profile
    from ..nikke_roster.commands import allowed
    from ..nikke_roster.service import RosterCooldown
    from ..nikke_message.persona import send_reply
    policy = get_policy()
    if not await allowed(policy, ev):
        await send_reply(bot, ev, '当前用户或群未开放妮姬查询，请联系管理员。', at_sender=True)
        return
    client, bind = await load_client(ev.user_id, ev.bot_id)
    if client is None:
        await send_reply(bot, ev, unavailable_message(bind), at_sender=True)
        return
    try:
        from ..nikke_message.persona import wait_profile_refresh
        await send_reply(bot, ev, wait_profile_refresh(), at_sender=True)
        data = await ensure_profile(client, bind, refresh=True)
        await send_profile_image(bot, ev, client, bind, data, policy=policy, theme=theme)
    except RosterCooldown as exc:
        await send_reply(bot, ev, str(exc), at_sender=True)
    except NikkeLoginRequired:
        await send_reply(bot, ev, RELOGIN, at_sender=True)
    except NikkeApiError as exc:
        await send_reply(bot, ev, RELOGIN if is_login_error(exc) else '资料刷新未完成，原缓存保留，请稍后重试。', at_sender=True)
    finally:
        await client.close()
