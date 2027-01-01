# Shared data format (v1)

Every part of the bot (picture posts now; Reels, the admin panel and comment replies later) reads and writes these files. All paths are relative to the repository root, which is the `news-bot/` folder. All times are ISO 8601 in UTC, and IST is only used for display. **No secrets and no personal data** (no emails, follower names or DM text) go in any of them: the repository is public.

| path | written by | what |
|---|---|---|
| `control.json` | the user (GitHub website, later the panel) | instructions, read at the start of every run |
| `config.json` | the developer | feeds, slots, API settings |
| `state/queue.json` | bot | posts built and waiting: `{id: item}` |
| `state/posts.json` | bot | every published post: `[record]` |
| `state/checks.json` | bot | the three-check trail: `{key: {label, state, checks[]}}` |
| `state/history.json` | bot | `{player_name_lower: last_queued_at, "_posted_keys": [key]}` |
| `state/token.json` | bot | token refresh dates only, never the token |
| `state/daily/YYYY-MM-DD.md` | bot | daily summary (the "day" is the IST evening, 5 PM–1 AM) |
| `state/wikidata_cache.json` | bot | player lookups and photo candidates (cache) |
| `logs/decisions.jsonl` | bot | one JSON object per line for every decision (below) |
| `media/posts/<id>.jpg` | bot | the image for each queued/published post (public link for Instagram) |
| `media/reels/<id>.mp4`, `media/voice/<id>.wav` | Reels (phase 2) | reserved |

Files older than 60 days in `media/` and log lines older than 60 days are pruned automatically.

## Keys
- **story key**: `"<wikidata QID>|<LABEL>|<destination club or ->"`, for example `Q130442747|OFFICIAL|Arsenal`. A story key is never posted twice.
- **item id**: `"<YYYYmmdd-HHMM IST>-<player_slug>"`.
- **LABEL**: one of `OFFICIAL`, `RUMOUR`, `DEAL NOT DONE`, `FAKE`.

## control.json
```json
{"paused": false, "mode": "auto", "posts_per_day": 3,
 "window_ist": {"start": "17:00", "end": "01:00"}, "min_score": 45,
 "block": {"players": [], "clubs": [], "words": []},
 "boost": {"players": [], "clubs": []},
 "skip_ids": [], "post_next": null, "notes": []}
```
- `mode`: `"auto"` posts with no approval; `"approve"` waits for Telegram or the review page.
- `notes`: reserved for the panel's free-text instructions. The bot never lets them bypass the fact-check or photo rules.

**Kill switch:** posting stops if ANY of these is true: repo variable `PAUSE=true`, `control.json` `"paused": true`, or a file named `STOP` in the repo root.

## queue item (`state/queue.json`)
`id, story_id, key, check_key, status, status_label, score, check, image, caption, player, photo, sources[], story_latest, created`, plus after publishing: `published_at, media_id, permalink, image_url`.

`status`: `ready` (auto) | `pending` / `approved` / `rejected` (approve mode) | `published` | `skipped` | `expired` | `failed`.

`photo`: `null` for a text-only card, otherwise `{title, url, page, licence, artist, source, year, width, height}`.

`sources[]`: `{outlet, title, link, published, lang, tier}`.

## post record (`state/posts.json`)
`id, key, player, status_label, score, check, caption, sources, photo, image_url, media_id, permalink, published_at, slot`. Insights (likes, comments, views) are added later under `insights: {...}`.

## checks (`state/checks.json`)
`{key: {player, label, state: "waiting"|"passed"|"failed"|"posted", checks: [{n: 1|2|3, at, ok, sources: ["Outlet: headline"], contradicted_by: [...]}]}}`

## decisions log (`logs/decisions.jsonl`)
Every line has `at` and `kind`:

