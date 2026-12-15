"""Lazy GsCore configuration and shared renderer-safe card theme tokens."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from functools import lru_cache
import base64
import io
import threading
from weakref import WeakKeyDictionary

THEME_RANDOM_STRATEGIES = ('纯随机', '交替', '昼夜')
RANDOM_THEMES = ('light', 'dark', 'official')
_DAY_LIGHT_THEMES = ('light', 'official')
_ALT_LOCK = threading.Lock()
_ALT_NEXT = 'light'
_TASK_ALT_THEME: WeakKeyDictionary = WeakKeyDictionary()
_TASK_DAY_THEME: WeakKeyDictionary = WeakKeyDictionary()
_BJ_TZ = timezone(timedelta(hours=8))


def _configured(key: str, allowed: tuple[str, ...], default: str) -> str:
    try:
        from ..nikke_config.config import AliceUIDConfig
        value = AliceUIDConfig.get_config(key).data
    except (ImportError, AttributeError, KeyError, RuntimeError):
        value = default
    return value if value in allowed else default


def get_theme_random_strategy() -> str:
    return _configured('AliceUID_ThemeRandomStrategy', THEME_RANDOM_STRATEGIES, '纯随机')


def _day_night_theme(now: datetime | None = None) -> str:
    import random
    dt = now.astimezone(_BJ_TZ) if now is not None else datetime.now(_BJ_TZ)
    if not (6 <= dt.hour < 18):
        return 'dark'
    if now is not None:
        return random.choice(_DAY_LIGHT_THEMES)
    try:
        task = asyncio.current_task()
    except RuntimeError:
        task = None
    if task is not None and task in _TASK_DAY_THEME:
        return _TASK_DAY_THEME[task]
    chosen = random.choice(_DAY_LIGHT_THEMES)
    if task is not None:
        _TASK_DAY_THEME[task] = chosen
    return chosen


def _next_alternating_theme() -> str:
    """Advance alternating cursor once per async request task (or per call in sync mode)."""
    try:
        task = asyncio.current_task()
    except RuntimeError:
        task = None
    if task is not None and task in _TASK_ALT_THEME:
        return _TASK_ALT_THEME[task]
    global _ALT_NEXT
    with _ALT_LOCK:
        cur = _ALT_NEXT if _ALT_NEXT in RANDOM_THEMES else RANDOM_THEMES[0]
        _ALT_NEXT = RANDOM_THEMES[(RANDOM_THEMES.index(cur) + 1) % len(RANDOM_THEMES)]
    if task is not None:
        _TASK_ALT_THEME[task] = cur
    return cur


def resolve_random_color(*, strategy: str | None = None, now: datetime | None = None) -> str:
    import random
    strat = strategy if strategy in THEME_RANDOM_STRATEGIES else get_theme_random_strategy()
    if strat == '昼夜':
        return _day_night_theme(now)
    if strat == '交替':
        return _next_alternating_theme()
    return random.choice(RANDOM_THEMES)


def get_card_theme(theme: str | None = None, default: str = 'random') -> str:
    if theme in ('light', 'dark', 'official'):
        return theme
    selected = theme if theme == 'random' else get_card_theme_mode(default)
    if selected == 'random':
        return resolve_random_color()
    return selected


def get_card_theme_mode(default='random'):
    """Stable cache identity; resolves concrete theme under 交替/昼夜 so per-theme caches work."""
    raw = _configured('AliceUID_CardTheme', ('light', 'dark', 'official', 'random'), default if default in ('light', 'dark', 'official', 'random') else 'random')
    if raw == 'random':
        strat = get_theme_random_strategy()
        if strat == '昼夜':
            return _day_night_theme()
        if strat == '交替':
            return _next_alternating_theme()
    return raw


_COMMAND_THEME_TOKENS = {
    '官方': 'official',
    '亮色': 'light',
    '暗色': 'dark',
}


def parse_theme_token(token: str | None) -> str | None:
    """Map single-command theme suffix ('官方'/'亮色'/'暗色') to internal theme key."""
    return _COMMAND_THEME_TOKENS.get(str(token or '').strip())


def get_card_style(style: str | None = None) -> str:
    from .layouts import character_layout_keys
    if style in character_layout_keys():
        return style
    return get_character_style()


def card_theme(theme: str | None = None) -> dict:
    resolved = apply_theme({}, theme, with_wallpaper=False)
    return dict(resolved['theme'], card_theme=resolved['card_theme'])


CHARACTER_THEMES = ('纵版亮色', '纵版暗色', '横版亮色', '横版暗色', '横版官方', '纵版官方')
LEGACY_STYLE_MAP = {
    'compact_light': '纵版亮色',
    'compact_dark': '纵版暗色',
    'compact_official': '纵版官方',
    'wide_light': '横版亮色',
    'wide_dark': '横版暗色',
    'wide_official': '横版官方',
}
STYLE_LAYOUT_THEME = {
    '纵版亮色': ('compact', 'light'),
    '纵版暗色': ('compact', 'dark'),
    '纵版官方': ('compact', 'official'),
    '横版亮色': ('wide', 'light'),
    '横版暗色': ('wide', 'dark'),
    '横版官方': ('wide', 'official'),
}
CHARACTER_RANDOM_MODES = ('关闭随机', '横版随机', '纵版随机', '全部随机')
LEGACY_RANDOM_MAP = {
    'off': '关闭随机',
    'wide': '横版随机',
    'compact': '纵版随机',
    'all': '全部随机',
}


def normalize_character_style(value: object, *, default: str = '横版亮色') -> str:
    text = str(value or '').strip()
    if text in STYLE_LAYOUT_THEME:
        return text
    return LEGACY_STYLE_MAP.get(text, default)


def normalize_character_random(value: object, *, default: str = '关闭随机') -> str:
    text = str(value or '').strip()
    if text in CHARACTER_RANDOM_MODES:
        return text
    return LEGACY_RANDOM_MAP.get(text, default)


def character_presentation_mode():
    try:
        from ..nikke_config.config import AliceUIDConfig
        fixed_raw = AliceUIDConfig.get_config('AliceUID_CharacterCardStyle').data
        random_raw = AliceUIDConfig.get_config('AliceUID_CharacterRandomTheme').data
    except (ImportError, AttributeError, KeyError, RuntimeError):
        fixed_raw, random_raw = '横版亮色', '关闭随机'
    fixed = normalize_character_style(fixed_raw)
    rnd = normalize_character_random(random_raw)
    result = dict(fixed=fixed, random=rnd)
    if rnd != '关闭随机':
        strat = get_theme_random_strategy()
        if strat in ('交替', '昼夜'):
            result['strategy'] = strat
            result['resolved_color'] = resolve_random_color(strategy=strat)
    return result


def get_character_style(default='wide'):
    fixed = character_presentation_mode()['fixed']
    return STYLE_LAYOUT_THEME.get(fixed, (default, 'light'))[0]


def resolve_character_presentation(style=None, theme=None):
    """Choose once per new paint; the image cache keys the stable mode, not a random draw."""
    import random
    from .layouts import character_layout_keys
    mode = character_presentation_mode()
    if style in STYLE_LAYOUT_THEME:
        layout, color = STYLE_LAYOUT_THEME[style]
    elif style in LEGACY_STYLE_MAP:
        layout, color = STYLE_LAYOUT_THEME[LEGACY_STYLE_MAP[style]]
    elif style in character_layout_keys():
        layout = style
        color = STYLE_LAYOUT_THEME[mode['fixed']][1]
    elif style:
        layout = 'compact'
        color = STYLE_LAYOUT_THEME[mode['fixed']][1]
    else:
        if mode['random'] == '关闭随机':
            layout, color = STYLE_LAYOUT_THEME[mode['fixed']]
        elif mode['random'] == '横版随机':
            layout = 'wide'
            color = mode.get('resolved_color') or resolve_random_color()
        elif mode['random'] == '纵版随机':
            layout = 'compact'
            color = mode.get('resolved_color') or resolve_random_color()
        else:  # 全部随机
            layout = random.choice(('wide', 'compact'))
            color = mode.get('resolved_color') or resolve_random_color()
    if theme in ('light', 'dark', 'official'):
        color = theme
    elif theme == 'random':
        color = resolve_random_color()
    return layout, color


V2_UNIFIED_ACCENTS = {
    'light': '#D43D51',
    'dark': '#F6C15C',
    'soft_light': 'rgba(212,61,81,0.12)',
    'soft_dark': 'rgba(246,193,92,0.16)',
    'border_light': 'rgba(212,61,81,0.32)',
    'border_dark': 'rgba(246,193,92,0.38)',
}

V2_PALETTES = {
    'light': {
        'page_bg': '#E6EEF8',
        'ink': '#142234',
        'muted': '#465B75',
        'line': 'rgba(25,50,82,0.18)',
        'glass_bg': 'linear-gradient(180deg, rgba(255,255,255,0.72) 0%, rgba(255,255,255,0.56) 100%)',
        'glass_border': 'rgba(255,255,255,0.92)',
        'glass_shadow': '0 8px 24px rgba(14,34,62,0.14), inset 0 1px 1px rgba(255,255,255,0.96)',
        'inner_top': 'rgba(255,255,255,0.88)',
        'slot_bg': 'rgba(255,255,255,0.44)',
        'empty_slot_bg': 'rgba(255,255,255,0.22)',
        'icon_stage_bg': 'rgba(255,255,255,0.48)',
        'portrait_stage_bg': 'rgba(255,255,255,0.42)',
        'sub_border': 'rgba(255,255,255,0.78)',
        'pill_bg': 'rgba(255,255,255,0.82)',
        'pill_inner_bg': 'rgba(255,255,255,0.52)',
        'line_normal_bg': 'rgba(255,255,255,0.46)',
        'line_normal_border': 'rgba(255,255,255,0.78)',
        'stage_tag': '#1C304A',
        'credit_ink': '#2D4159',
    },
    'dark': {
        'page_bg': '#0A1220',
        'ink': '#F2F7FF',
        'muted': '#B2C6DE',
        'line': 'rgba(176,208,242,0.24)',
        'glass_bg': 'linear-gradient(180deg, rgba(16,28,48,0.80) 0%, rgba(10,18,34,0.68) 100%)',
        'glass_border': 'rgba(176,208,242,0.36)',
        'glass_shadow': '0 10px 28px rgba(2,6,14,0.46), inset 0 1px 1px rgba(255,255,255,0.18)',
        'inner_top': 'rgba(255,255,255,0.18)',
        'slot_bg': 'rgba(255,255,255,0.08)',
        'empty_slot_bg': 'rgba(255,255,255,0.035)',
        'icon_stage_bg': 'rgba(255,255,255,0.11)',
        'portrait_stage_bg': 'rgba(10,18,34,0.52)',
        'sub_border': 'rgba(176,208,242,0.22)',
        'pill_bg': 'rgba(10,18,34,0.80)',
        'pill_inner_bg': 'rgba(255,255,255,0.10)',
        'line_normal_bg': 'rgba(255,255,255,0.065)',
        'line_normal_border': 'rgba(176,208,242,0.18)',
        'stage_tag': '#DCE8F7',
        'credit_ink': '#C9D8EB',
    },
}


def _scale_alpha(base_alpha: float, transparency: int) -> float:
    from .glass_settings import TRANSPARENCY_DEFAULT
    lvl = max(0, min(100, int(transparency)))
    if lvl == TRANSPARENCY_DEFAULT:
        return base_alpha
    if lvl > TRANSPARENCY_DEFAULT:
        t = (lvl - TRANSPARENCY_DEFAULT) / (100 - TRANSPARENCY_DEFAULT)
        return base_alpha * (1.0 - t)
    t = (TRANSPARENCY_DEFAULT - lvl) / TRANSPARENCY_DEFAULT
    return base_alpha + (1.0 - base_alpha) * t


PAGE_SCRIM_BASE_ALPHA = 0.48
MAX_SCENE_SIDE = 8192  # pytakumi 图像解码器单边上限，超过即 RuntimeError
MAX_SCENE_PIXELS = 20_000_000


def page_scrim(theme: str = 'light', transparency: int | None = None) -> str:
    """Full-page scrim gradient alpha tied to AliceUID_CardTransparency."""
    if theme == 'official':
        return 'rgba(232,240,250,0.08)'
    from .glass_settings import get_card_transparency, valid_transparency
    level = transparency if valid_transparency(transparency) else get_card_transparency()
    alpha = _scale_alpha(PAGE_SCRIM_BASE_ALPHA, level)
    rgb = '10,18,34' if theme == 'dark' else '255,255,255'
    return f'rgba({rgb},{alpha:.2f})'


def glass_gradient(theme: str = 'light', transparency: int | None = None) -> str:
    """Return unified glass panel & Powered By pill gradient for transparency level (0=solid, 50=base, 100=clear)."""
    from .glass_settings import get_card_transparency, valid_transparency
    lvl = transparency if valid_transparency(transparency) else get_card_transparency()
    if theme == 'dark':
        a_top = _scale_alpha(0.80, lvl)
        a_bot = _scale_alpha(0.68, lvl)
        return f'linear-gradient(180deg, rgba(16,28,48,{a_top:.2f}) 0%, rgba(10,18,34,{a_bot:.2f}) 100%)'
    a_top = _scale_alpha(0.72, lvl)
    a_bot = _scale_alpha(0.56, lvl)
    return f'linear-gradient(180deg, rgba(255,255,255,{a_top:.2f}) 0%, rgba(255,255,255,{a_bot:.2f}) 100%)'


def v2_theme_tokens(element_key: str | None = None, theme: str = 'light', *, transparency: int | None = None) -> dict:
    """Return unified Bento v2 palette and theme accent tokens (gold on dark, crimson on light)."""
    color = 'dark' if theme == 'dark' else 'light'
    acc = V2_UNIFIED_ACCENTS
    palette = dict(V2_PALETTES[color])
    palette['glass_bg'] = glass_gradient(color, transparency=transparency)
    return {
        'palette': palette,
        'element_accent': acc[color],
        'element_accent_soft': acc[f'soft_{color}'],
        'element_accent_border': acc[f'border_{color}'],
    }


@lru_cache(maxsize=1)
def official_diag_uris() -> tuple[str, str]:
    """Cached subtle 45-deg tactical stripe PNG data URIs for NIKKE_OFFICIAL v3."""
    from PIL import Image, ImageDraw
    def _build(rgba: tuple[int, int, int, int]) -> str:
        im = Image.new('RGBA', (24, 24), (0, 0, 0, 0))
        draw = ImageDraw.Draw(im)
        for offset in range(-24, 48, 6):
            draw.line((offset, 24, offset + 24, 0), fill=rgba, width=1)
        buf = io.BytesIO()
        im.save(buf, format='PNG')
        return 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode('ascii')
    return _build((140, 205, 255, 11)), _build((255, 255, 255, 14))


@lru_cache(maxsize=1)
def light_texture_uri() -> str:
    """Tiny deterministic abstract texture; no downloaded material."""
    from PIL import Image
    image = Image.new('RGBA', (96, 96))
    image.putdata([(80, 102, 130, 5 if (x * 17 + y * 29) % 11 == 0 else 0)
                   for y in range(96) for x in range(96)])
    output = io.BytesIO()
    image.save(output, format='PNG')
    return 'data:image/png;base64,' + base64.b64encode(output.getvalue()).decode('ascii')


def configured_render_dpi() -> int:
    try:
        from ..nikke_config.config import AliceUIDConfig
        dpi = int(AliceUIDConfig.get_config('AliceUID_RenderDpi').data or 144)
        return max(72, min(288, dpi))
    except (ImportError, AttributeError, KeyError, RuntimeError, TypeError, ValueError):
        return 144


def effective_dpr(dpi: int | None = None) -> float:
    raw = configured_render_dpi() if dpi is None else int(dpi)
    return max(1.0, min(3.0, float(raw) / 96.0))


def apply_theme(context: dict, theme: str | None = None, *, scene_width=1000, scene_height=1400, with_wallpaper=True, boxes=None, dpi: int | None = None, smart_focus: bool = False) -> dict:
    """Return a context copy with card_theme name, theme tokens and texture URI."""
    from .glass_settings import capture_glass, blur_radius
    from ..nikke_commands import command_prefix
    context = capture_glass(context)
    theme = theme if theme in ('light', 'dark', 'official') else get_card_theme()
    dark = theme == 'dark'
    tokens = dict(page='#141c28' if dark else '#e9eef4',
                  ink='#f1f5fc' if dark else '#182536',
                  muted='#bdcce0' if dark else '#35475d',
                  accent='#81c8ff' if dark else '#124c77',
                  line='#4b5e76' if dark else '#ced8e3',
                  panel='#263448' if dark else '#f6f8fb',
                  glass='rgba(31,44,62,.91)' if dark else 'rgba(250,253,255,.88)',
                  surface_glass='rgba(20,32,50,.80)' if dark else 'rgba(248,251,255,.80)',
                  container_glass='rgba(20,32,50,.30)' if dark else 'rgba(248,251,255,.30)',
                  soft='#334359' if dark else '#e6edf5',
                  texture_uri=light_texture_uri())
    from .glass import abstract_scene, apply_panel_blur, image_uri
    dpr = effective_dpr(dpi)
    phys_w = max(1, round(scene_width * dpr))
    phys_h = max(1, round(scene_height * dpr))
    # 双约束：像素总量（PIL 侧壁纸预算）+ 单边长度（pytakumi 解码器硬上限）。
    area_scale = (MAX_SCENE_PIXELS / (phys_w * phys_h)) ** 0.5 if phys_w * phys_h > MAX_SCENE_PIXELS else 1.0
    side_scale = MAX_SCENE_SIDE / max(phys_w, phys_h) if max(phys_w, phys_h) > MAX_SCENE_SIDE else 1.0
    scale_down = min(area_scale, side_scale)
    if scale_down < 1.0:
        phys_w = max(1, round(phys_w * scale_down))
        phys_h = max(1, round(phys_h * scale_down))
        box_scale = dpr * scale_down
    else:
        box_scale = dpr
    bg_source = 'local-card-bg'
    if with_wallpaper:
        from .wallpaper import wallpaper_scene
        from PIL import ImageFilter
        try:
            scene = wallpaper_scene(phys_w, phys_h, theme, smart_focus=smart_focus)
        except FileNotFoundError:
            scene = abstract_scene(phys_w, phys_h, theme)
            bg_source = 'abstract-fallback'
        bg_strength = context['glass_strength']
        card_blur = context['card_blur']
        if boxes:
            if bg_strength > 0:
                scene = scene.filter(ImageFilter.GaussianBlur(blur_radius(bg_strength) * box_scale))
            if card_blur > 0:
                scaled_boxes = tuple(
                    ((round(x * box_scale), round(y * box_scale), round(bw * box_scale), round(bh * box_scale)), max(1, round(r * box_scale)))
                    for (x, y, bw, bh), r in boxes
                )
                scene = apply_panel_blur(scene, scaled_boxes, blur_radius(card_blur) * box_scale, theme=theme)
        else:
            effective = max(bg_strength, card_blur)
            if effective > 0:
                scene = scene.filter(ImageFilter.GaussianBlur(blur_radius(effective) * box_scale))
        photo_uri = image_uri(scene)
    else:
        photo_uri = ''
    if theme == 'official':
        diag_dark, diag_light = official_diag_uris()
    else:
        diag_dark, diag_light = '', ''
    return dict(context, command_prefix=command_prefix(), card_theme=theme, theme=tokens, texture_uri=tokens['texture_uri'],
                frost_scene_uri=photo_uri, frost_panel_uri='',
                official_diag_dark_uri=diag_dark, official_diag_light_uri=diag_light,
                background_source=bg_source, background_scene_width=scene_width, background_scene_height=scene_height)


WIDE_ART_BASE_SCALE = 0.825
WIDE_ART_SCALE_KEY = 'AliceUID_WideArtScaleOffset'


def parse_wide_art_scale_offset(value) -> int:
    """Parse a wide-card portrait scale offset percentage in [-100, 100]."""
    import re
    if isinstance(value, bool):
        raise ValueError('缩放微调不能为布尔值')
    if isinstance(value, int):
        offset = value
    elif isinstance(value, str):
        text = value.strip()
        if text.endswith('%'):
            text = text[:-1].strip()
        if not re.fullmatch(r'[+-]?\d+', text):
            raise ValueError('请输入 -100 到 +100 之间的整数百分比')
        offset = int(text)
    else:
        raise ValueError('请输入 -100 到 +100 之间的整数百分比')
    if not -100 <= offset <= 100:
        raise ValueError('缩放微调范围须在 -100 到 +100 之间')
    return offset


def normalize_wide_art_scale_offset(value) -> str:
    try:
        return str(parse_wide_art_scale_offset(value))
    except ValueError:
        return '0'


def get_wide_art_scale_offset() -> int:
    try:
        from ..nikke_config.config import AliceUIDConfig
        raw = AliceUIDConfig.get_config(WIDE_ART_SCALE_KEY).data
        return parse_wide_art_scale_offset(raw)
    except (ImportError, AttributeError, KeyError, TypeError, ValueError):
        return 0
