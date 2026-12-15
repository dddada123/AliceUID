"""个人名片 HTML 渲染。"""
from __future__ import annotations

from pathlib import Path

from jinja2 import Environment, FileSystemLoader, select_autoescape
from ..nikke_render.theme import apply_theme, v2_theme_tokens
from .presentation import profile_lead_index


TEMPLATE_DIR = Path(__file__).parent.parent / "templates"

_env = Environment(
    loader=FileSystemLoader(str(TEMPLATE_DIR)),
    autoescape=select_autoescape(["html", "xml"]),
)


def render_profile_html(context: dict) -> str:
    from datetime import datetime, timedelta, timezone
    from ..nikke_render.card_background import wide_backdrop
    from ..nikke_character.draw import upper_body_placement, portrait_placement, _scale_placement
    from ..nikke_render.icon_effects import portrait_shadow, prepare_light_icon
    from ..nikke_render.fonts import apply_font_html
    from ..nikke_resource.cache import PLACEHOLDER
    result = apply_theme(context, context.get('card_theme'), with_wallpaper=False)
    result.update(wide_backdrop(result['card_theme'], result.get('glass_strength', 0), background_name=context.get('wide_background_name')))
    defaults = [('作战人员', '—'), ('部队战斗力', '—'), ('时装', '—'), ('苏醒日', '—'), ('同步等级', '—'), ('超频模式', '—')]
    stats = list(result.get('stats') or [])
    for label, value in defaults[len(stats):]:
        stats.append(dict(label=label, value=value))
    result['stats'] = stats
    for key, labels in [('progress', ['主线 Normal', '主线 Hard', '无限之塔']), ('outpost', ['前哨等级', '基础设施核心', '循环室研究'])]:
        rows = list(result.get(key) or [])
        rows.extend(dict(label=label, value='—') for label in labels[len(rows):])
        result[key] = rows
    result.setdefault('corp_towers', [])
    team = [dict(row) for row in (result.get('top_nikke') or [])[:5]]
    lead_index = profile_lead_index(team)
    lead = dict(team[lead_index]) if team else dict(name='暂无展示角色', level='—', combat_text='—', rarity='—', role_icons=[], star_states=[], core_display='')
    lead_icon_theme = 'dark' if result['card_theme'] == 'official' else result['card_theme']
    lead_role_icons = []
    for icon in lead.get('role_icons') or []:
        fg, sh = prepare_light_icon(icon.get('icon_url'), lead_icon_theme)
        lead_role_icons.append(dict(icon, icon_url=fg, icon_shadow_url=sh))
    lead['role_icons'] = lead_role_icons
    result.update(top_nikke=team, lead=lead, squad_nikke=[row for index, row in enumerate(team) if index != lead_index])
    result['avatar_url'] = result.get('avatar_url') or PLACEHOLDER
    source = result.get('hero_art_url') or (lead.get('portrait_url') if not lead.get('portrait_missing', True) else lead.get('icon_url'))
    result['hero_art_url'] = source
    if source:
        if result.get('hero_art_kind') == 'full':
            anchor = result.get('hero_anchor') or {}
            ax = anchor.get('x') if anchor.get('matched', True) else None
            raw_placement = upper_body_placement(
                source, width=424, height=672,
                full_bounds=result.get('hero_full_bounds'),
                anchor_x=ax, anchor_y=anchor.get('y'), head_top=anchor.get('head_top'),
            )
            placement = _scale_placement(raw_placement, 424, 0.90, ax)
        else:
            placement = portrait_placement(source, 'portraits', 424, 672)
        if result.get('hero_art_kind') == 'full' and result.get('hero_sp_framing'):
            from ..nikke_resource.special_art import apply_sp_framing
            placement = apply_sp_framing(placement, result.get('hero_sp_framing'))
        result['hero_art_style'] = placement or 'width:424px;height:672px;left:0px;top:0px'
        result['hero_shadow_url'], result['hero_shadow_style'] = portrait_shadow(source, result['hero_art_style'], glow=result['card_theme'] == 'dark')
    else:
        result.update(hero_art_style='', hero_shadow_url='', hero_shadow_style='')
    try:
        stamp = datetime.fromisoformat(str(result.get('generated_at') or ''))
        if stamp.tzinfo:
            stamp = stamp.astimezone(timezone(timedelta(hours=8)))
    except (ValueError, TypeError):
        stamp = datetime.now(timezone(timedelta(hours=8)))
    result['credit_timestamp'] = stamp.strftime('%Y-%m-%d·%H:%M')

    # Bento v2 theme tokens (unified gold on dark, crimson on light)
    color = result['card_theme']
    v2_color = 'light' if color == 'official' else color
    v2_base = v2_theme_tokens(None, v2_color)
    result['palette'] = v2_base['palette']
    result['accent'] = v2_base['element_accent']
    result['lead_accent'] = v2_base['element_accent']
    result['lead_accent_soft'] = v2_base['element_accent_soft']
    result['lead_accent_border'] = v2_base['element_accent_border']
    for badge_key in ('neutral_frame', 'star_on', 'star_off', 'core_icon'):
        result.setdefault(badge_key, '')
    if not result.get('power_icon_url'):
        from ..nikke_resource.base_icons import STATIC_BADGES
        result['power_icon_url'] = 'data:image/png;base64,' + STATIC_BADGES['power']['base64']
    result['synchro_level'] = result['stats'][4]['value'] if len(result.get('stats') or ()) > 4 else ''
    result['squad_fallback'] = bool(result.get('team_source')) and result.get('team_source') != '个人主页展示队伍'
    result['lead_name_font_size'] = 20 if len(str(lead.get('name') or '')) >= 8 else 23
    corp_icons = result.get('_corp_icons') or {}
    corp_icon_theme = 'light' if color == 'official' else color
    towers = []
    for t in (result.get('corp_towers') or []):
        fg, sh = prepare_light_icon(t.get('icon_url') or corp_icons.get(t.get('label'), ''), corp_icon_theme)
        towers.append(dict(t, icon_url=fg, icon_shadow_url=sh))
    result['corp_towers'] = towers
    if not result.get('lead_corp_watermark_url'):
        # 复用与背景同源的亮/暗企业水印，避免主推铭牌黑标污染半透底水印
        wm_raw = next(
            (r.get('icon_url') for r in (team[lead_index].get('role_icons') or []) if isinstance(r, dict) and r.get('kind') == 'corporation' and r.get('icon_url')) if team else (),
            '',
        )
        if wm_raw:
            wm_fg, wm_sh = prepare_light_icon(wm_raw, corp_icon_theme)
            result['lead_corp_watermark_url'] = wm_fg
            result['lead_corp_watermark_shadow_url'] = wm_sh
        else:
            result['lead_corp_watermark_url'] = ''
            result['lead_corp_watermark_shadow_url'] = ''
    else:
        wm_fg, wm_sh = prepare_light_icon(result.get('lead_corp_watermark_url'), corp_icon_theme)
        result['lead_corp_watermark_url'] = wm_fg
        result['lead_corp_watermark_shadow_url'] = wm_sh
    from ..nikke_render.theme import official_diag_uris
    if color == 'official':
        diag_dark, diag_light = official_diag_uris()
        result['official_diag_dark_uri'] = diag_dark
        result['official_diag_light_uri'] = diag_light
    else:
        result['official_diag_dark_uri'] = ''
        result['official_diag_light_uri'] = ''
    result['font_family'] = 'MiSans'
    return apply_font_html(_env.get_template('profile.html').render(**result), embed=False)


