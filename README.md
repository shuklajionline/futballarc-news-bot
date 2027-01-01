# futballarc news bot

This is the automation for **The Football Arc** Instagram account (**@futballarc**). Every 30 minutes it reads football transfer news, checks it, builds a picture post, and publishes the strongest story at the evening peak (IST) through the official Instagram Graph API. It runs on **GitHub Actions**, so it needs no PC, no Claude session, and nobody at the keyboard.

> **Fully automatic by default** (`control.json` → `"mode": "auto"`). Nobody approves posts. The safety rules below are built into the code and cannot be turned off from `control.json`.

## What it does on every run
1. **Collect**: news from the last 36 hours from BBC Sport, Sky Sports, ESPN, The Guardian, Goal, Marca, AS, Gazzetta, L'Équipe, Kicker, Voetbalkrant and Fabrizio Romano. Romano comes via news sites that quote him; nothing is scraped from X.
2. **Merge and rank**: each player is checked on Wikidata (so managers are skipped), stories are merged across languages, and each gets a 0–100 score (outlets, freshness, club/player size, status, audience fit, debate).
3. **Fact check**: a story is kept only if a reliable outlet reports it as official, or **2+ reliable outlets** carry it. It gets a label (OFFICIAL, RUMOUR, DEAL NOT DONE or FAKE) and the source is always named.
4. **Three-check rule for FAKE and OFFICIAL** (`checks.py`):
   - Check 1: direct evidence. For FAKE that means a denial from the player, club, agent or a top reporter.
   - Check 2: at least 30 minutes later, in fresh news, nothing newer may contradict it.
   - Check 3: right before posting, a new Google News search.
   - If any check fails, the story is posted as RUMOUR (only if 2+ outlets carry it) or skipped.
   - Every check is logged with its sources.
5. **Photo**: licensed photos only, from Wikimedia Commons, then Openverse (Flickr and other CC sources).
   - Allowed: CC0, public domain, CC BY, CC BY-SA.
   - Rejected: NC, ND, all-rights-reserved, anything from Getty, Reuters, AP, AFP, PA, Shutterstock or Imago, and files that don't name the player.
   - Credit line: "Photo: creator / licence (cropped, text added), via source", with the same-licence line for BY-SA.
   - If no photo passes: a **text-only card**, never a press photo.
6. **Caption**: keyword in line 1, the facts with the source, a question that splits fans, "Send this to a … fan", the source with date, the photo credit, the follow line, and exactly 5 hashtags. Templates work without any AI. The Claude API (`claude-opus-5-6`) is optional: with no key, or if the call fails, the template is used and the bot still posts.
7. **Publish**:
   - Slots: 17:00, 19:30, 22:00 or 00:30 IST.
   - At most 3 posts a day (`posts_per_day`, up to 4), at least 2 hours apart, inside the 5 PM–1 AM window.
   - The highest-scoring ready story goes out. **If nothing is strong enough (score < `min_score`), the slot is skipped.**
   - A story is never posted twice, and the same player is not posted again within 72 hours.
8. **Log**: every post, skipped story (with the reason), fact check, skipped slot and error goes to `logs/decisions.jsonl`. A daily summary goes to `state/daily/`. All formats are in [DATA_FORMAT.md](DATA_FORMAT.md).
9. **Recover on its own**:
   - Network calls retry, and one bad story is skipped instead of crashing the run.
   - A crash is logged and the next run starts clean.
   - Two runs never overlap.
   - The Instagram token is renewed weekly (with a warning if that fails).
   - Media and logs older than 60 days are pruned.

## Kill switch (stop all posting)
Use any one of these. From a phone, the first is easiest:
- GitHub → repo → **Settings → Secrets and variables → Actions → Variables → New variable**: name `PAUSE`, value `true`. Delete it (or set it to `false`) to resume.
- Edit `control.json` on github.com and set `"paused": true`.
- Add a file named `STOP` to the repo.

The bot keeps collecting and logging while paused. It just doesn't post.

## control.json (instructions you can edit on github.com)
`mode` (`auto` / `approve`), `posts_per_day`, `window_ist`, `min_score`, `block` (players / clubs / words), `boost` (players / clubs, +15 score), `skip_ids`, `post_next`. See [DATA_FORMAT.md](DATA_FORMAT.md). The admin panel (phase 3) will edit this same file.

**Learning mode**: until `learning_until` in `config.json` (5 Jan 2027), every ranked story is logged with its full score breakdown and sources, so tuning can be done against real results.

---

## One-time setup (the user does this, about 30–45 minutes)

