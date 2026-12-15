"""Experimental command: actor-only binding, bounded work, guarded delivery."""
import asyncio
import time
from dataclasses import replace, dataclass
from gsuid_core.sv import SV
from gsuid_core.logger import logger
from gsuid_core.segment import MessageSegment
from ..nikke_commands import command_prefix
from ..nikke_permissions.runtime import get_policy
from ..nikke_user.models import AliceBind
from ..nikke_user.service import load_client, binding_lock
from ..nikke_user.auth_state import unavailable_message, RELOGIN, is_login_error, expired, known_invalid, mark_invalid
from ..nikke_api.client import NikkeApiError, NikkeLoginRequired
from ..nikke_status.service import binding_key
from ..nikke_logs.store import record_failure, request_scope, event
from .service import SITE, SoloUnavailable, owned_account, capture
from .draw import draw_solo, get_solo_theme_mode
from ..nikke_render.theme import get_card_theme
from ..nikke_api.client import REGIONS, HMT_REGION
from .cache import get_cache, identity, style_key
from .selection import parse_selection
from .site import get_monitor, revision
from .service import SERVERS
from .errors import SoloTransient, RetryAborted
from .resilience import RetryBudget, RequestGate, IDLE_SECONDS
from .loading import BrowserRecovery
from .queue import browser_queue
from ..nikke_privacy.service import begin_recommendation, schedule_restore, get_service as privacy_service, LABELS, ITEM_LABELS, PrivacyError
from datetime import datetime
from zoneinfo import ZoneInfo

sv_solo = SV('妮姬个人突袭推荐（实验性）',pm=6,priority=3)
_requests = RequestGate()
_active = _requests.active
CACHE_CHECK_SECONDS = 5
DILDORO_FOOTER = f'详细计算：{SITE}'

async def allowed(ev):
    policy = get_policy()
    return policy.user_allowed(ev.user_id) and await policy.query_allowed(getattr(ev,'group_id',None))

def authenticated(bind):
    return bool(bind.cookie_enc) and not expired(bind) and not known_invalid(bind)

async def current(ev, bind):
    latest = await AliceBind.get_bind(ev.user_id,ev.bot_id)
    return latest is not None and binding_key(latest)==binding_key(bind) and await allowed(ev)

@dataclass
class RequestState:
    lease: object = None
    admission: object = None


