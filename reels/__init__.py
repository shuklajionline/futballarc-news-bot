"""Phase 2: automatic Instagram Reels (photo news Reels, Kokoro voice, ffmpeg).

  python -m reels.build            pick today's story, build the Reel, queue it
  python -m reels.build --dry-run  build only (out/reels/), no state written
  python -m reels.voice_test       Kokoro voice test (GitHub Actions only)

Publishing is done by the main bot (bot.py publish_due) through
reels.publish_reel.publish_reel()."""
import sys
from pathlib import Path

# the bot's modules (common, render, publish, ...) live one folder up
_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))
