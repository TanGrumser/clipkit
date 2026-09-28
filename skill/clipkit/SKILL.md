---
name: clipkit
description: Edit videos from raw recordings (screen recordings, phone/camera footage, voice-over) into a finished cut with clipkit, and iterate on review comments from the clipkit web UI. Use when the user asks to cut/edit/schneiden videos in a folder, to start a review server, or to work through clipkit comments ("weiter", "arbeite die Kommentare ab").
---

# clipkit – editing videos with a JSON timeline

The user drops recordings into a folder and wants a finished edit. You do the editing;
the user only reviews in the web UI (comments, tiny trims). `edit.json` is the single
source of truth; the UI and every render derive from it. Talk to the user in German.

`edit.json` holds shared `sources` and one or more **variants** – independent timelines
(e.g. `reddit`, `youtube`, `v2-kurz`). Variants are the versioning: duplicate one before a
bigger change (`clipkit fork NAME`) instead of overwriting. No git in project folders.
Commands work on the active variant (`clipkit use NAME`) or `clipkit -V NAME <cmd>`.

Tool repo: `~/Projects/clipkit` (CLI `clipkit`, schema in `docs/schema.md`).

## 1. Start a new edit

```bash
cd "<project folder>"
clipkit init --title "…"       # scans media → edit.json with sources (scr1, cam1, …)
clipkit ingest                  # audio + 720p SDR proxies (HDR tone-mapped) → .clipkit/
clipkit sync                    # cameras ↔ screen recordings by audio cross-correlation
clipkit transcribe --print      # sentence-level transcript per source
```

Check `clipkit sync` output: confidence > 3 is solid; drift should be a few ms.
If a camera has no match it was probably a test clip – ask or leave it out.

## 2. Understand the material (don't skip)

- Read all transcripts. Identify the story, retakes (same sentence twice → keep the last
  complete one), false starts, dead time (installs, loading, waiting).
- Look at the pictures: `clipkit sheet <src> --every 4` (or `--start 120 --dur 30 --every 1`)
  prints a jpg path – Read it. Do this for every source you use.
- For cameras decide per sentence whether the speaker looks into the lens
  (1-s contact sheets of the camera at that range). Looking into camera → `cam-main`,
  looking at the laptop → `screen-main`.
- Ask the user only for real decisions (target length, which clips are tests, format).

## 3. Place cuts precisely

Whisper word timestamps are unreliable at sentence starts. Always derive cut points from audio:

```bash
clipkit energy scr4 14-40            # ascii level, 1 char = 0.1 s
clipkit gaps scr4 14-40 [--threshold -48]
clipkit say scr4 15.95-31.4 38.8-39.95           # what does each window say?
clipkit say scr4 179.1-180.95 185.0-186.6 --join # what does the joined cut sound like?
clipkit edges --clip c07                          # silence / fragments at the cut
```

Rules that matter:
- Cut inside pauses, ~0.05–0.15 s before speech starts and after it ends.
- A window must start with the intended first word: `say` of the window must not begin
  with the tail of the previous word ("page.", "like") and must not end with the start
  of the next one. Leftovers like these are the most common complaint.
- When a speaker looks away from the laptop the mic level drops – lower the gap threshold.
- Retakes can be spliced mid-sentence (`--join` to check it sounds natural).
- Remove long pauses (> ~0.4 s) inside kept passages by splitting into several clips.
- Fast-forward boring stretches with `speed` (they become silent above 2×) and add a
  `label` like "Claude building the plugin · fast-forward". Keep moments with meaningful
  sound (game music, reactions) in real time, possibly as short excerpts with `fade: 0.12`.

## 4. Write edit.json

See `~/Projects/clipkit/docs/schema.md`. Essentials per clip:
`id` (stable, never renumber existing clips), `source`, `in`, `out`, `layout`
(`full` | `screen-main` | `cam-main` | `cam-only`), `camera` (synced source) when the
layout needs one, optional `speed`, `mute`, `fade`, `label`, `captions`, `overlays`,
`music`, `why`. Edit variant clips at `variants.<name>.clips`; new clip ids via the highest
existing number + 1 (ids are unique per variant).

