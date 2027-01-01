"""Step 1: pull the latest items from every RSS feed in config.json."""
import html, re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from email.utils import parsedate_to_datetime
from datetime import datetime

from common import UTC, get_logger, http_get, now

log = get_logger()


def _clean(s):
    s = html.unescape(re.sub(r'<[^>]+>', ' ', s or ''))
    return re.sub(r'\s+', ' ', s).strip()


def _date(s):
    if not s:
        return None
    try:
        d = parsedate_to_datetime(s)
    except (TypeError, ValueError):
        try:
            d = datetime.fromisoformat(s.replace('Z', '+00:00'))
        except ValueError:
            return None
    if d.tzinfo is None:
        d = d.replace(tzinfo=UTC)
    return d.astimezone(UTC)


def _text(el, *names):
    for n in names:
        for child in el:
            tag = child.tag.split('}')[-1]
            if tag == n and (child.text or '').strip():
                return child.text
    return ''


def fetch_feed(feed, max_age_h):
    try:
        r = http_get(feed['url'])
        r.raise_for_status()
        root = ET.fromstring(r.content)
    except Exception as e:  # one broken feed must not stop the run
        log.warning('feed %s failed: %s', feed['name'], e)
        return []
    cutoff = now() - timedelta(hours=max_age_h)
    items = []
    for it in root.iter():
        if it.tag.split('}')[-1] not in ('item', 'entry'):
            continue
        title = _clean(_text(it, 'title'))
        pub = _date(_text(it, 'pubDate', 'published', 'updated', 'date'))
        if not title or not pub or pub < cutoff:
            continue
        outlet = feed['name']
        src_el = next((c for c in it if c.tag.split('}')[-1] == 'source'), None)
        if src_el is not None and (src_el.text or '').strip():  # Google News item
            outlet_in = src_el.text.strip()
            title = re.sub(r'\s+-\s+' + re.escape(outlet_in) + r'\s*$', '', title)
            title = re.sub(r'\s*\|\s*Goal(\.com)?[^|]*$', '', title)
            only = feed.get('google_news_only_source')
            if only and only not in outlet_in.lower():
                continue
            if feed.get('quoted_reporter'):
                if 'romano' not in (title + _clean(_text(it, 'description'))).lower() and 'here we go' not in title.lower():
                    continue
                outlet = f'Fabrizio Romano (via {outlet_in})'
        items.append({
            'source_key': feed['key'], 'source': feed['name'], 'outlet': outlet,
            'tier': feed.get('tier', 2), 'lang': feed.get('lang', 'en'),
            'title': title, 'summary': _clean(_text(it, 'description', 'summary'))[:600],
            'link': _text(it, 'link') or next((c.get('href') for c in it if c.tag.split('}')[-1] == 'link'), ''),
            'published': pub.isoformat(),
        })
    log.info('feed %-22s %3d items', feed['name'], len(items))
    return items


def collect(cfg):
    with ThreadPoolExecutor(max_workers=6) as ex:
        chunks = list(ex.map(lambda f: fetch_feed(f, cfg['max_story_age_hours']), cfg['feeds']))
    items, seen = [], set()
    for ch in chunks:
        for it in ch:
            k = (it['source_key'], it['title'].lower())
            if k not in seen:
                seen.add(k); items.append(it)
    log.info('collected %d items from %d feeds', len(items), sum(1 for c in chunks if c))
    return items
