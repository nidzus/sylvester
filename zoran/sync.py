#!/usr/bin/env python3
"""Bring Zoran's practice log from the phone into the data folder: <data>/zoran/sessions.csv.

    python zoran/sync.py            # Netlify form submissions + any exported CSVs in <data>/zoran/inbox
    python zoran/sync.py --offline  # only the inbox

Two ways in, both merged by session id (a later copy of the same session wins):
  1. Netlify Forms. The phone page posts each finished session to the site's "zoran-session" form.
     Needs form detection on (Netlify: Forms, Enable form detection, then deploy again) and a
     personal access token (Netlify: User settings, Applications, Personal access tokens) saved
     as <data>/secrets/netlify_token.txt. The site is <data>/zoran/settings.json -> base_url.
  2. Export log on the phone, saved into <data>/zoran/inbox/ (any number of CSVs).

Standard library only. The token is read, never printed.
"""

import argparse
import csv
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from core import paths  # noqa: E402

COLS = ["id", "date", "time", "tz", "kind", "item", "planned_s", "done_s", "completed", "ramp", "focus", "via", "note",
        "lang"]   # lang: the lessons' language on the phone (sr, en); empty for sessions logged before there were two
API = "https://api.netlify.com/api/v1"
FORM = "zoran-session"


def zoran_dir():
    return paths.DATA / "zoran"


def sessions_path():
    return zoran_dir() / "sessions.csv"


def clean(row):
    """A valid session row, or None. Rows come from a public form, so check every field."""
    r = {c: str(row.get(c, "") or "").strip() for c in COLS}
    if r["kind"] not in ("lesson", "breath") or not r["id"] or len(r["id"]) > 80:
        return None
    try:
        datetime.strptime(r["date"], "%Y-%m-%d")
        for c in ("planned_s", "done_s"):
            r[c] = str(max(0, min(4 * 3600, int(float(r[c] or 0)))))
    except ValueError:
        return None
    r["completed"] = "1" if r["completed"] in ("1", "true", "True") else "0"
    r["ramp"] = "1" if r["ramp"] in ("1", "true", "True") else "0"
    r["focus"] = r["focus"] if r["focus"] in ("1", "2", "3", "4", "5") else ""
    r["note"] = r["note"][:200]
    r["lang"] = r["lang"].lower() if re.fullmatch(r"[A-Za-z]{2,3}", r["lang"]) else ""
    return r


def read_csv(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def load():
    p = sessions_path()
    return {r["id"]: r for r in read_csv(p)} if p.exists() else {}


def save(rows):
    p = sessions_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    with open(tmp, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=COLS)
        w.writeheader()
        for r in sorted(rows.values(), key=lambda r: (r["date"], r["time"], r["id"])):
            w.writerow({c: r.get(c, "") for c in COLS})
    tmp.replace(p)
    return p


def merge(rows, new):
    """new: [(stamp, row)] in any order; per id the latest stamp wins over what is there."""
    added = changed = 0
    for _, row in sorted(new, key=lambda x: x[0]):
        r = clean(row)
        if not r:
            continue
        old = rows.get(r["id"])
        if old is None:
            added += 1
        elif any(old.get(c, "") != r[c] for c in COLS):
            changed += 1
        rows[r["id"]] = r
    return added, changed


def from_inbox():
    inbox = zoran_dir() / "inbox"
    out = []
    for f in sorted(inbox.glob("*.csv")) if inbox.exists() else []:
        stamp = datetime.fromtimestamp(f.stat().st_mtime, timezone.utc).isoformat()
        out += [(stamp, r) for r in read_csv(f)]
    return out


def api(path, token):
    req = urllib.request.Request(API + path, headers={"Authorization": f"Bearer {token}", "User-Agent": "zoran-sync"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def from_netlify():
    token_file = paths.SECRETS / "netlify_token.txt"
    base = (paths.read_json(zoran_dir() / "settings.json", {}) or {}).get("base_url", "")
    if not token_file.exists() or not base:
        missing = "the token (secrets/netlify_token.txt)" if not token_file.exists() else "the site address (--base-url in build_site.py)"
        print(f"Netlify: skipped, no {missing}.")
        return []
    token = token_file.read_text(encoding="utf-8").strip()
    host = urllib.parse.urlparse(base).netloc or base
    try:
        forms = api(f"/sites/{urllib.parse.quote(host)}/forms", token)
    except urllib.error.HTTPError as e:
        print(f"Netlify: the API answered {e.code} for the site's forms (check the token and the site address).")
        return []
    except urllib.error.URLError as e:
        print(f"Netlify: no connection ({e.reason}).")
        return []
    form = next((f for f in forms if f.get("name") == FORM), None)
    if not form:
        print("Netlify: no 'zoran-session' form yet. Turn on form detection (Forms) and deploy the site again.")
        return []
    out = []
    for state in ("", "spam"):
        page = 1
        while True:
            q = urllib.parse.urlencode({k: v for k, v in (("per_page", 100), ("page", page), ("state", state)) if v})
            subs = api(f"/forms/{form['id']}/submissions?{q}", token)
            for s in subs:
                data = s.get("data") or {}
                if data.get("app") == "zoran-1":   # ours, even if the spam filter caught it
                    out.append((s.get("created_at", ""), data))
            if len(subs) < 100:
                break
            page += 1
    print(f"Netlify: {len(out)} session posts read.")
    return out


def main():
    ap = argparse.ArgumentParser(description="Merge Zoran sessions from Netlify and the inbox into sessions.csv.")
    ap.add_argument("--offline", action="store_true", help="skip Netlify, only read the inbox")
    a = ap.parse_args()
    rows = load()
    new = from_inbox() + ([] if a.offline else from_netlify())
    added, changed = merge(rows, new)
    p = save(rows)
    print(f"{p}: {len(rows)} sessions ({added} new, {changed} updated)")


if __name__ == "__main__":
    main()
