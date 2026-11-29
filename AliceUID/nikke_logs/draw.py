"""nk自检 Bento 诊断卡片渲染（1280×720 CSS px，无边框开放立绘舞台 + 智能识别构图）。"""
from __future__ import annotations

import asyncio
import base64
from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..nikke_render.theme import apply_theme, v2_theme_tokens

TEMPLATE_DIR = Path(__file__).parent.parent / 'templates'

BUNNY_RESOURCE_ID = 195
STAGE_WIDTH = 460
STAGE_HEIGHT = 720
STAGE_SCALE = 0.94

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


async def prepare_self_check_art() -> dict:
    """加载爱丽丝：仙境兔女郎 full 立绘并套用智能锚点识别；本地未就绪时返回空字典触发 ICON 兜底。"""
    try:
        from ..nikke_resource.service import get_resources
        resources = get_resources()
        full = await resources.images.resolved_source('full', BUNNY_RESOURCE_ID, 0)
        if full.missing or full.fallback or not full.source:
            return {}
        info: dict = {'url': str(full.source), 'bounds': None, 'anchor': {}}
        try:
            from PIL import Image
            full_path = Path(resources.images.root) / 'characters/full' / f'c{BUNNY_RESOURCE_ID:03d}_{full.skin_index:02d}.png'
            if full_path.is_file():
                with Image.open(full_path) as original:
                    if original.width * original.height <= 8_000_000:
                        info['bounds'] = original.convert('RGBA').getchannel('A').getbbox()
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        try:
            port = await resources.images.resolved_source('portraits', BUNNY_RESOURCE_ID, 0)
            if not port.missing and not port.fallback and port.source:
                from ..nikke_resource.framing import cached_anchor
                info['anchor'] = await asyncio.to_thread(
                    cached_anchor,
                    resources.images.root,
                    full.source,
                    port.source,
                    full.content_hash,
                    port.content_hash,
                ) or {}
        except Exception:
            pass
        return info
    except Exception:
        return {}


def render_self_check_html(
    data: dict,
    card_theme: str | None = None,
    *,
    hero_art_url: str = '',
    hero_full_bounds=None,
    hero_anchor: dict | None = None,
    icon_uri: str = '',
) -> str:
    from ..nikke_character.draw import upper_body_placement, _scale_placement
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
        anchor = hero_anchor or {}
        ax = anchor.get('x') if anchor.get('matched', True) else None
        raw_place = upper_body_placement(
            hero_art_url,
            width=STAGE_WIDTH,
            height=STAGE_HEIGHT,
            full_bounds=hero_full_bounds,
            anchor_x=ax,
            anchor_y=anchor.get('y'),
            head_top=anchor.get('head_top'),
        )
        hero_style = (
            _scale_placement(raw_place, STAGE_WIDTH, STAGE_SCALE, ax)
            or f'width:{STAGE_WIDTH}px;height:{STAGE_HEIGHT}px;left:0px;top:0px'
        )
        result['hero_art_url'] = hero_art_url
        result['hero_art_style'] = hero_style
        result['hero_shadow_url'], result['hero_shadow_style'] = portrait_shadow(
            hero_art_url,
            hero_style,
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

    art = await prepare_self_check_art()
    html = render_self_check_html(
        data,
        card_theme=card_theme,
        hero_art_url=art.get('url', ''),
        hero_full_bounds=art.get('bounds'),
        hero_anchor=art.get('anchor'),
    )
    return await render_html(html, root_width=1280, dpi=144)
