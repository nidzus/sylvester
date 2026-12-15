"""Zoran: the phone site build, the log merge and the practice-recovery join (made-up data, no network)."""

import csv
import json
import os
import unittest
import xml.dom.minidom
from datetime import date

from tests import DATA, remove, write

from zoran import analyze, build_site, icons, sync

LESSON = {"id": "I", "n": 1, "lvl": 1, "topic": "A made-up lesson", "after": "", "file": "audio/lesson-01.m4a",
          "bytes": 4, "dur": 400.0, "main": 310.0, "parts": [{"n": "Part one", "note": None}],
          "items": [{"k": "intro", "t0": 0, "t1": 6, "text": "Lesson I", "sub": "A made-up lesson"},
                    {"k": "ramp", "t0": 6, "t1": 315, "text": "Breathing", "sub": "6 a minute",
                     "breath": {"b0": 12, "inhale": 4, "exhale": 6, "cycles": 30}},
                    {"k": "head", "t0": 315, "t1": 319, "text": "Part one", "part": 0},
                    {"k": "ask", "t0": 319, "t1": 379, "text": "A first thought.", "part": 0, "viz": "the chest"},
                    {"k": "end", "t0": 379, "t1": 400, "text": "End"}]}
BREATH = {"id": "6-4-6", "label": "6 a minute", "default": True, "file": "audio/breath-6-4-6.m4a", "bytes": 4,
          "dur": 74.0, "items": [{"k": "intro", "t0": 0, "t1": 10, "text": "Breathing", "sub": "6 a minute"},
                                 {"k": "breath", "t0": 10, "t1": 60, "text": "Breathe", "sub": "6 a minute",
                                  "breath": {"b0": 10, "inhale": 4, "exhale": 6, "cycles": 5}},
                                 {"k": "end", "t0": 60, "t1": 74, "text": "End"}]}
COLS = sync.COLS


def session(id_, day, kind="lesson", item="I", done=1500, completed=1, focus=""):
    return {"id": id_, "date": day, "time": "07:10", "tz": "UTC", "kind": kind, "item": item, "planned_s": "1800",
            "done_s": str(done), "completed": str(completed), "ramp": "1", "focus": focus, "via": "app", "note": ""}


def write_csv(rel, rows):
    p = DATA / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        w.writerows(rows)
    return p


class Site(unittest.TestCase):
    def setUp(self):
        write("zoran/audio/cues.json", {"version": 1, "voice": "test", "speed": 1, "rendered": "2026-01-05",
                                        "levels": {"1": "One"}, "title": "Test program", "lessons": [LESSON], "breaths": [BREATH]})
        write("zoran/audio/lesson-01.m4a", "fake")
        write("zoran/audio/breath-6-4-6.m4a", "fake")
        write("zoran/settings.json", {"base_url": "https://example-zoran.netlify.app"})
        for name in build_site.ICON_FILES + ("cover.jpg",):   # the data folder's own images: no drawing in tests
            write("zoran/assets/" + name, "img")

    def test_the_page_carries_the_timing_and_the_feed_its_address(self):
        site = build_site.build(out=str(DATA / "zoran" / "site-test"))
        page = (site / "index.html").read_text(encoding="utf-8")
        self.assertNotIn("__CUES__", page)
        self.assertIn("A made-up lesson", page)
        self.assertIn('"feed":"https://example-zoran.netlify.app/feed.xml"', page)
        self.assertTrue((site / "audio" / "lesson-01.m4a").exists())
        feed = xml.dom.minidom.parse(str(site / "feed.xml"))
        urls = [e.getAttribute("url") for e in feed.getElementsByTagName("enclosure")]
        self.assertEqual(urls, ["https://example-zoran.netlify.app/audio/lesson-01.m4a",
                                "https://example-zoran.netlify.app/audio/breath-6-4-6.m4a"])
        self.assertIn("Yes", feed.getElementsByTagName("itunes:block")[0].firstChild.data)
        self.assertEqual(feed.getElementsByTagName("itunes:image")[0].getAttribute("href"),
                         "https://example-zoran.netlify.app/cover.jpg")

    def test_no_address_means_no_feed(self):
        write("zoran/settings.json", {})
        site = build_site.build(out=str(DATA / "zoran" / "site-nofeed"))
        self.assertFalse((site / "feed.xml").exists())

    def test_a_copy_to_share_logs_nothing_and_keeps_the_owners_settings(self):
        site = build_site.build(out=str(DATA / "zoran" / "site-share"), url="https://example-share.netlify.app/", log=False)
        page = (site / "index.html").read_text(encoding="utf-8")
        self.assertIn('"forms":false', page)
        self.assertIn('"feed":"https://example-share.netlify.app/feed.xml"', page)
        feed = (site / "feed.xml").read_text(encoding="utf-8")
        self.assertIn("https://example-share.netlify.app/audio/lesson-01.m4a", feed)
        self.assertNotIn("example-zoran", feed)
        settings = build_site.read_settings()
        self.assertEqual(settings["base_url"], "https://example-zoran.netlify.app")   # the owner's address stays


