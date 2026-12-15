"""Role-aware help content and standalone HTML rendering, without network IO."""
from __future__ import annotations
from ..version import VERSION, BUILD
from ..nikke_commands import command_prefix

import base64
from functools import lru_cache
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from ..nikke_render.theme import apply_theme

PACKAGE = Path(__file__).resolve().parent.parent
_ENV = Environment(loader=FileSystemLoader(str(PACKAGE / 'templates')), autoescape=select_autoescape(['html']))


@lru_cache(maxsize=1)
def _hero_art() -> str:
    from ..nikke_resource.media import media_path
    path = media_path('assets/ICON.png')
    return 'data:image/png;base64,' + base64.b64encode(path.read_bytes()).decode() if path.is_file() else ''


def build_help_context(permission: int = 6, *, login_mode='browser') -> dict:
    from ..nikke_community.runtime import configured_sign_time
    sign_time = configured_sign_time()
    if type(permission) is not int or not 0 <= permission <= 6:
        permission = 6
    permission = 0 if permission == 0 else 6
    p = command_prefix()
    sections = [
        {'title': '账号与 UID', 'tag': '本人账号', 'description': '登录绑定、凭据维护、UID 登记与官网妮姬隐私。', 'items': [
            {'command': f'{p}我的账号 / 我的状态', 'description': '查看绑定区服、缓存与自动化状态总览'},
            {'command': f'{p}重新登录', 'description': '更新本人 Cookie 并在同步后自动发送名片'},
            {'command': f'{p}导入cookie 日服 Cookie内容', 'description': '高级导入（仅限私聊，需指定区服）'},
            {'command': f'{p}解绑', 'description': '退出登录绑定并停止自动社区'},
            {'command': f'{p}绑定UID / 我的UID / 解绑UID', 'description': '登记、查看或清除本地社区标识 / 游戏 UID'},
            {'command': f'{p}妮姬公开 / 隐藏 / 公开状态', 'description': '控制或查看 Blablalink 官网个人妮姬资料公开范围'},
        ]},
        {'title': '社区功能', 'tag': '社区日常', 'description': 'Blablalink 自动与手动签到、浏览及点赞。', 'items': [
            {'command': f'{p}签到 / 开启全量签到', 'description': '立即签到，或一键开启并执行每日签到、浏览与点赞'},
            {'command': f'{p}自动社区 开启/关闭/状态', 'description': f'开关自动签到与浏览（每天 {sign_time} 开始）或查看状态'},
            {'command': f'{p}自动社区 点赞开启/点赞关闭', 'description': '单独开关社区自动点赞'},
        ]},
        {'title': '攻略与公告', 'tag': '无需登录', 'description': 'Blablalink 攻略长图、联盟战攻略与官方最新公告查询。', 'items': [
            {'command': f'{p}<角色/关键词>攻略', 'description': '查询角色、单突或机制攻略并转发长图与正文'},
            {'command': f'{p}攻略查询 [筛选/页码]', 'description': '查看最新攻略（转发默认20篇）并检查新帖，支持翻页'},
            {'command': f'{p}查询1 ～ 查询20', 'description': '收到攻略或角色候选列表后 120 秒内回复编号获取'},
            {'command': f'{p}会战攻略 / 会战阵容', 'description': '获取当期或最近一期联盟战攻略与阵容长图'},
            {'command': f'{p}公告 [分类/序号] / 刷新公告', 'description': '查看 Blablalink 官方最新公告与长图，或立即刷新'},
            {'command': f'{p}订阅公告 / 取消订阅公告 / 公告订阅状态', 'description': '管理本群官方公告 20 分钟自动推送（群管/Bot主）'},
        ]},
        {'title': '联盟查询', 'tag': '联盟与会战', 'description': '联盟突袭出刀统计、个人详情与 BOSS 血量。', 'items': [
            {'command': f'{p}出刀 / 查刀', 'description': '查看联盟出刀统计、伤害与击杀前三'},
            {'command': f'{p}出刀 Day1 / 出刀速查 Day2', 'description': '按指定会战阶段统计出刀与击杀进度'},
            {'command': f'{p}出刀详情 [排名]', 'description': f'查本人或指定排名的出刀详情（如 {p}出刀详情10）'},
            {'command': f'{p}会战血量 [刷新]', 'description': '查看联盟当前阶段与 BOSS 血量'},
        ]},
        {'title': '个人查询', 'tag': '本人面板与公开工具', 'description': '指挥官名片、角色练度、图鉴、练度导出、活动日历与别名查询。', 'items': [
            {'command': f'{p}信息 / 名片 [官方/亮色/暗色] [刷新]', 'description': '展示或刷新指挥官名片、战役爬塔与主推立绘'},
            {'command': f'{p}[刷新]<角色>面板 / 练度 [主题]', 'description': '查看或刷新指定角色立绘、装备与技能练度（支持官方/亮/暗）'},
            {'command': f'{p}卡片 / 阵容卡片', 'description': '生成主力妮姬卡片（任一技能 ≥ Lv.7）'},
            {'command': f'{p}图鉴 / 妮姬图鉴', 'description': '生成全量图鉴（含灰阶未解锁妮姬展示）'},
            {'command': f'{p}刷新面板', 'description': '全量刷新本人资料与全部角色练度并出图'},
            {'command': f'{p}[400]练度全量导出[json] [链接]', 'description': '导出原始或指定等级模拟 Excel/JSON（支持公开链接）'},
            {'command': f'{p}日历 [帮助]', 'description': '生成官网当期活动日历与卡池排期图（无需登录）'},
            {'command': f'{p}<角色>别名查询', 'description': '查询角色官方名称与可用别名（无需登录）'},
        ]},
        {'title': '收菜与个人突袭', 'tag': '本人助手', 'description': '前哨基地收菜提醒与个人突袭智能配队推荐。', 'items': [
            {'command': f'{p}资源查询 / 资源 / 保管箱 [紧凑/详细] [主题] [刷新]', 'description': '查看收菜进度与 90%/满仓预估（支持官方/亮/暗，每5分可查）'},
            {'command': f'{p}开启/关闭收菜提醒 / 收菜提醒状态', 'description': '开关当前会话收菜提醒或查进度（连两晚满仓自动暂停）'},
            {'command': f'{p}收菜免打扰 00:00-08:00', 'description': '设置收菜免打扰时段（北京时间，输入关闭取消）'},
            {'command': f'{p}个人突袭推荐[属性][刷新] [主题]', 'description': '实验性：按火/水/风/电/铁生成或重算配队（亮/暗/随机）'},
        ]},
        {'title': '兑换码', 'tag': 'CDK', 'description': '官方、GameWith 与成员兑换码整合查询及自动兑换。', 'items': [
            {'command': f'{p}查询兑换码 / 兑换码速查', 'description': '查看当前可用兑换码与奖励详情（无需绑定，不兑换）'},
            {'command': f'{p}兑换码 [指定码]', 'description': '列出当前码并自动兑换未领取项，或跟具体码单兑'},
            {'command': f'{p}兑换官方兑换码 / 第三方兑换码', 'description': '仅兑换对应来源的当前可用兑换码'},
            {'command': f'{p}增加兑换码<CDK>', 'description': '提交并核验新兑换码，有效时自动为开启者兑换'},
            {'command': f'{p}[关闭]自动兑换码', 'description': '开关本人新兑换码自动兑换'},
        ]},
    ]
    if permission == 0:
        sections.extend([
            {'title': '数据库与全局管理', 'tag': '仅 Bot 主', 'description': '公开数据库、账号权限、角色别名与全局外观维护。', 'items': [
                {'command': f'{p}数据库更新 [状态/帮助]', 'description': '增量更新角色资料与图库，或查看日历调度状态'},
                {'command': f'{p}攻略重索引 [清空]', 'description': '重新回溯全量攻略索引；追加“清空”可重置后重建'},
                {'command': f'{p}日志导出[分钟数]', 'description': f'导出最近 1～1440 分钟脱敏诊断日志（如 {p}日志导出10）'},
                {'command': f'{p}自检 [卡片/转发/文字] / 清理缓存', 'description': '运行环境与配置体检，或清理可再生图片/攻略缓存'},
                {'command': f'{p}刷新兑换码', 'description': '立即检查并同步最新官方/第三方兑换码'},
                {'command': f'{p}启用/停用自动兑换码', 'description': '控制全插件自动兑换码总开关'},
                {'command': f'{p}[关闭]全员自动兑换码', 'description': '批量开关全部已绑定用户的自动兑换'},
                {'command': f'{p}账号列表 / 用户黑名单 / 白名单', 'description': '查看已绑定账号摘要，或增删 QQ 号权限名单'},
                {'command': f'{p}<角色>新增别名 / 注销别名 / 别名导出', 'description': f'管理全局角色别名（如 {p}红莲暗影新增别名黑莲）或导出'},
                {'command': '后台：每日签到 / 外观 / SP立绘 / 绑定管理', 'description': '在 GsCore 网页后台调整全局外观、上传 SP 立绘与绑定管理'},
            ]},
            {'title': '群组查询与管理', 'tag': '仅 Bot 主', 'description': '群查询开关、签到通知、自动兑换与群名单维护。', 'items': [
                {'command': f'{p}群查询 开启/关闭/状态', 'description': '管理本群查询权限及当前状态'},
                {'command': f'{p}签到查询 [页码]', 'description': '查看本群成员本周期本地签到记录'},
                {'command': f'{p}[全群]签到通知 开启/关闭/状态', 'description': '设置本群或所有群的每日签到汇总通知'},
                {'command': f'{p}群黑名单 / 群白名单 / 群策略 状态', 'description': '添加或移除群号，或查看当前群策略状态'},
                {'command': f'{p}[关闭]全群自动兑换码', 'description': '批量设置本群已绑定成员的自动兑换开关'},
            ]},
        ])
    steps = [
        {'number': '01', 'command': f'{command_prefix()}登录', 'description': '登录/登陆均可，先选择角色所在区服'},
        {'number': '02', 'command': '打开登录链接', 'description': '支持账号密码或 Cookie 导入'},
        {'number': '03', 'command': f'{command_prefix()}信息', 'description': '回到聊天获取指挥官名片与练度'},
    ]
    if login_mode == 'cookie':
        steps[1] = {'number': '02', 'command': '网页导入 Cookie', 'description': '当前仅 Cookie 模式，粘贴内容或上传 cookies.txt'}
    return {
        'role': 'Bot 主' if permission == 0 else '群管理员' if permission <= 3 else '普通用户',
        'regions': [f'{command_prefix()}登录日服', f'{command_prefix()}登录国际服', f'{command_prefix()}登录北美服', f'{command_prefix()}登录韩服', f'{command_prefix()}登录东南亚服'],
        'steps': steps, 'sections': sections, 'hero_art': _hero_art(),
        'cookie_hint': f'请使用已有游戏邮箱；凭据失效直接发送 {command_prefix()}重新登录 即可更新，切勿在群聊发送密码或 Cookie。',
        'limit_hint': '社区签到以北京时间 08:00 为周期分界，每日最多 30 次请求，连续三天异常将自动暂停；UID 登记不提供匿名练度授权。',
        'database_hint': '公共资料库每周五 02:33 增量检查，攻略索引每天 04:15 / 14:15 自动检查新帖；皮肤显示以本人账号接口为准。',
        'version': VERSION, 'build': BUILD,
        'footer': f'选错区服或换号：先 {command_prefix()}解绑 再重新登录。暂不支持港澳台服登录流程。',
    }


