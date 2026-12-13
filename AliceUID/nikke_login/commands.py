"""账号相关命令：登录、解绑、导入 Cookie、查看绑定。"""
from __future__ import annotations
from ..nikke_commands import command_prefix

import asyncio
import hashlib
from functools import wraps
from io import BytesIO

from gsuid_core.bot import Bot
from gsuid_core.config import core_config
from gsuid_core.logger import logger
from gsuid_core.models import Event
from gsuid_core.segment import MessageSegment
from gsuid_core.sv import SV

from ..nikke_api.auth import credentials_from_cookie
from ..nikke_api.client import NikkeClient, REGIONS
from ..nikke_config.config import AliceUIDConfig
from ..nikke_user.models import AliceBind
from ..nikke_user.service import BindingPersistenceError, bind_summary, is_master, save_login, set_public
from . import session as _session_mod
from .session import sessions


def _pair_code_text(sess) -> str:
    raw = str(getattr(sess, "pair_code", "") or "")
    fn = getattr(_session_mod, "format_pair_code", None)
    if callable(fn):
        return fn(raw)
    return f"{raw[:4]}-{raw[4:]}" if len(raw) == 8 else ""
from .expiry import expiry_notice
from .transport import external_base, require_https, LoginAddressError
from .regions import REGION_ALIASES, REGION_HELP, selected_role

sv_account = SV("妮姬账号", pm=6, priority=4)
sv_account_admin = SV("妮姬账号管理", pm=0, priority=4)


async def _login_reply(bot, ev, text):
    try:
        from ..nikke_message.persona import send_reply
    except (ImportError, KeyError):
        return await bot.send(text, at_sender=True)
    return await send_reply(bot, ev, text, at_sender=True)


def account_errors(func):
    @wraps(func)
    async def guarded(bot, ev):
        async def reply(msg):
            try:
                from ..nikke_message.persona import send_reply
            except (ImportError, KeyError):
                return await bot.send(msg, at_sender=True)
            return await send_reply(bot, ev, msg, at_sender=True)
        try:
            return await func(bot, ev)
        except LoginAddressError as exc:
            await reply(str(exc))
        except Exception as exc:
            logger.error(f"[AliceUID] 账号命令失败 command={func.__name__} error_type={type(exc).__name__}")
            await reply("账号操作失败，未确认完成，请稍后重试并请管理员检查日志。")
    return guarded


def get_base_url() -> str:
    return external_base(AliceUIDConfig.get_config("AliceUID_LoginUrl").data,
                         str(core_config.get_config("HOST") or "127.0.0.1"),
                         str(core_config.get_config("PORT") or "8765"), secure=require_https())


def _make_qr_png(url: str) -> bytes | None:
    try:
        import qrcode

        img = qrcode.make(url)
        buf = BytesIO()
        img.save(buf, format="PNG")
        return buf.getvalue()
    except Exception as exc:  # noqa: BLE001
        logger.warning(f"[AliceUID] 生成二维码失败 error_type={type(exc).__name__}")
        return None