class Editions(unittest.TestCase):
    """Two languages: the main edition in audio/, a second in audio/en/; one page, a feed each."""

    def setUp(self):
        sr = dict(json.loads(json.dumps(LESSON)), topic="Izmišljena lekcija")
        write("zoran/audio/cues.json", {"version": 1, "voice": "sr-Latn-RS-SophieNeural", "engine": "azure", "speed": 0.9,
                                        "rendered": "2026-01-05", "levels": {"1": "Jedan"}, "lessons": [sr], "breaths": [BREATH]})
        en_lesson = dict(json.loads(json.dumps(LESSON)), file="audio/en/lesson-01.m4a")
        en_breath = dict(json.loads(json.dumps(BREATH)), file="audio/en/breath-6-4-6.m4a")
        write("zoran/audio/en/cues.json", {"version": 1, "language": "en", "voice": "af_heart", "speed": 0.9,
                                           "rendered": "2026-01-05", "levels": {"1": "One"}, "lessons": [en_lesson], "breaths": [en_breath]})
        for rel in ("zoran/audio/lesson-01.m4a", "zoran/audio/breath-6-4-6.m4a",
                    "zoran/audio/en/lesson-01.m4a", "zoran/audio/en/breath-6-4-6.m4a"):
            write(rel, "fake")
        write("zoran/settings.json", {"base_url": "https://example-zoran.netlify.app"})
        for name in build_site.ICON_FILES + ("cover.jpg",):
            write("zoran/assets/" + name, "img")

    def tearDown(self):
        for rel in ("zoran/audio/en/cues.json", "zoran/audio/en/lesson-01.m4a", "zoran/audio/en/breath-6-4-6.m4a"):
            remove(rel)

    def test_both_languages_reach_the_page_and_each_has_its_feed(self):
        site = build_site.build(out=str(DATA / "zoran" / "site-two"))
        page = (site / "index.html").read_text(encoding="utf-8")
        self.assertIn('"langs":["sr","en"]', page)                 # the main edition first: the page's default
        self.assertIn("Izmišljena lekcija", page)
        self.assertIn("A made-up lesson", page)
        self.assertIn('"en":"https://example-zoran.netlify.app/feed-en.xml"', page)
        self.assertTrue((site / "audio" / "en" / "lesson-01.m4a").exists())
        sr = xml.dom.minidom.parse(str(site / "feed.xml"))
        en = xml.dom.minidom.parse(str(site / "feed-en.xml"))
        self.assertEqual(sr.getElementsByTagName("title")[0].firstChild.data, "Zoran · srpski")
        self.assertEqual(sr.getElementsByTagName("language")[0].firstChild.data, "sr")
        self.assertEqual([e.getAttribute("url") for e in en.getElementsByTagName("enclosure")],
                         ["https://example-zoran.netlify.app/audio/en/lesson-01.m4a",
                          "https://example-zoran.netlify.app/audio/en/breath-6-4-6.m4a"])

    def test_settings_order_picks_the_default_language(self):
        write("zoran/settings.json", {"base_url": "https://example-zoran.netlify.app", "languages": ["en", "sr"]})
        page = (build_site.build(out=str(DATA / "zoran" / "site-en-first")) / "index.html").read_text(encoding="utf-8")
        self.assertIn('"langs":["en","sr"]', page)
        self.assertIn('"feed":"https://example-zoran.netlify.app/feed.xml"', page)   # feed.xml stays the main edition's

    def test_an_editions_language_comes_from_its_voice_when_unrecorded(self):
        self.assertEqual(build_site.language_of({"voice": "sr-Latn-RS-SophieNeural", "engine": "azure"}), "sr")
        self.assertEqual(build_site.language_of({"voice": "bf_emma"}), "en")
        self.assertEqual(build_site.language_of({"language": "hr", "voice": "af_heart"}), "hr")


