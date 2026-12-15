# Zoran

Zoran is Sylvester's quiet sibling: a daily meditation and breathing practice on the phone, and a practice log that sits in the same data folder as the Oura, Polar and Apple Health data the Coach uses. Each lesson is one audio file; the phone page shows the current thought, what to visualize and the time to the next thought, in step with the audio. The same files play in Apple Podcasts, with every thought a chapter, for a locked phone or offline.

Like the rest of Sylvester, the code here is generic and the personal part lives in the data folder: the program text, the audio, the site address and the log.

## Where things are

| App (this folder) | Data folder (`<data>/zoran/`, never in git) |
|---|---|
| `web/index.html`: the phone page (lesson ring, thought, countdown, breathing orb, log, Podcasts link) | `program/program.json`: the program's text and timing, the voice, pronunciation fixes |
| `icons.py`: draws the icon (pictures stay out of the app folder) | `assets/`: optional own images, e.g. `cover.jpg` for Podcasts |
| `build_site.py`: builds the site to drag onto Netlify Drop | `audio/`: one `.m4a` per lesson and breathing pattern (chapters inside) and `cues.json`, the timing the page follows |
| `sync.py`: brings the phone's log home | `settings.json`: `base_url` (the site address), `forms` |
| `analyze.py`: practice next to recovery | `site/`: the built site (regenerate, don't edit) |
| `tools/render_audio.py`: makes the audio (optional, see below) | `inbox/`: logs exported from the phone; `sessions.csv`: the merged log |

Reports go to `<data>/records/zoran_daily.csv` and `zoran_trends.md`, beside Sylvester's own. The sync token is `<data>/secrets/netlify_token.txt`.

## Publish once (Netlify Drop, free)

1. `python zoran/build_site.py`
2. Drag the folder `<data>/zoran/site` onto <https://app.netlify.com/drop>, then sign in or sign up so the site is kept (an anonymous drop is deleted after an hour).
3. Project configuration: change the project name to the one in `settings.json` (`base_url`), so the Podcasts feed's links are right. If you choose another name, run `python zoran/build_site.py --base-url https://<name>.netlify.app`.
4. Forms: Enable form detection. Then drag the `site` folder again onto the project's Deploys page (detection starts with the next deploy).
5. iPhone: open the address in Safari, Share, Add to Home Screen. In Zoran, "Open in Podcasts" adds the feed.

Updating later is the same drag onto the Deploys page. Each production deploy uses 15 of the free plan's 300 monthly credits.

## A copy to share

A second Netlify project with the same lessons and no logging: each person's sessions stay on their own phone (history, streak, Export log), nothing is posted, and your log stays yours. Its address is `share_url` in `settings.json`.

```
python zoran/build_site.py --url <share_url> --no-log --out <data>/zoran/site-share
```

then deploy `<data>/zoran/site-share` to that project. Leave its form detection off and, if your Netlify account protects new projects with team login, turn that off for this project so friends can open it. Each update is another production deploy (15 credits).

## Every day

On the phone, Begin. Sessions of 30 seconds or more are logged on the phone and posted to the site's form when they end. At home:

```
python zoran/sync.py      # Netlify form posts + CSVs in <data>/zoran/inbox -> <data>/zoran/sessions.csv
python zoran/analyze.py   # -> <data>/records/zoran_trends.md
```

`sync.py` needs a Netlify personal access token (User settings, Applications) in `<data>/secrets/netlify_token.txt`. Without one, export the log on the phone and save it into `<data>/zoran/inbox/`.

## The audio

`tools/render_audio.py` lays out each lesson as: a bowl, the lesson's name, five minutes of paced breathing (higher chime in, lower chime out), a bowl, then each part's name and every thought at the start of its slot followed by silence for the rest of the slot, a bowl between parts, three at the end. `cues.json` records where everything falls, and `main` is where the breathing ends (the page starts there when "Start lessons with 5 minutes of breathing" is off).

`"narrate": false` in `program.json` keeps the voice to the thoughts themselves (and their visualisation cues): the lesson's name, the breathing instructions, the parts' names and the closing line are then shown on the page and in the Podcasts chapters but not spoken. `"viz_gain"` sets the visualisation cue's loudness against the thoughts (`0.65` is 65%). `"tempo"` slows or quickens the voice without synthesising it again (`0.95` is 5% slower, same pitch; ffmpeg's `atempo` on the cached phrases), where changing `"speed"` would re-synthesise every phrase.

