#!/usr/bin/env python3
"""Render Zoran's guided audio from a program file.

One .m4a per lesson and per breathing pattern, each with a chapter for every thought (Apple
Podcasts shows the chapter title as the thought), plus cues.json, which the phone page uses to
show the current thought in step with the audio.

    python zoran/tools/render_audio.py <data>/zoran/program/program.json <data>/zoran/audio \
        --model kokoro-v1.0.onnx --voices voices.npz [--voice af_heart] [--speed 0.9] [--only I,II]

Optional tool. Unlike the rest of Zoran it needs extra packages (`pip install kokoro-onnx`),
the Kokoro-82M ONNX model with its voice styles (an .npz of voice name -> 510x1x256 float32),
and ffmpeg on PATH. Phrases are cached by text, voice and speed, so a re-run after an edit only
synthesises what changed.

Lesson layout: bowl, "Lesson three. <topic>.", five minutes of paced breathing (higher chime in,
lower chime out), bowl, then each part: its name, then every thought at the start of its slot
followed by silence for the rest of the slot (the program's own timing), a bowl between parts,
three bowls and a closing line at the end. cues.json's `main` is where the breathing ends, for
starting without it. With "narrate": false in the program only the thoughts (and their
visualisation cues) are spoken: the lesson's name, the breathing instructions, the parts' names
and the closing line stay on screen and in the chapters, silent.

The same program in a second language goes into a language folder, and build_site.py offers it
beside the main one (the page's language switch, and a Podcasts feed of its own):

    python zoran/tools/render_audio.py <data>/zoran/program/program_en.json <data>/zoran/audio/en ...

Its files are listed as audio/en/... and its cues.json records "language" (the program's "lang",
else its voice's).
"""

import argparse
import hashlib
import json
import re
import subprocess
import sys
from datetime import date
from pathlib import Path

import numpy as np

SR = 24000
ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50}
SMALL = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
         "fifteen sixteen seventeen eighteen nineteen").split()
TENS = "_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()


def roman(s):
    total, prev = 0, 0
    for ch in reversed(s.upper()):
        v = ROMAN[ch]
        total, prev = (total - v, prev) if v < prev else (total + v, v)
    return total