@sv_account.on_command(("登录", "登陆", "绑定账号"))
@account_errors
async def nikke_login_cmd(bot: Bot, ev: Event):
    area_id = REGION_ALIASES.get((ev.text or "").strip())
    if area_id is None:
        await _login_reply(bot, ev, REGION_HELP)
        return
    bind = await AliceBind.get_bind(ev.user_id, ev.bot_id)
    if bind:
        await _login_reply(
            bot, ev,
            f"你已经绑定过「{bind.nickname or '未知'}」。\n更新Cookie请发 {command_prefix()}重新登录；如需换号，先发 {command_prefix()} 解绑。",
        )
        return

    active = sessions.active(ev.user_id, ev.bot_id)
    if active is not None:
        url = f"{get_base_url()}/nikke/i/{active.token}"
        await _send_login_link(bot,
            f"[AliceUID·账号绑定]\n已有「{REGIONS[active.area_id].label}」登录正在处理，请继续原链接完成验证：\n{url}\n"
            "本次未更换区服；完成或超时后再重新选择。",
            url, pair_code=_pair_code_text(active), ev=ev,
        )
        return
    base_url = get_base_url()
    ttl = int(AliceUIDConfig.get_config("AliceUID_LoginTTL").data or 600)
    session = sessions.create(ev.user_id, ev.bot_id, ev.group_id, area_id=area_id, ttl=ttl)
    session.completion_target = (bot, ev)
    session.mode = "cookie" if AliceUIDConfig.get_config("AliceUID_LoginMode").data == "cookie" else "password"
    url = f"{base_url}/nikke/i/{session.token}"
    pair_code = _pair_code_text(session)
    text = (
        f"[AliceUID·账号绑定]\n区服：{REGIONS[area_id].label}\n"
        f"请在{ttl // 60}分钟内打开下一条链接，登录账号或导入Cookie。\n"
        f"{url}\n\n"
        "已安装 AliceUID 浏览器助手并记住本 Bot 后，可直接复制下方短匹配码快速验证。\n"
        "仅绑定所选区服，不自动换区。\n"
        "登录后加密保存Cookie，请勿在聊天中发送密码。\n"
        "链接与短匹配码仅供本人使用，请勿转发；请不要使用其他人的链接。\n"
        "如有拼图验证，按页面提示完成。\n" + expiry_notice()
    )

    await _send_login_link(bot, text, url, pair_code=pair_code, ev=ev)
    asyncio.create_task(_notify_login(bot, ev, session.token))


@sv_account.on_fullmatch(("重新登录", "重新登陆"))
@account_errors
async def nikke_relogin_cmd(bot: Bot, ev: Event):
    bind = await AliceBind.get_bind(ev.user_id, ev.bot_id)
    if bind is None:
        await _login_reply(bot, ev, f"还没有绑定账号，请先发送 {command_prefix()}登录 选择区服。")
        return
    if bind.area_id not in REGIONS:
        await _login_reply(bot, ev, "原绑定区服暂不支持网页登录，请联系Bot主检查绑定。")
        return
    active = sessions.active(ev.user_id, ev.bot_id)
    if active is not None:
        url = f"{get_base_url()}/nikke/i/{active.token}"
        await _send_login_link(
            bot, f"已有登录正在处理，请继续原链接：\n{url}",
            url, pair_code=_pair_code_text(active), ev=ev,
        )
        return
    base_url = get_base_url()
    ttl = int(AliceUIDConfig.get_config("AliceUID_LoginTTL").data or 600)
    session = sessions.create(ev.user_id, ev.bot_id, ev.group_id, area_id=bind.area_id, ttl=ttl)
    session.replace_revision = hashlib.sha256(bind.cookie_enc.encode()).hexdigest()
    session.completion_target = (bot, ev)
    session.mode = "cookie" if AliceUIDConfig.get_config("AliceUID_LoginMode").data == "cookie" else "password"
    url = f"{base_url}/nikke/i/{session.token}"
    pair_code = _pair_code_text(session)
    method = "导入新Cookie" if AliceUIDConfig.get_config("AliceUID_LoginMode").data == "cookie" else "登录原blablalink账号或导入其Cookie"
    text = (f"[AliceUID·重新登录]\n区服：{REGIONS[bind.area_id].label}\n请在{ttl // 60}分钟内打开链接，{method}：\n{url}\n"
            "已安装 AliceUID 浏览器助手并记住本 Bot 后，也可直接复制下方短匹配码一键更新。\n"
            "仅更新本人同账号同区服的Cookie；失败保留原绑定。链接与短匹配码仅供本人使用，请勿转发。\n"
            "同号更新后将自动尝试延续已开启的自动签到与自动兑换码；收菜提醒需按需重新开启，每日预算不会重置。")
    await _send_login_link(bot, text, url, pair_code=pair_code, ev=ev)
    asyncio.create_task(_notify_login(bot, ev, session.token))


