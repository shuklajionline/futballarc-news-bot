/* The Football Arc - news bot admin panel.
 * Pure static, no dependencies. Reads the public repo through raw.githubusercontent.com
 * (no login needed). Writes go through the GitHub REST API with a fine-grained token
 * that is kept ONLY in this browser's localStorage. See DATA_FORMAT.md. */
(function () {
  'use strict';

  var OWNER = 'shuklajionline', REPO = 'futballarc-news-bot', BRANCH = 'main';
  var RAW = 'https://raw.githubusercontent.com/' + OWNER + '/' + REPO + '/' + BRANCH + '/';
  var API = 'https://api.github.com/repos/' + OWNER + '/' + REPO;
  var TOKEN_KEY = 'futballarc_panel_token';
  var IST_MS = 330 * 60 * 1000;

  var D = {};            // loaded data
  var UI = { skipQ: '', skipReason: '', skipLabel: '', checkState: '', commentFilter: '', commentSource: 'ig', dailyDate: '' };

  // ------------------------------------------------------------ helpers
  function $(s, el) { return (el || document).querySelector(s); }
  function $$(s, el) { return Array.prototype.slice.call((el || document).querySelectorAll(s)); }
  function esc(v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function safeUrl(u) { u = String(u || ''); return /^https?:\/\//i.test(u) ? u : ''; }
  function link(u, text) {
    var s = safeUrl(u);
    return s ? '<a href="' + esc(s) + '" target="_blank" rel="noopener noreferrer">' + esc(text || s) + '</a>' : esc(text || '');
  }
  function mediaUrl(p) {
    if (!p) return '';
    if (/^https?:\/\//i.test(p)) return p;
    return RAW + String(p).replace(/^\/+/, '').split('/').map(encodeURIComponent).join('/');
  }
  function token() { try { return localStorage.getItem(TOKEN_KEY) || ''; } catch (e) { return ''; } }
  function loggedIn() { return !!token(); }
  function arr(x) { return Array.isArray(x) ? x : []; }
  function toList(x) {            // list or {id: item} or {items|reels|comments: [...]}
    if (!x) return [];
    if (Array.isArray(x)) return x;
    if (typeof x === 'object') {
      for (var k of ['items', 'reels', 'comments', 'records', 'list']) if (Array.isArray(x[k])) return x[k];
      return Object.keys(x).filter(function (k) { return k.charAt(0) !== '_' && x[k] && typeof x[k] === 'object'; })
        .map(function (k) { var v = x[k]; if (v.id == null) v.id = k; return v; });
    }
    return [];
  }

  // time, all shown in IST
  function fmt(iso) {
    if (!iso) return '';
    var d = new Date(iso); if (isNaN(d)) return esc(iso);
    return d.toLocaleString('en-IN', { timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit', hour12: false }) + ' IST';
  }
  function istParts(ms) { var d = new Date(ms + IST_MS); return { y: d.getUTCFullYear(), m: d.getUTCMonth(), d: d.getUTCDate(), h: d.getUTCHours(), mi: d.getUTCMinutes() }; }
  function ymd(p) { return p.y + '-' + String(p.m + 1).padStart(2, '0') + '-' + String(p.d).padStart(2, '0'); }
  function istDate(iso) { return ymd(istParts(new Date(iso).getTime())); }
  function eveningOf(ms) { return ymd(istParts(ms - 5 * 3600 * 1000)); }   // same as publish.evening_of
  function istToMs(y, m, d, h, mi) { return Date.UTC(y, m, d, h, mi) - IST_MS; }
  function hm(s) { var a = String(s || '0:0').split(':'); return [parseInt(a[0], 10) || 0, parseInt(a[1], 10) || 0]; }

  function stamp(label) {
    var L = String(label || '').toUpperCase();
    var cls = ['OFFICIAL', 'RUMOUR', 'DEAL NOT DONE', 'FAKE'].indexOf(L) >= 0 ? L.replace(/ /g, '-') : 'other';
    return L ? '<span class="stamp ' + cls + '">' + esc(L) + '</span>' : '';
  }
  function empty(title, text) { return '<div class="empty"><b>' + esc(title) + '</b>' + (text || '') + '</div>'; }
  function toast(msg, err) {
    var t = $('#toast'); t.textContent = msg; t.className = 'toast' + (err ? ' err' : ''); t.hidden = false;
    clearTimeout(toast._t); toast._t = setTimeout(function () { t.hidden = true; }, err ? 7000 : 3500);
  }

  // UTF-8 safe base64
  function b64encode(str) {
    var bytes = new TextEncoder().encode(str), bin = '';
    for (var i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(bin);
  }
  function b64decode(b64) {
    var bin = atob(String(b64).replace(/\s/g, '')), bytes = new Uint8Array(bin.length);
    for (var i = 0; i < bin.length; i++) bytes[i] = bin.charCodeAt(i);
    return new TextDecoder().decode(bytes);
  }

  // ------------------------------------------------------------ network
  function api(path, opts) {
    opts = opts || {};
    var h = { 'Accept': opts.accept || 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28' };
    if (token()) h.Authorization = 'Bearer ' + token();
    if (opts.body) h['Content-Type'] = 'application/json';
    return fetch(API + path, { method: opts.method || 'GET', headers: h, body: opts.body ? JSON.stringify(opts.body) : undefined, cache: 'no-store' });
  }

  // read a repo file as text; null when it does not exist
  function readText(path) {
    var p;
    if (loggedIn()) {   // fresher than the raw CDN (which can lag ~5 min)
      p = api('/contents/' + path.split('/').map(encodeURIComponent).join('/') + '?ref=' + BRANCH, { accept: 'application/vnd.github.raw+json' })
        .then(function (r) {
          if (r.status === 404) return null;
          if (r.status === 401) { D.authError = true; return rawText(path); }
          if (!r.ok) return rawText(path);
          return r.text();
        });
    } else p = rawText(path);
    return p.catch(function () { return null; });
  }
  function rawText(path) {
    return fetch(RAW + path + '?t=' + Date.now(), { cache: 'no-store' }).then(function (r) {
      if (r.status === 404) return null;
      if (!r.ok) throw new Error('HTTP ' + r.status + ' for ' + path);
      return r.text();
    });
  }
  function readJSON(path) {
    return readText(path).then(function (t) {
      if (t == null) return null;
      try { return JSON.parse(t); } catch (e) { D.errors.push(path + ': bad JSON'); return null; }
    });
  }
  function readJSONL(path) {
    return readText(path).then(function (t) {
      if (t == null) return null;
      var out = [];
      t.split('\n').forEach(function (l) { l = l.trim(); if (!l) return; try { out.push(JSON.parse(l)); } catch (e) { } });
      return out;
    });
  }
  function listDir(path) {   // needs a token
    if (!loggedIn()) return Promise.resolve(null);
    return api('/contents/' + path + '?ref=' + BRANCH).then(function (r) { return r.ok ? r.json() : (r.status === 404 ? [] : null); })
      .catch(function () { return null; });
  }

  // ------------------------------------------------------------ load
  function loadAll() {
    D = { errors: [], loadedAt: new Date() };
    $('#statusbar').textContent = 'Loading live data…';
    var jobs = {
      posts: readJSON('state/posts.json'), queue: readJSON('state/queue.json'), checks: readJSON('state/checks.json'),
      history: readJSON('state/history.json'), decisions: readJSONL('logs/decisions.jsonl'), control: readJSON('control.json'),
      config: readJSON('config.json'), reels: readJSON('state/reels.json'), comments: readJSON('state/comments.json'),
      ytComments: readJSON('state/yt_comments.json'),
      dailyList: listDir('state/daily'), voiceList: listDir('media/voice')
    };
    var keys = Object.keys(jobs);
    return Promise.all(keys.map(function (k) { return jobs[k]; })).then(function (vals) {
      keys.forEach(function (k, i) { D[k] = vals[i]; });
      return loadDaily(UI.dailyDate);
    }).then(renderAll).catch(function (e) {
      $('#statusbar').textContent = 'Could not load data: ' + e.message;
    });
  }

  function loadDaily(date) {
    var tries = [];
    if (date) tries.push(date);
    else {
      var now = Date.now();
      tries.push(eveningOf(now), ymd(istParts(now)), eveningOf(now - 86400000));
    }
    tries = tries.filter(function (x, i) { return tries.indexOf(x) === i; });
    var i = 0;
    function next() {
      if (i >= tries.length) { D.daily = null; D.dailyDate = tries[0]; return null; }
      var d = tries[i++];
      return readText('state/daily/' + d + '.md').then(function (t) { if (t == null) return next(); D.daily = t; D.dailyDate = d; return t; });
    }
    return next();
  }

  // ------------------------------------------------------------ derived data
  function allPosts() { return toList(D.posts); }
  function picturePosts() { return allPosts().filter(function (p) { return (p.type || 'post') !== 'reel'; }); }
  function queueItems() { return toList(D.queue); }
  function ctrl() { return D.control || {}; }
  function events(kind) { return arr(D.decisions).filter(function (e) { return !kind || e.kind === kind; }); }

  function nextSlots(n) {
    var sc = (D.config && D.config.schedule) || {};
    var slots = arr(sc.slots_ist).length ? sc.slots_ist : ['17:00', '19:30', '22:00', '00:30'];
    var c = ctrl(), win = c.window_ist || { start: '17:00', end: '01:00' };
    var ws = hm(win.start), we = hm(win.end), wsM = ws[0] * 60 + ws[1], weM = we[0] * 60 + we[1];
    var perDay = parseInt(c.posts_per_day != null ? c.posts_per_day : (sc.max_posts_per_day || 3), 10);
    var taken = picturePosts().map(function (p) { return new Date(p.published_at).getTime(); }).filter(function (x) { return !isNaN(x); });
    arr(sc.external_posts_ist).forEach(function (s) {
      var m = /^(\d{4})-(\d\d)-(\d\d) (\d\d):(\d\d)$/.exec(s); if (m) taken.push(istToMs(+m[1], m[2] - 1, +m[3], +m[4], +m[5]));
    });
    var gapH = sc.min_gap_hours || 2, now = Date.now(), p = istParts(now), out = [];
    for (var day = 0; day < 4 && out.length < n; day++) {
      slots.forEach(function (s) {
        var t = hm(s), ms = istToMs(p.y, p.m, p.d + day, t[0], t[1]);
        if (ms < now - (sc.publish_grace_minutes || 45) * 60000) return;
        var mins = t[0] * 60 + t[1];
        var inWin = wsM <= weM ? (mins >= wsM && mins <= weM) : (mins >= wsM || mins <= weM);
        var ev = eveningOf(ms), note = '';
        if (!inWin) note = 'outside window';
        else if (taken.filter(function (x) { return eveningOf(x) === ev; }).length >= perDay) note = 'daily limit reached';
        else if (taken.some(function (x) { return Math.abs(x - ms) < gapH * 3600000; })) note = 'too close to another post';
        out.push({ ms: ms, label: s, note: note });
      });
    }
    out.sort(function (a, b) { return a.ms - b.ms; });
    return out.slice(0, n);
  }

  // ------------------------------------------------------------ render
  function renderAll() {
    renderStatus(); renderPosts(); renderQueue(); renderReels(); renderVoice(); renderSkipped();
    renderChecks(); renderComments(); renderStats(); renderControl();
    $('#btn-connect').textContent = loggedIn() ? 'Connected' : 'Connect';
    $('#btn-connect').classList.toggle('ghost', loggedIn());
  }

  function renderStatus() {
    var c = ctrl(), bits = [];
    bits.push(c.paused ? '<span class="pill bad">PAUSED</span>' : '<span class="pill ok">Running</span>');
    bits.push('mode <b>' + esc(c.mode || 'auto') + '</b>');
    bits.push('<b>' + esc(c.posts_per_day != null ? c.posts_per_day : '?') + '</b>/day');
    var last = arr(D.decisions).length ? D.decisions[D.decisions.length - 1].at : null;
    if (last) bits.push('last bot event ' + fmt(last));
    bits.push(loggedIn() ? '<span class="pill y">logged in</span>' : 'read-only');
    if (D.authError) bits.push('<span class="pill bad">token rejected, log out and reconnect</span>');
    if (D.errors.length) bits.push('<span class="pill warn">' + esc(D.errors.join('; ')) + '</span>');
    $('#statusbar').innerHTML = bits.map(function (b) { return '<span>' + b + '</span>'; }).join('');
  }

  function sourcesList(sources) {
    var s = arr(sources);
    if (!s.length) return '<p class="muted">No sources listed.</p>';
    return '<ul class="plain">' + s.map(function (x) {
      if (typeof x === 'string') return '<li>' + esc(x) + '</li>';
      return '<li><b>' + esc(x.outlet) + '</b>' + (x.tier ? ' <small>tier ' + esc(x.tier) + '</small>' : '') + '<br>' +
        link(x.link, x.title || x.link) + (x.published ? '<br><small>' + fmt(x.published) + '</small>' : '') + '</li>';
    }).join('') + '</ul>';
  }
  function photoCredit(ph) {
    if (!ph) return '<p class="muted">Text-only card (no licensed photo).</p>';
    return '<p><small>Photo: ' + esc(ph.artist || 'unknown') + ' / ' + esc(ph.licence || '?') + (ph.source ? ', via ' + esc(ph.source) : '') +
      (ph.year ? ' (' + esc(ph.year) + ')' : '') + (ph.page ? ' · ' + link(ph.page, 'file page') : '') + '</small></p>';
  }
  function insightsBlock(ins) {
    if (!ins || typeof ins !== 'object') return '';
    return '<div class="row" style="margin-top:8px">' + Object.keys(ins).filter(function (k) { return typeof ins[k] !== 'object'; }).map(function (k) {
      var icon = { likes: '♥', like_count: '♥', comments: '💬', comments_count: '💬', views: '▶', plays: '▶', reach: '👁', saved: '🔖', shares: '↗' }[k] || '';
      return '<span class="pill">' + icon + ' ' + esc(k.replace(/_/g, ' ')) + ': <b>' + esc(ins[k]) + '</b></span>';
    }).join('') + '</div>';
  }

  function renderPosts() {
    var posts = picturePosts().slice().sort(function (a, b) { return String(b.published_at).localeCompare(String(a.published_at)); });
    var h = '<h2>Published posts <small>(' + posts.length + ')</small></h2>';
    if (!posts.length) {
      h += empty('No posts published yet', '<p>They show up here once the bot posts to @futballarc.</p>');
      var would = events('would_publish');
      if (would.length) h += '<h3>Would have posted (Instagram was off)</h3><ul class="plain card">' + would.slice(-10).reverse().map(function (e) {
        return '<li>' + esc(e.player) + ' <small>slot ' + fmt(e.slot) + '</small></li>'; }).join('') + '</ul>';
    }
    posts.forEach(function (p) {
      var img = p.image_url || mediaUrl(p.image || ('media/posts/' + p.id + '.jpg'));
      h += '<article class="card"><div class="card-head"><div><div class="card-title">' + esc(p.player) + '</div>' +
        '<div class="meta">Posted ' + fmt(p.published_at) + (p.slot ? ' · slot ' + fmt(p.slot) : '') + (p.score != null ? ' · score ' + esc(p.score) : '') + '</div></div>' +
        stamp(p.status_label) + '</div>' +
        '<img class="post-img" loading="lazy" alt="' + esc(p.player) + ' post" src="' + esc(img) + '" onerror="this.style.display=\'none\'">' +
        insightsBlock(p.insights) +
        (p.permalink ? '<div class="btn-row"><a class="btn small" target="_blank" rel="noopener noreferrer" href="' + esc(safeUrl(p.permalink)) + '">Open on Instagram</a></div>' : '') +
        (p.check ? '<p><small>Check: ' + esc(p.check) + '</small></p>' : '') +
        photoCredit(p.photo) +
        '<details><summary>Caption</summary><pre>' + esc(p.caption) + '</pre></details>' +
        '<details><summary>Sources (' + arr(p.sources).length + ')</summary>' + sourcesList(p.sources) + '</details></article>';
    });
    $('#tab-posts').innerHTML = h;
  }

  function writeBtn(attrs, text, cls) {
    return '<button type="button" class="btn small ' + (cls || '') + '" ' + attrs + (loggedIn() ? '' : ' disabled title="Connect first"') + '>' + text + '</button>';
  }

  function renderQueue() {
    var c = ctrl(), skip = arr(c.skip_ids);
    var h = '<h2>Next slots</h2><div class="card compact"><ul class="plain">' + nextSlots(6).map(function (s) {
      return '<li class="row"><b>' + esc(s.label) + '</b> <span class="muted">' + fmt(new Date(s.ms).toISOString()) + '</span><span class="spacer"></span>' +
        (s.note ? '<span class="pill warn">' + esc(s.note) + '</span>' : '<span class="pill ok">open</span>') + '</li>';
    }).join('') + '</ul><p><small>Window ' + esc((c.window_ist || {}).start || '17:00') + '–' + esc((c.window_ist || {}).end || '01:00') +
      ' IST · min score ' + esc(c.min_score != null ? c.min_score : 45) + ' · ' + esc(c.posts_per_day != null ? c.posts_per_day : 3) + ' posts/day' +
      (c.paused ? ' · <b style="color:#ff8b9b">paused: nothing will post</b>' : '') + '</small></p></div>';

    var items = queueItems(), live = items.filter(function (v) { return ['ready', 'pending', 'approved'].indexOf(v.status) >= 0; });
    live.sort(function (a, b) { return (b.id === c.post_next) - (a.id === c.post_next) || (b.score || 0) - (a.score || 0); });
    h += '<h2>Waiting to post <small>(' + live.length + ')</small></h2>';
    if (!live.length) h += empty('Queue is empty', '<p>The bot builds new posts every 30 minutes.</p>');
    if (!loggedIn() && live.length) h += '<div class="note">Connect (top right) to use Skip and Post this next.</div>';
    live.forEach(function (v) { h += queueCard(v, c, skip); });
    var rest = items.filter(function (v) { return live.indexOf(v) < 0; });
    if (rest.length) {
      h += '<details><summary>Other queue items (' + rest.length + ')</summary>';
      rest.sort(function (a, b) { return String(b.created).localeCompare(String(a.created)); })
        .forEach(function (v) { h += '<div class="card compact"><div class="card-head"><div><b>' + esc(v.player) + '</b><div class="meta">' + esc(v.status) +
          ' · ' + fmt(v.published_at || v.created) + '</div></div>' + stamp(v.status_label) + '</div></div>'; });
      h += '</details>';
    }
    $('#tab-queue').innerHTML = h;
  }
  function queueCard(v, c, skip) {
    var isNext = c.post_next === v.id, isSkip = skip.indexOf(v.id) >= 0, low = c.min_score != null && v.score < c.min_score;
    var img = mediaUrl(v.image || ('media/posts/' + v.id + '.jpg'));
    return '<article class="card"><div class="card-head"><div><div class="card-title">' + esc(v.player) + '</div>' +
      '<div class="meta">' + esc(v.status) + ' · built ' + fmt(v.created) + '</div></div><div style="text-align:right">' + stamp(v.status_label) +
      '<div class="score">' + esc(v.score) + '</div></div></div>' +
      '<div class="row" style="margin-top:6px">' + (isNext ? '<span class="pill y">posts next</span>' : '') +
      (isSkip ? '<span class="pill bad">will be skipped</span>' : '') + (low ? '<span class="pill warn">below min score</span>' : '') + '</div>' +
      '<img class="post-img" loading="lazy" alt="' + esc(v.player) + ' post" src="' + esc(img) + '" onerror="this.style.display=\'none\'">' +
      (v.check ? '<p><small>Check: ' + esc(v.check) + '</small></p>' : '') + photoCredit(v.photo) +
      '<details><summary>Caption</summary><pre>' + esc(v.caption) + '</pre></details>' +
      '<details><summary>Sources (' + arr(v.sources).length + ')</summary>' + sourcesList(v.sources) + '</details>' +
      '<div class="btn-row">' +
      (isSkip ? writeBtn('data-act="unskip" data-id="' + esc(v.id) + '"', 'Undo skip', 'ghost') : writeBtn('data-act="skip" data-id="' + esc(v.id) + '"', 'Skip', 'danger')) +
      (isNext ? writeBtn('data-act="clearnext"', 'Clear "post next"', 'ghost') : writeBtn('data-act="postnext" data-id="' + esc(v.id) + '"', 'Post this next', 'ok')) +
      '</div></article>';
  }

  function reelRecords() {
    var list = toList(D.reels).concat(allPosts().filter(function (p) { return p.type === 'reel'; }));
    var seen = {};
    return list.filter(function (r) { var k = r.id || r.media_id || JSON.stringify(r).slice(0, 80); if (seen[k]) return false; seen[k] = 1; return true; });
  }
  function renderReels() {
    var reels = reelRecords();
    var h = '<h2>Reels <small>(' + reels.length + ')</small></h2>';
    if (!D.reels && !reels.length) { $('#tab-reels').innerHTML = h + empty('Reels not active yet', '<p>This tab fills in once phase 2 writes <code>state/reels.json</code>.</p>'); return; }
    if (!reels.length) h += empty('No Reels yet', '');
    reels.sort(function (a, b) { return String(b.published_at || b.created || '').localeCompare(String(a.published_at || a.created || '')); });
    reels.forEach(function (r) {
      var vid = mediaUrl(r.video || r.video_path || ('media/reels/' + r.id + '.mp4'));
      var cover = mediaUrl(r.cover || r.cover_path || r.thumbnail || '');
      var voice = r.voice_file || r.audio || r.voice_path;
      var views = (r.insights && (r.insights.views || r.insights.plays)) || r.views;
      h += '<article class="card"><div class="card-head"><div><div class="card-title">' + esc(r.player || r.title || r.id) + '</div>' +
        '<div class="meta">' + esc(r.status || '') + ' ' + fmt(r.published_at || r.created) + '</div></div>' + stamp(r.status_label || r.label) + '</div>' +
        '<video class="reel" controls preload="metadata" playsinline src="' + esc(vid) + '"' + (cover ? ' poster="' + esc(cover) + '"' : '') + '></video>' +
        '<div class="row">' + (views != null ? '<span class="pill">▶ views: <b>' + esc(views) + '</b></span>' : '') +
        (r.voice || r.voice_name ? '<span class="pill">voice: ' + esc(r.voice_name || r.voice) + '</span>' : '') +
        (cover ? '<a class="pill" target="_blank" rel="noopener noreferrer" href="' + esc(cover) + '">cover</a>' : '') + '</div>' +
        insightsBlock(r.insights) +
        (voice ? '<audio controls preload="none" src="' + esc(mediaUrl(voice)) + '"></audio>' : '') +
        (r.permalink ? '<div class="btn-row"><a class="btn small" target="_blank" rel="noopener noreferrer" href="' + esc(safeUrl(r.permalink)) + '">Open on Instagram</a></div>' : '') +
        (r.script ? '<details><summary>Script</summary><pre>' + esc(typeof r.script === 'string' ? r.script : JSON.stringify(r.script, null, 2)) + '</pre></details>' : '') +
        (r.caption ? '<details><summary>Caption</summary><pre>' + esc(r.caption) + '</pre></details>' : '') +
        (r.sources ? '<details><summary>Sources</summary>' + sourcesList(r.sources) + '</details>' : '') + '</article>';
    });
    $('#tab-reels').innerHTML = h;
  }

  function renderVoice() {
    var c = ctrl();
    var h = '<h2>Voice</h2><div class="card compact"><p>Voice set in control: <b>' + esc(c.voice || '(default)') + '</b> <small>(change it in Control)</small></p></div>';
    // voice names from reel records, by file name
    var names = {};
    reelRecords().forEach(function (r) {
      var f = r.voice_file || r.audio || r.voice_path; if (f) names[String(f).split('/').pop()] = r.voice_name || r.voice || '';
    });
    var files = null;
    if (Array.isArray(D.voiceList)) files = D.voiceList.filter(function (f) { return f.type === 'file'; }).map(function (f) { return f.path; });
    else if (!loggedIn()) {
      files = reelRecords().map(function (r) { return r.voice_file || r.audio || r.voice_path; }).filter(Boolean);
      h += '<div class="note">Read-only: showing the voice files named in Reel records. Connect to list every file in <code>media/voice/</code>.</div>';
    }
    if (D.voiceList === null && loggedIn()) h += '<div class="note red">Could not list <code>media/voice/</code>.</div>';
    files = arr(files);
    if (!files.length) { $('#tab-voice').innerHTML = h + empty(D.reels ? 'No voice files yet' : 'Voice not active yet', '<p>Voiceovers from phase 2 (Reels) appear here.</p>'); return; }
    h += '<div class="card">' + files.sort().reverse().map(function (p) {
      var n = String(p).split('/').pop();
      return '<div style="padding:8px 0;border-top:1px solid var(--line)"><b>' + esc(n) + '</b>' + (names[n] ? ' <span class="pill">' + esc(names[n]) + '</span>' : '') +
        '<audio controls preload="none" src="' + esc(mediaUrl(p)) + '"></audio></div>';
    }).join('') + '</div>';
    $('#tab-voice').innerHTML = h;
  }

  function renderSkipped() {
    var all = events('story').filter(function (e) { return e.outcome === 'skipped'; }).reverse();
    var reasons = {}, labels = {};
    all.forEach(function (e) { var r = reasonGroup(e.reason); reasons[r] = (reasons[r] || 0) + 1; labels[e.label] = 1; });
    var q = UI.skipQ.toLowerCase();
    var list = all.filter(function (e) {
      return (!UI.skipReason || reasonGroup(e.reason) === UI.skipReason) && (!UI.skipLabel || e.label === UI.skipLabel) &&
        (!q || (e.player + ' ' + e.reason + ' ' + (e.check || '') + ' ' + e.key).toLowerCase().indexOf(q) >= 0);
    });
    var h = '<h2>Skipped stories <small>(' + list.length + ' of ' + all.length + ')</small></h2>' +
      '<div class="filters"><input type="search" id="skip-q" placeholder="Search player, club, reason…" value="' + esc(UI.skipQ) + '">' +
      '<select id="skip-reason"><option value="">All reasons</option>' + Object.keys(reasons).sort().map(function (r) {
        return '<option value="' + esc(r) + '"' + (UI.skipReason === r ? ' selected' : '') + '>' + esc(r) + ' (' + reasons[r] + ')</option>'; }).join('') + '</select>' +
      '<select id="skip-label"><option value="">All labels</option>' + Object.keys(labels).sort().map(function (l) {
        return '<option' + (UI.skipLabel === l ? ' selected' : '') + '>' + esc(l) + '</option>'; }).join('') + '</select></div>';
    if (!list.length) h += empty(all.length ? 'Nothing matches the filter' : 'No skipped stories logged', '');
    list.slice(0, 300).forEach(function (e) {
      h += '<div class="card compact"><div class="card-head"><div><b>' + esc(e.player) + '</b> ' + (e.dry_run ? '<span class="pill">dry run</span>' : '') +
        '<div class="meta">' + fmt(e.at) + (e.score != null ? ' · score ' + esc(e.score) : '') + '</div></div>' + stamp(e.label) + '</div>' +
        '<p><span class="pill warn">' + esc(e.reason) + '</span></p>' + (e.check ? '<p><small>' + esc(e.check) + '</small></p>' : '') +
        (arr(e.sources).length ? '<details><summary>Sources (' + e.sources.length + ')</summary>' + sourcesList(e.sources) + '</details>' : '') + '</div>';
    });
    if (list.length > 300) h += '<p class="muted">Showing the newest 300.</p>';
    $('#tab-skipped').innerHTML = h;
  }
  function reasonGroup(r) { return String(r || 'no reason').replace(/\d+(\.\d+)?/g, 'N').replace(/\(.*\)/, '').trim(); }

  function renderChecks() {
    var ch = D.checks || {}, keys = Object.keys(ch);
    var states = {}; keys.forEach(function (k) { states[ch[k].state] = (states[ch[k].state] || 0) + 1; });
    var h = '<h2>Fact checks <small>(' + keys.length + ')</small></h2>' +
      '<div class="note">OFFICIAL and FAKE need three checks: direct evidence, nothing contradicting it 30+ min later, and a fresh search right before posting.</div>' +
      '<div class="filters"><select id="check-state"><option value="">All states</option>' + Object.keys(states).map(function (s) {
        return '<option value="' + esc(s) + '"' + (UI.checkState === s ? ' selected' : '') + '>' + esc(s) + ' (' + states[s] + ')</option>'; }).join('') + '</select></div>';
    if (!D.checks) h += empty('No fact-check file', '<p><code>state/checks.json</code> was not found.</p>');
    keys.filter(function (k) { return !UI.checkState || ch[k].state === UI.checkState; })
      .sort(function (a, b) { return lastAt(ch[b]).localeCompare(lastAt(ch[a])); }).forEach(function (k) {
        var c = ch[k], st = c.state, cls = st === 'passed' || st === 'posted' ? 'ok' : st === 'failed' ? 'bad' : 'warn';
        h += '<article class="card"><div class="card-head"><div><div class="card-title">' + esc(c.player) + '</div><div class="meta">' + esc(k) + '</div></div>' +
          stamp(c.label) + '</div><p><span class="pill ' + cls + '">' + esc(st) + '</span> <small>' + arr(c.checks).length + ' of 3 checks</small></p>' +
          [1, 2, 3].map(function (n) {
            var x = arr(c.checks).filter(function (y) { return y.n === n; }).pop();
            if (!x) return '<div class="card compact" style="background:var(--card2)"><b>Check ' + n + '</b> <span class="muted">not run yet</span></div>';
            return '<div class="card compact" style="background:var(--card2)"><div class="row"><b>Check ' + n + '</b>' +
              (x.ok ? '<span class="pill ok">passed</span>' : '<span class="pill bad">failed</span>') + '<span class="spacer"></span><small>' + fmt(x.at) + '</small></div>' +
              (arr(x.sources).length ? '<ul class="plain">' + x.sources.map(function (s) { return '<li>' + esc(typeof s === 'string' ? s : JSON.stringify(s)) + '</li>'; }).join('') + '</ul>' : '') +
              (arr(x.contradicted_by).length ? '<p><b style="color:#ff8b9b">Contradicted by:</b></p><ul class="plain">' + x.contradicted_by.map(function (s) {
                return '<li>' + esc(typeof s === 'string' ? s : JSON.stringify(s)) + '</li>'; }).join('') + '</ul>' : '') + '</div>';
          }).join('') + '</article>';
      });
    $('#tab-checks').innerHTML = h;
  }
  function lastAt(c) { var a = arr(c.checks); return a.length ? String(a[a.length - 1].at) : ''; }

  function commentSwitch() {
    return '<div class="seg" style="margin-bottom:10px">' + [['ig', 'Instagram'], ['yt', 'YouTube']].map(function (o) {
      return '<button type="button" data-act="csrc" data-v="' + o[0] + '" class="' + (UI.commentSource === o[0] ? 'on' : '') + '">' + o[1] + '</button>'; }).join('') + '</div>';
  }
  function renderComments() {
    if (UI.commentSource === 'yt') return renderYtComments();
    var h = '<h2>Comments</h2>' + commentSwitch();
    if (!D.comments) { $('#tab-comments').innerHTML = h + empty('Comment replies not active yet', '<p>This tab fills in once phase 4 writes <code>state/comments.json</code>.</p>'); return; }
    var all = toList(D.comments), f = UI.commentFilter;
    var list = all.filter(function (c) {
      return !f || (f === 'replied' && c.reply) || (f === 'unreplied' && !c.reply) || (f === 'hidden' && c.hidden) || (f === 'flagged' && c.flagged);
    }).sort(function (a, b) { return String(b.replied_at || b.at || '').localeCompare(String(a.replied_at || a.at || '')); });
    h += '<div class="filters"><select id="comment-filter">' + [['', 'All'], ['replied', 'Replied'], ['unreplied', 'Not replied'], ['hidden', 'Hidden'], ['flagged', 'Flagged']]
      .map(function (o) { return '<option value="' + o[0] + '"' + (f === o[0] ? ' selected' : '') + '>' + o[1] + '</option>'; }).join('') + '</select></div>' +
      '<p class="muted">' + list.length + ' of ' + all.length + ' · replied ' + all.filter(function (c) { return c.reply; }).length +
      ' · hidden ' + all.filter(function (c) { return c.hidden; }).length + ' · flagged ' + all.filter(function (c) { return c.flagged; }).length + '</p>';
    if (!list.length) h += empty('No comments here', '');
    list.slice(0, 300).forEach(function (c) {
      h += '<div class="card compact"><div class="row"><span class="pill">' + esc(c.type || 'comment') + '</span>' +
        (c.hidden ? '<span class="pill bad">hidden</span>' : '') + (c.flagged ? '<span class="pill warn">flagged</span>' : '') +
        '<span class="spacer"></span><small>' + fmt(c.replied_at || c.at) + '</small></div>' +
        '<p>“' + esc(c.text_excerpt) + '”</p>' + (c.reply ? '<p><b style="color:var(--accent)">Reply:</b> ' + esc(c.reply) + '</p>' : '<p class="muted">No reply</p>') +
        '<small class="muted">media ' + esc(c.media_id) + '</small></div>';
    });
    $('#tab-comments').innerHTML = h;
  }

  // YouTube (phase 5): state/yt_comments.json
  function renderYtComments() {
    var h = '<h2>Comments</h2>' + commentSwitch();
    if (!D.ytComments) { $('#tab-comments').innerHTML = h + empty('YouTube comment replies not active yet', '<p>This fills in once phase 5 writes <code>state/yt_comments.json</code>.</p>'); return; }
    var all = toList(D.ytComments), f = UI.ytCommentFilter || '', q = D.ytComments.quota || {};
    var list = all.filter(function (c) {
      return !f || (f === 'replied' && c.reply) || (f === 'unreplied' && !c.reply) || (f === 'held' && c.held) || (f === 'flagged' && c.flagged) ||
        (f === 'long' && c.video_kind === 'long') || (f === 'short' && c.video_kind === 'short');
    }).sort(function (a, b) { return String(b.replied_at || b.timestamp || '').localeCompare(String(a.replied_at || a.timestamp || '')); });
    h += '<div class="filters"><select id="yt-comment-filter">' + [['', 'All'], ['replied', 'Replied'], ['unreplied', 'Not replied'], ['held', 'Held for review'], ['flagged', 'Flagged'], ['long', 'Long videos'], ['short', 'Shorts']]
      .map(function (o) { return '<option value="' + o[0] + '"' + (f === o[0] ? ' selected' : '') + '>' + o[1] + '</option>'; }).join('') + '</select></div>' +
      '<p class="muted">' + list.length + ' of ' + all.length + ' · replied ' + all.filter(function (c) { return c.reply; }).length +
      ' · held ' + all.filter(function (c) { return c.held; }).length + ' · flagged ' + all.filter(function (c) { return c.flagged; }).length +
      (q.date ? ' · quota ' + esc(q.units_used || 0) + ' / 7000 units on ' + esc(q.date) + ' (Pacific day)' : '') + '</p>';
    if (!list.length) h += empty('No comments here', '');
    list.slice(0, 300).forEach(function (c) {
      var vid = /^[A-Za-z0-9_-]{11}$/.test(String(c.video_id || '')) ? c.video_id : '';
      h += '<div class="card compact"><div class="row"><span class="pill">' + esc(c.video_kind === 'short' ? 'Short' : 'long video') + '</span>' +
        '<span class="pill">' + esc(c.type || 'comment') + '</span>' +
        (c.held ? '<span class="pill bad">held</span>' : '') + (c.flagged ? '<span class="pill warn">flagged' + (c.flag_reason ? ': ' + esc(c.flag_reason) : '') + '</span>' : '') +
        '<span class="spacer"></span><small>' + fmt(c.replied_at || c.timestamp) + '</small></div>' +
        '<p>“' + esc(c.text_excerpt) + '”</p>' + (c.reply ? '<p><b style="color:var(--accent)">Reply:</b> ' + esc(c.reply) + '</p>' : '<p class="muted">No reply</p>') +
        '<small class="muted">' + (vid ? link('https://youtu.be/' + vid, 'video ' + vid) : 'video ' + esc(c.video_id)) + ' · ' + esc(c.lang || '') + '</small></div>';
    });
    $('#tab-comments').innerHTML = h;
  }

  function bars(obj, labelCls) {
    var ks = Object.keys(obj), max = Math.max.apply(null, ks.map(function (k) { return obj[k]; }).concat([1]));
    if (!ks.length) return '<p class="muted">No data yet.</p>';
    return '<div class="bars">' + ks.map(function (k) {
      return '<div class="bar"><span>' + esc(k) + '</span><div class="track"><div class="fill ' + (labelCls ? esc(k.replace(/ /g, '-')) : '') +
        '" style="width:' + (obj[k] / max * 100).toFixed(1) + '%"></div></div><span class="n">' + obj[k] + '</span></div>';
    }).join('') + '</div>';
  }
  function renderStats() {
    var ev = arr(D.decisions).filter(function (e) { return !e.dry_run; });
    var posts = picturePosts(), pubTimes = posts.map(function (p) { return p.published_at; });
    if (!pubTimes.length) pubTimes = ev.filter(function (e) { return e.kind === 'published'; }).map(function (e) { return e.slot || e.at; });
    var perDay = {}, perWeek = {}, now = Date.now();
    for (var i = 13; i >= 0; i--) perDay[eveningOf(now - i * 86400000).slice(5)] = 0;
    pubTimes.forEach(function (t) {
      var ms = new Date(t).getTime(), d = eveningOf(ms).slice(5); if (d in perDay) perDay[d]++;
      var w = weekStart(eveningOf(ms)); perWeek[w] = (perWeek[w] || 0) + 1;
    });
    var labelPosts = {}; posts.forEach(function (p) { labelPosts[p.status_label] = (labelPosts[p.status_label] || 0) + 1; });
    var stories = ev.filter(function (e) { return e.kind === 'story'; }), made = stories.filter(function (e) { return e.outcome === 'made'; });
    var labelStories = {}; stories.forEach(function (e) { labelStories[e.label] = (labelStories[e.label] || 0) + 1; });
    var fc = ev.filter(function (e) { return e.kind === 'fact_check'; }), fcOk = fc.filter(function (e) { return e.ok; }).length;
    var slots = ev.filter(function (e) { return e.kind === 'slot_skipped'; }), slotR = {};
    slots.forEach(function (e) { slotR[reasonGroup(e.reason)] = (slotR[reasonGroup(e.reason)] || 0) + 1; });
    var errs = ev.filter(function (e) { return e.kind === 'publish_failed' || e.kind === 'crash' || (e.kind === 'token_refresh' && e.ok === false); });
    var kinds = {}; ev.forEach(function (e) { kinds[e.kind] = (kinds[e.kind] || 0) + 1; });

    var h = '<h2>Stats</h2><div class="kpis">' +
      kpi(posts.length, 'posts published') + kpi(made.length + ' / ' + stories.length, 'stories made / seen') +
      kpi(fc.length ? fcOk + ' / ' + (fc.length - fcOk) : '0', 'fact checks pass / fail') + kpi(errs.length, 'errors') + '</div>';
    h += '<div class="grid2"><div class="card"><h3>Posts per day (last 14 evenings)</h3>' + bars(perDay) + '</div>' +
      '<div class="card"><h3>Posts per week</h3>' + bars(perWeek) + '</div>' +
      '<div class="card"><h3>Labels: published posts</h3>' + bars(labelPosts, true) + '<h3>Labels: all stories seen</h3>' + bars(labelStories, true) + '</div>' +
      '<div class="card"><h3>Slots skipped (' + slots.length + ')</h3>' + bars(slotR) + '</div></div>';
    h += '<div class="card"><h3>Errors (' + errs.length + ')</h3>' + (errs.length ? '<ul class="plain">' + errs.slice(-30).reverse().map(function (e) {
      return '<li><span class="pill bad">' + esc(e.kind) + '</span> <small>' + fmt(e.at) + '</small><br>' + esc(e.error || JSON.stringify(e)) + '</li>'; }).join('') + '</ul>' : '<p class="muted">No errors logged. 👍</p>') + '</div>';
    h += '<details class="card"><summary>All event kinds in the log</summary>' + bars(kinds) + '</details>';
    // daily summary
    var opts = Array.isArray(D.dailyList) ? D.dailyList.filter(function (f) { return /\.md$/.test(f.name); }).map(function (f) { return f.name.replace(/\.md$/, ''); }).sort().reverse() : [];
    h += '<div class="card"><h3>Daily summary ' + esc(D.dailyDate || '') + '</h3>' +
      (opts.length ? '<select id="daily-date">' + opts.map(function (d) { return '<option' + (d === D.dailyDate ? ' selected' : '') + '>' + esc(d) + '</option>'; }).join('') + '</select>' :
        (loggedIn() ? '' : '<p class="muted"><small>Showing the current evening. Connect to pick older days.</small></p>')) +
      (D.daily != null ? '<pre>' + esc(D.daily) + '</pre>' : '<p class="muted">No summary file for this day yet.</p>') + '</div>';
    $('#tab-stats').innerHTML = h;
  }
  function kpi(v, k) { return '<div class="kpi"><div class="v">' + esc(v) + '</div><div class="k">' + esc(k) + '</div></div>'; }
  function weekStart(dstr) {
    var p = dstr.split('-').map(Number), d = new Date(Date.UTC(p[0], p[1] - 1, p[2])), wd = (d.getUTCDay() + 6) % 7;
    d.setUTCDate(d.getUTCDate() - wd); return 'wk ' + d.toISOString().slice(5, 10);
  }

  // ------------------------------------------------------------ control tab
  function listText(a) { return arr(a).join(', '); }
  function parseList(s) { return String(s || '').split(/[\n,]/).map(function (x) { return x.trim(); }).filter(Boolean); }

  function renderControl() {
    var c = ctrl(), dis = loggedIn() ? '' : ' disabled', cm = c.comments || {};
    var win = c.window_ist || {}, block = c.block || {}, boost = c.boost || {};
    var h = '<h2>Control</h2>';
    if (!D.control) h += '<div class="note red">control.json could not be read.</div>';
    if (!loggedIn()) h += '<div class="note">Read-only. <button type="button" class="btn small" data-act="connect">Connect</button> to change settings.</div>';
    h += '<div class="note green"><b>Safety rules always win.</b> Nothing here (including the free-text box) can switch off the three-check fact-check, the 2-reliable-outlet rule or the photo-licence rules. Those live in the code.</div>';

    h += '<div class="card"><h3>Posting</h3>' +
      '<button type="button" class="btn big-toggle ' + (c.paused ? 'ok' : 'danger') + '" data-act="pause"' + dis + '>' + (c.paused ? '▶ Resume posting' : '⏸ Pause all posting') + '</button>' +
      '<p><small>Now: ' + (c.paused ? '<b style="color:#ff8b9b">paused</b>' : '<b style="color:#7ee29a">running</b>') + '. The bot still collects and logs while paused. The repo variable PAUSE and a STOP file also pause it.</small></p>' +
      '<label class="f">Mode</label><div class="seg">' + ['auto', 'approve'].map(function (m) {
        return '<button type="button" data-act="mode" data-v="' + m + '" class="' + ((c.mode || 'auto') === m ? 'on' : '') + '"' + dis + '>' + m + '</button>'; }).join('') + '</div>' +
      '<p><small>auto = posts with no approval · approve = waits for Telegram / review page.</small></p></div>';

    h += '<form class="card" id="f-sched"><h3>Schedule &amp; strength</h3>' +
      '<label class="f" for="c-ppd">Posts per day (1–4)</label><input id="c-ppd" type="number" min="1" max="4" value="' + esc(c.posts_per_day != null ? c.posts_per_day : 3) + '"' + dis + '>' +
      '<div class="grid2"><div><label class="f" for="c-ws">Window start (IST)</label><input id="c-ws" type="time" value="' + esc(win.start || '17:00') + '"' + dis + '></div>' +
      '<div><label class="f" for="c-we">Window end (IST)</label><input id="c-we" type="time" value="' + esc(win.end || '01:00') + '"' + dis + '></div></div>' +
      '<label class="f" for="c-min">Minimum score (0–100)</label><input id="c-min" type="number" min="0" max="100" value="' + esc(c.min_score != null ? c.min_score : 45) + '"' + dis + '>' +
      '<label class="f" for="c-rpd">Reels per day</label><input id="c-rpd" type="number" min="0" max="5" value="' + esc(c.reels_per_day != null ? c.reels_per_day : 1) + '"' + dis + '>' +
      '<label class="f" for="c-voice">Voice for Reels</label><input id="c-voice" type="text" placeholder="e.g. Liam" value="' + esc(c.voice || '') + '"' + dis + '>' +
      '<div class="btn-row"><button class="btn" type="submit"' + dis + '>Save schedule</button></div></form>';

    h += '<form class="card" id="f-lists"><h3>Block &amp; boost</h3><p><small>Comma or one per line. Boost adds +15 to the score.</small></p>' +
      ta('c-bp', 'Block players', block.players, dis) + ta('c-bc', 'Block clubs', block.clubs, dis) + ta('c-bw', 'Block words', block.words, dis) +
      ta('c-xp', 'Boost players', boost.players, dis) + ta('c-xc', 'Boost clubs', boost.clubs, dis) +
      '<div class="btn-row"><button class="btn" type="submit"' + dis + '>Save lists</button></div></form>';

    h += '<form class="card" id="f-comments"><h3>Comment replies</h3>' +
      '<label class="check"><input type="checkbox" id="c-cen"' + (cm.enabled ? ' checked' : '') + dis + '> Reply to comments automatically</label>' +
      '<label class="f" for="c-ctone">Tone</label><select id="c-ctone"' + dis + '>' + ['friendly', 'banter', 'neutral'].map(function (t) {
        return '<option' + ((cm.tone || 'friendly') === t ? ' selected' : '') + '>' + t + '</option>'; }).join('') + '</select>' +
      '<label class="f" for="c-ccap">Daily reply cap</label><input id="c-ccap" type="number" min="0" max="500" value="' + esc(cm.daily_cap != null ? cm.daily_cap : 30) + '"' + dis + '>' +
      ta('c-cbw', 'Blocked words (never reply; hide/flag)', cm.blocked_words, dis) +
      '<div class="btn-row"><button class="btn" type="submit"' + dis + '>Save comment settings</button></div></form>';

    var yc = c.youtube_comments || {};
    h += '<form class="card" id="f-ytcomments"><h3>YouTube comment replies</h3>' +
      '<p><small>Replies on our YouTube videos and Shorts. Needs the YT_CLIENT_ID, YT_CLIENT_SECRET and YT_REFRESH_TOKEN secrets. Hate and spam are held for review, never answered.</small></p>' +
      '<label class="check"><input type="checkbox" id="c-yen"' + (yc.enabled === true ? ' checked' : '') + dis + '> Reply to YouTube comments automatically</label>' +
      '<label class="f" for="c-ytone">Tone</label><select id="c-ytone"' + dis + '>' + ['friendly', 'banter', 'neutral'].map(function (t) {
        return '<option' + ((yc.tone || 'friendly') === t ? ' selected' : '') + '>' + t + '</option>'; }).join('') + '</select>' +
      '<label class="f" for="c-ycap">Daily reply cap (max 100)</label><input id="c-ycap" type="number" min="0" max="100" value="' + esc(yc.daily_cap != null ? yc.daily_cap : 100) + '"' + dis + '>' +
      '<div class="btn-row"><button class="btn" type="submit"' + dis + '>Save YouTube comment settings</button></div></form>';

    h += '<form class="card" id="f-note"><h3>Instruction for the bot</h3>' +
      '<p><small>Free text, saved to <code>notes</code> in control.json. The bot reads it as guidance only: it <b>never</b> overrides fact-check or photo-licence rules, and it is public (no personal data).</small></p>' +
      '<textarea id="c-note" maxlength="1000" placeholder="e.g. More La Liga stories this week"' + dis + '></textarea>' +
      '<div class="btn-row"><button class="btn" type="submit"' + dis + '>Add instruction</button></div>' +
      (arr(c.notes).length ? '<details><summary>Saved instructions (' + c.notes.length + ')</summary><ul class="plain">' + c.notes.slice().reverse().map(function (n) {
        return '<li>' + esc(typeof n === 'string' ? n : n.text) + (n.at ? '<br><small>' + fmt(n.at) + '</small>' : '') + '</li>'; }).join('') + '</ul></details>' : '') + '</form>';

    h += '<div class="card"><h3>Skip list &amp; post next</h3><p>Post next: <b>' + esc(c.post_next || 'none') + '</b></p>' +
      (c.post_next ? writeBtn('data-act="clearnext"', 'Clear post next', 'ghost') : '') +
      '<p>Skipped ids: ' + (arr(c.skip_ids).length ? '' : '<span class="muted">none</span>') + '</p><ul class="plain">' + arr(c.skip_ids).map(function (id) {
        return '<li class="row"><span>' + esc(id) + '</span><span class="spacer"></span>' + writeBtn('data-act="unskip" data-id="' + esc(id) + '"', 'Undo', 'ghost') + '</li>'; }).join('') + '</ul></div>';

    var log = arr(c.change_log);
    h += '<div class="card"><h3>Change log</h3>' + (log.length ? '<ul class="plain">' + log.slice(-25).reverse().map(function (x) {
      return '<li>' + esc(x.change) + '<br><small>' + fmt(x.at) + '</small></li>'; }).join('') + '</ul>' : '<p class="muted">No panel changes yet.</p>') + '</div>';
    $('#tab-control').innerHTML = h;
  }
  function ta(id, label, val, dis) {
    return '<label class="f" for="' + id + '">' + esc(label) + '</label><textarea id="' + id + '" rows="2"' + dis + '>' + esc(listText(val)) + '</textarea>';
  }

  // ------------------------------------------------------------ writes
  var busy = false;
  function updateControl(change, mutate) {
    if (!loggedIn()) { openConnect(); return Promise.resolve(); }
    if (busy) { toast('Still saving the last change…'); return Promise.resolve(); }
    busy = true; toast('Saving: ' + change + '…');
    function attempt(retry) {
      return api('/contents/control.json?ref=' + BRANCH).then(function (r) {
        if (r.status === 401 || r.status === 403) throw new Error('GitHub refused the token (' + r.status + '). Check it has Contents: Read and write, or reconnect.');
        if (!r.ok) throw new Error('Could not read control.json (HTTP ' + r.status + ')');
        return r.json();
      }).then(function (file) {
        var obj = JSON.parse(b64decode(file.content));
        mutate(obj);
        var cl = arr(obj.change_log); cl.push({ at: new Date().toISOString(), change: change }); obj.change_log = cl.slice(-200);
        var body = { message: 'panel: ' + change, content: b64encode(JSON.stringify(obj, null, 2) + '\n'), sha: file.sha, branch: BRANCH };
        return api('/contents/control.json', { method: 'PUT', body: body }).then(function (r) {
          if ((r.status === 409 || r.status === 422) && !retry) return attempt(true);   // file changed meanwhile: re-read, redo
          if (!r.ok) return r.json().catch(function () { return {}; }).then(function (j) { throw new Error('Save failed (HTTP ' + r.status + ') ' + (j.message || '')); });
          D.control = obj; return obj;
        });
      });
    }
    return attempt(false).then(function () {
      busy = false; toast('Saved: ' + change); renderAll();
    }).catch(function (e) { busy = false; toast(e.message, true); });
  }

  function onClick(e) {
    var b = e.target.closest('[data-act]'); if (!b || b.disabled) return;
    var act = b.getAttribute('data-act'), id = b.getAttribute('data-id');
    if (act === 'connect') return openConnect();
    if (act === 'csrc') { UI.commentSource = b.getAttribute('data-v') === 'yt' ? 'yt' : 'ig'; return renderComments(); }
    if (act === 'skip') return updateControl('skip ' + id, function (o) { o.skip_ids = arr(o.skip_ids); if (o.skip_ids.indexOf(id) < 0) o.skip_ids.push(id); if (o.post_next === id) o.post_next = null; });
    if (act === 'unskip') return updateControl('unskip ' + id, function (o) { o.skip_ids = arr(o.skip_ids).filter(function (x) { return x !== id; }); });
    if (act === 'postnext') return updateControl('post next ' + id, function (o) { o.post_next = id; o.skip_ids = arr(o.skip_ids).filter(function (x) { return x !== id; }); });
    if (act === 'clearnext') return updateControl('clear post_next', function (o) { o.post_next = null; });
    if (act === 'pause') {
      var p = !ctrl().paused;
      if (p && !confirm('Pause all posting?')) return;
      return updateControl(p ? 'pause posting' : 'resume posting', function (o) { o.paused = p; });
    }
    if (act === 'mode') { var v = b.getAttribute('data-v'); return updateControl('mode ' + v, function (o) { o.mode = v; }); }
  }

  function onSubmit(e) {
    var f = e.target; if (!f.id || f.id.indexOf('f-') !== 0) return;
    e.preventDefault();
    if (f.id === 'f-sched') {
      var ppd = Math.max(1, Math.min(4, parseInt($('#c-ppd').value, 10) || 3)), min = Math.max(0, Math.min(100, parseFloat($('#c-min').value) || 0));
      var ws = $('#c-ws').value || '17:00', we = $('#c-we').value || '01:00', rpd = Math.max(0, parseInt($('#c-rpd').value, 10) || 0), voice = $('#c-voice').value.trim();
      updateControl('schedule: ' + ppd + '/day, window ' + ws + '-' + we + ', min score ' + min + ', reels ' + rpd + '/day, voice ' + (voice || 'default'), function (o) {
        o.posts_per_day = ppd; o.window_ist = { start: ws, end: we }; o.min_score = min; o.reels_per_day = rpd; o.voice = voice || null;
      });
    } else if (f.id === 'f-lists') {
      var nb = { players: parseList($('#c-bp').value), clubs: parseList($('#c-bc').value), words: parseList($('#c-bw').value) };
      var nx = { players: parseList($('#c-xp').value), clubs: parseList($('#c-xc').value) };
      updateControl('block/boost lists (block ' + (nb.players.length + nb.clubs.length + nb.words.length) + ', boost ' + (nx.players.length + nx.clubs.length) + ')', function (o) {
        o.block = Object.assign({}, o.block || {}, nb); o.boost = Object.assign({}, o.boost || {}, nx);
      });
    } else if (f.id === 'f-comments') {
      var cm = { enabled: $('#c-cen').checked, tone: $('#c-ctone').value, daily_cap: Math.max(0, parseInt($('#c-ccap').value, 10) || 0), blocked_words: parseList($('#c-cbw').value) };
      updateControl('comments: ' + (cm.enabled ? 'on' : 'off') + ', ' + cm.tone + ', cap ' + cm.daily_cap, function (o) { o.comments = Object.assign({}, o.comments || {}, cm); });
    } else if (f.id === 'f-ytcomments') {
      var tone = $('#c-ytone').value;
      var ycs = { enabled: $('#c-yen').checked, tone: ['friendly', 'banter', 'neutral'].indexOf(tone) >= 0 ? tone : 'friendly',
        daily_cap: Math.max(0, Math.min(100, parseInt($('#c-ycap').value, 10) || 0)) };
      updateControl('youtube comments: ' + (ycs.enabled ? 'on' : 'off') + ', ' + ycs.tone + ', cap ' + ycs.daily_cap, function (o) { o.youtube_comments = Object.assign({}, o.youtube_comments || {}, ycs); });
    } else if (f.id === 'f-note') {
      var t = $('#c-note').value.trim(); if (!t) return toast('Type an instruction first', true);
      updateControl('note: ' + t.slice(0, 60), function (o) { o.notes = arr(o.notes); o.notes.push({ at: new Date().toISOString(), text: t }); });
    }
  }

  function onChange(e) {
    var id = e.target.id;
    if (id === 'skip-reason') { UI.skipReason = e.target.value; renderSkipped(); }
    if (id === 'skip-label') { UI.skipLabel = e.target.value; renderSkipped(); }
    if (id === 'check-state') { UI.checkState = e.target.value; renderChecks(); }
    if (id === 'comment-filter') { UI.commentFilter = e.target.value; renderComments(); }
    if (id === 'yt-comment-filter') { UI.ytCommentFilter = e.target.value; renderComments(); }
    if (id === 'daily-date') { UI.dailyDate = e.target.value; loadDaily(UI.dailyDate).then(renderStats); }
  }
  function onInput(e) {
    if (e.target.id === 'skip-q') {
      UI.skipQ = e.target.value; var pos = e.target.selectionStart; renderSkipped();
      var i = $('#skip-q'); i.focus(); try { i.setSelectionRange(pos, pos); } catch (x) { }
    }
  }

  // ------------------------------------------------------------ connect screen
  function openConnect() {
    var body = $('#connect-body');
    if (loggedIn()) {
      body.innerHTML = '<div class="note green">Connected. The token is saved only in this browser (localStorage) and is sent only to api.github.com.</div>' +
        '<div class="btn-row"><button type="button" class="btn danger" id="btn-logout">Log out (forget token)</button></div>' +
        '<p><small>To revoke it everywhere: GitHub → Settings → Developer settings → Personal access tokens → Fine-grained tokens → the token → Delete.</small></p>';
    } else {
      body.innerHTML = '<p>Reading works without logging in. To change settings from this panel, paste a <b>fine-grained GitHub token</b> once.</p>' +
        '<ol class="steps">' +
        '<li>On github.com (signed in as <b>' + OWNER + '</b>) open your picture → <b>Settings</b> → <b>Developer settings</b> → <b>Personal access tokens</b> → <b>Fine-grained tokens</b> → <b>Generate new token</b>. ' +
        link('https://github.com/settings/personal-access-tokens/new', 'Direct link') + '</li>' +
        '<li>Token name: <code>futballarc panel</code>. Expiration: 90 days (you can make a new one later).</li>' +
        '<li>Repository access: <b>Only select repositories</b> → <b>' + REPO + '</b>.</li>' +
        '<li>Repository permissions: <b>Contents: Read and write</b>, <b>Actions: Read and write</b>, <b>Issues: Read and write</b>. Leave everything else at No access.</li>' +
        '<li>Click <b>Generate token</b>, copy it (it starts with <code>github_pat_</code>) and paste it below.</li></ol>' +
        '<div class="note red">The token stays only in this browser. Never paste it into a file, a commit, control.json or a chat. Use <b>Log out</b> on a shared phone.</div>' +
        '<form id="connect-form"><label class="f" for="tok">Token</label>' +
        '<input id="tok" type="password" autocomplete="off" autocapitalize="off" spellcheck="false" placeholder="github_pat_…">' +
        '<div class="btn-row"><button class="btn" type="submit">Connect</button></div><p id="connect-msg" class="muted"></p></form>';
    }
    $('#connect').hidden = false;
  }
  function closeConnect() { $('#connect').hidden = true; $('#connect-body').innerHTML = ''; }

  function connectSubmit(e) {
    if (e.target.id !== 'connect-form') return;
    e.preventDefault(); e.stopPropagation();
    var t = $('#tok').value.trim(), msg = $('#connect-msg');
    if (!/^(github_pat_|ghp_)[A-Za-z0-9_]+$/.test(t)) { msg.textContent = 'That does not look like a GitHub token.'; return; }
    msg.textContent = 'Checking…';
    fetch(API, { headers: { Authorization: 'Bearer ' + t, Accept: 'application/vnd.github+json' }, cache: 'no-store' }).then(function (r) {
      if (!r.ok) throw new Error('GitHub said ' + r.status + '. Check the token and that it includes ' + REPO + '.');
      return r.json();
    }).then(function (repo) {
      if (repo.permissions && !repo.permissions.push) throw new Error('This token cannot write to the repo. Give it Contents: Read and write.');
      localStorage.setItem(TOKEN_KEY, t); $('#tok').value = '';
      closeConnect(); toast('Connected'); loadAll();
    }).catch(function (err) { msg.textContent = err.message; });
  }

  // ------------------------------------------------------------ boot
  function showTab(name) {
    $$('#tabs button').forEach(function (b) {
      var on = b.getAttribute('data-tab') === name; b.classList.toggle('active', on); b.setAttribute('aria-selected', on ? 'true' : 'false');
      if (on && b.scrollIntoView) b.scrollIntoView({ block: 'nearest', inline: 'center' });
    });
    $$('.tab').forEach(function (s) { s.classList.toggle('active', s.id === 'tab-' + name); });
    try { history.replaceState(null, '', '#' + name); } catch (e) { }
    window.scrollTo(0, 0);
  }
  $('#tabs').addEventListener('click', function (e) { var b = e.target.closest('button[data-tab]'); if (b) showTab(b.getAttribute('data-tab')); });
  $('#main').addEventListener('click', onClick);
  $('#main').addEventListener('submit', onSubmit);
  $('#main').addEventListener('change', onChange);
  $('#main').addEventListener('input', onInput);
  $('#btn-refresh').addEventListener('click', loadAll);
  $('#btn-connect').addEventListener('click', openConnect);
  $('#connect-close').addEventListener('click', closeConnect);
  $('#connect').addEventListener('click', function (e) {
    if (e.target.id === 'connect') closeConnect();
    if (e.target.id === 'btn-logout') { localStorage.removeItem(TOKEN_KEY); closeConnect(); toast('Logged out. Token removed from this browser.'); loadAll(); }
  });
  $('#connect').addEventListener('submit', connectSubmit);
  window.addEventListener('hashchange', function () { var h = location.hash.replace('#', ''); if (h && $('#tab-' + h)) showTab(h); });
  var h0 = location.hash.replace('#', '');
  if (h0 && $('#tab-' + h0)) showTab(h0);
  loadAll();
})();
