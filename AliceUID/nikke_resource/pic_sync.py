"""External gallery & font sync engine with remote manifest, 3-tier fallback, and CDN speedtest."""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import ipaddress
import json
import os
from pathlib import Path, PurePosixPath
import time
from typing import Any
from urllib.parse import quote, urljoin, urlparse

import httpx

REMOTE_REPO = 'dddada123/AliceUID_PIC'
REMOTE_BRANCH = 'main'
REMOTE_MANIFEST_FILE = 'pic_manifest.json'
CACHE_MANIFEST_NAME = 'pic_manifest.cache.json'
_BJ_TZ = timezone(timedelta(hours=8))

MIRROR_NODES = (
    'gh-proxy.com',
    'hk.gh-proxy.com',
    'gh.dpik.top',
    'edgeone.gh-proxy.com',
)

MIRROR_OPTION_MAP = {
    'gh-proxy.com (推荐)': 'gh-proxy.com',
    '智能测速国内镜像 (国内免梯推荐)': 'auto',
    'hk.gh-proxy.com': 'hk.gh-proxy.com',
    'gh.dpik.top': 'gh.dpik.top',
    'edgeone.gh-proxy.com': 'edgeone.gh-proxy.com',
    'Github 原生拉取 (海外/代理专用)': 'direct',
}

_GITHUB_ALLOWED_HOSTS = {
    'raw.githubusercontent.com',
    'github.com',
    *MIRROR_NODES,
}

_ALLOWED_ASSET_PREFIXES = ('aliceuid_pic/', 'formts/')
_ALLOWED_ASSET_EXTS = {'.jpg', '.jpeg', '.png', '.webp', '.ttf', '.otf', '.ttc'}

_SYNC_LOCK = asyncio.Lock()
_BEST_NODE_CACHE: tuple[str, float] | None = None
_BEST_NODE_TTL = 1800.0
_STARTUP_TASK: asyncio.Task | None = None
_MAX_ASSET_BYTES = 40 * 1024 * 1024


@dataclass
class SyncReport:
    total: int = 0
    already: int = 0
    downloaded: int = 0
    updated: int = 0
    failed: int = 0
    used_mirror: str = ''
    manifest_source: str = 'bundled'
    manifest_changed: bool = False
    errors: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return self.failed == 0


def _bundled_manifest_path() -> Path:
    return Path(__file__).resolve().parents[1] / 'data' / 'pic_manifest.json'


def _resource_root() -> Path | None:
    from .media import external_resource_root
    ext = external_resource_root()
    if ext is not None:
        return ext
    try:
        from ..nikke_config.config import RESOURCE_PATH
        return RESOURCE_PATH
    except (ImportError, AttributeError, RuntimeError):
        return None


def _is_safe_rel_path(rel: str) -> bool:
    if not rel or '\\' in rel or rel.startswith('/') or '\x00' in rel:
        return False
    p = PurePosixPath(rel)
    if '..' in p.parts or p.is_absolute():
        return False
    if not any(rel.startswith(prefix) for prefix in _ALLOWED_ASSET_PREFIXES):
        return False
    return p.suffix.lower() in _ALLOWED_ASSET_EXTS


def _is_safe_public_https(url: str) -> bool:
    if not url:
        return True
    try:
        parsed = urlparse(url)
    except Exception:
        return False
    if parsed.scheme != 'https' or not parsed.hostname:
        return False
    if parsed.port not in (None, 443):
        return False
    host = parsed.hostname.lower()
    if host in ('localhost', 'localhost.localdomain') or host.endswith('.local'):
        return False
    try:
        ip = ipaddress.ip_address(host)
        if ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_reserved or ip.is_multicast:
            return False
    except ValueError:
        pass
    return True


