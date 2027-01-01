"""Voice: Kokoro-82M (hexgrad/Kokoro-82M, Apache 2.0, PyPI `kokoro`), stock voices only.

synthesize() -> WAV (24 kHz mono) + word timings [{w, start, end}] in seconds.
Timings come from Kokoro's token timestamps (English pipelines 'a'/'b'); where
a chunk has none, they are estimated from word length. kokoro/torch/numpy are
imported lazily, so the rest of the bot never needs them.

Voice ids (from the model's VOICES.md): American am_michael, am_adam, am_puck,
am_fenrir, am_echo, am_eric, am_liam, am_onyx, af_heart, af_bella ...; British
bm_george, bm_fable, bm_lewis, bm_daniel, bf_emma ...; Hindi hm_omega, hm_psi,
hf_alpha, hf_beta. The first letter is Kokoro's lang_code."""
import re, time, wave
from pathlib import Path

SR = 24000
REPO = 'hexgrad/Kokoro-82M'
DEFAULT_VOICE = 'am_michael'
_PIPES, _MODEL = {}, [None]
# all-caps label words would be spelled out letter by letter: speak them as words
_SAY_AS_WORD = {'REAL', 'FAKE', 'OFFICIAL', 'RUMOUR', 'DEAL', 'NOT', 'DONE'}


def lang_of(voice):
    c = (voice or 'a')[:1]
    return c if c in 'abefhijpz' else 'a'


def tts_text(text):
    return re.sub(r'\b[A-Z]{2,}\b', lambda m: m.group(0).lower() if m.group(0) in _SAY_AS_WORD else m.group(0), text)


def pipeline(lang):
    """One KPipeline per language, all sharing one loaded model."""
    if lang not in _PIPES:
        from kokoro import KPipeline
        p = KPipeline(lang_code=lang, repo_id=REPO, model=_MODEL[0] if _MODEL[0] is not None else True)
        _MODEL[0] = p.model
        _PIPES[lang] = p
    return _PIPES[lang]


def _words_from_tokens(tokens, offset):
    words = []
    for t in tokens or []:
        txt = getattr(t, 'text', '') or ''
        if re.search(r'\w', txt):
            s, e = getattr(t, 'start_ts', None), getattr(t, 'end_ts', None)
            if s is None or e is None:
                return None
            words.append({'w': txt, 'start': round(offset + s, 3), 'end': round(offset + e, 3)})
        elif words and txt.strip():
            words[-1]['w'] += txt.strip()  # punctuation sticks to the word before
    return words or None


def estimate_words(text, duration, offset=0.0, lead=0.05):
    """Spread `duration` over the words by length, with small pauses at punctuation."""
    ws = text.split()
    if not ws:
        return []
    weight = [len(re.sub(r'\W', '', w)) + 1.5 + (3 if w[-1] in '.?!' else 1.5 if w[-1] in ',;:' else 0) for w in ws]
    span = max(0.1, duration - 2 * lead)
    unit = span / sum(weight)
    out, t = [], offset + lead
    for w, k in zip(ws, weight):
        talk = unit * (len(re.sub(r'\W', '', w)) + 1.5)
        out.append({'w': w, 'start': round(t, 3), 'end': round(t + talk, 3)})
        t += unit * k
    return out


def write_wav(path, samples):
    """float samples in [-1, 1] -> 16-bit mono WAV."""
    import numpy as np
    a = np.clip(np.asarray(samples, dtype='float32'), -1, 1)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes((a * 32767).astype('<i2').tobytes())


def synthesize(text, wav_path, voice=DEFAULT_VOICE, lang=None, speed=1.0):
    import numpy as np
    lang = lang or lang_of(voice)
    t0 = time.time()
    pipe = pipeline(lang)
    t_load = time.time() - t0
    chunks, words, offset, timing = [], [], 0.0, 'tokens'
    for res in pipe(tts_text(text), voice=voice, speed=speed, split_pattern=r'\n+'):
        audio = res.audio
        if audio is None:
            continue
        a = audio.detach().cpu().numpy() if hasattr(audio, 'detach') else np.asarray(audio)
        dur = len(a) / SR
        cw = _words_from_tokens(getattr(res, 'tokens', None), offset)
        if cw is None:
            cw, timing = estimate_words(res.graphemes or '', dur, offset), 'estimated'
        words += cw
        chunks.append(a)
        offset += dur
    if not chunks:
        raise RuntimeError('Kokoro returned no audio')
    write_wav(wav_path, np.concatenate(chunks))
    return {'wav': str(wav_path), 'duration': round(offset, 3), 'words': words, 'voice': voice, 'lang': lang,
            'speed': speed, 'engine': 'kokoro', 'model': REPO, 'timing': timing,
            'load_seconds': round(t_load, 2), 'synth_seconds': round(time.time() - t0 - t_load, 2)}


def placeholder(text, wav_path, wps=2.6):
    """Local tests only (no Kokoro): silent WAV of the estimated length + estimated timings."""
    n = len(text.split())
    dur = round(n / wps + 0.25 * text.count('.') + 0.5, 2)
    Path(wav_path).parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(wav_path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(SR)
        w.writeframes(b'\x00\x00' * int(dur * SR))
    return {'wav': str(wav_path), 'duration': dur, 'words': estimate_words(text, dur), 'voice': 'placeholder',
            'lang': 'a', 'speed': 1.0, 'engine': 'placeholder', 'model': None, 'timing': 'estimated'}