async def _solo_command(bot,ev,state=None):
    state = state if state is not None else RequestState()
    if not await allowed(ev):
        return
    try:
        selection = parse_selection(ev.text)
    except ValueError:
        from ..nikke_message.persona import send_reply
        await send_reply(bot, ev, f'用法：{command_prefix()}个人突袭推荐[火/水/风/电/铁][刷新] [官方/亮色/暗色/随机]（不填属性默认跟随当期赛季）', at_sender=True)
        return
    refresh = selection.refresh
    refresh_command = f'{command_prefix()}个人突袭推荐{selection.suffix}刷新'
    theme = get_card_theme(selection.theme or get_solo_theme_mode())
    actor = (str(ev.user_id),str(ev.bot_id))
    retries = RetryBudget()
    recovery = BrowserRecovery()
    client = bind = reply = fallback = None
    cache_warning = ''
    async def enter_queue():
        if state.admission is not None:
            return
        async def queued(ahead):
            try:
                from ..nikke_message.persona import send_reply, solo_wait_text
                await send_reply(bot, ev, solo_wait_text(ahead), at_sender=True)
            except Exception as exc:
                record_failure('个人突袭', '排队或等待提示发送', exc)
                raise RetryAborted() from None
        admission = browser_queue.turn(queued)
        await admission.__aenter__()
        state.admission = admission
    async def retry_allowed():
        return (bind is not None and authenticated(bind) and await current(ev,bind)
                and (state.lease is None or privacy_service().valid(state.lease)))
    try:
        bind = await AliceBind.get_bind(*actor)
        if bind is None:
            reply = unavailable_message(bind)
        elif not authenticated(bind):
            reply = unavailable_message(bind)
        else:
            cache = get_cache()
            key = identity(bind,actor,selection.mode)
            try:
                cache.cleanup()
            except (OSError, ValueError) as exc:
                logger.warning(f'[AliceUID] solo cache cleanup error_type={type(exc).__name__}')
            latest = None
            image = None if refresh else cache.read(key)
            if image is None:
                await enter_queue()
            if selection.mode == 'default' and image is None:
                # Uncached work owns its FIFO position before preflight starts.
                try:
                    latest = await retries.run(lambda:get_monitor().inspect(selection.mode, SERVERS[int(bind.area_id)][0]),
                                               valid=retry_allowed, timeout=IDLE_SECONDS)
                except (SoloTransient,RetryAborted):
                    raise
                except Exception as exc:
                    record_failure('个人突袭', '赛季预检', exc)
                    # Do not label old results as current when the latest season is unknown.
                    raise SoloUnavailable('本次赛季检查未完成，未使用旧缓存。' + str(exc) if isinstance(exc, ValueError)
                                          else '本次赛季检查失败，请稍后重试；尚未确认是否已有本期排行。') from None
            unchecked_cache = False
            if image is not None:
                try:
                    if latest is None:
                        monitor = get_monitor()
                        inspect_fn = monitor.inspect_cached if hasattr(monitor, 'inspect_cached') else monitor.inspect
                        latest = await asyncio.wait_for(
                            retries.run(lambda: inspect_fn(selection.mode, SERVERS[int(bind.area_id)][0]),
                                        valid=retry_allowed, timeout=IDLE_SECONDS), timeout=CACHE_CHECK_SECONDS)
                    if not image.site or revision(latest) != revision(image.site) or (latest.get('active') is not False and time.time()-image.captured_at >= 21600):
                        fallback, image = image, None
                except RetryAborted:
                    raise
                except Exception as exc:
                    record_failure('个人突袭', '网站更新检查', exc)
                    unchecked_cache = True
            region = REGIONS.get(int(bind.area_id)) or (HMT_REGION if int(bind.area_id)==91 else None)
            if image is not None and region is not None:
                from .identity import prepare_identity
                decoration = await prepare_identity(bind=bind)
                if decoration:
                    image = replace(image, presentation=decoration)
                style = style_key(image,bind,theme)
                png = cache.card(key,image,style)
                if png is None:
                    png = await draw_solo(image,bind,region,theme=theme)
                    async with binding_lock(*actor):
                        if not await current(ev,bind) or not authenticated(bind):return
                        try:
                            cache.save(key,image,style,png)
                        except (OSError,ValueError) as exc:
                            logger.warning(f'[AliceUID] solo cache write error_type={type(exc).__name__}')
                from ..nikke_message.persona import solo_cache_reply
                stamp = datetime.fromtimestamp(image.captured_at,ZoneInfo('Asia/Shanghai')).strftime('%m-%d %H:%M')
                reply = [MessageSegment.image(png), solo_cache_reply(stamp, refresh_command, SITE, unchecked=unchecked_cache)]
            else:
                await enter_queue()
                previous_key = key
                client,bind = await load_client(*actor)
                if client is None:
                    reply = unavailable_message(bind)
                elif await current(ev,bind):
                    # A binding replacement during local loading must use its own cache identity.
                    key = identity(bind,actor,selection.mode)
                    if key != previous_key:
                        fallback = None
                    async def prepare():
                        account = await owned_account(client,bind)
                        async def opening(originals):
                            try:
                                from ..nikke_message.persona import send_reply, solo_privacy_text
                                if isinstance(originals, dict):
                                    parts = []
                                    for k, val in originals.items():
                                        name = ITEM_LABELS.get(k, k)
                                        state_txt = ('关闭' if val == 0 else '开启') if k == 'show_my_game_card' else LABELS.get(val, str(val))
                                        parts.append(f'{name}（{state_txt}）')
                                    desc = '、'.join(parts)
                                else:
                                    desc = LABELS.get(originals, str(originals))
                                await send_reply(bot, ev, solo_privacy_text(desc), at_sender=True)
                            except Exception as exc:
                                record_failure('个人突袭', '临时公开提示发送', exc)
                                raise RetryAborted() from None
                        async with binding_lock(*actor):
                            if not await current(ev,bind) or not authenticated(bind):return None
                            state.lease = await begin_recommendation(client,bind,account,opening,
                                register=lambda lease:setattr(state,'lease',lease))
                        if not await retry_allowed():return None
                        image = await retries.run(lambda:capture(account, mode=selection.mode, recovery=recovery),
                                                  valid=retry_allowed)
                        from .identity import prepare_identity
                        image = replace(image, presentation=await prepare_identity(account, bind))
                        try:
                            await get_monitor().record(image, SERVERS[int(bind.area_id)][0])
                        except (OSError, ValueError) as exc:
                            record_failure('个人突袭', '网站快照保存', exc)
                        if not await retry_allowed():return None
                        png = await draw_solo(image,bind,client.region,theme=theme)
                        if not await retry_allowed():return None
                        style = style_key(image,bind,theme)
                        async with binding_lock(*actor):
                            if not await retry_allowed():return None
                            try:
                                cache.save(key,image,style,png)
                            except (OSError,ValueError) as exc:
                                logger.warning(f'[AliceUID] solo cache write error_type={type(exc).__name__}')
                                return [MessageSegment.image(png), f'计算成功，但本地缓存保存失败。\n{DILDORO_FOOTER}']
                        from ..nikke_message.persona import solo_fresh_reply
                        return [MessageSegment.image(png), solo_fresh_reply(refresh_command, SITE)]
                    reply = await asyncio.wait_for(prepare(),timeout=720)
    except NikkeLoginRequired:
        if bind is not None:mark_invalid(bind,401)
        reply = RELOGIN
    except RetryAborted:
        return
    except SoloTransient as exc:
        from ..nikke_message.persona import solo_error_reply
        reply = solo_error_reply('transient', SITE, stage=exc.stage or '')
    except (SoloUnavailable, PrivacyError) as exc:
        reply = str(exc)
    except NikkeApiError as exc:
        record_failure('个人突袭', '本人资料读取', exc)
        if bind is not None and is_login_error(exc):mark_invalid(bind,exc.code)
        reply = RELOGIN if is_login_error(exc) else '本人账号资料查询失败，请稍后重试。'
    except asyncio.TimeoutError as exc:
        record_failure('个人突袭', '总等待', exc)
        from ..nikke_message.persona import solo_error_reply
        reply = solo_error_reply('timeout', SITE)
    except Exception as exc:
        record_failure('个人突袭', '命令执行', exc)
        logger.warning(f'[AliceUID] solo experimental error_type={type(exc).__name__}')
        from ..nikke_message.persona import solo_error_reply
        reply = solo_error_reply('error', SITE)
    finally:
        if client is not None:
            try:
                await client.close()
            except Exception as exc:
                record_failure('个人突袭','连接关闭',exc)
    if fallback is not None and reply is not None and not isinstance(reply,list) and bind is not None and authenticated(bind) and await current(ev,bind):
        try:
            # Only automatic updates may fall back; explicit refresh never reads old data.
            if latest is not None:
                fallback = replace(fallback, site={**fallback.site, 'current_raid': latest.get('current_raid'), 'active': latest.get('active'), '_listing': latest.get('_listing', {})})
            png = await draw_solo(fallback,bind,REGIONS.get(int(bind.area_id)) or HMT_REGION,theme=theme)
            from ..nikke_message.persona import solo_fallback_reply
            stamp = datetime.fromtimestamp(fallback.captured_at,ZoneInfo('Asia/Shanghai')).strftime('%m-%d %H:%M')
            reply = [MessageSegment.image(png), solo_fallback_reply(stamp, str(reply), refresh_command, SITE)]
        except Exception as exc:
            record_failure('个人突袭','旧结果重绘',exc)
    if reply is not None and state.lease is not None:
        from ..nikke_message.persona import solo_privacy_restore_note
        note = '\n' + solo_privacy_restore_note(command_prefix())
        if isinstance(reply,list):
            reply.append(note)
        else:
            reply += note
    if reply is not None and await allowed(ev):
        from ..nikke_message.persona import send_reply
        if bind is None:
            await send_reply(bot, ev, reply, at_sender=True)
        else:
            async with binding_lock(*actor):
                if await current(ev,bind):
                    if isinstance(reply,list) and not authenticated(bind):reply = unavailable_message(bind)
                    await send_reply(bot, ev, reply, at_sender=True)


@sv_solo.on_command(('个人突袭推荐', '单人突袭推荐'))
async def solo_command(bot,ev):
    if not await allowed(ev):
        return
    actor = _requests.enter(ev)
    if actor is None:
        return
    state = RequestState()
    try:
        with request_scope('个人突袭'):
            await _solo_command(bot,ev,state)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        record_failure('个人突袭','最终处理或发送',exc)
    finally:
        try:
            if state.lease is not None:
                schedule_restore(state.lease)
        finally:
            try:
                if state.admission is not None:
                    await state.admission.__aexit__(None,None,None)
            finally:
                _requests.leave(actor)