class Icons(unittest.TestCase):
    def test_the_drawn_icon_is_a_valid_png(self):
        data = icons.png(icons.render(24))
        self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
        self.assertEqual(data[16:24], (24).to_bytes(4, "big") * 2)   # IHDR width and height


class Log(unittest.TestCase):
    def tearDown(self):
        for rel in ("zoran/inbox/a.csv", "zoran/inbox/b.csv", "zoran/sessions.csv"):
            remove(rel)

    def test_inbox_exports_merge_by_id_and_bad_rows_are_dropped(self):
        a = write_csv("zoran/inbox/a.csv", [session("s1", "2026-01-05", done=600, completed=0),
                                            dict(session("bad", "2026-01-05"), kind="other")])
        b = write_csv("zoran/inbox/b.csv", [session("s1", "2026-01-05", done=1700, completed=1, focus="4")])
        os.utime(a, (1, 1))   # a is the older export
        rows = sync.load()
        added, changed = sync.merge(rows, sync.from_inbox())
        sync.save(rows)
        self.assertEqual(sorted(rows), ["s1"])
        self.assertEqual(rows["s1"]["done_s"], "1700")
        self.assertEqual(rows["s1"]["focus"], "4")
        self.assertEqual(added, 1)

    def test_the_language_is_kept_and_nonsense_dropped(self):
        self.assertEqual(sync.clean(dict(session("s3", "2026-01-06"), lang="SR"))["lang"], "sr")
        self.assertEqual(sync.clean(dict(session("s4", "2026-01-06"), lang="<b>"))["lang"], "")
        self.assertEqual(sync.clean(session("s5", "2026-01-06"))["lang"], "")   # logged before there were two

    def test_numbers_are_clamped_and_text_trimmed(self):
        r = sync.clean(dict(session("s2", "2026-01-06"), done_s="99999", note="x" * 500, focus="9"))
        self.assertEqual(r["done_s"], str(4 * 3600))
        self.assertEqual(len(r["note"]), 200)
        self.assertEqual(r["focus"], "")


