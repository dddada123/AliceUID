"""Persistent SQLite storage for official announcements, group subscriptions, and push dedup."""
from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import sqlite3
import time

from .classifier import classify_news


@dataclass(frozen=True)
class NewsPost:
    post_uuid: str
    title: str
    title_sc: str
    title_norm: str
    category: str
    post_url: str
    lead_image_url: str | None
    created_on: int
    modified_on: int
    content_html: str
    fetched_at: int


@dataclass(frozen=True)
class NewsSubscription:
    bot_id: str
    bot_self_id: str
    ws_bot_id: str
    group_id: str
    enabled: bool
    categories: tuple[str, ...]
    updated_by: str
    updated_at: int


class NewsStore:
    def __init__(self, root: Path, *, clock=time.time):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.db_path = self.root / 'news.sqlite3'
        self.clock = clock
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS official_posts (
                    post_uuid TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    title_sc TEXT NOT NULL,
                    title_norm TEXT NOT NULL,
                    category TEXT NOT NULL,
                    post_url TEXT NOT NULL,
                    lead_image_url TEXT,
                    created_on INTEGER NOT NULL,
                    modified_on INTEGER NOT NULL,
                    content_html TEXT NOT NULL,
                    fetched_at INTEGER NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_official_posts_created ON official_posts(created_on DESC);
                CREATE INDEX IF NOT EXISTS idx_official_posts_cat ON official_posts(category, created_on DESC);

                CREATE TABLE IF NOT EXISTS news_subscriptions (
                    bot_id TEXT NOT NULL,
                    bot_self_id TEXT NOT NULL,
                    ws_bot_id TEXT NOT NULL,
                    group_id TEXT NOT NULL,
                    enabled INTEGER NOT NULL,
                    categories_json TEXT NOT NULL,
                    updated_by TEXT NOT NULL,
                    updated_at INTEGER NOT NULL,
                    PRIMARY KEY (bot_id, bot_self_id, group_id)
                );

                CREATE TABLE IF NOT EXISTS news_push_log (
                    group_id TEXT NOT NULL,
                    post_uuid TEXT NOT NULL,
                    pushed_at INTEGER NOT NULL,
                    PRIMARY KEY (group_id, post_uuid)
                );

                CREATE TABLE IF NOT EXISTS news_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS news_video (
                    post_uuid TEXT PRIMARY KEY,
                    platform TEXT NOT NULL,
                    video_id TEXT NOT NULL,
                    cover_url TEXT NOT NULL,
                    page_url TEXT NOT NULL,
                    updated_at INTEGER NOT NULL
                );
                """
            )

    def get_meta(self, key: str, default: str = '') -> str:
        with self._connect() as conn:
            row = conn.execute('SELECT value FROM news_meta WHERE key = ?', (key,)).fetchone()
            return str(row['value']) if row else default

    def set_meta(self, key: str, value: str) -> None:
        with self._connect() as conn:
            conn.execute(
                'INSERT INTO news_meta(key, value) VALUES(?, ?) '
                'ON CONFLICT(key) DO UPDATE SET value = excluded.value',
                (key, str(value)),
            )

    def known_modified_map(self) -> dict[str, int]:
        with self._connect() as conn:
            rows = conn.execute('SELECT post_uuid, modified_on FROM official_posts').fetchall()
            return {str(r['post_uuid']): int(r['modified_on']) for r in rows}

    def count_posts(self) -> int:
        with self._connect() as conn:
            row = conn.execute('SELECT COUNT(*) AS cnt FROM official_posts').fetchone()
            return int(row['cnt']) if row else 0

    def upsert_posts(self, items: list[dict], *, post_url_prefix: str, sc_fn, norm_fn, lead_img_fn) -> list[NewsPost]:
        now = int(self.clock())
        existing = self.known_modified_map()
        newly_added: list[NewsPost] = []
        with self._connect() as conn:
            for raw in items:
                uid = str(raw.get('post_uuid') or '').strip()
                if not uid:
                    continue
                title = str(raw.get('title') or '').strip()
                title_sc = sc_fn(title) if title else ''
                title_norm = norm_fn(title_sc or title)
                content_html = str(raw.get('content') or '')
                cat = classify_news(title)
                created_on = int(raw.get('created_on') or 0)
                modified_on = int(raw.get('modified_on') or created_on)
                lead_img = lead_img_fn(content_html)
                post_url = f'{post_url_prefix}{uid}'
                conn.execute(
                    """
                    INSERT INTO official_posts(
                        post_uuid, title, title_sc, title_norm, category,
                        post_url, lead_image_url, created_on, modified_on, content_html, fetched_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(post_uuid) DO UPDATE SET
                        title = excluded.title,
                        title_sc = excluded.title_sc,
                        title_norm = excluded.title_norm,
                        category = excluded.category,
                        lead_image_url = COALESCE(excluded.lead_image_url, official_posts.lead_image_url),
                        modified_on = excluded.modified_on,
                        content_html = CASE WHEN excluded.content_html != '' THEN excluded.content_html ELSE official_posts.content_html END,
                        fetched_at = excluded.fetched_at
                    """,
                    (uid, title, title_sc, title_norm, cat, post_url, lead_img, created_on, modified_on, content_html, now),
                )
                if uid not in existing:
                    newly_added.append(NewsPost(
                        post_uuid=uid, title=title, title_sc=title_sc, title_norm=title_norm,
                        category=cat, post_url=post_url, lead_image_url=lead_img,
                        created_on=created_on, modified_on=modified_on,
                        content_html=content_html, fetched_at=now,
                    ))
        return newly_added

    @staticmethod
    def _row_to_post(r: sqlite3.Row) -> NewsPost:
        return NewsPost(
            post_uuid=str(r['post_uuid']),
            title=str(r['title']),
            title_sc=str(r['title_sc']),
            title_norm=str(r['title_norm']),
            category=str(r['category']),
            post_url=str(r['post_url']),
            lead_image_url=r['lead_image_url'],
            created_on=int(r['created_on']),
            modified_on=int(r['modified_on']),
            content_html=str(r['content_html']),
            fetched_at=int(r['fetched_at']),
        )

    def get_post(self, post_uuid: str) -> NewsPost | None:
        with self._connect() as conn:
            row = conn.execute('SELECT * FROM official_posts WHERE post_uuid = ?', (post_uuid,)).fetchone()
            return self._row_to_post(row) if row else None

    def upsert_videos(self, refs: list[dict]) -> int:
        """Store video metadata; rows with only post_uuid act as scanned-empty markers."""
        rows = [
            (
                str(r.get('post_uuid') or ''),
                str(r.get('platform') or ''),
                str(r.get('video_id') or ''),
                str(r.get('cover_url') or ''),
                str(r.get('page_url') or ''),
                int(self.clock()),
            )
            for r in refs
            if r.get('post_uuid')
        ]
        if not rows:
            return 0
        with self._connect() as conn:
            conn.executemany(
                'INSERT INTO news_video(post_uuid, platform, video_id, cover_url, page_url, updated_at) '
                'VALUES(?, ?, ?, ?, ?, ?) '
                'ON CONFLICT(post_uuid) DO UPDATE SET '
                'platform = excluded.platform, video_id = excluded.video_id, '
                'cover_url = excluded.cover_url, page_url = excluded.page_url, '
                'updated_at = excluded.updated_at',
                rows,
            )
        return len(rows)

    def has_video_record(self, post_uuid: str) -> bool:
        with self._connect() as conn:
            row = conn.execute('SELECT 1 FROM news_video WHERE post_uuid = ?', (str(post_uuid),)).fetchone()
            return row is not None

    def get_video(self, post_uuid: str) -> dict | None:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT post_uuid, platform, video_id, cover_url, page_url "
                "FROM news_video WHERE post_uuid = ? AND platform <> ''",
                (str(post_uuid),),
            ).fetchone()
        return dict(row) if row else None

    def list_video_scan_targets(self, *, limit: int = 3, since: int = 0) -> list[str]:
        with self._connect() as conn:
            rows = conn.execute(
                'SELECT p.post_uuid FROM official_posts p '
                'LEFT JOIN news_video v ON v.post_uuid = p.post_uuid '
                'WHERE v.post_uuid IS NULL AND p.created_on >= ? '
                'ORDER BY p.created_on DESC LIMIT ?',
                (int(since), int(limit)),
            ).fetchall()
        return [str(r['post_uuid']) for r in rows]

    def video_cache_dir(self) -> Path:
        return self.root / 'media' / 'video'

    def original_cache_dir(self) -> Path:
        return self.root / 'media' / 'original'

    def reclassify_other_posts(self) -> int:
        """Re-evaluate historical 'other' posts locally when classifier rules expand."""
        changed = 0
        with self._connect() as conn:
            rows = conn.execute("SELECT post_uuid, title FROM official_posts WHERE category = 'other'").fetchall()
            for row in rows:
                new_cat = classify_news(str(row['title'] or ''))
                if new_cat != 'other':
                    conn.execute(
                        'UPDATE official_posts SET category = ? WHERE post_uuid = ?',
                        (new_cat, str(row['post_uuid'])),
                    )
                    changed += 1
        return changed

    def list_recent(self, *, category: str | None = None, limit: int = 10) -> list[NewsPost]:
        with self._connect() as conn:
            if category:
                rows = conn.execute(
                    'SELECT * FROM official_posts WHERE category = ? ORDER BY created_on DESC LIMIT ?',
                    (category, int(limit)),
                ).fetchall()
            else:
                rows = conn.execute(
                    'SELECT * FROM official_posts ORDER BY created_on DESC LIMIT ?',
                    (int(limit),),
                ).fetchall()
            return [self._row_to_post(r) for r in rows]

    def search_posts(self, query_norm: str, *, limit: int = 10) -> list[NewsPost]:
        with self._connect() as conn:
            rows = conn.execute(
                'SELECT * FROM official_posts WHERE title_norm LIKE ? ORDER BY created_on DESC LIMIT ?',
                (f'%{query_norm}%', int(limit)),
            ).fetchall()
            return [self._row_to_post(r) for r in rows]

    def set_subscription(
        self,
        *,
        bot_id: str,
        bot_self_id: str,
        ws_bot_id: str,
        group_id: str,
        enabled: bool,
        categories: list[str] | tuple[str, ...],
        updated_by: str,
    ) -> NewsSubscription:
        now = int(self.clock())
        cats = tuple(categories) if categories else ('all',)
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO news_subscriptions(
                    bot_id, bot_self_id, ws_bot_id, group_id, enabled, categories_json, updated_by, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(bot_id, bot_self_id, group_id) DO UPDATE SET
                    ws_bot_id = excluded.ws_bot_id,
                    enabled = excluded.enabled,
                    categories_json = excluded.categories_json,
                    updated_by = excluded.updated_by,
                    updated_at = excluded.updated_at
                """,
                (bot_id, bot_self_id, ws_bot_id, group_id, 1 if enabled else 0, json.dumps(list(cats)), str(updated_by), now),
            )
        return NewsSubscription(
            bot_id=bot_id, bot_self_id=bot_self_id, ws_bot_id=ws_bot_id,
            group_id=group_id, enabled=enabled, categories=cats,
            updated_by=str(updated_by), updated_at=now,
        )

    def get_subscription(self, *, bot_id: str, bot_self_id: str, group_id: str) -> NewsSubscription | None:
        with self._connect() as conn:
            r = conn.execute(
                'SELECT * FROM news_subscriptions WHERE bot_id = ? AND bot_self_id = ? AND group_id = ?',
                (bot_id, bot_self_id, group_id),
            ).fetchone()
            if not r:
                return None
            return NewsSubscription(
                bot_id=str(r['bot_id']),
                bot_self_id=str(r['bot_self_id']),
                ws_bot_id=str(r['ws_bot_id']),
                group_id=str(r['group_id']),
                enabled=bool(r['enabled']),
                categories=tuple(json.loads(r['categories_json'] or '["all"]')),
                updated_by=str(r['updated_by']),
                updated_at=int(r['updated_at']),
            )

    def list_enabled_subscriptions(self) -> list[NewsSubscription]:
        with self._connect() as conn:
            rows = conn.execute('SELECT * FROM news_subscriptions WHERE enabled = 1').fetchall()
            return [
                NewsSubscription(
                    bot_id=str(r['bot_id']),
                    bot_self_id=str(r['bot_self_id']),
                    ws_bot_id=str(r['ws_bot_id']),
                    group_id=str(r['group_id']),
                    enabled=True,
                    categories=tuple(json.loads(r['categories_json'] or '["all"]')),
                    updated_by=str(r['updated_by']),
                    updated_at=int(r['updated_at']),
                )
                for r in rows
            ]

    def is_pushed(self, group_id: str, post_uuid: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                'SELECT 1 FROM news_push_log WHERE group_id = ? AND post_uuid = ?',
                (str(group_id), str(post_uuid)),
            ).fetchone()
            return row is not None

    def mark_pushed(self, group_id: str, post_uuid: str) -> None:
        now = int(self.clock())
        with self._connect() as conn:
            conn.execute(
                'INSERT OR IGNORE INTO news_push_log(group_id, post_uuid, pushed_at) VALUES(?, ?, ?)',
                (str(group_id), str(post_uuid), now),
            )