| kind | extra fields |
|---|---|
| `story` | `story_id, key, player, label, score, verified, outcome ("made"/"skipped"), reason, check, dry_run`; in learning mode also `score_parts, sources` |
| `fact_check` | `key, player, label, check (1-3), ok, sources, contradicted_by` |
| `published` | `id, player, label, permalink, slot` |
| `would_publish` | `id, player, slot` (Instagram not enabled yet) |
| `slot_skipped` | `slot, reason` |
| `paused` | `reason` |
| `expired` / `skipped_by_control` | `id, player` |
| `publish_failed` / `crash` | `error` |
| `token_refresh` | `ok, saved_back, expires` |

Later phases add new `kind` values. They never change or remove these.

## control.json additions (panel)
The admin panel (`panel/`, served on GitHub Pages) edits `control.json` through the GitHub contents API. Every write is one commit with the message `panel: <change>`, the file is saved pretty-printed (2 spaces), and a conflict (file changed meanwhile) is re-read and retried once. New keys; readers must treat every one of them as optional:

| key | type | default | meaning |
|---|---|---|---|
| `change_log` | `[{at, change}]` | `[]` | one entry per panel write (ISO UTC time, short description); only the last 200 are kept |
| `reels_per_day` | int | `1` | Reels (phase 2) to publish per day |
| `voice` | string or `null` | `null` | voice name for Reels voiceovers; `null` means the Reels default |
| `comments` | object | see below | comment-reply settings (phase 4) |
| `notes` | `[{at, text}]` | `[]` | free-text instructions from the panel (key already reserved above; the panel appends `{at, text}` objects) |

`comments`: `{"enabled": false, "tone": "friendly" | "banter" | "neutral", "daily_cap": 30, "blocked_words": []}`.

The panel also writes the existing keys `paused`, `mode`, `posts_per_day`, `window_ist`, `min_score`, `block`, `boost`, `skip_ids` (Skip) and `post_next` (Post this next). **Nothing in `notes` or any other panel setting may switch off the three-check fact-check, the reliable-outlet rule or the photo-licence rules.**

The panel reads (when present) `state/reels.json` (list or `{id: record}`; uses `id, player, status_label, video, cover, voice, voice_file, script, caption, permalink, published_at, insights.views`) and `state/comments.json` (list of `{comment_id, media_id, type, text_excerpt, reply, replied_at, hidden, flagged}`). Missing files show "not active yet".

## Comments (phase 4)
`comments.py` runs once per bot run (after publishing) and answers comments on our own posts from the last 7 days, through the official Graph API (`GET /{media-id}/comments`, `POST /{comment-id}/replies`, `POST /{comment-id}` with `hide=true`). Only comments from the last 48 h are considered. Usernames are read only in memory, to skip our own comments and comments we already answered; they are **never** stored or logged.

### `state/comments.json`
```json
{"version": 1,
 "comments": [{
   "comment_id": "17890000000000000", "media_id": "17840000000000000",
   "timestamp": "2027-01-01T14:00:00+0000", "lang": "en", "type": "question",
   "text_excerpt": "Is this confirmed?", "reply": "As of 31 Dec, Fabrizio Romano says ...",
   "replied_at": "2027-01-01T15:00:05+00:00", "hidden": false, "flagged": false, "flag_reason": null}],
 "recent_templates": [{"id": "en/friendly/praise/3", "at": "2027-01-01T15:00:05+00:00"}]}
```
- `lang`: `en` | `hi` (Hindi or romanised Hinglish) | `es` | `other` (answered in English).
- `type`: `question` | `debate` | `praise` | `disagreement` | `joke` | `spam` | `hate` | `tag` (only tags friends, never answered).
- `comments` is a list (oldest first), matching what the panel reads; `recent_templates` holds template ids used in the last 24 h so the same text is not reused.
- `text_excerpt`: at most 80 characters with @mentions, links, emails and phone numbers removed. Spam and hate are stored as `[hidden: spam]` / `[hidden: abusive]` so abuse is not republished.
- `reply` / `replied_at`: `null` when we chose not to reply (skipped, hidden, or no fresh template).
- `flag_reason`: `"recheck requested"` (someone says the post is wrong and points to a newer report or link; the post itself is not changed), `"abusive or threatening"`, or `"blocked word"`. Flagged items are for the owner to look at.
- A comment id in this file is never answered again. Comments skipped only because a cap was reached are **not** stored, so a later run can answer them. Records older than 30 days and `recent_templates` older than 24 h are pruned.

