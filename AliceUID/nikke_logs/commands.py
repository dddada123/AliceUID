"""Export bounded, sanitized plugin diagnostics to the requesting master."""
import asyncio
import re
from datetime import datetime

from gsuid_core.sv import SV
from gsuid_core.segment import MessageSegment
from ..nikke_commands import command_prefix
from ..nikke_user.service import is_master
from .store import export_markdown, record_failure

sv_logs = SV('妮姬插件日志导出', pm=0, priority=3)
_busy = set()


@sv_logs.on_command('日志导出', block=True)
async def export_logs(bot, ev):
    if not is_master(ev.user_id):
        await bot.send('仅Bot主可以导出插件日志。')
        return
    text = ev.text.strip()
    if not re.fullmatch(r'[0-9]{1,4}', text) or not 1 <= int(text) <= 1440:
        await bot.send(f'用法：{command_prefix()}日志导出[分钟数]，范围1～1440。例如 {command_prefix()}日志导出10。')
        return
    owner = (str(ev.bot_id), str(ev.user_id))
    if owner in _busy:
        await bot.send('日志正在导出或发送，请稍候。')
        return
    _busy.add(owner)
    try:
        from gsuid_core import logger as core_logging
        history = tuple(core_logging.log_history.copy()) if hasattr(core_logging, 'log_history') else ()
        data = await asyncio.to_thread(export_markdown, int(text), history)
        if not is_master(ev.user_id):
            return
        filename = f'AliceUID_logs_{datetime.now():%Y%m%d_%H%M%S}_{int(text)}min.md'
        receipt = await bot.send(MessageSegment.file(data, filename))
        if receipt is False or receipt == []:
            await bot.send('日志文件已生成，但发送未确认。请检查接入端文件上传支持；未自动重发。')
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        record_failure('日志导出', 'EXPORT', exc)
        await bot.send('日志导出或文件发送失败，请检查接入端文件上传和路径权限。')
    finally:
        _busy.discard(owner)


def _parse_self_check_args(raw_text: str, default_mode: str) -> tuple[str, str | None]:
    text = str(raw_text or '').strip()
    mode = default_mode if default_mode in ('卡片模式', '转发模式', '纯文本模式') else '卡片模式'
    if any(tok in text for tok in ('纯文本', '文本', '文字')):
        mode = '纯文本模式'
    elif '转发' in text:
        mode = '转发模式'
    elif '卡片' in text:
        mode = '卡片模式'

    theme = None
    if '官方' in text:
        theme = 'official'
    elif '亮色' in text:
        theme = 'light'
    elif '暗色' in text:
        theme = 'dark'
    return mode, theme


@sv_logs.on_command(('自检', '插件自检'), block=True)
async def self_check_cmd(bot, ev):
    if getattr(ev, 'user_pm', 6) != 0 and not is_master(ev.user_id):
        await bot.send('仅Bot主可以执行插件自检。')
        return
    from ..nikke_config.config import AliceUIDConfig
    from ..nikke_message import send_with_forward
    from .draw import draw_self_check
    from .ops import collect_self_check_data, format_self_check_text

    default_mode = str(AliceUIDConfig.get_config('AliceUID_SelfCheckMode').data or '卡片模式')
    mode, theme_override = _parse_self_check_args(getattr(ev, 'text', ''), default_mode)
    data = await collect_self_check_data()
    report_text = format_self_check_text(data)

    if mode == '纯文本模式':
        await bot.send(report_text, at_sender=False)
        return

    try:
        card_png = await draw_self_check(data, card_theme=theme_override)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        record_failure('插件自检', 'RENDER', exc)
        await bot.send(f'{report_text}\n（自检卡片渲染异常，已自动回退纯文本：{type(exc).__name__}）', at_sender=False)
        return

    if mode == '转发模式':
        await send_with_forward(
            bot,
            ev,
            [report_text, card_png],
            config_key='self_check',
            title=f'[AliceUID·插件自检] v{data["version"]}',
            at_sender=False,
            preserve_order=True,
        )
        return

    await bot.send(MessageSegment.image(card_png), at_sender=False)


@sv_logs.on_command('清理缓存', block=True)
async def clean_cache_cmd(bot, ev):
    if getattr(ev, 'user_pm', 6) != 0 and not is_master(ev.user_id):
        await bot.send('仅Bot主可以清理插件缓存。')
        return
    from .ops import clean_cache
    result = await asyncio.to_thread(clean_cache, (ev.text or '').strip())
    await bot.send(result)


@sv_logs.on_command(('更新图库', '同步图库'), block=True)
async def sync_gallery_cmd(bot, ev):
    if getattr(ev, 'user_pm', 6) != 0 and not is_master(ev.user_id):
        await bot.send('仅Bot主可以更新外置图库与字体。')
        return
    from ..nikke_resource.pic_sync import sync_missing_assets
    force = '强制' in (ev.text or '')
    await bot.send('开始重扫远端图库清单并同步素材（图床优先 → GitHub 镜像 → 原生兜底），请稍候...')
    rep = await sync_missing_assets(force=force)
    src_label = {'remote': '远端最新清单', 'cache': '本地缓存清单（远端暂不可达）', 'bundled': '内置保底清单'}.get(rep.manifest_source, rep.manifest_source)
    msg = (
        f'[AliceUID·图库同步完成]\n'
        f'• 清单来源：{src_label}\n'
        f'• 使用节点：{rep.used_mirror}\n'
        f'• 清单总数：{rep.total} ｜ 新增：{rep.downloaded} ｜ 更新：{rep.updated} ｜ 已就绪：{rep.already} ｜ 失败：{rep.failed}'
    )
    if rep.errors:
        msg += '\n• 失败明细（前3条）：' + '；'.join(rep.errors[:3])
    await bot.send(msg)