The voice is Kokoro-82M, an open (Apache-2.0) neural voice run locally. Re-rendering needs `pip install kokoro-onnx`, the model's ONNX file and its voices as an `.npz` (kept in `<data>/zoran/models/`), and ffmpeg; phrases are cached in `<data>/zoran/audio/.phrases/`, so changing one line re-synthesises only that line. Then `build_site.py` and a new deploy.

### Prayers in another language

The prayers (and the brain-wave steps) can be spoken and shown in the program's original language while everything else stays in English. List each distinct prayer once in `<data>/zoran/program/prayers_<lang>.txt` (format in `tools/translate.py`), then:

```
python zoran/tools/translate.py <data>/zoran/program/program.json <data>/zoran/program/prayers_sr.txt --lang sr
python zoran/tools/render_audio.py <data>/zoran/program/program.json <data>/zoran/audio \
    --model <data>/zoran/models/kokoro-v1.0.onnx --voices <data>/zoran/models/voices-v1.0.bin \
    --lang sr --azure <data>/secrets/azure_speech.json
```

The translated lines are spoken by an Azure neural voice (the program's `sr_voice`, e.g. `sr-Latn-RS-SophieNeural`); the key file is `{"key", "region"}` and is never printed. Each phrase goes to Azure once and is cached; playback never calls it.

### A whole program in another language

A program can also be written entirely in its own language and spoken by Azure throughout. In `program.json`: `"engine": "azure"` and `"voice": "<Azure voice>"`; `"phrases"` for the fixed lines around the program's text (lesson intro and close, "Breathing", "End", the visualisation cue and its label, Podcasts titles; English defaults in `render_audio.py`), `"ordinals"` for spoken lesson numbers, optional `say` on any item or part and `topic_say` on a lesson when the spoken form differs from the screen. `"viz_gain"` sets the visualisation cue's loudness against its thought (e.g. `0.7`). Then render with `--azure <key file>` and no Kokoro files. The page's buttons and menus stay in English.

### Two languages on one site

The page can offer the same lessons in two languages, switched with **SR | EN** at the top: audio, thoughts on screen, lesson names and the Podcasts feed all follow the switch; buttons and menus stay in English. Each language is a whole program of its own, with the same lessons, parts and timing:

| | Main language (the page's default) | Second language |
|---|---|---|
| Program | `program/program.json` | `program/program_<lang>.json`, e.g. `program_en.json` |
| Audio | `audio/` | `audio/<lang>/` |
| Podcasts | `feed.xml` | `feed-<lang>.xml` |

Give each program a `"lang"` (`"sr"`, `"en"`). Render the second one into its folder; its files are then listed as `audio/en/...`:

```
python zoran/tools/render_audio.py <data>/zoran/program/program_en.json <data>/zoran/audio/en \
    --model <data>/zoran/models/kokoro-v1.0.onnx --voices <data>/zoran/models/voices-v1.0.bin
```

`build_site.py` picks up every rendered language (the main one first, or the order in `settings.json` `"languages"`, e.g. `["en", "sr"]`). Sessions record the language they were played in (`lang` in `sessions.csv`); a lesson's full days count in either language.

## Privacy

The site is unlisted and tells search engines to stay away, but anyone with the address can open it. A session posts only its id, date, time, time zone, lesson or pattern, planned and heard seconds, whether it reached the end, whether it began with breathing, the optional 1 to 5 rating and note, and where it was played. Nothing from the health data goes to the phone or to Netlify.