### `control.json` → `comments`
```json
"comments": {"enabled": true, "tone": "friendly", "daily_cap": 150, "hourly_cap": 30,
             "per_run_cap": 8, "blocked_words": [], "use_claude": true}
```
All keys are optional (these are the defaults). `tone`: `friendly` | `banter` | `neutral`. Caps count replies in `state/comments.json` (hour and day are rolling). `blocked_words`: any comment containing one is hidden and flagged, never answered. `use_claude`: Claude writes replies only if this is true **and** `ANTHROPIC_API_KEY` is set; otherwise, or on any failure, templates from `comment_templates.py` are used. The kill switch (PAUSE / `paused` / STOP file) also stops comment replies. Fixed limits in `comments.py`: 3 replies per post per run, 15 per post per day, a random 20–90 s pause between replies, at most 6 min of pauses per run.

### `logs/decisions.jsonl`, kind `comment`
`action, comment_id, media_id, lang, type`, plus depending on the action:

| action | extra fields |
|---|---|
| `replied` | `reply, source ("template"/"claude"), flagged, flag_reason` |
| `hidden` | `flagged, flag_reason` (spam: not flagged; hate/blocked word: flagged) |
| `flagged` | `flag_reason` (flagged without a reply or a hide) |
| `skipped` | `reason` |
| `reply_failed` / `hide_failed` | `error` (short message, no token) |
| `error` | `error` (only `action` and `error`: the whole comment step failed, bot run continues) |

No usernames, profile names or @mentions in any of these.

## Reels (phase 2)
Built once a day by `.github/workflows/reel.yml` (`python -m reels.build`, same `news-bot` concurrency group as the main bot). Publishing is done by the main bot in a normal slot (`reels.publish_reel.publish_reel`). Photo news Reels only: the licensed photo already chosen for the story, or the brand text card when its `photo` is `null`. Voice: Kokoro-82M stock voices (Apache 2.0), no cloning.

| path | written by | what |
|---|---|---|
| `state/reels.json` | `reels.build` (the bot updates it after publishing) | every Reel built: `{reel_id: record}` |
| `media/reels/<reel_id>.mp4` | `reels.build` | 1080x1920 H.264/AAC 48 kHz, 20-32 s, committed so later runs can publish it |
| `media/reels/<reel_id>.jpg` | `reels.build` | cover (first frame without captions), 1080x1920 |
| `out/reels/<reel_id>/` | `reels.build` | work folder (not committed): `reel.mp4, cover.jpg, voice.wav, words.json, script.txt, caption.txt` |

`media/voice/` stays reserved; the voice WAV is not committed (the MP4 carries the audio).

**reel id**: `"<YYYYmmdd-HHMM IST>-reel-<player_slug>"`.

### reel record (`state/reels.json`)
`id, key (the story key), source_id (queue/post id it was made from), player, status_label, built_at, status, video, cover, seconds, voice, voice_file (null), script, caption, permalink, published_at`. `status` follows the queue item (`hold` / `ready` / `pending` / `published` / `failed` / `expired`). Insights are added later under `insights: {views, ...}`.

### reel queue item (`state/queue.json`)
All queue item fields (`id, story_id, key, check_key, status, status_label, score, check, image, caption, player, photo, sources[], story_latest, created`) plus:
- `type`: `"reel"` (picture posts have no `type`; treat missing as `"post"`)
- `key`: `"REEL|<story key>"`, so a Reel of a story that was already posted as a picture is not a duplicate; `check_key` is the story's own key (check 3 runs on it for FAKE/OFFICIAL)
- `source_id`: the queue/post id the Reel was made from
- `video`, `cover`: repo-relative paths under `media/reels/`; `image` = `cover`
- `script`: the spoken text; `voice`: `{voice, lang, speed, engine, model, timing ("tokens"|"estimated"), duration}`
- `duration` (seconds of video), `window_general` (true only for a story about the January window in general; then the caption has the line "Full video on YouTube: youtu.be/KnlzDm3eXCc")
- `status`: `hold` until `config.json` has `"reels": {"enabled": true}` (the bot can publish Reels), then `ready` (`pending` in approve mode)
- after publishing, like picture posts: `published_at, media_id, permalink`, and `video_url` instead of `image_url`