class Recovery(unittest.TestCase):
    def setUp(self):
        src = DATA / "sources" / "oura_daily.csv"
        self.kept = src.read_text(encoding="utf-8") if src.exists() else None   # put back whatever other tests rely on
        write_csv("zoran/sessions.csv", [session("s1", "2026-01-05", done=1800), session("s2", "2026-01-07", done=600)])
        write("sources/oura_daily.csv", "date,readiness_score,avg_hrv,lowest_hr,total_sleep_h,latency_min,sleep_score,"
              "stress_high_min,recovery_high_min\n"
              "2026-01-05,70,40,55,7.0,12,75,90,30\n2026-01-06,80,52,52,7.5,8,82,60,45\n"
              "2026-01-07,75,45,54,7.1,10,78,80,35\n2026-01-08,78,50,53,7.4,9,80,70,40\n")

    def tearDown(self):
        for rel in ("zoran/sessions.csv", "sources/oura_daily.csv", "records/zoran_daily.csv", "records/zoran_trends.md"):
            remove(rel)
        if self.kept is not None:
            write("sources/oura_daily.csv", self.kept)

    def test_a_practice_day_meets_the_following_night(self):
        analyze.analyze(today=date(2026, 1, 8))
        with open(DATA / "records" / "zoran_daily.csv", newline="", encoding="utf-8") as f:
            rows = {r["date"]: r for r in csv.DictReader(f)}
        self.assertEqual(rows["2026-01-05"]["avg_hrv_next"], "52.0")       # the night after, filed by Oura under the 6th
        self.assertEqual(rows["2026-01-05"]["stress_high_min"], "90.0")    # same-day stress
        self.assertEqual(rows["2026-01-06"]["practised"], "0")
        self.assertEqual(rows["2026-01-05"]["total_min"], "30.0")
        md = (DATA / "records" / "zoran_trends.md").read_text(encoding="utf-8")
        self.assertIn("Night HRV", md)

    def test_detectable_correlation_shrinks_with_more_days(self):
        self.assertAlmostEqual(analyze.detectable_r(30), 0.5, delta=0.02)
        self.assertAlmostEqual(analyze.detectable_r(47), 0.4, delta=0.02)
        self.assertAlmostEqual(analyze.detectable_r(85), 0.3, delta=0.02)


class Translation(unittest.TestCase):
    """tools/translate.py: a made-up prayer list in a made-up language onto a made-up program."""

    TEXT = "\n".join([
        "# comment",
        "01 EN: I ask for calm.",
        "   XX: Kalma (ja).",
        "   SAY: Kalma ja.",
        "   NOTE: ignored",
        "02 EN: I ask to go down to 10⁻¹⁰.   (the steps after it are only numbers: 10⁻²⁰ …)",
        "   XX: Daun 10⁻¹⁰.",
        "   STEPS: 10⁻²⁰ = Ten twenty. | 10⁻⁵⁰ = Ten fifty.",
        "03 EN: I ask for nothing yet.",
        "   XX: ",
    ])

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("translate", os.path.join(os.path.dirname(icons.__file__), "tools", "translate.py"))
        self.tr = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.tr)

    def test_prayers_and_steps_are_matched_and_empty_lines_stay_english(self):
        prayers, steps = self.tr.parse(self.TEXT, "xx")
        self.assertEqual(prayers["I ask for calm."], ("Kalma (ja).", "Kalma ja."))
        self.assertEqual(prayers["I ask to go down to 10⁻¹⁰."], ("Daun 10⁻¹⁰.", "Daun 10⁻¹⁰."))
        self.assertNotIn("I ask for nothing yet.", prayers)
        self.assertEqual(steps, {"10⁻²⁰": "Ten twenty.", "10⁻⁵⁰": "Ten fifty."})

        items = [{"k": "ask", "t": "I ask for calm."}, {"k": "step", "t": "I ask to go down to 10⁻¹⁰."},
                 {"k": "step", "t": "10⁻²⁰"}, {"k": "ask", "t": "I ask for nothing yet."},
                 {"k": "ins", "t": "I ask for calm."}]
        prog = {"lessons": [{"parts": [{"items": items}]}]}
        done, missing = self.tr.apply(prog, prayers, steps, "xx")
        self.assertEqual(done, 3)
        self.assertEqual(missing, ["I ask for nothing yet."])
        self.assertEqual((items[0]["xx"], items[0]["xx_say"]), ("Kalma (ja).", "Kalma ja."))
        self.assertEqual((items[2]["xx"], items[2]["xx_say"]), ("10⁻²⁰", "Ten twenty."))
        self.assertNotIn("xx", items[4])   # only prayers and steps are translated


