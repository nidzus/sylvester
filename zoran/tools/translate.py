#!/usr/bin/env python3
"""Put a translation of the program's prayers into program.json.

    python zoran/tools/translate.py <data>/zoran/program/program.json <data>/zoran/program/prayers_sr.txt [--lang sr]

The translation file lists each distinct prayer once:

    01 EN: I ask God to lower my brain waves.
       SR: <shown on screen, as the original has it>
       SAY: <how it is spoken, when that differs; optional>
       STEPS: 10⁻²⁰ = <spoken> | 10⁻⁵⁰ = <spoken> | ...   (optional: the bare numbers that follow a step prayer)
       NOTE: <free text, ignored>

Every program item whose English text ("t") matches an EN line gets "<lang>" (screen) and
"<lang>_say" (speech) fields; a bare step number (k "step") gets them from STEPS. An empty
translation line leaves the item in English. render_audio.py speaks these items in the
program's "<lang>_voice". Standard library only.
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROW = re.compile(r"^(\d+)\s+EN:\s*(.*?)\s*(?:\(the steps after it.*)?$")
FIELD = re.compile(r"^\s+([A-Z]+):\s*(.*)$")


def parse(text, lang):
    """-> ({english: (screen, spoken)}, {number: spoken})"""
    tag = lang.upper()
    prayers, steps, cur = {}, {}, None
    for line in text.splitlines():
        if line.startswith("#") or not line.strip():
            continue
        m = ROW.match(line)
        if m:
            cur = {"en": m.group(2).strip()}
            prayers[cur["en"]] = cur
            continue
        f = FIELD.match(line)
        if not f or cur is None:
            continue
        key, val = f.group(1), f.group(2).strip()
        if key == tag:
            cur["screen"] = val
        elif key == "SAY":
            cur["say"] = val
        elif key == "STEPS":
            for part in val.split("|"):
                if "=" in part:
                    num, spoken = part.split("=", 1)
                    steps[num.strip()] = spoken.strip()
    out = {en: (p["screen"], p.get("say") or p["screen"]) for en, p in prayers.items() if p.get("screen")}
    return out, steps


def apply(prog, prayers, steps, lang):
    done, missing = 0, set()
    for L in prog["lessons"]:
        for part in L["parts"]:
            for it in part["items"]:
                for k in (lang, lang + "_say"):
                    it.pop(k, None)
                if it.get("k") not in ("ask", "step"):
                    continue
                if it["t"] in prayers:
                    it[lang], it[lang + "_say"] = prayers[it["t"]]
                    done += 1
                elif it.get("k") == "step" and it["t"] in steps:
                    it[lang], it[lang + "_say"] = it["t"], steps[it["t"]]
                    done += 1
                else:
                    missing.add(it["t"])
    return done, sorted(missing)


def main():
    ap = argparse.ArgumentParser(description="Put a prayer translation into program.json.")
    ap.add_argument("program")
    ap.add_argument("translation")
    ap.add_argument("--lang", default="sr")
    a = ap.parse_args()
    path = Path(a.program)
    prog = json.loads(path.read_text(encoding="utf-8"))
    prayers, steps = parse(Path(a.translation).read_text(encoding="utf-8"), a.lang)
    done, missing = apply(prog, prayers, steps, a.lang)
    path.write_text(json.dumps(prog, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"{done} prayer items now in '{a.lang}'; {len(prayers)} translations, {len(steps)} spoken steps")
    for t in missing:
        print("still English:", t, file=sys.stderr)


if __name__ == "__main__":
    main()
