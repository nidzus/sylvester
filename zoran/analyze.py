#!/usr/bin/env python3
"""Zoran's practice next to Sylvester's recovery data.

    python zoran/analyze.py          # -> <data>/records/zoran_daily.csv and zoran_trends.md

Joins <data>/zoran/sessions.csv with <data>/sources/oura_daily.csv (and Apple Health's mindful
minutes when present). Practice on day D is compared with that day's daytime stress and recovery,
and with the following night and morning, which Oura files under D + 1.

It reports what the data can carry and no more: every comparison shows its number of days and
the smallest correlation that many days can tell apart from noise (80% power, two-sided 5%):
about 0.5 at 30 days, 0.4 at 47, 0.3 at 85. Daily recovery numbers are autocorrelated, so treat
anything under twelve weeks as a direction, not a finding.

Standard library only.
"""

import csv
import math
import sys
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from core import paths  # noqa: E402

# (column in oura_daily.csv, label, which Oura day: 0 same day, 1 the next morning, better: up/down)
METRICS = [
    ("stress_high_min", "Daytime high stress, min", 0, "down"),
    ("recovery_high_min", "Daytime recovery, min", 0, "up"),
    ("avg_hrv", "Night HRV, ms", 1, "up"),
    ("lowest_hr", "Lowest night heart rate, bpm", 1, "down"),
    ("total_sleep_h", "Sleep, h", 1, "up"),
    ("latency_min", "Time to fall asleep, min", 1, "down"),
    ("sleep_score", "Sleep score", 1, "up"),
    ("readiness_score", "Next-morning readiness", 1, "up"),
]


def num(v):
    try:
        x = float(v)
        return x if math.isfinite(x) else None
    except (TypeError, ValueError):
        return None


