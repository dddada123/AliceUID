"""Keyword-based classification for official NIKKE Blablalink announcements."""
from __future__ import annotations

import re

NEWS_CATEGORIES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ('fix', '异常修复', (r'修(?:復|复)公告', r'異常問題', r'异常问题', r'已知問題', r'已知问题', r'補償', r'紧急修(?:复|復)', r'安全加固', r'違規', r'封禁')),
    ('maintenance', '维护更新', (r'維(?:護|护)', r'更新維(?:護|护)', r'版本更新', r'啟(?:動|动)器更新', r'伺服器維(?:護|护)', r'停機', r'maintenance')),
    ('recruit', '新妮姬/招募', (r'全新妮姬', r'pick\s*up', r'招募預告', r'招募预告', r'限定招募', r'復刻招募', r'新角色', r'技能(?:展示|介紹|介绍|說明|说明)')),
    ('costume', '时装皮肤', (r'時裝', r'时装', r'服裝', r'服装', r'轉盤時裝', r'\bpass\b')),
    ('event', '活动预告', (r'劇情活動', r'剧情活动', r'活動預告', r'活动预告', r'聯盟突襲', r'联盟突袭', r'單人突襲', r'单人突袭', r'協同作戰', r'协同作战', r'競技場', r'頭像發放', r'兌換碼', r'兑换码', r'福利')),
    ('dev_note', '开发笔记', (r'開發者筆記', r'开发者笔记', r'特別放送', r'特别放送', r'前瞻直播', r'製作人', r'週年')),
    ('media', '衍生内容', (r'四格漫(?:畫|画)', r'桌布', r'壁紙', r'壁纸', r'\bost\b', r'\bpv\b', r'創作徵集', r'目擊報告')),
)

CATEGORY_LABELS: dict[str, str] = {k: label for k, label, _ in NEWS_CATEGORIES}
CATEGORY_LABELS['other'] = '其他动态'

CORE_CATEGORIES: frozenset[str] = frozenset({'maintenance', 'fix', 'recruit', 'costume', 'event', 'dev_note'})
ALL_CATEGORIES: frozenset[str] = frozenset(CATEGORY_LABELS.keys())

_COMPILED_RULES: tuple[tuple[str, tuple[re.Pattern[str], ...]], ...] = tuple(
    (cat, tuple(re.compile(pat, re.I) for pat in pats))
    for cat, _, pats in NEWS_CATEGORIES
)

CATEGORY_ALIASES: dict[str, str] = {
    '维护': 'maintenance', '维护更新': 'maintenance', '更新': 'maintenance', '停服': 'maintenance',
    '修复': 'fix', '异常': 'fix', '异常修复': 'fix', '补偿': 'fix', 'bug': 'fix',
    '招募': 'recruit', '新角色': 'recruit', '新妮姬': 'recruit', 'up': 'recruit', '卡池': 'recruit', '技能': 'recruit', '技能展示': 'recruit', '技能介绍': 'recruit',
    '时装': 'costume', '皮肤': 'costume', '时装皮肤': 'costume',
    '活动': 'event', '活动预告': 'event', '会战': 'event', '突袭': 'event', '协同': 'event', '兑换码': 'event',
    '开发笔记': 'dev_note', '开发者笔记': 'dev_note', '前瞻': 'dev_note', '直播': 'dev_note',
    '衍生': 'media', '衍生内容': 'media', '漫画': 'media', '壁纸': 'media', '桌布': 'media', 'ost': 'media', 'pv': 'media',
    '其他': 'other', '其他动态': 'other',
}


def classify_news(title: str, *, content_preview: str = '') -> str:
    """Classify an official post into one of the 8 announcement categories."""
    text = str(title or '').strip()
    for cat, patterns in _COMPILED_RULES:
        if any(p.search(text) for p in patterns):
            return cat
    body = str(content_preview or '').strip()
    if body:
        for cat, patterns in _COMPILED_RULES:
            if any(p.search(body) for p in patterns):
                return cat
    return 'other'


def resolve_category_token(token: str) -> str | None:
    key = str(token or '').strip().lower()
    if not key:
        return None
    if key in CATEGORY_LABELS:
        return key
    return CATEGORY_ALIASES.get(key)


def parse_subscription_scope(raw_args: str, *, default_scope: str = '全部公告') -> list[str]:
    """Parse user scope text into ['all'], ['core'], or explicit category keys."""
    text = str(raw_args or '').strip()
    if not text:
        return ['core'] if '核心' in default_scope else ['all']
    if any(w in text for w in ('全部', '所有', 'all')):
        return ['all']
    if any(w in text for w in ('核心', '重要', 'core')):
        return ['core']
    cats: list[str] = []
    for tok in re.split(r'[\s,，、/]+', text):
        cat = resolve_category_token(tok)
        if cat and cat not in cats:
            cats.append(cat)
    return cats or (['core'] if '核心' in default_scope else ['all'])


def scope_matches(scope: list[str] | tuple[str, ...], category: str) -> bool:
    if not scope or 'all' in scope:
        return True
    if 'core' in scope:
        return category in CORE_CATEGORIES
    return category in scope


_STANDALONE_IMAGE_RE = re.compile(
    r'技能(?:展示|介紹|介绍|說明|说明)|桌布|壁[紙纸]|月[曆历]|日[曆历]|頭像發放|头像发放|四格漫(?:畫|画)',
    re.I,
)


def should_extract_standalone_images(title: str) -> bool:
    """Return True for skill showcases and image-centric posts (wallpapers, calendars, avatars, 4-koma)."""
    return bool(_STANDALONE_IMAGE_RE.search(str(title or '').strip()))


def format_scope_label(scope: list[str] | tuple[str, ...]) -> str:
    if not scope or 'all' in scope:
        return '全部公告'
    if 'core' in scope:
        return '核心公告（维护/修复/招募/时装/活动/开发笔记）'
    return '、'.join(CATEGORY_LABELS.get(c, c) for c in scope)