def words(n):
    if n < 20:
        return SMALL[n]
    if n < 100:
        return TENS[n // 10] + ("-" + SMALL[n % 10] if n % 10 else "")
    if n < 1000:
        return SMALL[n // 100] + " hundred" + (" " + words(n % 100) if n % 100 else "")
    if n < 1_000_000:
        return words(n // 1000) + " thousand" + (" " + words(n % 1000) if n % 1000 else "")
    return str(n)


SUP = str.maketrans("⁰¹²³⁴⁵⁶⁷⁸⁹", "0123456789")


def spoken(text):
    """Display text -> text to speak: 10⁻¹⁰⁰⁰ as words, parentheses as a spoken aside, no quotes."""
    text = re.sub(r"10⁻([⁰¹²³⁴⁵⁶⁷⁸⁹]+)", lambda m: "ten to the minus " + words(int(m.group(1).translate(SUP))), text)
    text = re.sub(r"\s*\(([^)]*)\)", r", \1", text)
    text = re.sub(r"[“”\"]", "", text)
    return re.sub(r"\s+", " ", text).strip()


# ---------------------------------------------------------------- sounds

def ease(x):
    return (1 - np.cos(np.pi * np.clip(x, 0, 1))) / 2


def bowl(gain, f0=196.0, dur=9.0):
    t = np.arange(int(SR * dur)) / SR
    out = np.zeros_like(t)
    for m, a, d in [(1, 1, 7), (2.76, .45, 4.5), (5.4, .22, 2.6), (8.93, .1, 1.6)]:
        env = np.exp(-t * 4.6 / d) * np.minimum(1, t / 0.012)
        out += a * np.sin(2 * np.pi * f0 * m * t + 0.25 * np.sin(2 * np.pi * 0.8 * t)) * env
    return (gain * out / 1.77).astype(np.float32)


def chime(f, gain, dur=1.8):
    t = np.arange(int(SR * dur)) / SR
    out = np.zeros_like(t)
    for m, a, d in [(1, 1, 1.6), (2.0, .22, .8), (3.01, .08, .45)]:
        out += a * np.sin(2 * np.pi * f * m * t) * np.exp(-t * 4.6 / d) * np.minimum(1, t / 0.02)
    return (gain * out / 1.3).astype(np.float32)


_LOOP = None


def noise_loop(seconds=24.0):
    """Soft band-limited pink noise that loops seamlessly: the breath 'swell'."""
    global _LOOP
    if _LOOP is None:
        rng = np.random.default_rng(7)
        n = int(SR * seconds)
        spec = np.fft.rfft(rng.standard_normal(n))
        f = np.fft.rfftfreq(n, 1 / SR)
        shape = np.zeros_like(f)
        band = f > 1
        shape[band] = 1 / np.sqrt(f[band])
        shape *= 1 / (1 + (180 / np.maximum(f, 1)) ** 4)
        shape *= 1 / (1 + (f / 1600) ** 4)
        x = np.fft.irfft(spec * shape, n)
        _LOOP = (x / np.sqrt(np.mean(x ** 2))).astype(np.float32)
    return _LOOP


class Track:
    def __init__(self, seconds):
        self.x = np.zeros(int(seconds * SR) + SR, dtype=np.float32)

    def add(self, t, a):
        i = int(round(t * SR))
        n = max(0, min(len(a), len(self.x) - i))
        self.x[i:i + n] += a[:n]

    def breathe(self, t0, inhale, exhale, cycles, swell=0.05):
        """Paced breathing from t0: swell rises on the inhale and falls on the exhale, a chime at each turn."""
        n = int(round(cycles * (inhale + exhale) * SR))
        env = np.zeros(n, dtype=np.float32)
        lo, hi = 0.1, 1.0
        for c in range(cycles):
            t = c * (inhale + exhale)
            a, b, e = (int(round(v * SR)) for v in (t, t + inhale, t + inhale + exhale))
            e = min(e, n)
            env[a:b] = lo + (hi - lo) * ease(np.arange(b - a) / max(1, b - a))
            env[b:e] = hi - (hi - lo) * ease(np.arange(e - b) / max(1, e - b))
            self.add(t0 + t, chime(528.0, 0.10))
            self.add(t0 + t + inhale, chime(396.0, 0.085))
        k = int(inhale * SR)
        env[:k] *= np.linspace(0, 1, k, dtype=np.float32)
        k = int(exhale * SR)
        env[-k:] *= np.linspace(1, 0, k, dtype=np.float32)
        loop = noise_loop()
        self.add(t0, np.tile(loop, n // len(loop) + 1)[:n] * env * swell)
        return t0 + cycles * (inhale + exhale)


# ---------------------------------------------------------------- speech

class Speaker:
    def __init__(self, model, voices, voice, speed, pronounce, cache):
        from kokoro_onnx import Kokoro
        self.k = Kokoro(model, voices)
        self.voice, self.speed, self.pron = voice, speed, pronounce or {}
        self.cache = Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.made = 0

    def __call__(self, text):
        text = spoken(text)
        key = hashlib.sha1(json.dumps([self.voice, self.speed, self.pron, text], ensure_ascii=False).encode()).hexdigest()[:16]
        path = self.cache / f"{key}.npy"
        if path.exists():
            return np.load(path)
        ph = self.k.tokenizer.phonemize(text, "en-us")
        for a, b in self.pron.items():
            ph = ph.replace(a, b)
        audio, sr = self.k.create(ph, voice=self.voice, speed=self.speed, is_phonemes=True,
                                  sentence_pause=0.55, clause_pause=0.15)
        assert sr == SR
        audio = level(np.asarray(audio, dtype=np.float32))
        np.save(path, audio)
        self.made += 1
        return audio


class AzureSpeaker:
    """Speech in another language (the program's translated prayers) from Azure's neural voices.

    The key file is JSON: {"key": ..., "region": ...}; the key is read, never printed. Phrases are
    cached like Kokoro's, so Azure is asked once per phrase, not on every render or playback."""

    def __init__(self, key_file, voice, rate, cache):
        cfg = json.loads(Path(key_file).read_text(encoding="utf-8"))
        self.key, self.region = cfg["key"], cfg["region"]
        self.voice, self.rate = voice, rate
        self.lang = "-".join(voice.split("-")[:-1])  # sr-Latn-RS-SophieNeural -> sr-Latn-RS
        self.cache = Path(cache)
        self.cache.mkdir(parents=True, exist_ok=True)
        self.made = 0

    def __call__(self, text):
        import urllib.request
        from xml.sax.saxutils import escape
        text = re.sub(r"\s*\(([^)]*)\)", r", \1", text)      # parentheses as a spoken aside
        text = re.sub(r"\s+", " ", re.sub(r"[“”„\"]", "", text)).strip()
        key = hashlib.sha1(json.dumps(["azure", self.voice, self.rate, text], ensure_ascii=False).encode()).hexdigest()[:16]
        path = self.cache / f"{key}.npy"
        if path.exists():
            return np.load(path)
        ssml = (f"<speak version='1.0' xml:lang='{self.lang}'><voice name='{self.voice}'>"
                f"<prosody rate='{self.rate}'>{escape(text)}</prosody></voice></speak>")
        req = urllib.request.Request(
            f"https://{self.region}.tts.speech.microsoft.com/cognitiveservices/v1", data=ssml.encode("utf-8"),
            headers={"Ocp-Apim-Subscription-Key": self.key, "Content-Type": "application/ssml+xml",
                     "X-Microsoft-OutputFormat": "raw-24khz-16bit-mono-pcm", "User-Agent": "zoran"})
        with urllib.request.urlopen(req, timeout=60) as r:
            pcm = np.frombuffer(r.read(), dtype="<i2").astype(np.float32) / 32768
        audio = level(trim(pcm))
        np.save(path, audio)
        self.made += 1
        return audio


class Paced:
    """A speaker's phrases at `tempo` times their pace (0.95: 5% slower), pitch kept: ffmpeg's atempo
    applied to the cached speech, so a change of pace synthesises nothing again."""

    def __init__(self, speak, tempo):
        self.speak, self.tempo, self.done = speak, float(tempo), {}

    @property
    def made(self):
        return self.speak.made

    def __call__(self, text):
        if text not in self.done:
            a = self.speak(text)
            if self.tempo != 1.0:
                cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "f32le", "-ar", str(SR), "-ac", "1",
                       "-i", "pipe:0", "-af", f"atempo={self.tempo}", "-f", "f32le", "-ar", str(SR), "-ac", "1", "pipe:1"]
                out = subprocess.run(cmd, input=np.ascontiguousarray(a, dtype="<f4").tobytes(),
                                     capture_output=True, check=True).stdout
                a = np.frombuffer(out, dtype="<f4").astype(np.float32)
            self.done[text] = a
        return self.done[text]


def trim(a, floor=0.01, keep=0.05):
    """Cut leading and trailing silence, keeping `keep` seconds either side."""
    on = np.flatnonzero(np.abs(a) > floor)
    if not len(on):
        return a
    k = int(keep * SR)
    return a[max(0, on[0] - k):on[-1] + k]


def join(*clips, gap=0.55):
    """Clips one after another with a pause between: a translated prayer, then its English cue."""
    pause = np.zeros(int(gap * SR), dtype=np.float32)
    out = []
    for i, c in enumerate(clips):
        out += [pause, c] if i else [c]
    return np.concatenate(out)


def level(a, target=0.1, peak=0.85):
    """Same loudness for every phrase: RMS of the voiced part to `target`, peaks under `peak`."""
    act = np.abs(a) > 0.02
    rms = float(np.sqrt(np.mean(a[act] ** 2))) if act.sum() > SR * 0.2 else float(np.sqrt(np.mean(a ** 2)))
    g = min(target / max(rms, 1e-6), peak / max(float(np.abs(a).max()), 1e-6))
    a = a * g
    f = int(0.01 * SR)
    a[:f] *= np.linspace(0, 1, f, dtype=np.float32)
    a[-f:] *= np.linspace(1, 0, f, dtype=np.float32)
    return a.astype(np.float32)


def secs(a):
    return len(a) / SR


# The fixed phrases around the program's own text. A program in another language sets its own
# under "phrases" (and "ordinals", spoken lesson numbers); {word} is the English number in words.
PHRASES = {
    "intro": "Lesson {word}. {topic}.", "close": "Lesson {word} is complete.", "label": "Lesson {id}",
    "complete": "Lesson {id} is complete", "breathing": "Breathing", "breathe": "Breathe", "end": "End",
    "breath_complete": "Breathing complete", "viz": "Visualize {viz}.", "viz_label": "Visualize",
    "part": "Part · {text}", "title": "Lesson {id} · {topic}", "breath_title": "Breathing · {label}",
    "episode": "Level {lvl}. Five minutes of paced breathing, then the lesson ({min} min): {thoughts}",
    "breath_episode": "Paced breathing, {min} minutes. Higher tone: breathe in. Lower tone: breathe out.",
}


def phrases(prog):
    return {**PHRASES, **(prog.get("phrases") or {})}


KOKORO_LANGS = {"a": "en", "b": "en", "e": "es", "f": "fr", "h": "hi", "i": "it", "j": "ja", "p": "pt", "z": "zh"}


def language_of(prog, voice, engine):
    """The program's language: its "lang", else its voice's (sr-Latn-RS-SophieNeural: sr; Kokoro's af_heart: en)."""
    if prog.get("lang"):
        return prog["lang"]
    if engine == "azure" and "-" in voice:
        return voice.split("-")[0].lower()
    return KOKORO_LANGS.get(voice[:1], "en")


def lesson_words(prog, L):
    """Fields for the lesson phrases: id, n, word, ordinal (and Ordinal, capitalised), topic."""
    n = roman(L["id"])
    ords = prog.get("ordinals") or []
    ordinal = ords[n - 1] if n <= len(ords) else words(n)
    return {"id": L["id"], "n": n, "word": words(n), "ordinal": ordinal, "Ordinal": ordinal[:1].upper() + ordinal[1:],
            "topic": L.get("topic_say") or L["topic"]}


# ---------------------------------------------------------------- plans

def lesson_plan(L, prog, say, warn, other=None, lang=None):
    """Lay out one lesson. Returns (events, items, main, total); events are (t, sound) or ('breathe', t, ...).
    With `other` (a speaker for `lang`), items carrying a `lang` translation are spoken and shown in it;
    their visualisation cue stays in the program's own voice."""
    P, w = phrases(prog), lesson_words(prog, L)
    viz_gain = float(prog.get("viz_gain", 1.0))
    narrate = prog.get("narrate", True)
    ev, items = [], []
    ev.append((0.0, bowl(0.34)))
    items.append({"k": "intro", "t0": 0.0, "text": P["label"].format(**w), "sub": L["topic"]})

    R = prog["ramp"]
    if narrate:
        intro = say(P["intro"].format(**w))
        ev.append((1.6, intro))
        r0 = round(1.6 + secs(intro) + 1.8, 2)
        ra = say(R["say"])
        ev.append((r0, ra))
        b0 = round(r0 + secs(ra) + 2.0, 2)
    else:   # only the thoughts are spoken: the lesson's name and the breathing show on screen
        r0, b0 = 3.0, 5.0
    cycles = int(round(R["seconds"] / (R["inhale"] + R["exhale"])))
    ev.append(("breathe", b0, R["inhale"], R["exhale"], cycles))
    b1 = b0 + cycles * (R["inhale"] + R["exhale"])
    items.append({"k": "ramp", "t0": r0, "text": P["breathing"], "sub": R["label"],
                  "breath": {"b0": b0, "inhale": R["inhale"], "exhale": R["exhale"], "cycles": cycles}})
    ev.append((b1 + 0.4, bowl(0.24)))
    main = round(b1 + 0.2, 2)
    t = b1 + 4.6

    for pi, p in enumerate(L["parts"]):
        if pi > 0:
            ev.append((t, bowl(0.2)))
            t += 4.0
        items.append({"k": "head", "t0": round(t, 2), "text": p["n"], "part": pi, "note": p.get("note")})
        if narrate:
            h = say(p.get("say") or p["n"] + ".")
            ev.append((t, h))
            t += secs(h) + 2.5
        else:
            t += 3.0
        for x in p["items"]:
            if other and x.get(lang):
                line = x.get(lang + "_say") or x[lang]
                a = other(line)
            else:
                line = x.get("say") or x["t"]
                a = say(line)
            if x.get("viz"):   # the visualisation cue: its own phrase, a pause after the thought, at viz_gain
                a = join(a, say(P["viz"].format(viz=x["viz"])) * viz_gain)
            if secs(a) > x["s"] - 1:
                warn(f"lesson {L['id']}: {secs(a):.1f}s of speech in a {x['s']}s slot: {line}")
            translated = bool(other and x.get(lang))
            it = {"k": x["k"], "t0": round(t, 2), "text": x[lang] if translated else x["t"], "part": pi}
            if translated:
                it["en"] = x["t"]
            for key in ("viz", "note", "d"):
                if x.get(key):
                    it[key] = x[key]
            items.append(it)
            ev.append((t, a))
            t += x["s"]

    end = t
    for dt in (0.3, 4.3, 8.3):
        ev.append((end + dt, bowl(0.3)))
    if narrate:
        close = say(P["close"].format(**w))
        ev.append((end + 13.0, close))
        total = end + 13.0 + secs(close) + 3.0
    else:
        total = end + 15.0
    items.append({"k": "end", "t0": round(end, 2), "text": P["end"], "sub": P["complete"].format(**w)})
    return ev, items, main, total


def breath_plan(B, say, P=PHRASES, narrate=True):
    ev, items = [(0.0, bowl(0.34))], []
    items.append({"k": "intro", "t0": 0.0, "text": P["breathing"], "sub": B["label"]})
    if narrate:
        intro = say(B["say"])
        ev.append((1.6, intro))
        b0 = round(1.6 + secs(intro) + 2.5, 2)
    else:
        b0 = 5.0
    per = B["inhale"] + B["exhale"]
    cycles = int(round(B["minutes"] * 60 / per))
    ev.append(("breathe", b0, B["inhale"], B["exhale"], cycles))
    b1 = b0 + cycles * per
    items.append({"k": "breath", "t0": b0, "text": P["breathe"], "sub": B["label"],
                  "breath": {"b0": b0, "inhale": B["inhale"], "exhale": B["exhale"], "cycles": cycles}})
    for dt in (0.4, 4.4, 8.4):
        ev.append((b1 + dt, bowl(0.3)))
    total = b1 + 14.0
    items.append({"k": "end", "t0": round(b1, 2), "text": P["end"], "sub": P["breath_complete"]})
    return ev, items, b0, total


def finish_items(items, total):
    for i, it in enumerate(items):
        it["t1"] = round(items[i + 1]["t0"] if i + 1 < len(items) else total, 2)
    return items


def mix(ev, total):
    tr = Track(total)
    for e in ev:
        if e[0] == "breathe":
            tr.breathe(*e[1:])
        else:
            tr.add(e[0], e[1])
    x = tr.x[:int(total * SR)]
    peak = float(np.abs(x).max())
    if peak > 0.98:
        x *= 0.98 / peak
    return x


def ff_escape(s):
    return re.sub(r"([=;#\\\n])", r"\\\1", str(s))


def encode(x, out, meta, chapters, bitrate="48k"):
    """float32 mono -> AAC .m4a with metadata and QuickTime chapters (what Apple's players read)."""
    out.parent.mkdir(parents=True, exist_ok=True)
    mf = out.with_suffix(".ffmeta")
    lines = [";FFMETADATA1"] + [f"{k}={ff_escape(v)}" for k, v in meta.items()]
    for t0, t1, title in chapters:
        lines += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={int(t0 * 1000)}", f"END={int(t1 * 1000)}",
                  f"title={ff_escape(title)}"]
    mf.write_text("\n".join(lines) + "\n", encoding="utf-8")
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "1",
           "-i", "pipe:0", "-i", str(mf), "-map", "0:a", "-map_metadata", "1", "-map_chapters", "1",
           "-c:a", "aac", "-b:a", bitrate, "-movflags", "+faststart", "-f", "ipod", str(out)]
    subprocess.run(cmd, input=np.ascontiguousarray(x, dtype="<f4").tobytes(), check=True)
    mf.unlink()
    return out.stat().st_size


def chapter_title(it, P=PHRASES):
    if it["k"] == "intro":
        return f"{it['text']} · {it['sub']}"
    if it["k"] in ("ramp", "breath"):
        return f"{it['text']} · {it['sub']}"
    if it["k"] == "head":
        return P["part"].format(text=it["text"])
    return it["text"]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("program")
    ap.add_argument("out")
    ap.add_argument("--model", help="Kokoro ONNX model (not needed when the program's engine is azure)")
    ap.add_argument("--voices", help="Kokoro voices file (not needed when the program's engine is azure)")
    ap.add_argument("--voice")
    ap.add_argument("--speed", type=float)
    ap.add_argument("--only", help="comma-separated lesson ids and/or breath ids")
    ap.add_argument("--cache")
    ap.add_argument("--lang", help="speak and show the prayers' translation in this language (e.g. sr; see translate.py)")
    ap.add_argument("--azure", help="Azure Speech key file, JSON {key, region}: for --lang, or a program whose engine is azure")
    ap.add_argument("--lang-voice", help="Azure voice for --lang (default: the program's '<lang>_voice')")
    ap.add_argument("--prefix", help="the files' path on the site (default: audio, or audio/<folder> when OUT is a "
                                     "language folder such as <data>/zoran/audio/en)")
    a = ap.parse_args()

    prog = json.loads(Path(a.program).read_text(encoding="utf-8"))
    voice = a.voice or prog.get("voice", "af_heart")
    speed = a.speed or prog.get("speed", 0.9)
    out = Path(a.out)
    cache = Path(a.cache) if a.cache else out / ".phrases"
    prefix = (a.prefix or ("audio" if out.name == "audio" else f"audio/{out.name}")).strip("/")
    engine = prog.get("engine", "kokoro")
    rate = f"{round((speed - 1) * 100):+d}%"
    if engine == "azure":   # the whole program spoken by an Azure neural voice ("voice" names it)
        if not a.azure:
            sys.exit("This program's engine is azure: pass --azure <key file>.")
        say = AzureSpeaker(a.azure, voice, rate, cache)
    else:
        if not (a.model and a.voices):
            sys.exit("Kokoro needs --model and --voices.")
        say = Speaker(a.model, a.voices, voice, speed, prog.get("pronounce"), cache)
    P = phrases(prog)
    other, lang_voice = None, None
    if a.lang:
        lang_voice = a.lang_voice or prog.get(a.lang + "_voice")
        if not (a.azure and lang_voice):
            sys.exit(f"--lang {a.lang} needs --azure <key file> and a voice (--lang-voice or '{a.lang}_voice' in the program)")
        other = AzureSpeaker(a.azure, lang_voice, rate, cache)
    if prog.get("tempo", 1.0) != 1.0:   # the pace of the cached speech, e.g. 0.95 for 5% slower
        say = Paced(say, prog["tempo"])
        other = other and Paced(other, prog["tempo"])
    only =set(a.only.split(",")) if a.only else None
    warnings = []

    cues_path = out / "cues.json"
    cues = json.loads(cues_path.read_text(encoding="utf-8")) if cues_path.exists() else {}
    old = {("L", c["id"]): c for c in cues.get("lessons", [])}
    old.update({("B", c["id"]): c for c in cues.get("breaths", [])})
    lessons, breaths = [], []
    count = len(prog["lessons"])

    for L in prog["lessons"]:
        n = roman(L["id"])
        if only and L["id"] not in only:
            if ("L", L["id"]) in old:
                lessons.append(old[("L", L["id"])])
            continue
        ev, items, main_t, total = lesson_plan(L, prog, say, warnings.append, other, a.lang)
        items = finish_items(items, total)
        x = mix(ev, total)
        f = out / f"lesson-{n:02d}.m4a"
        meta = {"title": P["title"].format(**lesson_words(prog, L)), "artist": "Zoran", "album_artist": "Zoran",
                "album": prog.get("title", "Zoran"), "track": f"{n}/{count}", "genre": "Meditation",
                "date": str(date.today().year), "comment": f"{prog.get('title', '')}: {prog.get('authors', '')}. Voice: "
                + ("Azure" if engine == "azure" else "Kokoro") + f" {voice}" + (f"; prayers: Azure {lang_voice}." if other else ".")}
        size = encode(x, f, meta, [(it["t0"], it["t1"], chapter_title(it, P)) for it in items])
        lessons.append({"id": L["id"], "n": n, "lvl": L.get("lvl"), "topic": L["topic"], "after": L.get("after", ""),
                        "file": f"{prefix}/{f.name}", "bytes": size, "dur": round(total, 2), "main": main_t,
                        "parts": [{"n": p["n"], "note": p.get("note")} for p in L["parts"]], "items": items})
        print(f"lesson {L['id']:>5}  {total / 60:5.1f} min  {size / 1e6:5.2f} MB  ({say.made} new phrases so far)", flush=True)

    for B in prog.get("breaths", []):
        if only and B["id"] not in only:
            if ("B", B["id"]) in old:
                breaths.append(old[("B", B["id"])])
            continue
        ev, items, b0, total = breath_plan(B, say, P, prog.get("narrate", True))
        items = finish_items(items, total)
        x = mix(ev, total)
        f = out / f"breath-{B['id']}.m4a"
        meta = {"title": P["breath_title"].format(label=B["label"]), "artist": "Zoran", "album_artist": "Zoran",
                "album": prog.get("title", "Zoran"), "genre": "Meditation", "date": str(date.today().year)}
        size = encode(x, f, meta, [(it["t0"], it["t1"], chapter_title(it, P)) for it in items])
        breaths.append({"id": B["id"], "label": B["label"], "default": bool(B.get("default")), "file": f"{prefix}/{f.name}",
                        "bytes": size, "dur": round(total, 2), "items": items})
        print(f"breath {B['id']:>8}  {total / 60:5.1f} min  {size / 1e6:5.2f} MB", flush=True)

    cues = {"version": 1, "language": language_of(prog, voice, engine), "voice": voice, "engine": engine, "speed": speed,
            "rendered": date.today().isoformat(),
            "phrases": {k: P[k] for k in ("viz_label", "title", "breath_title", "episode", "breath_episode")},
            **({"lang": a.lang, "lang_voice": lang_voice} if other else {}),
            "levels": prog.get("levels", {}), "title": prog.get("title", ""),
            "lessons": sorted(lessons, key=lambda c: c["n"]), "breaths": breaths}
    cues_path.write_text(json.dumps(cues, ensure_ascii=False, indent=1), encoding="utf-8")
    for w in warnings:
        print("WARNING", w, file=sys.stderr)
    extra = f" + {other.made} from Azure ({lang_voice})" if other else ""
    print(f"wrote {cues_path} · {say.made} phrases synthesised{extra}, the rest from cache")


if __name__ == "__main__":
    main()
