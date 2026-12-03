#!/usr/bin/env python3
"""Build Zoran's phone site: one folder to drag onto Netlify Drop.

    python zoran/build_site.py                       # build <data>/zoran/site
    python zoran/build_site.py --base-url https://zoran-imt-xxxx.netlify.app   # set the address once

Reads <data>/zoran/audio (the lesson audio and cues.json from tools/render_audio.py) and
<data>/zoran/settings.json, and writes <data>/zoran/site: the page (with the lessons' timing
built in), its service worker, manifest and icons, the audio, and feed.xml, a private podcast
feed for Apple Podcasts (only when the site address is known).

Every language the program has been rendered in is an edition: the main one in audio/, others
in audio/<lang>/ (e.g. audio/en). The page switches between them (SR | EN) and each gets its own
feed: feed.xml for the main edition, feed-<lang>.xml for the others. settings.json "languages"
(e.g. ["sr", "en"]) sets their order; the first is the page's default.

Standard library only. Nothing personal is written into this folder: the program, the audio and
the site address all live in the data folder.
"""

import argparse
import hashlib
import json
import shutil
import sys
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime
from pathlib import Path
from xml.sax.saxutils import escape

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from core import paths  # noqa: E402
from zoran import icons  # noqa: E402

WEB = HERE / "web"
ICON_FILES = ("apple-touch-icon.png", "icon-192.png", "icon-512.png", "icon-maskable-512.png")


def zoran_dir():
    return paths.DATA / "zoran"


def read_settings():
    return paths.read_json(zoran_dir() / "settings.json", {}) or {}


PHRASES = {   # English defaults; render_audio.py writes the program's own into cues.json
    "title": "Lesson {id} · {topic}", "breath_title": "Breathing · {label}",
    "episode": "Level {lvl}. Five minutes of paced breathing, then the lesson ({min} min): {thoughts}",
    "breath_episode": "Paced breathing, {min} minutes. Higher tone: breathe in. Lower tone: breathe out.",
}


def program_credit():
    """The page footer's credit line, from the program file in the data folder (never from this folder)."""
    p = paths.read_json(zoran_dir() / "program" / "program.json", {}) or {}
    name, title, authors = p.get("name", ""), p.get("title", ""), p.get("authors", "")
    credit = ", ".join(x for x in (name, title) if x)
    return credit + (f", by {authors}" if authors else "") if credit else ""


def site_version(cues_text, template):
    h = hashlib.sha1((cues_text + template).encode("utf-8")).hexdigest()[:8]
    return f"{datetime.now():%Y.%m.%d}-{h}"


LANGUAGE_NAMES = {"sr": "srpski", "hr": "hrvatski", "bs": "bosanski", "en": "English", "de": "Deutsch",
                  "fr": "français", "es": "español", "it": "italiano", "ru": "русский"}
KOKORO_LANGS = {"a": "en", "b": "en", "e": "es", "f": "fr", "h": "hi", "i": "it", "j": "ja", "p": "pt", "z": "zh"}


def language_of(cues):
    """An edition's language: cues.json "language" (render_audio.py writes it), else its voice's."""
    if cues.get("language"):
        return cues["language"]
    voice = cues.get("voice", "")
    if cues.get("engine") == "azure" and "-" in voice:
        return voice.split("-")[0].lower()
    return KOKORO_LANGS.get(voice[:1], "en")


def editions(z, order=None):
    """[(lang, cues_text, cues, feed_name)]: the main edition (audio/cues.json) and each audio/<lang>/cues.json,
    in settings' "languages" order when given (main first otherwise)."""
    found = []
    for path in [z / "audio" / "cues.json"] + sorted((z / "audio").glob("*/cues.json")):
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        cues = json.loads(text)
        lang = language_of(cues)
        if any(lang == f[0] for f in found):
            print(f"Skipped {path}: a second edition in '{lang}'.")
            continue
        found.append((lang, text, cues, "feed.xml" if not found else f"feed-{lang}.xml"))
    if order:
        rank = {lang: i for i, lang in enumerate(order)}
        found.sort(key=lambda e: rank.get(e[0], len(rank)))
    return found


