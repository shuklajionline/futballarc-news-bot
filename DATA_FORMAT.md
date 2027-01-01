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
