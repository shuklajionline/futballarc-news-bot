"""Step 6b: time slots + publishing through the official Instagram Graph API
(content publishing endpoints, professional account). No browser bots, no
unofficial libraries."""
import base64, time
from datetime import datetime, timedelta

import requests

from common import IST, SESSION, get_logger, now, secret

log = get_logger()


# ---------------------------------------------------------------- slots

def _ist(s):
    return datetime.strptime(s, '%Y-%m-%d %H:%M').replace(tzinfo=IST)


def evening_of(t):
    """The IST evening a time belongs to (00:30 counts for the evening before)."""
    t = t.astimezone(IST)
    return (t - timedelta(hours=5)).date()


def taken_times(queue, cfg):
    ts = [_ist(s) for s in cfg['schedule'].get('external_posts_ist', [])]
    for q in queue.values():
        if q['status'] == 'published' and q.get('published_at'):
            ts.append(datetime.fromisoformat(q['published_at']))
        elif q['status'] == 'approved' and q.get('slot'):
            ts.append(datetime.fromisoformat(q['slot']))
    return ts


def next_slot(queue, cfg, after=None):
    sc = cfg['schedule']
    after = after or now() + timedelta(minutes=5)
    taken = taken_times(queue, cfg)
    gap = timedelta(hours=sc['min_gap_hours'])
    start = after.astimezone(IST).date() - timedelta(days=1)
    for day in range(0, 5):
        d = start + timedelta(days=day)
        for hm in sc['slots_ist']:
            h, m = map(int, hm.split(':'))
            t = datetime(d.year, d.month, d.day, h, m, tzinfo=IST)
            if h < 5:
                t += timedelta(days=1)  # 00:30 is after midnight
            if t < after:
                continue
            if sum(1 for x in taken if evening_of(x) == evening_of(t)) >= sc['max_posts_per_day']:
                continue
            if any(abs(x - t) < gap for x in taken):
                continue
            return t
    return None


# ---------------------------------------------------------------- image hosting
# The Graph API fetches the picture from a public https URL, so the JPEG must be
# put online first. Supported: a GitHub repo you own ("github") or any folder
# you already serve on the web ("url_prefix", you sync it yourself).

def host_image(path, cfg):
    ig = cfg['instagram']
    name = f"{datetime.now(IST).strftime('%Y%m%d-%H%M%S')}-{path.parent.name}.jpg"
    if ig['image_host'] == 'repo':
        return _host_in_this_repo(path)
    if ig['image_host'] == 'github':
        tok = secret('GITHUB_TOKEN')
        if not tok:
            raise RuntimeError('GITHUB_TOKEN missing in news-bot/.env')
        repo, br = ig['github_repo'], ig.get('github_branch', 'main')
        r = requests.put(f'https://api.github.com/repos/{repo}/contents/posts/{name}',
                         headers={'Authorization': f'Bearer {tok}', 'Accept': 'application/vnd.github+json'},
                         json={'message': f'news post {name}', 'branch': br,
                               'content': base64.b64encode(path.read_bytes()).decode()}, timeout=60)
        r.raise_for_status()
        url = f'https://raw.githubusercontent.com/{repo}/{br}/posts/{name}'
    elif ig['image_host'] == 'url_prefix' and ig.get('url_prefix'):
        url = ig['url_prefix'].rstrip('/') + '/' + path.parent.name + '/' + path.name
    else:
        raise RuntimeError('instagram.image_host is not set up (see README)')
    for _ in range(10):  # wait until the file is really online
        if SESSION.head(url, timeout=20).status_code == 200:
            return url
        time.sleep(3)
    raise RuntimeError(f'image not reachable at {url}')


def _host_in_this_repo(path):
    """GitHub Actions: the image lives in media/ of this (public) repo, so it has a
    raw.githubusercontent.com link. If it isn't pushed yet, push just that file."""
    import os, subprocess
    from common import BOT
    repo = os.environ.get('GITHUB_REPOSITORY')
    branch = os.environ.get('GITHUB_REF_NAME', 'main')
    if not repo:
        raise RuntimeError('image_host "repo" only works inside GitHub Actions')
    rel = path.resolve().relative_to(BOT).as_posix()
    url = f'https://raw.githubusercontent.com/{repo}/{branch}/{rel}'
    if SESSION.head(url, timeout=20).status_code != 200:
        git = lambda *a: subprocess.run(['git', *a], cwd=BOT, check=True, capture_output=True)
        git('add', rel)
        git('commit', '-m', f'bot: image {path.name}')
        for _ in range(3):
            try:
                git('pull', '--rebase', '-X', 'theirs'); git('push'); break
            except subprocess.CalledProcessError:
                time.sleep(5)
    for _ in range(20):
        if SESSION.head(url, timeout=20).status_code == 200:
            return url
        time.sleep(6)
    raise RuntimeError(f'image not reachable at {url}')


# ---------------------------------------------------------------- Graph API

def _base(cfg):
    ig = cfg['instagram']
    host = 'graph.facebook.com' if ig['api'] == 'facebook' else 'graph.instagram.com'
    return f"https://{host}/{ig['graph_version']}"


def _creds():
    tok, uid = secret('IG_ACCESS_TOKEN'), secret('IG_USER_ID')
    if not tok or not uid:
        raise RuntimeError('IG_ACCESS_TOKEN / IG_USER_ID missing in news-bot/.env')
    return tok, uid


def _check(r):
    if r.status_code >= 400:
        try:
            err = r.json().get('error', {})
            raise RuntimeError(f"Graph API {r.status_code}: {err.get('message')} (code {err.get('code')})")
        except ValueError:
            r.raise_for_status()
    return r.json()


def check_account(cfg):
    tok, uid = _creds()
    info = _check(SESSION.get(f'{_base(cfg)}/{uid}', params={'fields': 'username', 'access_token': tok}, timeout=30))
    lim = _check(SESSION.get(f'{_base(cfg)}/{uid}/content_publishing_limit',
                             params={'fields': 'quota_usage,config', 'access_token': tok}, timeout=30))
    return info, lim


def publish(image_path, caption, cfg):
    tok, uid = _creds()
    base = _base(cfg)
    _, lim = check_account(cfg)
    d = (lim.get('data') or [{}])[0]
    if d.get('quota_usage', 0) >= (d.get('config') or {}).get('quota_total', 100):
        raise RuntimeError('Instagram 24h publishing limit reached')
    url = host_image(image_path, cfg)
    c = _check(SESSION.post(f'{base}/{uid}/media', data={'image_url': url, 'caption': caption, 'access_token': tok}, timeout=60))
    cid = c['id']
    for _ in range(20):
        st = _check(SESSION.get(f'{base}/{cid}', params={'fields': 'status_code', 'access_token': tok}, timeout=30))
        if st.get('status_code') == 'FINISHED':
            break
        if st.get('status_code') == 'ERROR':
            raise RuntimeError('Instagram could not process the image')
        time.sleep(3)
    m = _check(SESSION.post(f'{base}/{uid}/media_publish', data={'creation_id': cid, 'access_token': tok}, timeout=60))
    link = _check(SESSION.get(f"{base}/{m['id']}", params={'fields': 'permalink', 'access_token': tok}, timeout=30))
    return m['id'], link.get('permalink'), url


def refresh_instagram_token(cfg):
    """Only for api = "instagram" (Instagram Login): extend a long-lived token by 60 days."""
    tok, _ = _creds()
    r = _check(SESSION.get('https://graph.instagram.com/refresh_access_token',
                           params={'grant_type': 'ig_refresh_token', 'access_token': tok}, timeout=30))
    return r['access_token'], r.get('expires_in')