SW = """// Zoran's service worker: the page works offline; audio always streams (range requests stay native).
const V = 'zoran-__VERSION__';
const SHELL = ['./', 'index.html', 'manifest.webmanifest', 'icon-192.png', 'icon-512.png', 'apple-touch-icon.png'];
self.addEventListener('install', e => { e.waitUntil(caches.open(V).then(c => c.addAll(SHELL)).then(() => self.skipWaiting())); });
self.addEventListener('activate', e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== V).map(k => caches.delete(k)))).then(() => self.clients.claim()));
});
self.addEventListener('fetch', e => {
  const r = e.request;
  if (r.method !== 'GET') return;
  const u = new URL(r.url);
  if (u.origin !== location.origin || u.pathname.includes('/audio/') || u.pathname.endsWith('.xml')) return;
  if (r.mode === 'navigate') {
    e.respondWith(fetch(r).then(res => { const copy = res.clone(); caches.open(V).then(c => c.put('index.html', copy)); return res; })
      .catch(() => caches.match('index.html')));
    return;
  }
  e.respondWith(caches.match(r).then(m => m || fetch(r)));
});
"""

HEADERS = """/*
  X-Robots-Tag: noindex, nofollow
  Referrer-Policy: no-referrer
/feed.xml
  Content-Type: application/rss+xml; charset=utf-8
/manifest.webmanifest
  Content-Type: application/manifest+json
/audio/*
  Content-Type: audio/mp4
"""

MANIFEST = {
    "name": "Zoran", "short_name": "Zoran", "description": "Lessons and paced breathing",
    "start_url": "./", "scope": "./", "display": "standalone", "orientation": "portrait",
    "background_color": "#17151c", "theme_color": "#17151c",
    "icons": [{"src": "icon-192.png", "sizes": "192x192", "type": "image/png"},
              {"src": "icon-512.png", "sizes": "512x512", "type": "image/png"},
              {"src": "icon-maskable-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"}],
}


def place_images(site):
    """Icons and the podcast cover: the data folder's own (<data>/zoran/assets/) when there, else drawn by icons.py."""
    assets = zoran_dir() / "assets"
    for name in ICON_FILES:
        if (assets / name).exists():
            copy_if_changed(assets / name, site / name)
        else:
            icons.write(name, site / name)
    own = next((assets / n for n in ("cover.jpg", "cover.png") if (assets / n).exists()), None)
    if own:
        copy_if_changed(own, site / own.name)
        return own.name
    icons.write("cover.png", site / "cover.png")
    return "cover.png"


def feed_xml(cues, base, cover, show="Zoran", lang="en"):
    """A private podcast feed: every lesson and breathing track as an episode, in program order."""
    base = base.rstrip("/")
    rendered = datetime.fromisoformat(cues.get("rendered", "2026-01-01")).replace(hour=6, tzinfo=timezone.utc)
    items = []
    episodes = [("lesson", c) for c in cues["lessons"]] + [("breath", c) for c in cues["breaths"]]
    total = len(episodes)
    P = {**PHRASES, **(cues.get("phrases") or {})}   # the program's own words, when it has them
    for i, (kind, c) in enumerate(episodes):
        when = rendered - timedelta(minutes=total - i)   # program order, oldest first
        if kind == "lesson":
            title = P["title"].format(id=c["id"], topic=c["topic"])
            thoughts = [it["text"] for it in c["items"] if it["k"] not in ("intro", "ramp", "head", "end")]
            desc = P["episode"].format(lvl=c.get("lvl", ""), min=round((c["dur"] - c["main"]) / 60), thoughts=" · ".join(thoughts))
            extra = f"<itunes:episode>{c['n']}</itunes:episode><itunes:episodeType>full</itunes:episodeType>"
        else:
            title = P["breath_title"].format(label=c["label"])
            desc = P["breath_episode"].format(min=round((c["dur"] - 14) / 60))
            extra = "<itunes:episodeType>bonus</itunes:episodeType>"
        url = f"{base}/{c['file']}"
        guid = f"zoran-{c['file']}-{cues.get('rendered', '')}"
        items.append(
            f"<item><title>{escape(title)}</title><description>{escape(desc)}</description>"
            f"<guid isPermaLink=\"false\">{escape(guid)}</guid><pubDate>{format_datetime(when)}</pubDate>"
            f"<enclosure url=\"{escape(url)}\" length=\"{c['bytes']}\" type=\"audio/x-m4a\"/>"
            f"<itunes:duration>{int(round(c['dur']))}</itunes:duration>{extra}</item>")
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" '
        'xmlns:content="http://purl.org/rss/1.0/modules/content/">\n<channel>'
        f"<title>{escape(show)}</title><link>{escape(base)}/</link><language>{escape(lang)}</language>"
        f"<description>{escape(cues.get('title') or 'Zoran')}: lessons and paced breathing. Private feed.</description>"
        "<itunes:author>Zoran</itunes:author><itunes:type>serial</itunes:type><itunes:explicit>false</itunes:explicit>"
        "<itunes:block>Yes</itunes:block>"
        f"<itunes:image href=\"{escape(base)}/{escape(cover)}\"/>"
        "<itunes:category text=\"Religion &amp; Spirituality\"><itunes:category text=\"Spirituality\"/></itunes:category>"
        + "".join(items) + "</channel>\n</rss>\n")