def _validate_manifest(raw: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(raw, dict) or not isinstance(raw.get('assets'), list):
        raise ValueError('Manifest must be a dict with an assets list')
    clean_assets = []
    for item in raw['assets']:
        if not isinstance(item, dict):
            continue
        repo_path = str(item.get('repo_path') or '').strip()
        local_path = str(item.get('local_path') or repo_path).strip()
        if not (_is_safe_rel_path(repo_path) and _is_safe_rel_path(local_path)):
            continue
        img_url = str(item.get('imagehost_url') or '').strip()
        if img_url and not _is_safe_public_https(img_url):
            img_url = ''
        entry: dict[str, Any] = {
            'id': str(item.get('id') or Path(local_path).stem),
            'category': str(item.get('category') or 'other'),
            'repo_path': repo_path,
            'local_path': local_path,
            'imagehost_url': img_url,
            'sha256': str(item.get('sha256') or '').strip().lower(),
            'size': int(item.get('size') or 0),
        }
        raw_framing = item.get('framing')
        if isinstance(raw_framing, dict) and raw_framing:
            clean_framing: dict[str, float] = {}
            for fk in ('scale', 'offset_x', 'offset_y'):
                if fk in raw_framing:
                    try:
                        clean_framing[fk] = float(raw_framing[fk])
                    except (TypeError, ValueError):
                        pass
            if clean_framing:
                entry['framing'] = clean_framing
        clean_assets.append(entry)
    return {
        'schema_version': int(raw.get('schema_version') or 1),
        'repo': REMOTE_REPO,
        'branch': REMOTE_BRANCH,
        'probe_file': str(raw.get('probe_file') or 'README.md'),
        'assets': clean_assets,
        'synced_at': str(raw.get('synced_at') or ''),
    }


def _manifest_digest(manifest: dict[str, Any]) -> str:
    canonical = {k: v for k, v in manifest.items() if k != 'synced_at'}
    return hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def load_pic_manifest_with_source(resource_root: Path | None = None) -> tuple[dict[str, Any], str]:
    root = resource_root or _resource_root()
    if root is not None:
        cache_path = root / CACHE_MANIFEST_NAME
        if cache_path.is_file():
            try:
                data = _validate_manifest(json.loads(cache_path.read_text('utf-8')))
                if data['assets']:
                    return data, 'cache'
            except Exception:
                pass
    bundled = _bundled_manifest_path()
    if bundled.is_file():
        try:
            return _validate_manifest(json.loads(bundled.read_text('utf-8'))), 'bundled'
        except Exception:
            pass
    return {'schema_version': 1, 'repo': REMOTE_REPO, 'branch': REMOTE_BRANCH, 'probe_file': 'README.md', 'assets': []}, 'bundled'


def load_pic_manifest(resource_root: Path | None = None) -> dict[str, Any]:
    manifest, _ = load_pic_manifest_with_source(resource_root=resource_root)
    return manifest


def _mirror_mode(choice: str | None = None) -> str:
    if choice is None:
        try:
            from ..nikke_config.config import AliceUIDConfig
            choice = str(AliceUIDConfig.get_config('AliceUID_PicMirror').data or '')
        except Exception:
            choice = 'gh-proxy.com (推荐)'
    return MIRROR_OPTION_MAP.get(choice, 'gh-proxy.com')


def _mirror_order(mode: str, best_node: str | None = None) -> list[str]:
    if mode == 'auto':
        lead = best_node or MIRROR_NODES[0]
        return [lead] + [n for n in MIRROR_NODES if n != lead] + ['direct']
    if mode == 'direct':
        return ['direct'] + list(MIRROR_NODES)
    return [mode] + [n for n in MIRROR_NODES if n != mode] + ['direct']


def _raw_url(repo: str, branch: str, repo_path: str) -> str:
    encoded = quote(repo_path.lstrip('/'), safe='/')
    return f'https://raw.githubusercontent.com/{repo}/{branch}/{encoded}'


def _mirror_url(node: str, raw_url: str) -> str:
    return f'https://{node}/{raw_url}'


def _allowed_hosts(manifest: dict[str, Any]) -> set[str]:
    hosts = set(_GITHUB_ALLOWED_HOSTS)
    for item in manifest.get('assets') or ():
        img_url = str(item.get('imagehost_url') or '').strip()
        if _is_safe_public_https(img_url) and img_url:
            hosts.add(urlparse(img_url).hostname.lower())
    return hosts


def _validate_asset_bytes(data: bytes, repo_path: str, expected_sha256: str) -> bool:
    if not data or len(data) > _MAX_ASSET_BYTES:
        return False
    head = data[:64].lstrip().lower()
    if head.startswith((b'<!doctype', b'<html', b'<head', b'<body', b'{')):
        return False
    if expected_sha256:
        actual = hashlib.sha256(data).hexdigest().lower()
        if actual != expected_sha256.lower():
            return False
    ext = Path(repo_path).suffix.lower()
    if ext in ('.jpg', '.jpeg'):
        return data[:2] == b'\xff\xd8'
    if ext == '.png':
        return data[:8] == b'\x89PNG\r\n\x1a\n'
    if ext == '.webp':
        return data[:4] == b'RIFF' and data[8:12] == b'WEBP'
    if ext in ('.ttf', '.otf', '.ttc'):
        return data[:4] in (b'\x00\x01\x00\x00', b'OTTO', b'ttcf', b'true')
    return True


async def _fetch_https_bytes(
    url: str,
    allowed_hosts: set[str],
    *,
    trust_env: bool = False,
    timeout_s: float = 20.0,
) -> bytes:
    current = url
    async with httpx.AsyncClient(timeout=timeout_s, trust_env=trust_env, follow_redirects=False) as client:
        for _ in range(5):
            parsed = urlparse(current)
            host = (parsed.hostname or '').lower()
            if parsed.scheme != 'https' or host not in allowed_hosts:
                raise ValueError(f'Blocked URL host: {current}')
            resp = await client.get(current)
            if resp.status_code in (301, 302, 303, 307, 308):
                loc = resp.headers.get('location')
                if not loc:
                    raise ValueError('Redirect without location')
                current = urljoin(current, loc)
                continue
            resp.raise_for_status()
            return resp.content
    raise ValueError('Too many redirects')


async def select_best_mirror(manifest: dict[str, Any], *, force_retest: bool = False) -> str:
    """Concurrent CDN speedtest (10s fast + 20s deep probe) modeled after chisa_still_eating."""
    global _BEST_NODE_CACHE
    now = time.monotonic()
    if not force_retest and _BEST_NODE_CACHE is not None:
        cached_node, ts = _BEST_NODE_CACHE
        if now - ts < _BEST_NODE_TTL:
            return cached_node

    probe_url = _raw_url(REMOTE_REPO, REMOTE_BRANCH, manifest.get('probe_file', 'README.md'))
    allowed = set(_GITHUB_ALLOWED_HOSTS)

    async def probe(node: str) -> tuple[str, float]:
        t0 = time.monotonic()
        try:
            data = await _fetch_https_bytes(_mirror_url(node, probe_url), allowed, trust_env=False, timeout_s=10.0)
            if data:
                return node, (time.monotonic() - t0) * 1000.0
        except Exception:
            pass
        return node, float('inf')

    tasks = [asyncio.create_task(probe(n)) for n in MIRROR_NODES]
    done, pending = await asyncio.wait(tasks, timeout=10.0, return_when=asyncio.ALL_COMPLETED)

    best_node: str | None = None
    best_lat = float('inf')
    for t in done:
        try:
            node, lat = t.result()
            if lat < best_lat:
                best_lat = lat
                best_node = node
        except Exception:
            pass

    if best_node is None and pending:
        done2, pending2 = await asyncio.wait(pending, timeout=20.0, return_when=asyncio.ALL_COMPLETED)
        for t in done2:
            try:
                node, lat = t.result()
                if lat < best_lat:
                    best_lat = lat
                    best_node = node
            except Exception:
                pass
        for t in pending2:
            t.cancel()
    else:
        for t in pending:
            t.cancel()

    chosen = best_node or 'direct'
    _BEST_NODE_CACHE = (chosen, time.monotonic())
    return chosen


def invalidate_mirror_cache() -> None:
    global _BEST_NODE_CACHE
    _BEST_NODE_CACHE = None


def _atomic_write(target: Path, data: bytes) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name(f'.{target.name}.{os.getpid()}.tmp')
    tmp.write_bytes(data)
    os.replace(tmp, target)


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open('rb') as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


async def fetch_remote_manifest(
    mirror_order: list[str],
    resource_root: Path,
) -> tuple[dict[str, Any] | None, bool]:
    """Fetch remote pic_manifest.json with minute-level cache busting; return (manifest, changed)."""
    raw = _raw_url(REMOTE_REPO, REMOTE_BRANCH, REMOTE_MANIFEST_FILE)
    bust = int(time.time() // 60)
    raw_busted = f'{raw}?t={bust}'
    allowed = set(_GITHUB_ALLOWED_HOSTS)

    for node in mirror_order:
        url = raw_busted if node == 'direct' else _mirror_url(node, raw_busted)
        use_env = node == 'direct'
        try:
            data = await _fetch_https_bytes(url, allowed, trust_env=use_env, timeout_s=15.0)
            parsed = _validate_manifest(json.loads(data.decode('utf-8')))
            if not parsed['assets']:
                continue
            prev, prev_src = load_pic_manifest_with_source(resource_root)
            changed = prev_src != 'cache' or _manifest_digest(parsed) != _manifest_digest(prev)
            parsed['synced_at'] = datetime.now(_BJ_TZ).strftime('%Y-%m-%d %H:%M:%S')
            _atomic_write(
                resource_root / CACHE_MANIFEST_NAME,
                (json.dumps(parsed, ensure_ascii=False, indent=2) + '\n').encode('utf-8'),
            )
            return parsed, changed
        except Exception:
            if node != 'direct':
                invalidate_mirror_cache()
            continue
    return None, False


def inspect_gallery_status(resource_root: Path | None = None) -> tuple[int, int, list[dict[str, Any]]]:
    root = resource_root or _resource_root()
    manifest = load_pic_manifest(root)
    assets = manifest.get('assets') or []
    missing = []
    present = 0
    for item in assets:
        target = root / item['local_path']
        if target.is_file() and target.stat().st_size > 0:
            present += 1
        else:
            missing.append(item)
    return len(assets), present, missing


async def _download_single_asset(
    item: dict[str, Any],
    manifest: dict[str, Any],
    allowed: set[str],
    mirror_order: list[str],
) -> tuple[bytes, str]:
    repo = manifest.get('repo', REMOTE_REPO)
    branch = manifest.get('branch', REMOTE_BRANCH)
    repo_path = item['repo_path']
    expected_sha = str(item.get('sha256') or '').strip()
    raw = _raw_url(repo, branch, repo_path)

    candidates: list[tuple[str, str, bool]] = []
    img_url = str(item.get('imagehost_url') or '').strip()
    if img_url and _is_safe_public_https(img_url):
        candidates.append((img_url, 'imagehost', False))
    for node in mirror_order:
        if node == 'direct':
            candidates.append((raw, 'github-direct', True))
        else:
            candidates.append((_mirror_url(node, raw), f'mirror:{node}', False))
    if 'direct' not in mirror_order:
        candidates.append((raw, 'github-direct', True))

    last_err = 'unknown'
    for url, tag, use_env in candidates:
        try:
            data = await _fetch_https_bytes(url, allowed, trust_env=use_env, timeout_s=25.0)
            if _validate_asset_bytes(data, repo_path, expected_sha):
                return data, tag
            last_err = f'{tag}:validation-failed'
        except Exception as exc:
            last_err = f'{tag}:{type(exc).__name__}'
            if tag.startswith('mirror:'):
                invalidate_mirror_cache()
    raise RuntimeError(last_err)


async def sync_missing_assets(
    *,
    force: bool = False,
    mirror_choice: str | None = None,
    resource_root: Path | None = None,
    check_remote: bool = True,
) -> SyncReport:
    """Sync against latest remote manifest (additions + SHA-256 updates); never delete user uploads."""
    root = resource_root or _resource_root()
    async with _SYNC_LOCK:
        local_manifest, local_src = load_pic_manifest_with_source(root)
        mode = _mirror_mode(mirror_choice)
        if mode == 'auto':
            best = await select_best_mirror(local_manifest)
            mirror_order = _mirror_order('auto', best)
            used_mirror = f'auto({best})'
        else:
            mirror_order = _mirror_order(mode)
            used_mirror = mode

        manifest = local_manifest
        manifest_source = local_src
        manifest_changed = False
        if check_remote:
            remote_manifest, changed = await fetch_remote_manifest(mirror_order, root)
            if remote_manifest is not None:
                manifest = remote_manifest
                manifest_source = 'remote'
                manifest_changed = changed

        assets = manifest.get('assets') or []
        report = SyncReport(
            total=len(assets),
            used_mirror=used_mirror,
            manifest_source=manifest_source,
            manifest_changed=manifest_changed,
        )
        if not assets:
            return report

        targets: list[tuple[dict[str, Any], bool]] = []
        for item in assets:
            dest = root / item['local_path']
            if force:
                targets.append((item, dest.is_file()))
            elif not dest.is_file() or dest.stat().st_size == 0:
                targets.append((item, False))
            else:
                expected_sha = str(item.get('sha256') or '').strip().lower()
                if expected_sha and _file_sha256(dest) != expected_sha:
                    targets.append((item, True))
                else:
                    report.already += 1

        if not targets:
            return report

        allowed = _allowed_hosts(manifest)
        for item, is_update in targets:
            dest = root / item['local_path']
            try:
                data, _src = await _download_single_asset(item, manifest, allowed, mirror_order)
                _atomic_write(dest, data)
                if is_update:
                    report.updated += 1
                else:
                    report.downloaded += 1
            except Exception as exc:
                report.failed += 1
                report.errors.append(f"{item['local_path']}: {exc}")

        if report.downloaded > 0 or report.updated > 0:
            try:
                from ..nikke_render.fonts import _read_font
                _read_font.cache_clear()
            except Exception:
                pass
            try:
                from .special_art import refresh_special_art_index
                refresh_special_art_index()
            except Exception:
                pass
        return report


async def _scheduled_sync_runner(trigger: str = 'startup') -> None:
    try:
        from gsuid_core.logger import logger
        rep = await sync_missing_assets()
        if trigger == 'startup' or rep.manifest_changed or rep.downloaded or rep.updated or rep.failed:
            logger.info(
                f'[AliceUID] 外置图库同步({trigger})完成: 清单={rep.manifest_source}, '
                f'已就绪={rep.already + rep.downloaded + rep.updated}/{rep.total}, '
                f'新增={rep.downloaded}, 更新={rep.updated}, 失败={rep.failed}, 节点={rep.used_mirror}'
            )
        if rep.errors:
            logger.warning('[AliceUID] 外置图库部分拉取失败: ' + ' ; '.join(rep.errors[:5]))
    except Exception as exc:
        try:
            from gsuid_core.logger import logger
            logger.warning(f'[AliceUID] 外置图库同步({trigger})异常: {type(exc).__name__}: {exc}')
        except Exception:
            pass


def schedule_startup_sync(scheduler=None) -> None:
    """Register startup one-shot sync and daily 04:30 CST manifest re-scan on GsCore's scheduler."""
    global _STARTUP_TASK
    try:
        if scheduler is None:
            from gsuid_core.aps import scheduler
        scheduler.add_job(
            _scheduled_sync_runner,
            'date',
            args=('startup',),
            run_date=datetime.now(timezone.utc) + timedelta(seconds=2),
            id='aliceuid-pic-startup-sync',
            name='AliceUID外置图库与字体启动补齐',
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        scheduler.add_job(
            _scheduled_sync_runner,
            'cron',
            args=('daily',),
            hour=4,
            minute=30,
            timezone='Asia/Shanghai',
            id='aliceuid-pic-daily-sync',
            name='AliceUID外置图库每日静默巡检',
            replace_existing=True,
            max_instances=1,
            coalesce=True,
        )
        return
    except Exception:
        pass
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        return
    if _STARTUP_TASK is not None and not _STARTUP_TASK.done():
        return
    _STARTUP_TASK = loop.create_task(_scheduled_sync_runner('startup'))
