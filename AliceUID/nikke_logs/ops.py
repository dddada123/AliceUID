"""Bot-owner read-only self-check (nk自检) and safe regenerable cache cleanup (nk清理缓存)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import platform
import sys
from time import monotonic
from urllib.parse import urlparse


def _pkg_info(name: str, dist_name: str | None = None) -> tuple[bool, str]:
    try:
        spec = importlib.util.find_spec(name)
    except (ValueError, ImportError):
        spec = sys.modules.get(name)
    if spec is None:
        return False, '未安装'
    try:
        from importlib.metadata import version
        return True, version(dist_name or name)
    except Exception:
        return True, '已就绪'


def _pkg_version(name: str, dist_name: str | None = None) -> str:
    ready, ver = _pkg_info(name, dist_name)
    if not ready:
        return '未安装'
    return '已就绪' if ver == '已就绪' else f'已就绪（{ver}）'


def _dir_stats(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    files, total_bytes = 0, 0
    for item in path.rglob('*'):
        if item.is_file():
            files += 1
            try:
                total_bytes += item.stat().st_size
            except OSError:
                pass
    return files, total_bytes


def _format_mb(total_bytes: int) -> str:
    return f'{total_bytes / (1024 * 1024):.2f} MB'


def _format_compact_size(total_bytes: int) -> str:
    mb = total_bytes / (1024 * 1024)
    if mb >= 10:
        return f'{mb:.1f}M'
    if mb >= 0.1:
        return f'{mb:.1f}M'
    kb = total_bytes / 1024
    return f'{kb:.0f}K' if kb >= 1 else f'{total_bytes}B'


def _check_login_url(url: str) -> tuple[str, str]:
    raw = str(url or '').strip()
    if not raw:
        return 'warn', '未填写（留空将使用 Core HOST:PORT，群友外网可能无法访问）'
    parsed = urlparse(raw if '://' in raw else f'http://{raw}')
    host = (parsed.hostname or '').lower()
    if host in ('127.0.0.1', 'localhost', '0.0.0.0', '::1') or host.startswith(('10.', '192.168.', '172.16.', '172.17.', '172.18.', '172.19.', '172.2', '172.30.', '172.31.')):
        return 'warn', '当前为本地/内网地址，公网群友可能无法打开'
    return 'ok', f'已配置（{parsed.scheme or "http"}://{host}）'


async def collect_self_check_data() -> dict:
    from ..version import VERSION, BUILD
    from ..nikke_config.config import MAIN_PATH, AliceUIDConfig
    from ..nikke_commands import command_prefix

    prefix = command_prefix()
    bj_now = datetime.now(timezone(timedelta(hours=8)))

    py_ver = f'{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}'
    deps: list[dict] = [{'name': 'Python', 'ver': py_ver, 'ready': True, 'text': f'Python {py_ver}'}]
    for label, mod_name, dist_name in (
        ('GsCore', 'gsuid_core', None),
        ('PyTakumi', 'pytakumi', None),
        ('Playwright', 'playwright', None),
        ('XlsxWriter', 'xlsxwriter', 'XlsxWriter'),
        ('OpenCC', 'opencc', 'opencc-python-reimplemented'),
        ('QRCode', 'qrcode', None),
    ):
        ready, ver = _pkg_info(mod_name, dist_name)
        text_ver = '未安装' if not ready else ('已就绪' if ver == '已就绪' else f'已就绪（{ver}）')
        deps.append({'name': label, 'ver': ver, 'ready': ready, 'text': f'{label} {text_ver}'})

    arch = platform.machine() or ''
    os_label = f'{platform.system()} {arch}'.strip() or sys.platform
    deps.append({'name': '运行平台', 'ver': os_label, 'ready': True, 'text': os_label, 'platform_only': True})

    services: list[dict] = []

    login_url = AliceUIDConfig.get_config('AliceUID_LoginUrl').data
    require_https = bool(AliceUIDConfig.get_config('AliceUID_LoginRequireHTTPS').data)
    url_level, url_msg = _check_login_url(login_url)
    services.append({
        'label': '登录外网地址',
        'level': url_level,
        'detail': f'{url_msg}（HTTPS要求：{"开" if require_https else "关"}）',
        'text_prefix': '⚠️ ' if url_level != 'ok' else '✅ ',
    })

    write_ops = bool(AliceUIDConfig.get_config('AliceUID_EnableWriteOps').data)
    auto_cdk = bool(AliceUIDConfig.get_config('AliceUID_AutoCDKEnabled').data)
    if write_ops and auto_cdk:
        cdk_level, cdk_detail = 'ok', '允许兑换 + 自动兑换总开关均已开启'
    elif not write_ops:
        cdk_level, cdk_detail = 'warn', '「允许本人CDK兑换」（AliceUID_EnableWriteOps）未开启，无法执行兑换'
    else:
        cdk_level, cdk_detail = 'warn', '自动兑换总开关已关闭（手动兑换可用）'
    services.append({
        'label': '兑换码权限',
        'level': cdk_level,
        'detail': cdk_detail,
        'text_prefix': '⚠️ ' if cdk_level != 'ok' else '✅ ',
    })

    comm_paused = bool(AliceUIDConfig.get_config('AliceUID_CommunityPaused').data)
    services.append({
        'label': '社区任务状态',
        'level': 'warn' if comm_paused else 'ok',
        'detail': '全局已暂停' if comm_paused else '正常运行中',
        'text_prefix': '⚠️ ' if comm_paused else '✅ ',
    })

    card_theme = str(AliceUIDConfig.get_config('AliceUID_CardTheme').data or 'random')
    char_style = str(AliceUIDConfig.get_config('AliceUID_CharacterCardStyle').data or '横版亮色')
    services.append({
        'label': '卡片主题配置',
        'level': 'ok',
        'detail': f'全局：{card_theme} ｜ 角色：{char_style}',
        'text_prefix': '✅ ',
    })

    try:
        from ..nikke_message import _paused, _image_paused, _login_paused
        now = monotonic()
        tripped = []
        for label, store in (('文本', _paused), ('含图', _image_paused), ('登录', _login_paused)):
            active = [int(exp - now) for exp in store.values() if exp > now]
            if active:
                tripped.append(f'{label}通道冷却中({max(active)}s)')
        services.append({
            'label': '合并转发通道',
            'level': 'warn' if tripped else 'ok',
            'detail': '、'.join(tripped) if tripped else '全部正常（无熔断）',
            'text_prefix': '⚠️ ' if tripped else '✅ ',
        })
    except Exception:
        pass

    try:
        from ..nikke_resource.pic_sync import inspect_gallery_status, load_pic_manifest_with_source
        manifest, m_src = load_pic_manifest_with_source()
        g_total, g_present, g_missing = inspect_gallery_status()
        mirror_cfg = AliceUIDConfig.get_config('AliceUID_PicMirror').data
        synced_at = manifest.get('synced_at') or ''
        sync_note = f'，清单={m_src}' + (f'@{synced_at}' if synced_at else '')
        if not g_missing:
            g_level = 'ok'
            g_detail = f'已就绪 {g_present}/{g_total}（节点：{mirror_cfg}{sync_note}）'
        else:
            g_level = 'warn'
            g_detail = f'就绪 {g_present}/{g_total}，缺 {len(g_missing)} 项（可用 {prefix}更新图库 补齐{sync_note}）'
        services.append({
            'label': '外置图库与字体',
            'level': g_level,
            'detail': g_detail,
            'text_prefix': '⚠️ ' if g_level != 'ok' else '✅ ',
        })
    except Exception:
        pass

    try:
        from ..nikke_user.models import AliceBind
        binds = await AliceBind.get_all_binds()
        bind_count = len(binds)
    except Exception:
        bind_count = -1
    try:
        from ..nikke_resource.service import get_resources
        static_count = len(get_resources().load_static().characters)
    except Exception:
        static_count = -1
    try:
        from ..nikke_guide.service import get_guide_service
        guide_count = get_guide_service().store.count_posts()
    except Exception:
        guide_count = -1

    cache_root = MAIN_PATH / 'cache'
    cache_files, cache_bytes = _dir_stats(cache_root)
    cache_buckets: list[dict] = []
    for bucket_name in ('卡片', '攻略', '日历', '突袭', '帮助'):
        b_files, b_bytes = _target_stats(cache_root, CACHE_TARGETS[bucket_name])
        cache_buckets.append({
            'label': bucket_name,
            'files': b_files,
            'bytes': b_bytes,
            'size': _format_compact_size(b_bytes),
        })

    dep_missing = sum(1 for d in deps if not d['ready'])
    svc_issues = sum(1 for s in services if s['level'] != 'ok')

    return {
        'version': VERSION,
        'build': BUILD,
        'prefix': prefix,
        'timestamp': bj_now.strftime('%Y-%m-%d %H:%M（北京时间）'),
        'deps': deps,
        'services': services,
        'bind_count': bind_count,
        'static_count': static_count,
        'guide_count': guide_count,
        'data_kpis': [
            {'label': '绑定账号', 'value': str(bind_count) if bind_count >= 0 else '未知'},
            {'label': '角色库', 'value': str(static_count) if static_count >= 0 else '未知'},
            {'label': '攻略索引', 'value': str(guide_count) if guide_count >= 0 else '未知'},
        ],
        'cache_files': cache_files,
        'cache_bytes': cache_bytes,
        'cache_mb': f'{cache_bytes / (1024 * 1024):.2f}',
        'cache_mb_text': _format_mb(cache_bytes),
        'cache_buckets': cache_buckets,
        'issue_count': dep_missing + svc_issues,
        'error_count': dep_missing,
    }


def format_self_check_text(data: dict) -> str:
    prefix = data.get('prefix') or 'nk'
    lines = [f'[AliceUID·插件自检] 版本 {data["version"]}（构建 {data["build"]}）']
    dep_texts = [d['text'] for d in data.get('deps') or [] if not d.get('platform_only')]
    lines.append('• 运行环境：' + ' ｜ '.join(dep_texts))
    for svc in data.get('services') or []:
        lines.append(f'• {svc["label"]}：{svc.get("text_prefix", "")}{svc["detail"]}')
    bind_count = data.get('bind_count', -1)
    static_count = data.get('static_count', -1)
    guide_count = data.get('guide_count', -1)
    lines.append(
        f'• 本地数据：绑定账号 {bind_count if bind_count >= 0 else "未知"} 个'
        f' ｜ 角色库 {static_count if static_count >= 0 else "未知"} 名'
        f' ｜ 攻略索引 {guide_count if guide_count >= 0 else "未知"} 篇'
    )
    lines.append(
        f'• 可再生缓存总计：{data.get("cache_files", 0)} 个文件，共 {data.get("cache_mb_text", "0.00 MB")}'
        f'（可用 {prefix}清理缓存 查看分项）'
    )
    return '\n'.join(lines)


async def run_self_check() -> str:
    return format_self_check_text(await collect_self_check_data())


CACHE_TARGETS: dict[str, tuple[str, ...]] = {
    '攻略': ('guide', 'raid_guide'),
    '日历': ('calendar',),
    '突袭': ('solo',),
    '帮助': ('help',),
    '图鉴': ('roster', 'resource_images'),
    '卡片': ('roster', 'resource_images', 'panels_renders'),
}


def cache_overview(prefix: str) -> str:
    from ..nikke_config.config import MAIN_PATH
    cache_root = MAIN_PATH / 'cache'
    lines = ['[AliceUID·缓存概览]（清理不影响账号绑定、密钥或数据库账本）']
    for name in ('卡片', '攻略', '日历', '突袭', '帮助'):
        files, total = _target_stats(cache_root, CACHE_TARGETS[name])
        lines.append(f'• {name}：{files} 个文件（{_format_mb(total)}）')
    lines.append(f'用法：{prefix}清理缓存 [卡片/攻略/日历/突袭/帮助/全部]')
    return '\n'.join(lines)


def _target_stats(cache_root: Path, buckets: tuple[str, ...]) -> tuple[int, int]:
    files, total = 0, 0
    for bucket in buckets:
        if bucket == 'panels_renders':
            p_root = cache_root / 'panels'
            if p_root.exists():
                for item in p_root.rglob('render-*'):
                    if item.is_file():
                        files += 1
                        try:
                            total += item.stat().st_size
                        except OSError:
                            pass
        else:
            f, b = _dir_stats(cache_root / bucket)
            files += f
            total += b
    return files, total


def clean_cache(target: str) -> str:
    from ..nikke_config.config import MAIN_PATH
    from ..nikke_commands import command_prefix
    key = str(target or '').strip()
    if not key:
        return cache_overview(command_prefix())
    if key == '全部':
        buckets = tuple(dict.fromkeys(b for grp in CACHE_TARGETS.values() for b in grp))
    elif key in CACHE_TARGETS:
        buckets = CACHE_TARGETS[key]
    else:
        return f'未知缓存分类「{key}」。可用：{command_prefix()}清理缓存 [卡片/攻略/日历/突袭/帮助/全部]'

    cache_root = MAIN_PATH / 'cache'
    removed_files = 0
    removed_bytes = 0
    for bucket in buckets:
        if bucket == 'panels_renders':
            p_root = cache_root / 'panels'
            if p_root.exists():
                for item in list(p_root.rglob('render-*')):
                    if item.is_file():
                        try:
                            sz = item.stat().st_size
                            item.unlink()
                            removed_files += 1
                            removed_bytes += sz
                        except OSError:
                            pass
        else:
            b_root = cache_root / bucket
            if b_root.exists():
                for item in list(b_root.rglob('*')):
                    if item.is_file():
                        try:
                            sz = item.stat().st_size
                            item.unlink()
                            removed_files += 1
                            removed_bytes += sz
                        except OSError:
                            pass
    return f'[AliceUID·缓存清理完成]\n已清理「{key}」可再生缓存：{removed_files} 个文件，释放 {_format_mb(removed_bytes)}。'