def copy_if_changed(src, dst):
    if dst.exists() and dst.stat().st_size == src.stat().st_size and dst.stat().st_mtime >= src.stat().st_mtime - 2:   # some file systems keep 2 s
        return False
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    return True


def build(base_url=None, out=None, url=None, log=True):
    """url: this build's address only (a copy to share), not saved; log=False: sessions stay on the phone."""
    z = zoran_dir()
    settings = read_settings()
    if base_url is not None:
        settings["base_url"] = base_url.rstrip("/")
        paths.write_json(z / "settings.json", settings)
    base = (url or settings.get("base_url", "")).rstrip("/")
    eds = editions(z, settings.get("languages"))
    if not eds:
        sys.exit(f"No audio yet: {z / 'audio' / 'cues.json'} is missing. Render it with zoran/tools/render_audio.py.")
    template = (WEB / "index.html").read_text(encoding="utf-8")
    version = site_version("".join(e[1] for e in eds), template)
    site = Path(out) if out else z / "site"
    site.mkdir(parents=True, exist_ok=True)

    feeds = {lang: f"{base}/{feed_name}" if base else "" for lang, _, _, feed_name in eds}
    main_feed = next((f"{base}/feed.xml" for e in eds if e[3] == "feed.xml"), "") if base else ""
    cfg = {"version": version, "base": base, "feed": main_feed, "feeds": feeds, "langs": [e[0] for e in eds],
           "forms": bool(settings.get("forms", True)) and log, "program": program_credit()}
    js = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = template.replace("__EDITIONS__", js({lang: cues for lang, _, cues, _ in eds})).replace("__CFG__", js(cfg))
    (site / "index.html").write_text(page, encoding="utf-8", newline="\n")
    (site / "sw.js").write_text(SW.replace("__VERSION__", version), encoding="utf-8", newline="\n")
    (site / "manifest.webmanifest").write_text(json.dumps(MANIFEST, indent=1), encoding="utf-8", newline="\n")
    (site / "_headers").write_text(HEADERS, encoding="utf-8", newline="\n")
    (site / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8", newline="\n")
    cover = place_images(site)
    copied = 0
    for lang, _, cues, feed_name in eds:
        for c in cues["lessons"] + cues["breaths"]:
            copied += copy_if_changed(z / c["file"], site / c["file"])
            c["bytes"] = (site / c["file"]).stat().st_size   # the feed's enclosure lengths: the files as they are
        if base:
            show = "Zoran" if len(eds) == 1 else f"Zoran · {LANGUAGE_NAMES.get(lang, lang)}"
            (site / feed_name).write_text(feed_xml(cues, base, cover, show, lang), encoding="utf-8", newline="\n")
    size = sum(p.stat().st_size for p in site.rglob("*") if p.is_file())
    print(f"Built {site}  ({size / 1e6:.1f} MB, version {version}, {copied} audio files copied)")
    print(f"Languages: {', '.join(e[0] for e in eds)} (page default: {eds[0][0]})")
    for lang, url_ in feeds.items():
        if url_:
            print(f"Podcast feed ({lang}): {url_}")
    if not base:
        print("No site address yet: run again with --base-url to add the podcast feeds.")
    return site


def main():
    ap = argparse.ArgumentParser(description="Build Zoran's phone site (a folder for Netlify Drop).")
    ap.add_argument("--base-url", help="the site's address, e.g. https://zoran-imt-xxxx.netlify.app (saved)")
    ap.add_argument("--out", help="build somewhere else than <data>/zoran/site")
    ap.add_argument("--url", help="a copy to share: its own address, for this build only (settings keep yours)")
    ap.add_argument("--no-log", action="store_true", help="sessions stay on each phone; nothing is posted to Netlify")
    a = ap.parse_args()
    if a.url and not a.out:
        ap.error("--url builds a copy: give it its own --out folder")
    build(a.base_url, a.out, a.url, not a.no_log)


if __name__ == "__main__":
    main()