I (Claude) don't create accounts, accept terms or type passwords. These steps are yours.

### 1. The repository (account `shuklajionline`)
1. On github.com, signed in as **shuklajionline**, go to **github.com/new**: name `futballarc-news-bot`, **Public**, no README. Click **Create repository**.
2. Upload the contents of this `news-bot` folder, so that `bot.py` sits at the top level. Either:
   - on the website: **Add file → Upload files**, drag everything in. The `.github` folder can be hidden in Windows Explorer, so check it got uploaded, or create `.github/workflows/news-bot.yml` with **Add file → Create new file** and paste it in; or
   - with git (this PC is already signed in to GitHub):
     ```powershell
     cd toon-studio\news-bot
     git init -b main
     git add .
     git commit -m "futballarc news bot"
     git remote add origin https://github.com/shuklajionline/futballarc-news-bot.git
     git push -u origin main
     ```
   `.gitignore` keeps `.env`, `out/` and local logs out. Never upload a `.env` file.
3. Go to **Settings → Actions → General**: allow actions, and under **Workflow permissions** pick **Read and write permissions**. Save.

### 2. Instagram connection: "Instagram API with Instagram Login"
I chose this flow because it **doesn't need a Facebook Page**. Its token lasts 60 days, and the bot renews it by itself (step 4).
1. In the Instagram app, futballarc → Settings → **Account type and tools** must say **Professional** (Creator or Business).
2. Go to **developers.facebook.com** and sign in. Register as a developer (this accepts Meta's terms, which is your decision).
3. **My Apps → Create app**, use case **Manage messaging and content on Instagram**, name it `futballarc news bot`.
4. In the app: **Instagram → API setup with Instagram login**. Under **Generate access tokens → Add account**, sign in as futballarc and allow these permissions:
   - `instagram_business_basic`
   - `instagram_business_content_publish`
   - `instagram_business_manage_comments` (needed later for comment replies, phase 4)
5. Copy the **access token**, and the **Instagram user ID** shown next to the account.
6. Leave the app in **Development** mode. You are its admin, so it can post to your own account without App Review.

### 3. Secrets: repo → Settings → Secrets and variables → Actions → New repository secret
| name | value | needed |
|---|---|---|
| `IG_ACCESS_TOKEN` | the token from step 2 | yes |
| `IG_USER_ID` | the Instagram user ID | yes |
| `GH_SECRETS_TOKEN` | see step 4 | strongly recommended |
| `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` | for post alerts and the daily summary (see below) | optional |
| `ANTHROPIC_API_KEY` | Claude API key from platform.claude.com, for nicer captions | optional |

Secrets are never written to code, logs or commits. GitHub masks them in the run output.

### 4. Token auto-renewal (`GH_SECRETS_TOKEN`)
The bot renews the Instagram token every week. To save the new token back into `IG_ACCESS_TOKEN`, it needs permission:
1. GitHub → your picture → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. Repository access: **Only select repositories → futballarc-news-bot**.
3. Permissions: **Secrets: Read and write**.
4. Save the token as the secret `GH_SECRETS_TOKEN`.

Without it, the bot warns you 10 days before the token expires, and you would paste a new one by hand.

### 5. Turn it on
1. Repo → **Actions** → enable workflows if asked → **news-bot → Run workflow**, tick **Dry run**. Check the log: it should build posts.
2. In `config.json` on github.com, set `"enabled": true` under `instagram`. Until then, a due slot only logs "would post".
3. That's it. The schedule takes over.

### Optional: Telegram alerts
1. Message **@BotFather** → `/newbot` → copy the token.
2. Send `/start` to your bot, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` and copy `"chat":{"id":…}`.
3. Add both values as secrets, and set `"approval": {"telegram": true}` in config.json.

You then get a message for each post, failure, and the daily summary. This is also how `"mode": "approve"` asks you, if you ever switch to it.

## GitHub limits to know
- Scheduled runs often start a few minutes late, and sometimes up to ~15 minutes at busy times. Each slot allows 45 minutes of lateness.
- GitHub turns off scheduled workflows in a repository with **no activity for 60 days**. The bot commits its state after every run, which should keep the repo active. If runs ever stop, go to Actions → news-bot → **Enable workflow**.
- Actions minutes are **free and unlimited for public repositories**. A private repo on the free plan gets 2,000 minutes a month; this bot uses about 1–2 minutes a run, around 2,500–3,000 a month, so private would need a paid plan or fewer runs.
- Everything in a public repo is visible: posts, sources, logs and state. That is why none of them contain secrets or personal data.

## Backup: run on this PC (Windows Task Scheduler)
This only works **while the PC is on and you are logged in**.
1. Put the secrets in `news-bot\.env`. Copy `.env.example`; it is never committed.
2. Set `"image_host": "github"` and a `GITHUB_TOKEN`, because "repo" hosting only works inside Actions.
3. Run `.\install_task.ps1` in PowerShell.

Remove the task with:
```powershell
schtasks /Delete /TN "FootballArcNewsBot" /F
```

## Local commands
```powershell
python bot.py run --dry-run   # build 3 sample posts in out\, post nothing
python bot.py status          # queue
python bot.py summary         # today's summary
python bot.py check-instagram # test the token (needs IG_* in .env)
```

## Known limits
- Labels come from headline keywords in 6 languages plus the checks above. The three-check rule guards FAKE and OFFICIAL, but a RUMOUR or DEAL NOT DONE label can still be imperfect. `logs/decisions.jsonl` shows every decision so it can be tuned.
- The first run of the day takes 1–2 minutes longer, because Wikidata and Commons limit request rates. Results are cached in `state/`.
- The Graph API version is set in `config.json` (`graph_version`). If Meta retires it, raise it there.

---

## YouTube comment replies (phase 5): one-time setup
Replies on **The Football Arc** (@TheFootballArc7) use only the official YouTube Data API v3. They stay **off** until you set `"youtube_comments": {"enabled": true}` in `control.json` (or use the panel's Control tab). Limits: at most 100 replies a day and 20 an hour, with random gaps, within a 7,000 of 10,000 daily quota budget. Long videos go first, then Shorts. Hate and spam are held for review, never answered.

You sign in yourself; nobody else handles your password.
1. **Google Cloud project:** go to console.cloud.google.com → new project `futballarc-bot`.
2. **APIs & Services → Library → "YouTube Data API v3" → Enable.**
3. **OAuth consent screen:** User type **External**, app name `futballarc bot`, your email. Scope: `.../auth/youtube.force-ssl`. Add your Google account (the one that owns the channel) as a **Test user**.
   - Important: while the app is in **Testing**, Google expires the refresh token after **7 days**. For a bot that runs by itself, click **Publish app** (to "In production"). Google then shows an "unverified app" warning on your own sign-in screen, which is fine for personal use, and the token stops expiring every week.
4. **Credentials → Create credentials → OAuth client ID → Desktop app.** Note the client ID and client secret.
5. **Get the refresh token (once, on your PC):**
   ```powershell
   cd toon-studio\news-bot
   python tools\get_yt_refresh_token.py
   ```
   Paste the client ID and secret when asked. A browser opens: sign in with the channel's Google account and click Allow. The script prints a refresh token and checks it belongs to channel `UCcTHmbA7cRWcpvnw3nNPs8A`.
6. **GitHub repo → Settings → Secrets and variables → Actions:** add `YT_CLIENT_ID`, `YT_CLIENT_SECRET` and `YT_REFRESH_TOKEN`.
7. Turn it on: `"youtube_comments": {"enabled": true}` in `control.json`, or in the panel.

---

## Data-backed comment replies (optional Claude API key)
Comments that state or question a **fact** ("Rio IS getting minutes", "he already signed", "this is fake") are answered only with checked data:
- official Premier League stats from the FPL public API (minutes, starts, goals, assists),
- a web search by Claude (`claude-opus-5-6`, Anthropic's web search tool), and the post's own sources.

The verdict is right, wrong or partly right, with the numbers, in a light banter tone. Every number must come from the evidence, or the reply is thrown away. **Without a key, or without data, factual claims are flagged in the panel and not answered.** Praise, jokes and simple debate still get template replies.

**Turn it on (your decision, it costs money per reply):**
```
ant auth login   # or set ANTHROPIC_API_KEY, ant CLI: https://platform.claude.com/docs/en/cli-sdks-libraries/cli/quickstart
```
For GitHub Actions you need an API key: create one in the Claude Console (platform.claude.com → API keys), then add it as the repo secret `ANTHROPIC_API_KEY`. Set a monthly spend limit in the Console (Settings → Limits) before switching on.

**Rough cost** at current prices (Opus 5.6: $4 per million input tokens, $20 per million output; web search $10 per 1,000 searches):
- a fact-checked reply (1–2 searches): about **$0.08–0.10**
- another reply written by Claude (praise or debate): about **$0.01–0.02**
- at today's volume (a handful of comments a day): about **$5–10 a month**
- worst case at the full caps (150 Instagram + 100 YouTube replies a day, 40% of them factual): about **$11 a day, around $340 a month**. Lower `daily_cap` in the panel to limit this.