def read_csv(p):
    if not Path(p).exists():
        return []
    with open(p, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def d(s):
    return date.fromisoformat(s[:10])


def mean(xs):
    return sum(xs) / len(xs) if xs else None


def ranks(xs):
    order = sorted(range(len(xs)), key=lambda i: xs[i])
    r = [0.0] * len(xs)
    i = 0
    while i < len(xs):
        j = i
        while j + 1 < len(xs) and xs[order[j + 1]] == xs[order[i]]:
            j += 1
        for k in range(i, j + 1):
            r[order[k]] = (i + j) / 2 + 1
        i = j + 1
    return r


def pearson(x, y):
    n = len(x)
    if n < 3:
        return None
    mx, my = mean(x), mean(y)
    sx = math.sqrt(sum((a - mx) ** 2 for a in x))
    sy = math.sqrt(sum((b - my) ** 2 for b in y))
    if sx == 0 or sy == 0:
        return None
    return sum((a - mx) * (b - my) for a, b in zip(x, y)) / (sx * sy)


def spearman(x, y):
    return pearson(ranks(x), ranks(y))


def detectable_r(n):
    """Smallest |r| that n paired days detect with 80% power at two-sided 5% (Fisher z)."""
    return math.tanh((1.959964 + 0.841621) / math.sqrt(n - 3)) if n > 4 else None


def daily_practice(sessions):
    days = {}
    for s in sessions:
        k = s.get("date", "")
        if not k:
            continue
        x = days.setdefault(k, {"lesson_min": 0.0, "breath_min": 0.0, "full_lessons": 0, "focus": [], "lessons": set()})
        m = (num(s.get("done_s")) or 0) / 60
        if s.get("kind") == "lesson":
            x["lesson_min"] += m
            x["lessons"].add(s.get("item", ""))
            x["full_lessons"] += 1 if s.get("completed") == "1" else 0
        else:
            x["breath_min"] += m
        if num(s.get("focus")):
            x["focus"].append(num(s.get("focus")))
    return days


def analyze(today=None):
    today = today or date.today()
    sessions = read_csv(paths.DATA / "zoran" / "sessions.csv")
    oura = {r["date"]: r for r in read_csv(paths.SOURCES / "oura_daily.csv") if r.get("date")}
    apple = {r["date"]: r for r in read_csv(paths.SOURCES / "apple_daily.csv") if r.get("date")}
    prac = daily_practice(sessions)
    out_dir = paths.RECORDS
    out_dir.mkdir(parents=True, exist_ok=True)
    if not prac:
        (out_dir / "zoran_trends.md").write_text("# Zoran\n\nNo practice logged yet.\n", encoding="utf-8")
        print("No sessions yet.")
        return None

    first = min(d(k) for k in prac)
    start = first - timedelta(days=28)            # four weeks before the first session, as a baseline
    rows = []
    day = start
    while day <= today:
        k = day.isoformat()
        p = prac.get(k, {})
        o0, o1 = oura.get(k, {}), oura.get((day + timedelta(days=1)).isoformat(), {})
        row = {"date": k, "practised": 1 if p else 0,
               "lesson_min": round(p.get("lesson_min", 0), 1), "breath_min": round(p.get("breath_min", 0), 1),
               "total_min": round(p.get("lesson_min", 0) + p.get("breath_min", 0), 1),
               "full_lessons": p.get("full_lessons", 0), "lessons": " ".join(sorted(p.get("lessons", []))),
               "focus": round(mean(p["focus"]), 1) if p and p["focus"] else "",
               "apple_mindful_min": apple.get(k, {}).get("mindful_min", "")}
        for col, _, lag, _ in METRICS:
            v = num((o1 if lag else o0).get(col))
            row[col + ("_next" if lag else "")] = "" if v is None else v
        rows.append(row)
        day += timedelta(days=1)

    with open(out_dir / "zoran_daily.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    since = [r for r in rows if d(r["date"]) >= first]
    base = [r for r in rows if d(r["date"]) < first]
    last7 = [r for r in rows if d(r["date"]) > today - timedelta(days=7)]
    last28 = [r for r in rows if d(r["date"]) > today - timedelta(days=28)]
    by_lang = {}
    for s in sessions:   # minutes per language, once the phone logs it
        if s.get("lang"):
            by_lang[s["lang"]] = by_lang.get(s["lang"], 0) + (num(s.get("done_s")) or 0) / 60
    lesson_counts = {}
    for s in sessions:
        if s.get("kind") == "lesson" and s.get("completed") == "1":
            lesson_counts[s["item"]] = lesson_counts.get(s["item"], 0) + 1

    L = [f"# Zoran: practice and recovery", "",
         f"Updated {today.isoformat()}. First session {first.isoformat()}; {len(since)} days since.", "",
         "## Practice", "",
         f"- Last 7 days: {sum(r['practised'] for r in last7)} days, {round(sum(r['total_min'] for r in last7))} min.",
         f"- Last 28 days: {sum(r['practised'] for r in last28)} days, {round(sum(r['total_min'] for r in last28))} min.",
         f"- Since the start: {sum(r['practised'] for r in since)} of {len(since)} days, "
         f"{round(sum(r['lesson_min'] for r in since))} min of lessons, {round(sum(r['breath_min'] for r in since))} min of breathing.",
         "- Full lessons: " + (", ".join(f"{k} ×{v}" for k, v in sorted(lesson_counts.items(), key=lambda kv: kv[0])) or "none yet") + ".",
         *(["- By language: " + ", ".join(f"{k.upper()} {round(v)} min" for k, v in sorted(by_lang.items())) + "."] if len(by_lang) > 1 else []),
         "", "## Recovery on practice days", "",
         "| Measure | Practice days | Other days since start | 4 weeks before | Spearman r with minutes (n) | Needs |r| ≥ |",
         "|---|---|---|---|---|---|"]
    for col, label, lag, better in METRICS:
        key = col + ("_next" if lag else "")
        pr = [r[key] for r in since if r["practised"] and r[key] != ""]
        no = [r[key] for r in since if not r["practised"] and r[key] != ""]
        bl = [r[key] for r in base if r[key] != ""]
        pairs = [(r["total_min"], r[key]) for r in since if r[key] != ""]
        rho = spearman([a for a, _ in pairs], [b for _, b in pairs]) if len(pairs) >= 5 else None
        need = detectable_r(len(pairs))
        f1 = lambda xs: f"{mean(xs):.1f} ({len(xs)})" if xs else "n/a"
        L.append(f"| {label} | {f1(pr)} | {f1(no)} | {f1(bl)} | "
                 f"{'n/a' if rho is None else f'{rho:+.2f}'} ({len(pairs)}) | {'n/a' if need is None else f'{need:.2f}'} |")
    L += ["", "Read the last column first: a correlation smaller than it is indistinguishable from noise with this many days. "
          "Night and morning measures are from the night after the practice day. Oura's own sleep and stress data "
          "move with illness, alcohol, travel and training load, so a difference here is a lead to check, not a cause."]
    md = "\n".join(L) + "\n"
    (out_dir / "zoran_trends.md").write_text(md, encoding="utf-8")
    print(md)
    return md


if __name__ == "__main__":
    analyze()