async def draw_profile(context: dict, *, theme: str | None = None) -> bytes:
    from ..nikke_render.render import render_html
    from ..nikke_resource.service import get_resources
    from ..nikke_render.cache import get_card_cache, fingerprint, card_key
    from ..nikke_render.theme import get_card_theme, get_card_theme_mode
    from ..nikke_resource.special_art import special_art_cache_token
    resources = get_resources()
    if theme in ('light', 'dark', 'official'):
        context = dict(context, card_theme=theme)
        theme_slot = theme
    else:
        theme_slot = get_card_theme_mode()
    cache = get_card_cache() if context.get('_cache_scope') else None
    slot = fingerprint(['profile', 'alice-v1501-profile-1', context.get('_cache_scope'), theme_slot])
    dependencies = cache.dependencies(slot) if cache else []
    team = context.get('top_nikke') or []
    lead = team[profile_lead_index(team)] if team else {}
    lead_rid = lead.get('resource_id') if isinstance(lead, dict) else None
    lead_skin = resources._selected_skin(lead) if isinstance(lead, dict) and callable(getattr(resources, '_selected_skin', None)) else 0
    sp_token = special_art_cache_token(lead_rid, lead_skin)
    key = lambda: fingerprint([card_key(context, resources, dependencies=dependencies), sp_token, theme_slot])
    async def build():
        from ..nikke_resource.cache import track_assets
        with track_assets() as paths:
            prepared = await resources.prepare_profile(context)
            from .presentation import prepare_profile_art
            prepared = await prepare_profile_art(prepared, resources)
            if not prepared.get('card_theme'):
                prepared = dict(prepared, card_theme=get_card_theme(theme_slot))
        dependencies[:] = sorted(paths)
        dependency = key()
        image = await render_html(render_profile_html(prepared), root_width=1280)
        return image, dependency
    if not context.get('_cache_scope'):
        return (await build())[0]
    return await cache.get(slot, key, build, current=context.get('_current'), dependencies=dependencies)