Candidates: queue items that are `ready`/`approved`/`published` and `state/posts.json` records, at most `max_story_age_hours + 12` old, never reeled before (`key` not in `state/reels.json`), not in `skip_ids`; FAKE and OFFICIAL only when their `state/checks.json` state is `passed` or `posted`. Highest score first, at most `reels_per_day` a day.

### settings
- `reels_per_day` (control.json from the panel, else config.json, default 1) and `voice` (control.json, else `config.json reels.voice`, default `am_michael`; must be a Kokoro id like `am_michael`, `bm_george`, `hm_omega`).
- `config.json` `"reels"`: `{"enabled": false, "voice": "am_michael", "speed": 1.0, "video_host": "release"}`. `video_host` `"release"` = temporary asset on the GitHub Release `reel-hosting` of this repo (deleted right after publishing); `"repo"` = raw.githubusercontent link of the committed MP4.

### decisions log kinds
| kind | extra fields |
|---|---|
| `reel_built` | `id, source_id, player, label, seconds, voice, timing, render_seconds, status` |
| `reel_skipped` | `reason` (`reels_per_day N reached` / `no candidate`), `dry_run` |
| `reel_failed` | `source_id, player, error, dry_run` |

### Comments: all posts on the account (update)
- The replier now lists every post and Reel on @futballarc (`GET /{ig-user-id}/media`, up to 100, last 60 days) and checks each one that has comments. Bot posts use their saved facts; any other post uses **only its own caption** (`Source:` line if present). Story Reels (Big Match, Forgotten Battles, Jasey "The Cliq Arc", which is fiction) get only light replies to praise, jokes or debate, never news-style answers.
- `state/comments.json` gains `catchup_done` (ISO time). Until it is set, a run looks back 30 days (the one-time catch-up); it is set when a run finishes without hitting a cap. After that the window is 48 h.
- Run summaries in the log add `media_listed`, `media_with_comments` and `catchup`.

## YouTube comments (phase 5)
`yt_comments.py` answers comments on our own YouTube videos and Shorts (channel The Football Arc, `@TheFootballArc7`, id `UCcTHmbA7cRWcpvnw3nNPs8A`) through the official YouTube Data API v3 with an OAuth refresh token. It reuses the phase 4 classifier, language detection, excerpt cleaning, reply checks and `comment_templates.py`; only a few label-free templates and the link rule live in `yt_comments.py`. Call: `yt_comments.run(cfg, ctrl)` → `{checked, replied, held, flagged, skipped, units_used}` (plus `stopped`, `off` or `error`); it never raises.

- **Secrets** (GitHub Actions secrets or `.env`): `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN`. The owner gets the refresh token once with `python tools/get_yt_refresh_token.py` on their own PC (loopback OAuth with PKCE, scope `youtube.force-ssl`). Missing → the step reports `off: "no credentials"`. Tokens are never logged or stored.
- **Reads**: `commentThreads.list` (`part=snippet,replies`, `allThreadsRelatedToChannelId`, `order=time`, 50 per page, at most 4 pages, only comments from the last 48 h) and `videos.list` (`part=snippet,contentDetails`, up to 50 ids per call, cached per run). Author names and channel ids are only looked at in memory: our own top-level comments and threads we already replied in are skipped; they are **never** stored or logged.
- **Video kind**: `short` if the duration is ≤ 180 s or the title/description has `#shorts`, else `long`. Priority: question > disagreement > debate > praise > joke, then long videos before Shorts.
- **Facts** come only from the video's own title and description: the outlets named there (known outlet names, or the domains on a `Sources:` line) and the video's publish date. Replies never claim a transfer status, fee or date that is not there.
- **Links**: none, except one of **our own** video URLs (`https://youtu.be/<id>`) when someone asks for the full video: the video itself if it is long, else a long video of ours linked in the Short's description (checked with `videos.list`). Otherwise the reply points to the channel without a link.
- **Writes**: replies with `comments.insert` (`part=snippet`, `{snippet: {parentId, textOriginal}}`, never retried automatically). Hate, harassment, threats and blocked words: no reply, `comments.setModerationStatus` `heldForReview`, flagged. Spam: no reply, `heldForReview` (`rejected` for obvious spam: a spam phrase plus a link), not flagged. If moderation returns 403 (no permission), the comment is only flagged for the owner (`held: false`).