async def _send_login_link(bot, text, url, *, pair_code="", ev=None):
    from ..nikke_message import send_with_forward
    qr_enabled = bool(AliceUIDConfig.get_config("AliceUID_LoginQRCode").data)
    qr_png = _make_qr_png(url) if qr_enabled else None
    # URL & pair code are independent nodes for QQ Select All/Copy; no duplicate embedded URL.
    explanation = "\n".join(line.strip() for line in text.replace(url, "").splitlines() if line.strip())
    content = [MessageSegment.text(explanation), MessageSegment.text(url)]
    if pair_code:
        content.append(MessageSegment.text(pair_code))
    if qr_png:
        content.append(MessageSegment.image(qr_png))
    content.append(MessageSegment.text(
        '登录方式指引（最推荐方式一：与本地浏览器共享登录态，更持久）\n\n'
        '【方式一：安装 AliceUID 浏览器助手（推荐 · 自动提取免手动复制）】\n'
        '1. 打开上方登录链接，切到“导入Cookie”，点击“安装AliceUID浏览器助手”下载并按弹窗步骤安装（支持电脑版 Chrome / Edge）。\n'
        '2. 打开 https://www.blablalink.com/ 登录自己的账号后，点击浏览器右上角助手图标。\n'
        '3. 助手会自动识别已打开的登录页（也可直接粘贴上方专属链接；记住本 Bot 后可仅贴上方短匹配码），核对目标后点确认即可一步完成绑定。\n\n'
        '【方式二：网页账号密码登录（免装扩展 · 手机端适用）】\n'
        '1. 直接打开上方登录链接，默认即为“账号密码”模式，无需安装任何浏览器扩展。\n'
        '2. 输入 Blablalink 邮箱与密码并按页面提示完成拼图/点选验证即可绑定。\n\n'
        '【方式三：通用兜底 · Get cookies.txt Clean（已装过可直接用）】\n'
        '1. 安装 Get cookies.txt Clean：\n'
        'https://chromewebstore.google.com/detail/get-cookiestxt-clean/ahmnmhfbokciafffnknlekllgcnafnie\n'
        '2. 安装后打开 https://www.blablalink.com/ 并登录自己的账号。\n'
        '3. 点击浏览器中的扩展，复制当前站点Cookie，或导出cookies.txt。\n'
        '4. 回到上方Bot登录链接，选择“导入Cookie”，粘贴或选择导出的文件。\n\n'
        '安全提示：账号密码与 Cookie 请只在登录网页或浏览器助手中录入，不要发到群里。'))
    return await send_with_forward(bot, ev, content,
                                   config_key='AliceUID_LoginForward')

def _login_guidance():
    return (f"发送 {command_prefix()}帮助 查看具体命令。\n"
            f"推荐发送 {command_prefix()}开启全量签到，每日自动领取 Blablalink 社区金币。")


async def _notify_login(bot: Bot, ev: Event, token: str):
    """失败按尝试去重，继续等待同一有效链接的后续成功。"""
    failed_generation = None
    while True:
        await asyncio.sleep(2)
        session = sessions.get(token)
        if not session:
            return
        if session.status == "success":
            recovery_line = ""
            if session.replace_revision:
                try:
                    from ..nikke_community.runtime import login_recovery_notice
                    notice = await login_recovery_notice(ev.user_id, ev.bot_id)
                    if notice:
                        recovery_line = f"\n自动化状态：{notice}"
                except Exception:
                    pass
            text = (
                f"[AliceUID·账号绑定]\n{'重新登录' if session.replace_revision else '绑定'}成功：{session.nickname or '未知'}（{session.area_label}）\n"
                f"回到聊天窗口发送 {command_prefix()}我的账号 查看绑定与自动化状态。\n"
                + _login_guidance() + recovery_line + "\n"
                "正在后台准备本人资料、角色练度与皮肤缓存，完成后自动发送最新信息卡。"
            )
        elif session.status == "failed" and failed_generation != session.generation:
            failed_generation = session.generation
            text = (f"[AliceUID·账号绑定]\n{'重新登录' if session.replace_revision else '绑定'}失败：{session.error or '未知错误'}\n"
                    "若链接仍有效，可在原页面重试；成功后会再次通知。")
        else:
            continue
        completed = session.status == "success"
        try:
            from ..nikke_message.persona import send_reply
            await send_reply(bot, ev, text, at_sender=True)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            # Ambiguous send receipts are not replayed; a failed notice must
            # not kill observation of a later successful login.
            logger.warning(f"[AliceUID] 登录结果通知未确认 error_type={type(exc).__name__}")
        finally:
            if completed:
                session.notification_ready.set()
        if completed:
            return