- Text notes on screen: `overlays: [{"text": "…", "start": s, "end": e, "position": "top"}]`
  (clip-local seconds; positions `top|middle|bottom[-left|-right]`). To span a cut, put the
  same overlay on both clips.
- Music: `variants.<name>.music: [{"file": "track.mp3", "gain": -16, "duck": -12}]`; per clip
  `"music": "duck" | "full" | "off"` (default duck for speech, full for silent/fast-forward).
  Shared material lives in `~/clipkit-library` (`music/`, credits in `music/CREDITS.md`); reference it
  as `"file": "lib:music/Chill Wave.mp3"`. Prefer tracks longer than the video (loops are hard
  cuts). Check levels after rendering: music-only passages ~4–6 dB below speech (measure with
  loudnorm on `.clipkit/work/audio_<variant>_preview.wav`). Tell the user about attribution
  requirements (CC BY → credit line in the description). You cannot create music; new tracks
  can come from incompetech.com (catalog: `https://incompetech.com/music/royalty-free/pieces.json`).
- Per-variant settings: `output` (e.g. 3840×2160 for a 4K master), `captions.enabled`,
  `style` overrides.

- Set `framing` on camera sources (normalized `main` and `pip` crop boxes); check with
  `clipkit render` + `clipkit frame preview <t>`.
- Caption fixes: project-wide regexes in `captions.replace` (word by word), or a clip's full
  corrected text in `clips[].captions.text` (timings are aligned automatically), or manual
  `captions.items` ([text, src_start, src_end]) for speech over music. `{"off": true}` hides.
- Write a short `why` for non-obvious decisions – the user sees it in the UI.

## 5. Render, check, hand over

```bash
clipkit render -m "what changed"   # preview (960x540) of the active variant; bumps its version
clipkit verify                     # fragments, long pauses, repeated words at cuts
clipkit timeline                   # clip list with positions
clipkit sheet preview --every 6    # look at the result
clipkit serve --open               # review UI, prints its URL (default port 4410; run in background)
```

Fix everything `verify` reports that is real before handing over. Then tell the user the
URL and give a short summary of the structure.

## 6. Review rounds

The user writes comments in the UI and presses "Runde abschicken", then says "weiter".

```bash
clipkit comments          # open comments of all variants, anchors resolved to clips/source times
```

Each comment belongs to a variant – apply it there (`-V <variant>`). Anchor types: `clip`,
`range` (resolved through the clips it was drawn on) and `general` (whole video).

For each comment:
1. `clipkit reply k3 -s working`
2. Make the change in edit.json (keep clip ids stable; new clips get new ids).
3. After all changes: `clipkit render -m "Runde 2: …"` and `clipkit verify`.
4. `clipkit reply k3 -s done -t "<what you changed, in German, one or two sentences>"`
   If a comment is ambiguous: `-s question -t "<Rückfrage>"` instead of guessing.

Old range anchors without `from`/`to` only carry raw times of the version they were written
on – map them via the stored clip list and the history (user trims shift later clips).

The user may also trim in the UI (history entries by "user"); respect those values, but
check them with `say` – if a trim cuts a word, say so in your reply.
Run `clipkit verify` after every round and fix real findings even if nobody asked
(leading silence, fragments) – mention it in a reply.

## 7. Final export

`clipkit render --final -m "final"` → `renders/<variant>/final_vN.mp4` (variant output
resolution, originals, HDR tone-mapped). Tell the user the path.

## Extending

New layouts: `clipkit/render/layouts.py` (`@layout`). New per-layer effects such as zooms:
`clipkit/render/effects.py` (`@effect`), used as `clips[].effects`. Keep geometry in
1920×1080 units and scale with `g.s`.
