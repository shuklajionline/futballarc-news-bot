"""Kokoro voice test (run by .github/workflows/voice-test.yml, never on the PC).

Voices the script of the current top story (state/queue.json, then
state/posts.json, else a fixed sample) in several stock voices, writes
WAV + MP3 + word timings to out/voice-test/, and a timing table to
$GITHUB_STEP_SUMMARY."""
import argparse, json, os, subprocess, sys, time
from pathlib import Path

from . import script as rscript
from . import voice as rvoice
from common import OUT, STATE, read_json

SAMPLE = ("Big one for Liverpool fans. Fabrizio Romano and Goal are both on this. Talks are on, but nothing "
          "is signed yet. Does it get over the line? Follow for transfer news: REAL or FAKE.")


def top_story_text():
    q = [v for v in read_json(STATE / 'queue.json', {}).values()
         if v.get('type') != 'reel' and v.get('status') in ('ready', 'approved', 'published', 'pending')]
    q.sort(key=lambda v: -(v.get('score') or 0))
    recs = q or list(reversed(read_json(STATE / 'posts.json', [])))
    if recs:
        try:
            return rscript.build_script(recs[0])['text'], recs[0].get('id')
        except Exception as e:
            print('script from state failed, using sample:', e)
    return SAMPLE, None


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument('--voices', default='am_michael,bm_george,hm_omega')
    ap.add_argument('--hindi-lang', default='a', help="G2P for the h* voice: 'a' = English text read by the Hindi "
                                                      "voice (Indian accent), 'h' = Hindi G2P")
    ap.add_argument('--text', default='')
    ap.add_argument('--out', default=str(OUT / 'voice-test'))
    a = ap.parse_args(argv)
    job_start = float(os.environ.get('JOB_START') or time.time())
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    text, src = (a.text, 'input') if a.text.strip() else top_story_text()
    (out / 'text.txt').write_text(text + '\n', encoding='utf-8')
    print('TEXT:', text)

    t0 = time.time()
    rvoice.pipeline('a')                      # download + load the model once
    load_s = time.time() - t0
    rows = []
    for v in [x.strip() for x in a.voices.split(',') if x.strip()]:
        lang = a.hindi_lang if v.startswith('h') else rvoice.lang_of(v)
        t1 = time.time()
        res = rvoice.synthesize(text, out / f'{v}.wav', voice=v, lang=lang)
        took = time.time() - t1
        subprocess.run(['ffmpeg', '-y', '-loglevel', 'error', '-i', str(out / f'{v}.wav'), '-b:a', '128k',
                        str(out / f'{v}.mp3')], check=False)
        (out / f'{v}.words.json').write_text(json.dumps(res['words'], indent=1), encoding='utf-8')
        rows.append((v, lang, res['duration'], took, res['timing'], len(res['words'])))
        print(f'{v} ({lang}): {res["duration"]:.1f}s audio in {took:.1f}s, timings {res["timing"]}')

    total = time.time() - job_start
    md = ['## Kokoro voice test', '', f'Story: `{src or "sample line"}`', '', f'> {text}', '',
          f'Model download + load: **{load_s:.1f} s**', '',
          '| voice | G2P | audio s | synth s | x realtime | timings | words |', '|---|---|---|---|---|---|---|']
    for v, lang, dur, took, timing, nw in rows:
        md.append(f'| {v} | {lang} | {dur:.1f} | {took:.1f} | {dur / took if took else 0:.1f} | {timing} | {nw} |')
    md += ['', f'Total job time so far: **{total:.0f} s**', '', 'Files: artifact `voice-test` (WAV, MP3, word timings).']
    summary = os.environ.get('GITHUB_STEP_SUMMARY')
    if summary:
        with open(summary, 'a', encoding='utf-8') as f:
            f.write('\n'.join(md) + '\n')
    print('\n'.join(md))
    return 0


if __name__ == '__main__':
    sys.exit(main())