@sv_account.on_fullmatch(("解绑", "删除绑定"))
@account_errors
async def nikke_unbind_cmd(bot: Bot, ev: Event):
    async def reply(msg):
        try:
            from ..nikke_message.persona import send_reply
        except (ImportError, KeyError):
            return await bot.send(msg, at_sender=True)
        return await send_reply(bot, ev, msg, at_sender=True)
    try:
        bind = await AliceBind.get_bind(ev.user_id, ev.bot_id)
        if not bind:
            await reply(f"你还没有绑定登录账号。如只登记了UID，请发送 {command_prefix()}解绑UID 清除登记。")
            return
        result = await AliceBind.delete_bind(ev.user_id, ev.bot_id)
        if result != 0:
            raise RuntimeError("绑定删除返回失败")
    except Exception as exc:  # noqa: BLE001
        # Exception messages / model repr may contain cookies. Log the stage
        # and exception type only, never account data or database parameters.
        logger.error(f"[AliceUID] 解绑失败 stage=delete_bind error_type={type(exc).__name__}")
        await reply("解绑失败，本地绑定删除未确认，请稍后重试并请管理员检查日志。")
        return
    sessions.clear_owner(ev.user_id, ev.bot_id)
    from ..nikke_user.panel_refresh import cancel_prefetch
    cancel_prefetch(bind)
    cache_notice = ''
    try:
        from ..nikke_character.service import character_queries
        from ..nikke_character.cache import panel_identity
        character_queries.invalidate(bind)
        panel_store = character_queries.store()
        if panel_store is not None:
            panel_store.purge(panel_identity(bind))
        from ..nikke_roster.service import revoke_cached_binding
        revoke_cached_binding(bind, ev.user_id, ev.bot_id)
    except Exception as exc:
        logger.error(f'[AliceUID] 登录绑定已解除但卡片缓存清理未确认 error_type={type(exc).__name__}')
        cache_notice = '\n登录绑定已解除；卡片缓存清理未确认，请管理员检查日志。'
    # Solo results must also be erased if another card cache cleanup failed.
    try:
        from ..nikke_render.cache import revoke_cards
        revoke_cards(bind)
    except Exception as exc:
        logger.error(f'[AliceUID] 解绑后信息图缓存清理需复核 error_type={type(exc).__name__}')
        cache_notice += '\n登录绑定已解除；信息图缓存清理需管理员复核。'
    try:
        from ..nikke_solo.cache import invalidate_binding
        invalidate_binding(bind)
    except Exception as exc:
        logger.error(f'[AliceUID] 登录绑定已解除但突袭缓存清理未确认 error_type={type(exc).__name__}')
        cache_notice += '\n登录绑定已解除；个人突袭缓存清理未确认，请管理员检查日志。'
    try:
        from ..nikke_message.persona import send_reply, titled
    except (ImportError, KeyError):
        await bot.send(f"[AliceUID·账号绑定]\n已解绑「{bind.nickname or '未知'}」，本地 Cookie 已删除。" + cache_notice, at_sender=True)
        return
    await send_reply(bot, ev, titled('账号绑定', f"已解绑「{bind.nickname or '未知'}」，本地 Cookie 已删除。" + cache_notice), at_sender=True)


