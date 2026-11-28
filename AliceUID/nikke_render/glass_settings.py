"""Shared background blur, card blur, and transparency-level settings across all card renderers."""
KEY = 'AliceUID_GlassStrength'
DEFAULT = 0
CARD_BLUR_KEY = 'AliceUID_CardBlur'
CARD_BLUR_DEFAULT = 0
TRANSPARENCY_KEY = 'AliceUID_CardTransparency'
TRANSPARENCY_DEFAULT = 50
RESOURCE_LAYOUT_KEY = 'AliceUID_ResourceCardLayout'
RESOURCE_LAYOUT_DEFAULT = '紧凑'
RESOURCE_LAYOUT_OPTIONS = ('紧凑', '详细')
VERSION = 'glass-v1404-1'


def valid_strength(value):
    return type(value) is int and 0 <= value <= 100


def valid_transparency(value):
    return type(value) is int and 0 <= value <= 100


def get_glass_strength():
    try:
        from ..nikke_config.config import AliceUIDConfig
        value = AliceUIDConfig.get_config(KEY).data
    except (ImportError, AttributeError, KeyError, RuntimeError, TypeError):
        return DEFAULT
    return value if valid_strength(value) else DEFAULT


def get_card_blur():
    try:
        from ..nikke_config.config import AliceUIDConfig
        value = AliceUIDConfig.get_config(CARD_BLUR_KEY).data
    except (ImportError, AttributeError, KeyError, RuntimeError, TypeError):
        return CARD_BLUR_DEFAULT
    return value if valid_strength(value) else CARD_BLUR_DEFAULT


def get_card_transparency():
    try:
        from ..nikke_config.config import AliceUIDConfig
        value = AliceUIDConfig.get_config(TRANSPARENCY_KEY).data
    except (ImportError, AttributeError, KeyError, RuntimeError, TypeError):
        return TRANSPARENCY_DEFAULT
    return value if valid_transparency(value) else TRANSPARENCY_DEFAULT


def get_resource_card_layout(override=None):
    if override in RESOURCE_LAYOUT_OPTIONS:
        return override
    try:
        from ..nikke_config.config import AliceUIDConfig
        value = AliceUIDConfig.get_config(RESOURCE_LAYOUT_KEY).data
    except (ImportError, AttributeError, KeyError, RuntimeError, TypeError):
        return RESOURCE_LAYOUT_DEFAULT
    return value if value in RESOURCE_LAYOUT_OPTIONS else RESOURCE_LAYOUT_DEFAULT


def capture_glass(context):
    bg_blur = context.get('glass_strength')
    if not valid_strength(bg_blur):
        bg_blur = get_glass_strength()
    card_blur = context.get('card_blur')
    if not valid_strength(card_blur):
        card_blur = get_card_blur()
    transparency = context.get('card_transparency')
    if not valid_transparency(transparency):
        transparency = get_card_transparency()
    return dict(
        context,
        glass_strength=bg_blur,
        card_blur=card_blur,
        card_transparency=transparency,
        glass_fingerprint=f'{VERSION}:{bg_blur}:{card_blur}:{transparency}',
    )


def blur_radius(strength):
    return (strength if valid_strength(strength) else DEFAULT) * 0.8
