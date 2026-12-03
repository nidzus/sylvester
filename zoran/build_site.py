#!/usr/bin/env python3
"""Build Zoran's phone site: one folder to drag onto Netlify Drop.

    python zoran/build_site.py                       # build <data>/zoran/site
    python zoran/build_site.py --base-url https://zoran-imt-xxxx.netlify.app   # set the address once

Reads <data>/zoran/audio (the lesson audio and cues.json from tools/render_audio.py) and
<data>/zoran/settings.json, and writes <data>/zoran/site: the page (with the lessons' timing
built in), its service worker, manifest and icons, the audio, and feed.xml, a private podcast
feed for Apple Podcasts (only when the site address is known).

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


def feed_xml(cues, base, cover):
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
        f"<title>Zoran</title><link>{escape(base)}/</link><language>en</language>"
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
    cues_path = z / "audio" / "cues.json"
    if not cues_path.exists():
        sys.exit(f"No audio yet: {cues_path} is missing. Render it with zoran/tools/render_audio.py.")
    cues_text = cues_path.read_text(encoding="utf-8")
    cues = json.loads(cues_text)
    template = (WEB / "index.html").read_text(encoding="utf-8")
    version = site_version(cues_text, template)
    site = Path(out) if out else z / "site"
    site.mkdir(parents=True, exist_ok=True)

    cfg = {"version": version, "base": base, "feed": f"{base}/feed.xml" if base else "",
           "forms": bool(settings.get("forms", True)) and log, "program": program_credit()}
    js = lambda o: json.dumps(o, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c")
    page = template.replace("__CUES__", js(cues)).replace("__CFG__", js(cfg))
    (site / "index.html").write_text(page, encoding="utf-8", newline="\n")
    (site / "sw.js").write_text(SW.replace("__VERSION__", version), encoding="utf-8", newline="\n")
    (site / "manifest.webmanifest").write_text(json.dumps(MANIFEST, indent=1), encoding="utf-8", newline="\n")
    (site / "_headers").write_text(HEADERS, encoding="utf-8", newline="\n")
    (site / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8", newline="\n")
    cover = place_images(site)
    copied = 0
    files = [c["file"] for c in cues["lessons"]] + [c["file"] for c in cues["breaths"]]
    for rel in files:
        copied += copy_if_changed(z / rel, site / rel)
    for c in cues["lessons"] + cues["breaths"]:   # the feed's enclosure lengths: the files as they are
        c["bytes"] = (site / c["file"]).stat().st_size
    feed = site / "feed.xml"
    if base:
        feed.write_text(feed_xml(cues, base, cover), encoding="utf-8", newline="\n")
    size = sum(p.stat().st_size for p in site.rglob("*") if p.is_file())
    print(f"Built {site}  ({size / 1e6:.1f} MB, version {version}, {copied} audio files copied)")
    print(f"Podcast feed: {cfg['feed']}" if base else "No site address yet: run again with --base-url to add the podcast feed.")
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