@sv_account.on_fullmatch(("我的账号", "账号信息", "我的状态", "账号状态"))
@account_errors
async def nikke_account_cmd(bot: Bot, ev: Event):
    from ..nikke_message.persona import send_reply, titled
    from ..nikke_user.service import account_status_summary
    bind = await AliceBind.get_bind(ev.user_id, ev.bot_id)
    if not bind:
        await send_reply(bot, ev, f"还没有绑定登录账号。UID登记请发送 {command_prefix()}我的UID 查看；本人练度查询需先发送 {command_prefix()}登录 选择区服。", at_sender=True)
        return
    await send_reply(bot, ev, titled('账号状态', account_status_summary(bind, ev)), at_sender=True)


@sv_account.on_command(("导入cookie", "导入Cookie", "绑定cookie"))
@account_errors
async def nikke_cookie_cmd(bot: Bot, ev: Event):
    """高级用法：直接粘贴 Cookie。仅私聊，避免在群里泄露。"""
    if ev.group_id:
        await _login_reply(bot, ev, "Cookie 含账号凭证，请私聊我发送。")
        return
    if await AliceBind.get_bind(ev.user_id, ev.bot_id):
        await _login_reply(bot, ev, f"已有绑定，请先 {command_prefix()}解绑；不会自动覆盖。")
        return
    area_text, _, cookie = (ev.text or "").strip().partition(" ")
    area_id = REGION_ALIASES.get(area_text)
    if area_id is None:
        await _login_reply(bot, ev, f"请显式选择区服，例如：{command_prefix()}导入cookie 日服 game_openid=...; game_token=...; ...\n" + REGION_HELP)
        return
    if not cookie:
        await _login_reply(bot, ev, f"用法：{command_prefix()}导入cookie 日服 game_openid=...; game_token=...; ...")
        return
    try:
        cred = credentials_from_cookie(cookie, 0)
    except ValueError as exc:
        await _login_reply(bot, ev, str(exc))
        return
    if cred is None:
        await _login_reply(bot, ev, "Cookie 里缺少 game_openid / game_token。")
        return

    try:
        async with NikkeClient(cred, REGIONS[area_id]) as client:
            if not await client.check_login():
                await _login_reply(bot, ev, "Cookie 无效或已过期。")
                return
        region, role = await selected_role(cred, area_id)
        if await AliceBind.get_bind(ev.user_id, ev.bot_id):
            await _login_reply(bot, ev, "已有绑定，已停止覆盖；换号请先解绑。")
            return
        await save_login(
            ev.user_id,
            ev.bot_id,
            ev.group_id,
            openid=cred.openid,
            area_id=region.area_id,
            game_id=cred.game_id,
            cookie=cred.cookie,
            nickname=role.get("role_name") or "",
            uid=str(role.get("role_id") or ""),
            expire_at=cred.expire_at,
        )
        await _login_reply(
            bot, ev,
            f"绑定成功：{role.get('role_name') or '未知'}（{region.label}）\n"
            + _login_guidance() + "\n"
            + "正在后台准备本人资料、角色练度与皮肤缓存。\n"
            "提醒：这条消息里的 Cookie 请自行撤回。",
        )
    except BindingPersistenceError:
        await _login_reply(bot, ev, f"绑定保存未确认，请发送 {command_prefix()}我的账号 检查后重试。")
    except ValueError as exc:
        await _login_reply(bot, ev, str(exc))
    except Exception:  # noqa: BLE001
        logger.warning("[AliceUID] 导入 Cookie 失败（详情已省略以保护凭证）")
        await _login_reply(bot, ev, "Cookie 校验失败，请重新从浏览器复制。")


@sv_account.on_fullmatch(("公开", "公开账号"))
@account_errors
async def nikke_public_cmd(bot: Bot, ev: Event):
    if not await set_public(ev.user_id, ev.bot_id, True):
        await _login_reply(bot, ev, "还没有绑定账号。")
        return
    await _login_reply(bot, ev, "已开启插件本地排行预留标记；群排行尚未开放，不修改官网隐私。官网妮姬资料请用妮姬公开命令。")