### `state/yt_comments.json`
```json
{"version": 1,
 "quota": {"date": "2027-01-01", "units_used": 152},
 "comments": [{
   "comment_id": "UgxAbCdEf123", "video_id": "KnlzDm3eXCc", "video_kind": "long",
   "timestamp": "2027-01-01T14:00:00Z", "lang": "en", "type": "question",
   "text_excerpt": "Is this confirmed?", "reply": "Good question! Everything we know so far is in the video.",
   "replied_at": "2027-01-01T15:00:05+00:00", "held": false, "flagged": false, "flag_reason": null}],
 "recent_templates": [{"id": "en/friendly/praise/3", "at": "2027-01-01T15:00:05+00:00"}]}
```
- Same rules as `state/comments.json`: `comments` is a list (oldest first); `lang`, `type`, `text_excerpt` (≤ 80 chars, no @mentions/links/emails/phones; spam and hate stored as `[hidden: spam]` / `[hidden: abusive]`), `reply`/`replied_at` (`null` when not answered) and `flag_reason` (`"recheck requested"`, `"abusive or threatening"`, `"blocked word"`, or `"spam, could not hold for review"`) mean the same. `held`: true when the comment was set to `heldForReview` or `rejected`.
- `recent_templates` ids are `<lang>/<tone>/<kind>/<n>` (from `comment_templates.py`) or `yt/<lang>/<kind>/<n>` (the YouTube-only ones); a template text is not reused within 24 h.
- `quota`: units spent by this module on the current **Pacific-time** day (YouTube's quota resets at midnight PT). Costs: list calls 1 unit, `comments.insert` 50, `setModerationStatus` 50. Budget 7,000 units a day; the step stops (`stopped: "quota_low"`) before a call when fewer than 500 are left, or at once on a `quotaExceeded` 403 (then the day is marked as used up).
- A comment id in this file is never answered again. Comments skipped only because a cap or the quota was reached are **not** stored. Records older than 30 days are pruned.

### `control.json` → `youtube_comments`
```json
"youtube_comments": {"enabled": false, "tone": "friendly", "daily_cap": 100, "hourly_cap": 20,
                     "per_run_cap": 6, "blocked_words": [], "use_claude": true}
```
All keys optional (these are the defaults); it is **off** until `enabled` is `true`. `daily_cap` is capped at 100. The kill switch also stops it. Fixed limits (shared with phase 4): 3 replies per video per run, 15 per video per day, a random 20–90 s pause between replies, at most 6 min of pauses per run. `use_claude`: as in phase 4 (needs `ANTHROPIC_API_KEY`; only the cleaned comment and our own title/description are sent). The panel writes `enabled`, `tone` and `daily_cap`.

### `logs/decisions.jsonl`, kind `yt_comment`
`action, comment_id, video_id, video_kind, lang, type`, plus:

| action | extra fields |
|---|---|
| `replied` | `reply, source ("template"/"claude"), flagged, flag_reason` |
| `held` | `moderation ("heldForReview"/"rejected"), flagged, flag_reason` |
| `flagged` | `flag_reason` (flagged without a reply or moderation) |
| `skipped` | `reason` |
| `reply_failed` / `moderation_failed` / `moderation_denied` | `error` (short, no token) |
| `quota_low` | `units_used, reason` (only these fields) |
| `error` | `error` (only these fields: the whole step failed, the bot run continues) |

No author names, channel ids or @mentions in any of these.