def _numpy():
    try:
        import numpy  # noqa: F401
        return True
    except ImportError:
        return False


@unittest.skipUnless(_numpy(), "render_audio needs numpy")
class Narration(unittest.TestCase):
    """render_audio's layout: with narrate off, only the thoughts and their visualisation cues are spoken."""
    PROG = {"ramp": {"say": "Slow breathing.", "label": "6 a minute", "seconds": 20, "inhale": 4, "exhale": 6},
            "viz_gain": 0.65,
            "lessons": [{"id": "II", "topic": "A made-up lesson",
                         "parts": [{"n": "Part one", "items": [{"k": "ask", "t": "A first thought.", "s": 30, "viz": "the chest"}]},
                                   {"n": "Part two", "items": [{"k": "step", "t": "A second thought.", "s": 30}]}]}]}

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("render_audio", os.path.join(os.path.dirname(icons.__file__), "tools", "render_audio.py"))
        self.ra = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.ra)

    def plan(self, **extra):
        import numpy as np
        spoken = []

        def say(text):
            spoken.append(text)
            return np.full(self.ra.SR, 0.1, dtype=np.float32)   # one second of "speech"

        prog = {**self.PROG, **extra}
        ev, items, main, total = self.ra.lesson_plan(prog["lessons"][0], prog, say, lambda w: None)
        return spoken, ev, items, total

    def test_narration_off_speaks_only_the_thoughts(self):
        spoken, ev, items, total = self.plan(narrate=False)
        self.assertEqual(spoken, ["A first thought.", "Visualize the chest.", "A second thought."])
        self.assertEqual([it["k"] for it in items], ["intro", "ramp", "head", "ask", "head", "step", "end"])
        self.assertGreater(total, items[-1]["t0"])
        sr = self.ra.SR   # the thought, a pause, its cue: 2.55 s (the bowls ring for 9 s)
        cue = next(a for t, a in (e for e in ev if e[0] != "breathe") if 2 * sr < len(a) < 3 * sr)
        self.assertAlmostEqual(float(cue[10]), 0.1, places=5)            # the thought at full level
        self.assertAlmostEqual(float(cue[-10]), 0.1 * 0.65, places=5)   # the visualisation cue at 65%

    def test_narration_is_on_unless_switched_off(self):
        spoken = self.plan()[0]
        for line in ("Lesson two. A made-up lesson.", "Slow breathing.", "Part one.", "Part two.", "Lesson two is complete."):
            self.assertIn(line, spoken)

    @unittest.skipUnless(__import__("shutil").which("ffmpeg"), "tempo needs ffmpeg")
    def test_tempo_slows_the_cached_speech_without_synthesising_it_again(self):
        import numpy as np

        class Fake:
            made = 0

            def __call__(self, text):
                self.made += 1
                t = np.arange(2 * 24000) / 24000
                return (0.1 * np.sin(2 * np.pi * 220 * t)).astype(np.float32)

        fake = Fake()
        slow = self.ra.Paced(fake, 0.95)
        a = slow("A thought.")
        self.assertAlmostEqual(len(a) / self.ra.SR, 2 / 0.95, delta=0.05)
        slow("A thought.")
        self.assertEqual(slow.made, 1)   # asked once, then reused

    def test_a_breathing_track_without_narration_says_nothing(self):
        spoken = []
        B = {"say": "Breathe slowly.", "label": "6 a minute", "inhale": 4, "exhale": 6, "minutes": 1}
        ev, items, b0, total = self.ra.breath_plan(B, lambda t: spoken.append(t), narrate=False)
        self.assertEqual(spoken, [])
        self.assertEqual([it["k"] for it in items], ["intro", "breath", "end"])


if __name__ == "__main__":
    unittest.main()
