"""Background source extension point: external aliceuid_pic/portrait -> legacy card_bg."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from ..nikke_resource.media import IMAGE_EXTENSIONS, media_path, portrait_dirs

LOCAL_ROOT = media_path('card_bg')


def _scan_images(directory: Path, *, prefix: str | None = None) -> tuple[Path, ...]:
    if not directory.is_dir():
        return ()
    files = []
    for p in sorted(directory.iterdir()):
        if not p.is_file() or p.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        if prefix is not None and not p.name.startswith(prefix):
            continue
        files.append(p)
    return tuple(files)


class BackgroundProvider(Protocol):
    source_name: str
    def candidates(self, theme: str) -> tuple[Path, ...]: ...
    async def prepare(self, theme: str) -> tuple[Path, ...]: ...


class LocalBackgroundProvider:
    source_name = 'local-card-bg'

    def __init__(self, root=None):
        self.custom_root = Path(root) if root else None

    def candidates(self, theme):
        if theme == 'official':
            theme = 'light'
        if theme not in ('dark', 'light'):
            raise ValueError('unknown background theme')
        legacy_prefix = '暗色背景' if theme == 'dark' else '亮色背景'
        if self.custom_root is not None:
            return _scan_images(self.custom_root, prefix=legacy_prefix)
        for directory in portrait_dirs(theme):
            if directory.name == legacy_prefix or directory.name == 'card_bg':
                found = _scan_images(directory, prefix=legacy_prefix)
            else:
                found = _scan_images(directory)
            if found:
                return found
        return ()

    async def prepare(self, theme):
        return self.candidates(theme)


class OnlineBackgroundProviderReserved:
    """Reserved async download boundary; actual sync lives in nikke_resource.pic_sync."""
    source_name = 'online-reserved-disabled'

    def candidates(self, theme):
        return ()

    async def prepare(self, theme):
        raise NotImplementedError('在线背景由 pic_sync 统一管理')


_provider: BackgroundProvider = LocalBackgroundProvider()


def get_background_provider():
    return _provider


def register_background_provider(provider: BackgroundProvider):
    """Trusted code extension, not a public arbitrary-URL API."""
    global _provider
    if not callable(getattr(provider, 'candidates', None)) or not callable(getattr(provider, 'prepare', None)):
        raise TypeError('background provider contract incomplete')
    _provider = provider
