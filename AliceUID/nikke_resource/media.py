"""Media path resolution: external resource/ (flat layout) -> legacy bundled -> fallback."""
from __future__ import annotations

import json
from pathlib import Path
import tempfile

PLUGIN_ROOT = Path(__file__).resolve().parents[2]
IMAGE_EXTENSIONS = ('.jpg', '.jpeg', '.png', '.webp')
FONT_EXTENSIONS = ('.ttf', '.otf', '.ttc')


def media_root() -> Path:
    mapping = PLUGIN_ROOT.parent / 'workspace_paths.json'
    if mapping.is_file():
        value = json.loads(mapping.read_text('utf-8')).get('media_root')
        if value:
            return Path(value) / 'AliceUID'
    return PLUGIN_ROOT


def media_path(relative: str) -> Path:
    return media_root() / relative


def external_resource_root() -> Path | None:
    """Return MAIN_PATH / 'resource' when GsCore data_store is available."""
    try:
        from gsuid_core.data_store import get_res_path
        return Path(get_res_path()) / 'AliceUID' / 'resource'
    except (ImportError, AttributeError, RuntimeError):
        return None


def resource_upload_dir(*parts: str) -> str:
    """Return an absolute directory string under get_res_path()/AliceUID/resource for GsFilesUploadConfig."""
    ext = external_resource_root()
    if ext is not None:
        target = ext.joinpath(*parts)
    else:
        target = Path(tempfile.gettempdir()) / 'AliceUID' / 'resource'
        target = target.joinpath(*parts)
    return str(target)


def theme_folder(theme: str) -> str:
    return 'day' if theme == 'light' else 'night'


def portrait_dirs(theme: str) -> tuple[Path, ...]:
    folder = theme_folder(theme)
    ext = external_resource_root()
    dirs = []
    if ext is not None:
        dirs.append(ext / 'aliceuid_pic' / 'portrait' / folder)
    dirs.append(media_path('card_bg') / 'portrait' / folder)
    dirs.append(media_path('card_bg'))
    return tuple(dirs)


def landscape_dirs(theme: str) -> tuple[Path, ...]:
    folder = theme_folder(theme)
    ext = external_resource_root()
    dirs = []
    if ext is not None:
        dirs.append(ext / 'aliceuid_pic' / 'landscape' / folder)
    dirs.append(media_path('card_bg') / 'wallpaper' / folder)
    return tuple(dirs)


def login_wallpaper_dirs(mode: str) -> tuple[Path, ...]:
    folder = 'day' if mode in ('day', 'light') else 'night'
    ext = external_resource_root()
    dirs = []
    if ext is not None:
        dirs.append(ext / 'aliceuid_pic' / 'wallpaper' / folder)
    dirs.append(media_path('card_bg') / 'login_wallpaper' / folder)
    return tuple(dirs)


def font_dirs() -> tuple[Path, ...]:
    ext = external_resource_root()
    dirs = []
    if ext is not None:
        dirs.append(ext / 'formts')
    dirs.append(media_path('formts'))
    return tuple(dirs)