@sv_account.on_fullmatch(("隐藏", "隐藏账号"))
@account_errors
async def nikke_private_cmd(bot: Bot, ev: Event):
    if not await set_public(ev.user_id, ev.bot_id, False):
        await _login_reply(bot, ev, "还没有绑定账号。")
        return
    await _login_reply(bot, ev, "已关闭插件本地排行预留标记，不修改官网隐私。官网妮姬资料请用妮姬隐藏命令。")


def _account_admin(ev):
    return getattr(ev, 'user_pm', None) == 0 or is_master(ev.user_id)


def _masked_qq(value):
    number = str(value or '').strip()
    if not number.isascii() or not number.isdecimal() or len(number) <= 4:
        return '****'
    return number[:2] + '****' + number[-2:]


class _AccountListDelivery:
    """Recheck administrator access before forward and every plain fallback page."""
    def __init__(self, bot, ev):
        self.original, self.ev = bot, ev

    def __getattr__(self, name):
        return getattr(self.original, name)

    async def send(self, message, **kwargs):
        if not _account_admin(self.ev):
            return False
        if isinstance(message, list) and all(isinstance(page, str) for page in message):
            result = None
            for page in message:
                if not _account_admin(self.ev):
                    return False
                result = await self.original.send(page, **kwargs)
                if result is False:
                    return False
            return result
        return await self.original.send(message, **kwargs)


def _account_list_pages(binds, *, masked):
    from ..nikke_message import display_name
    # One account per owner/adapter is the model's binding contract.
    unique = {}
    for bind in binds:
        key = str(getattr(bind, 'user_id', '')), str(getattr(bind, 'bot_id', ''))
        unique.setdefault(key, bind)
    ordered = sorted(unique.values(), key=lambda row:(str(row.user_id), str(getattr(row, 'bot_id', ''))))
    groups = set()
    for bind in binds:
        groups.update((str(getattr(bind, 'bot_id', '')), group)
                      for group in str(getattr(bind, 'group_id', '') or '').split('_') if group)
    summary = f'[AliceUID·账号列表]\n当前绑定覆盖 {len(groups)} 个群组，共 {len(ordered)} 个账号。'
    if masked:
        summary += '\nQQ号仅保留前后两位。'
    lines = []
    for index, bind in enumerate(ordered, 1):
        qq = _masked_qq(bind.user_id) if masked else str(bind.user_id)
        nickname = display_name(getattr(bind, 'nickname', ''), '未知')[:60]
        if masked:
            import re
            nickname = re.sub(r'\d{5,}', lambda match:_masked_qq(match.group()), nickname)
        region = REGIONS.get(getattr(bind, 'area_id', 0))
        area = region.label if region is not None else ('港澳台服' if getattr(bind, 'area_id', 0) == 91 else '未知区服')
        lines.append(f'{index:04d}  {qq}  {nickname}  {area}  '
                     f'{"公开" if getattr(bind, "is_public", False) else "私密"}'
                     f'{"  ★主账号" if getattr(bind, "is_master", False) else ""}')
    pages = ['\n'.join(lines[start:start+20]) for start in range(0, len(lines), 20)] or ['暂无绑定账号。']
    return summary, pages


@sv_account_admin.on_fullmatch(("账号列表", "绑定列表"))
@account_errors
async def nikke_list_cmd(bot: Bot, ev: Event):
    if not _account_admin(ev):
        await _login_reply(bot, ev, '这个命令只有 Bot 主可以使用。')
        return
    binds = await AliceBind.get_all_binds()
    summary, pages = _account_list_pages(binds, masked=bool(getattr(ev, 'group_id', None)))
    from ..nikke_message import send_with_forward
    delivery = _AccountListDelivery(bot, ev)
    # Bound node count; numbering stays continuous across pages and batches.
    for start in range(0, len(pages), 40):
        if not _account_admin(ev):
            return
        intro = summary if len(pages) <= 40 else summary + f'\n列表第 {start//40+1}/{(len(pages)+39)//40} 批。'
        result = await send_with_forward(delivery, ev, [intro, *pages[start:start+40]],
                                         config_key='AliceUID_AccountListForward')
        if result is False:
            return
