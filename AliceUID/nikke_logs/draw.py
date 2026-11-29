"""nk自检 Bento 诊断卡片渲染（1280×720 CSS px，爱丽丝：仙境兔女郎定制装饰）。"""
from __future__ import annotations

import base64
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..nikke_render.theme import apply_theme, v2_theme_tokens

TEMPLATE_DIR = Path(__file__).parent.parent / 'templates'

# 针对 爱丽丝：仙境兔女郎 (c195_00.png) 定制的固定构图坐标（跳过智能匹配）：
# 面部正居 424px 左侧窗中轴，头部上移半个头高度，兔耳尖端微裁切入上边框。
BUNNY_RESOURCE_ID = 195
BUNNY_CUSTOM_STYLE = 'width:1185px;height:1185px;left:-359px;top:-22px'

_env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(['html', 'xml']),
)


def _icon_data_uri() -> str:
    for candidate in (
        Path(__file__).resolve().parents[2] / 'ICON.png',
        Path(__file__).resolve().parents[1] / 'assets' / 'ICON.png',
    ):
        if candidate.is_file():
            return 'data:image/png;base64,' + base64.b64encode(candidate.read_bytes()).decode('ascii')
    from ..nikke_resource.cache import PLACEHOLDER
    return PLACEHOLDER


async def prepare_self_check_art() -> str:
    """加载爱丽丝：仙境兔女郎 full 立绘；本地未就绪时返回空串触发 ICON 兜底。"""
    try:
        from ..nikke_resource.service import get_resources
        resources = get_resources()
        full = await resources.images.resolved_source('full', BUNNY_RESOURCE_ID, 0)
        if not full.missing and not full.fallback and full.source:
            return str(full.source)
    except Exception:
        pass
    return ''


def render_self_check_html(
    data: dict,
    card_theme: str | None = None,
    *,
    hero_art_url: str = '',
    icon_uri: str = '',
) -> str:
    from ..nikke_render.card_background import wide_backdrop
    from ..nikke_render.fonts import apply_font_html
    from ..nikke_render.icon_effects import portrait_shadow

    result = apply_theme(dict(data), card_theme, with_wallpaper=False)
    result.update(wide_backdrop(result['card_theme']))
    v2_base = v2_theme_tokens(None, result['card_theme'])
    result['palette'] = v2_base['palette']
    result['accent'] = v2_base['element_accent']
    result['icon_uri'] = icon_uri or _icon_data_uri()
    result['font_family'] = 'MiSans'

    if hero_art_url:
        result['hero_art_url'] = hero_art_url
        result['hero_art_style'] = BUNNY_CUSTOM_STYLE
        result['hero_shadow_url'], result['hero_shadow_style'] = portrait_shadow(
            hero_art_url,
            BUNNY_CUSTOM_STYLE,
            glow=(result['card_theme'] == 'dark'),
        )
    else:
        result['hero_art_url'] = ''
        result['hero_art_style'] = ''
        result['hero_shadow_url'] = ''
        result['hero_shadow_style'] = ''

    html = _env.get_template('self_check.html').render(**result)
    return apply_font_html(html, embed=False)


async def draw_self_check(data: dict, card_theme: str | None = None) -> bytes:
    from ..nikke_render.render import render_html

    hero_art_url = await prepare_self_check_art()
    html = render_self_check_html(data, card_theme=card_theme, hero_art_url=hero_art_url)
    return await render_html(html, root_width=1280, dpi=144)
