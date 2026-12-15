"""Reviewed local card wallpapers and compact-card geometry, with no HTTP."""
from __future__ import annotations
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
import random
from PIL import Image,ImageFilter
from .glass_settings import blur_radius
from .glass import compose_frost, image_uri

from ..nikke_resource.media import IMAGE_EXTENSIONS, landscape_dirs, media_path
BACKGROUND_ROOT = media_path('card_bg')


def background_candidates(theme='dark'):
    from .background_sources import get_background_provider
    resolved = 'light' if theme == 'official' else theme
    return tuple(sorted(
        p for p in get_background_provider().candidates(resolved)
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    ))


def choose_background(theme='dark'):
    choices=background_candidates(theme)
    if not choices:
        raise ValueError('对应主题card_bg背景缺失，请检查安装素材')
    return random.choice(choices)


@dataclass(frozen=True)
class CompactGeometry:
    width: int
    height: int
    aggregate_height: int
    main_height: int
    boxes: tuple
    portrait_height: int
    tools_top: int
    gear_top: int
    gear_height: int


COMPACT_WIDTH = 570
COMPACT_HEIGHT = 1048


def compact_geometry(aggregate_count=0):
    # v2 compact layout is 570x1048; glass panels are rendered by CSS Bento cards
    # so the backdrop must not bake misaligned v1 frost boxes onto the scene.
    aggregate_height = 196
    portrait_height = 556
    main_height = 820
    top = 154
    tools_top = top + portrait_height + 10
    gear_top = top + aggregate_height + 10
    gear_height = 146
    boxes = (
        (16, 16, 538, 126),
        (16, top, 280, portrait_height),
        (16, tools_top, 280, 114),
        (16, tools_top + 124, 280, 78),
        (16, tools_top + 212, 280, 42),
        (306, top, 248, aggregate_height),
        *((306, gear_top + i * (gear_height + 10), 248, gear_height) for i in range(4)),
    )
    return CompactGeometry(COMPACT_WIDTH, COMPACT_HEIGHT, aggregate_height, main_height, boxes, portrait_height, tools_top, gear_top, gear_height)


@lru_cache(maxsize=18)
def _backdrop(path_string,mtime_ns,size,width,height,boxes,theme,strength,dpr=1.0):
    path=Path(path_string)
    with Image.open(path) as original:
        source=original.convert('RGBA')
    # Single-step scale to exact output physical pixels (shrink if wider, stretch if narrower)
    scale=max(width/source.width,height/source.height)
    source=source.resize((round(source.width*scale),round(source.height*scale)),Image.Resampling.LANCZOS)
    x=max(0,(source.width-width)//2)
    y=max(0,round((source.height-height)*.46))
    scene=source.crop((x,y,x+width,y+height))
    if strength > 0:
        scene=scene.filter(ImageFilter.GaussianBlur(blur_radius(strength)*dpr))
    # Only a light veil; CSS .bento-card/.gear draws the glass panels cleanly.
    veil=(4,10,22,22) if theme=='dark' else (250,253,255,18)
    scene=Image.alpha_composite(scene,Image.new('RGBA',scene.size,veil))
    return image_uri(scene)


def compact_backdrop(theme,geometry,strength=0,*,dpi=None):
    from .theme import effective_dpr
    dpr = effective_dpr(dpi)
    phys_w = max(1, round(geometry.width * dpr))
    phys_h = max(1, round(geometry.height * dpr))
    try:
        chosen=choose_background(theme)
        stat=chosen.stat()
        return {'compact_background_uri':_backdrop(str(chosen.resolve()),stat.st_mtime_ns,stat.st_size,
                  phys_w,phys_h,geometry.boxes,theme,strength,dpr),
                'compact_background_name':chosen.name,'compact_geometry':geometry}
    except (ValueError, OSError):
        from .glass import abstract_scene
        scene = abstract_scene(phys_w, phys_h, theme)
        return {'compact_background_uri': image_uri(scene),
                'compact_background_name': 'abstract-fallback', 'compact_geometry': geometry}


WIDE_WIDTH = 1228
WIDE_HEIGHT = 810


def wide_background_candidates(theme=None):
    if theme == 'official':
        theme = 'light'
    themes = ('light',) if theme == 'light' else ('dark',) if theme == 'dark' else ('light', 'dark')
    found = []
    for t in themes:
        for d in landscape_dirs(t):
            if d.is_dir():
                files = sorted(
                    p for p in d.iterdir()
                    if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
                )
                if files:
                    found.extend(files)
                    break
    return tuple(found)


@lru_cache(maxsize=18)
def _wide_photo(path_string,mtime_ns,size,width,height,strength=0,dpr=1.0):
    from PIL import ImageOps
    with Image.open(path_string) as original:
        scene = ImageOps.fit(original.convert('RGB'), (width, height),
                             method=Image.Resampling.LANCZOS, centering=(.5,.5))
    if strength > 0:
        scene = scene.filter(ImageFilter.GaussianBlur(blur_radius(strength)*dpr))
    return image_uri(scene)


def wide_backdrop(theme='light', strength=0, *, background_name=None, dpi=None):
    """Single-step scale to exact output physical pixels (shrink if wider, stretch if narrower)."""
    from .theme import effective_dpr
    dpr = effective_dpr(dpi)
    phys_w = max(1, round(WIDE_WIDTH * dpr))
    phys_h = max(1, round(WIDE_HEIGHT * dpr))
    choices = wide_background_candidates(theme)
    if not choices:
        from .glass import abstract_scene
        return dict(wide_background_uri=image_uri(abstract_scene(phys_w, phys_h, theme)),
                    wide_background_name='abstract-fallback')
    chosen = next((p for p in choices if p.name == background_name), None) or random.choice(choices)
    try:
        stat = chosen.stat()
        return dict(wide_background_uri=_wide_photo(str(chosen.resolve()), stat.st_mtime_ns, stat.st_size, phys_w, phys_h, strength, dpr),
                    wide_background_name=chosen.name)
    except OSError:
        from .glass import abstract_scene
        return dict(wide_background_uri=image_uri(abstract_scene(phys_w, phys_h, theme)),
                    wide_background_name='abstract-fallback')
