# -*- coding: utf-8 -*-
"""One-time helper for the channel OWNER: get a YouTube refresh token for the comment bot (phase 5).

Run it on your own PC, from the news-bot folder:
    python tools/get_yt_refresh_token.py

What it does (Google's "installed app" loopback flow, with PKCE):
  1. asks for your OAuth client id and secret (Google Cloud Console > APIs & Services > Credentials,
     type "Desktop app"), or reads YT_CLIENT_ID / YT_CLIENT_SECRET from the environment;
  2. starts a tiny web server on 127.0.0.1 (your PC only) and opens Google's consent page;
  3. you sign in and pick the channel "The Football Arc" (@TheFootballArc7) - if Google asks which
     account or brand account, choose the channel, not your personal profile;
  4. it exchanges the code for tokens with Google and PRINTS the refresh token.

Then YOU paste it into GitHub: repo Settings > Secrets and variables > Actions > New repository secret:
    YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN

The token is only sent to Google (oauth2.googleapis.com, and one channels.list call to
googleapis.com to show which channel it belongs to). It is not saved to disk and not sent anywhere else.
Scope: https://www.googleapis.com/auth/youtube.force-ssl (read comments, reply, moderate).
Needs only `requests` and the Python standard library.
"""
import base64, getpass, hashlib, html, http.server, os, secrets, sys, threading, urllib.parse, webbrowser

import requests

AUTH_URL = 'https://accounts.google.com/o/oauth2/v2/auth'
TOKEN_URL = 'https://oauth2.googleapis.com/token'
CHANNELS_URL = 'https://www.googleapis.com/youtube/v3/channels'
SCOPE = 'https://www.googleapis.com/auth/youtube.force-ssl'
EXPECTED_CHANNEL = 'UCcTHmbA7cRWcpvnw3nNPs8A'
TIMEOUT = 300  # seconds to finish the consent screen


def ask(name, prompt, hidden=False):
    v = os.environ.get(name, '').strip()
    if v:
        print(f'{name}: read from the environment')
        return v
    v = (getpass.getpass(prompt) if hidden else input(prompt)).strip()
    if not v:
        sys.exit(f'{name} is required.')
    return v


def pkce_pair():
    verifier = secrets.token_urlsafe(64)[:96]  # 43-128 chars
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode('ascii')).digest()).rstrip(b'=').decode('ascii')
    return verifier, challenge


def wait_for_code(state):
    """Serve one request on 127.0.0.1:<free port>. Returns (redirect_uri, server, result dict, done event)."""
    result, done = {}, threading.Event()

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            if 'code' not in q and 'error' not in q:
                self.send_response(404); self.end_headers(); return
            if q.get('state', [''])[0] != state:
                result['error'] = 'state mismatch (possible forged request), try again'
            elif 'error' in q:
                result['error'] = q['error'][0]
            else:
                result['code'] = q['code'][0]
            ok = 'code' in result
            body = ('<h2>Done. You can close this tab and go back to the terminal.</h2>' if ok else
                    '<h2>Something went wrong: ' + html.escape(result.get('error', '')) + '</h2>')
            self.send_response(200 if ok else 400)
            self.send_header('Content-Type', 'text/html; charset=utf-8'); self.end_headers()
            self.wfile.write(body.encode('utf-8'))
            done.set()

        def log_message(self, *a):  # keep the code out of the terminal
            pass

    srv = http.server.HTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{srv.server_address[1]}/', srv, result, done


def main():
    print(__doc__.split('\n\n')[0] + '\n')
    cid = ask('YT_CLIENT_ID', 'OAuth client id (Desktop app): ')
    csec = ask('YT_CLIENT_SECRET', 'OAuth client secret (hidden while typing): ', hidden=True)
    verifier, challenge = pkce_pair()
    state = secrets.token_urlsafe(24)
    redirect, srv, result, done = wait_for_code(state)
    url = AUTH_URL + '?' + urllib.parse.urlencode({
        'client_id': cid, 'redirect_uri': redirect, 'response_type': 'code', 'scope': SCOPE,
        'access_type': 'offline', 'prompt': 'consent', 'include_granted_scopes': 'true',
        'code_challenge': challenge, 'code_challenge_method': 'S256', 'state': state})
    print('\nOpening Google in your browser. If it does not open, copy this link into it:\n\n' + url + '\n')
    webbrowser.open(url)
    try:
        if not done.wait(TIMEOUT):
            sys.exit('Timed out waiting for the Google consent screen. Run the script again.')
    finally:
        srv.shutdown()
    if 'code' not in result:
        sys.exit('Google did not give a code: ' + result.get('error', 'unknown error'))

    r = requests.post(TOKEN_URL, data={'code': result['code'], 'client_id': cid, 'client_secret': csec,
                                       'redirect_uri': redirect, 'grant_type': 'authorization_code',
                                       'code_verifier': verifier}, timeout=30)
    try:
        tok = r.json()
    except ValueError:
        tok = {}
    if r.status_code != 200 or not tok.get('refresh_token'):
        sys.exit(f"Token exchange failed (HTTP {r.status_code}): {tok.get('error', '')} {tok.get('error_description', '')}".strip())

    # which channel is this? (1 quota unit; only talks to Google)
    try:
        ch = requests.get(CHANNELS_URL, params={'part': 'snippet', 'mine': 'true'},
                          headers={'Authorization': 'Bearer ' + tok['access_token']}, timeout=30).json()
        items = ch.get('items') or []
        if items:
            cid_got, title = items[0].get('id'), (items[0].get('snippet') or {}).get('title')
            mark = 'OK, this is the right channel' if cid_got == EXPECTED_CHANNEL else \
                f'WARNING: expected {EXPECTED_CHANNEL}. Run again and pick The Football Arc channel.'
            print(f'\nChannel: {title} ({cid_got}) - {mark}')
        else:
            print('\nWARNING: this Google account has no YouTube channel. Run again and pick The Football Arc.')
    except Exception as e:
        print(f'\n(Could not check the channel: {type(e).__name__})')

    print('\n' + '=' * 70)
    print('YT_REFRESH_TOKEN (paste into GitHub secrets yourself; never share it or put it in chat):\n')
    print(tok['refresh_token'])
    print('=' * 70)
    print('\nAlso add YT_CLIENT_ID and YT_CLIENT_SECRET as secrets. Nothing was saved to disk.')
    print('Note: while the OAuth consent screen is in "Testing" mode, Google expires refresh tokens after 7 days;')
    print('publish the consent screen ("In production") to keep the token working.')


if __name__ == '__main__':
    main()
