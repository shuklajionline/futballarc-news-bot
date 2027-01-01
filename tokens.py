"""Keeps the Instagram token alive with nobody at the keyboard.

"api": "instagram" (Instagram Login) tokens last 60 days. Once a week the bot
asks Instagram for a refreshed token. If the reply is a new token string and the
repo secret GH_SECRETS_TOKEN is set, the bot saves it back into the repo secret
IG_ACCESS_TOKEN (encrypted, through the GitHub API). The token is never printed:
inside Actions it is masked first. Only dates are written to state/token.json.

"api": "facebook" uses a Page token that does not expire, so nothing to do."""
import base64, os
from datetime import datetime, timedelta

import requests

import approve
from common import STATE, SESSION, get_logger, log_event, now, read_json, secret, write_json

log = get_logger()
TOKEN_F = STATE / 'token.json'


def _save_secret(name, value):
    gh, repo = secret('GH_SECRETS_TOKEN'), os.environ.get('GITHUB_REPOSITORY')
    if not gh or not repo:
        return False
    from nacl import encoding, public  # pip install pynacl (done by the workflow)
    h = {'Authorization': f'Bearer {gh}', 'Accept': 'application/vnd.github+json'}
    k = requests.get(f'https://api.github.com/repos/{repo}/actions/secrets/public-key', headers=h, timeout=30)
    k.raise_for_status()
    box = public.SealedBox(public.PublicKey(k.json()['key'].encode(), encoding.Base64Encoder()))
    enc = base64.b64encode(box.encrypt(value.encode())).decode()
    r = requests.put(f'https://api.github.com/repos/{repo}/actions/secrets/{name}', headers=h, timeout=30,
                     json={'encrypted_value': enc, 'key_id': k.json()['key_id']})
    r.raise_for_status()
    return True


def maintain(cfg):
    ig = cfg['instagram']
    if not ig.get('enabled') or ig['api'] != 'instagram' or not secret('IG_ACCESS_TOKEN'):
        return
    st = read_json(TOKEN_F, {})
    last = datetime.fromisoformat(st['refreshed_at']) if st.get('refreshed_at') else None
    if last and now() - last < timedelta(days=7):
        exp = datetime.fromisoformat(st['expires_at']) if st.get('expires_at') else None
        if exp and exp - now() < timedelta(days=10):
            log.warning('Instagram token expires %s and was not saved back - update IG_ACCESS_TOKEN', exp.date())
        return
    try:
        r = SESSION.get('https://graph.instagram.com/refresh_access_token',
                        params={'grant_type': 'ig_refresh_token', 'access_token': secret('IG_ACCESS_TOKEN')}, timeout=30)
        r.raise_for_status()
        j = r.json()
    except Exception as e:
        log.warning('Instagram token refresh failed (%s) - check the token', type(e).__name__)
        log_event('token_refresh', ok=False, error=type(e).__name__)
        approve.notify('Instagram token refresh failed. Check IG_ACCESS_TOKEN in the repo secrets.', cfg)
        return
    new = j.get('access_token', '')
    if os.environ.get('GITHUB_ACTIONS') and new:
        print(f'::add-mask::{new}')
    saved = True
    if new and new != secret('IG_ACCESS_TOKEN'):
        try:
            saved = _save_secret('IG_ACCESS_TOKEN', new)
        except Exception as e:
            log.warning('could not save the renewed token (%s)', type(e).__name__); saved = False
    exp = now() + timedelta(seconds=int(j.get('expires_in', 0) or 0))
    write_json(TOKEN_F, {'refreshed_at': now().isoformat(), 'expires_at': exp.isoformat() if saved else st.get('expires_at'),
                         'saved_back': saved})
    log_event('token_refresh', ok=True, saved_back=saved, expires=exp.date().isoformat())
    if not saved:
        log.warning('token renewed but not saved: add the GH_SECRETS_TOKEN repo secret (see README)')
