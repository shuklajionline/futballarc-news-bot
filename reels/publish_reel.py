"""Publish a Reel through the official Instagram Graph API (Reels flow).

1. The MP4 (and cover JPG) are put online as assets of a GitHub Release of this
   public repo (tag "reel-hosting"), using GITHUB_TOKEN + GITHUB_REPOSITORY
   inside Actions. config reels.video_host = "repo" uses the raw.githubusercontent
   link of the committed file instead (same as picture posts).
2. POST /{ig-user-id}/media  media_type=REELS, video_url, caption, cover_url (or thumb_offset)
3. poll the container's status_code until FINISHED (up to ~5 min)
4. POST /{ig-user-id}/media_publish, then read the permalink
5. delete the release assets again (Instagram keeps its own copy)."""
import os, time
from pathlib import Path

from publish import _base, _check, _creds, _host_in_this_repo, check_account
from common import SESSION, get_logger, secret

log = get_logger()
TAG = 'reel-hosting'
API = 'https://api.github.com'
POLL_SECONDS, POLL_MAX = 10, 330


# ---------------------------------------------------------------- GitHub release hosting

def _gh(cfg):
    tok = secret('GITHUB_TOKEN')
    repo = os.environ.get('GITHUB_REPOSITORY') or cfg['instagram'].get('github_repo')
    if not tok or not repo:
        raise RuntimeError('GITHUB_TOKEN / GITHUB_REPOSITORY missing (release hosting only works inside Actions)')
    return repo, {'Authorization': f'Bearer {tok}', 'Accept': 'application/vnd.github+json',
                  'X-GitHub-Api-Version': '2022-11-28'}


def _release(repo, h):
    r = SESSION.get(f'{API}/repos/{repo}/releases/tags/{TAG}', headers=h, timeout=30)
    if r.status_code == 200:
        return r.json()
    if r.status_code != 404:
        r.raise_for_status()
    r = SESSION.post(f'{API}/repos/{repo}/releases', headers=h, timeout=30,
                     json={'tag_name': TAG, 'name': 'Reel hosting (temporary files)', 'prerelease': True,
                           'make_latest': 'false',
                           'body': 'The news bot puts each Reel here for a few minutes so Instagram can fetch it, '
                                   'then deletes it. Nothing to download.'})
    r.raise_for_status()
    return r.json()


def _delete_asset(repo, h, asset_id):
    r = SESSION.delete(f'{API}/repos/{repo}/releases/assets/{asset_id}', headers=h, timeout=30)
    if r.status_code not in (204, 404):
        log.warning('reel: could not delete release asset %s (%s)', asset_id, r.status_code)


def _upload(repo, h, rel, path, ctype):
    path = Path(path)
    name = f'{int(time.time())}-{path.name}'
    for a in rel.get('assets') or []:          # leftovers of a crashed run
        if a['name'].endswith(path.name):
            _delete_asset(repo, h, a['id'])
    up = rel['upload_url'].split('{')[0]
    r = SESSION.post(up, params={'name': name}, data=path.read_bytes(), timeout=300,
                     headers={**h, 'Content-Type': ctype})
    r.raise_for_status()
    a = r.json()
    url = a['browser_download_url']
    for _ in range(20):                         # wait until it is really public
        try:
            if SESSION.head(url, allow_redirects=True, timeout=30).status_code == 200:
                return url, a['id']
        except Exception:
            pass
        time.sleep(3)
    _delete_asset(repo, h, a['id'])
    raise RuntimeError(f'release asset not reachable at {url}')


# ---------------------------------------------------------------- Graph API

def publish_reel(video_path, caption, cover_path, cfg):
    """-> (media_id, permalink, video_url). Raises RuntimeError on any failure."""
    tok, uid = _creds()
    base = _base(cfg)
    _, lim = check_account(cfg)
    d = (lim.get('data') or [{}])[0]
    if d.get('quota_usage', 0) >= (d.get('config') or {}).get('quota_total', 100):
        raise RuntimeError('Instagram 24h publishing limit reached')
    host = (cfg.get('reels') or {}).get('video_host', 'release')
    assets, repo, h = [], None, None
    try:
        if host == 'repo':
            video_url = _host_in_this_repo(Path(video_path))
            cover_url = _host_in_this_repo(Path(cover_path)) if cover_path else None
        else:
            repo, h = _gh(cfg)
            rel = _release(repo, h)
            video_url, aid = _upload(repo, h, rel, video_path, 'video/mp4'); assets.append(aid)
            cover_url = None
            if cover_path and Path(cover_path).exists():
                cover_url, cid_ = _upload(repo, h, rel, cover_path, 'image/jpeg'); assets.append(cid_)
        data = {'media_type': 'REELS', 'video_url': video_url, 'caption': caption, 'share_to_feed': 'true',
                'access_token': tok}
        if cover_url:
            data['cover_url'] = cover_url
        else:
            data['thumb_offset'] = '500'
        c = _check(SESSION.post(f'{base}/{uid}/media', data=data, timeout=120))
        cid = c['id']
        t_end = time.time() + POLL_MAX
        while True:
            st = _check(SESSION.get(f'{base}/{cid}', params={'fields': 'status_code,status', 'access_token': tok},
                                    timeout=30))
            code = st.get('status_code')
            if code == 'FINISHED':
                break
            if code in ('ERROR', 'EXPIRED'):
                raise RuntimeError(f"Instagram could not process the video: {st.get('status') or code}")
            if time.time() > t_end:
                raise RuntimeError(f'Instagram still processing the video after {POLL_MAX}s ({code})')
            time.sleep(POLL_SECONDS)
        m = None
        for i in range(3):
            try:
                m = _check(SESSION.post(f'{base}/{uid}/media_publish', data={'creation_id': cid, 'access_token': tok},
                                        timeout=120))
                break
            except RuntimeError:
                if i == 2:
                    raise
                time.sleep(15)
        link = _check(SESSION.get(f"{base}/{m['id']}", params={'fields': 'permalink', 'access_token': tok}, timeout=30))
        return m['id'], link.get('permalink'), video_url
    finally:
        for aid in assets:
            _delete_asset(repo, h, aid)