def help_text(context: dict) -> str:
    lines = [f"AliceUID {VERSION}（构建{BUILD}）指令指南 · {context['role']}", '快速开始：' + ' → '.join(step['command'] for step in context['steps']),
             '区服命令：' + ' / '.join(context['regions']),
             f'登录/登陆均可，例如{command_prefix()}登陆日服；{command_prefix()}重新登录/{command_prefix()}重新登陆同样可用。']
    for section in context['sections']:
        lines.append('\n' + section['title'])
        lines.extend(f"{item['command']}：{item['description']}" for item in section['items'])
    lines.extend(['\n' + context['cookie_hint'], context['limit_hint'], context['database_hint'], context['footer'], f'{command_prefix()}帮助：图片指南；{command_prefix()}帮助 文字：可复制的文字版。'])
    return '\n'.join(lines)


WIDE_ITEM_THRESHOLD = 8


def _help_smart_focus_enabled() -> bool:
    try:
        from ..nikke_config.config import AliceUIDConfig
        val = AliceUIDConfig.get_config('AliceUID_ResourceSmartFocus').data
        return True if val is None else bool(val)
    except Exception:
        return True


def section_cards(sections: list[dict]) -> list[dict]:
    """Flat card list in document order, at most two cards per row, no grid holes."""
    cards: list[dict] = []
    pending: dict | None = None
    for section in sections:
        items = section.get('items') or []
        if not items:
            continue
        if len(items) > WIDE_ITEM_THRESHOLD:
            if pending is not None:
                cards.append(dict(pending, wide=True))
                pending = None
            cards.append(dict(section, wide=True))
        elif pending is None:
            pending = dict(section, wide=False)
        else:
            cards.append(pending)
            cards.append(dict(section, wide=False))
            pending = None
    if pending is not None:
        cards.append(dict(pending, wide=True))
    return cards


def render_help_html(context: dict) -> str:
    from datetime import datetime, timedelta, timezone
    from ..nikke_render.fonts import apply_font_html
    from ..nikke_render.theme import page_scrim, v2_theme_tokens
    cards = section_cards(context.get('sections', []))
    items = sum(len(card['items']) for card in cards)
    scene_height = min(1700, max(1250, 420 + items * 24))
    prepared = dict(context, section_cards=cards, item_total=items)
    themed = apply_theme(
        prepared,
        context.get("card_theme"),
        scene_height=scene_height,
        smart_focus=_help_smart_focus_enabled(),
    )
    themed.update(v2_theme_tokens(None, themed['card_theme']))
    themed['font_family'] = 'MiSans'
    themed['scrim'] = page_scrim(themed['card_theme'], themed.get('card_transparency'))
    themed['credit_timestamp'] = datetime.now(timezone(timedelta(hours=8))).strftime('%Y-%m-%d·%H:%M')
    return apply_font_html(_ENV.get_template('help.html').render(**themed), embed=False)


async def draw_help(context: dict) -> bytes:
    from ..nikke_render.render import render_html
    return await render_html(render_help_html(context), root_width=1000)
