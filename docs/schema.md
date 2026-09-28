# edit.json

```jsonc
{
  "schema": 1,
  "version": 7,                     // bumped by clipkit on every change (don't edit)
  "title": "Reddit – Games & Plugins",
  "output": { "width": 1920, "height": 1080, "fps": 30 },
  "style": { },                     // overrides of the defaults in clipkit/project.py (DEFAULT_STYLE)
  "captions": {
    "enabled": true,
    "replace": { "(?i)^cubeme(\\W*)$": "acubemy\\1" },   // regex per word
    "prompt": "acubemy, Claude, SDK"                      // vocabulary hint for whisper
  },
  "sources": {
    "scr4": { "path": "Screen Recording ….mov", "kind": "screen",
              "sync": { "group": "scr4", "offset": 0 }, "meta": { … } },
    "cam2": { "path": "IMG_5965.MOV", "kind": "camera",
              "sync": { "group": "scr4", "offset": 5.157, "confidence": 12.3, "drift": 0.002 },
              "framing": { "main": [0.1667, 0, 0.833, 0.833], "pip": [0.278, 0.296, 0.583, 0.583] },
              "meta": { "hdr": true, … } }
  },
  "clips": [
    { "id": "c12", "source": "scr4", "in": 128.4, "out": 131.95,
      "layout": "cam-main", "camera": "cam2",
      "speed": 1, "mute": false, "fade": 0.02, "gain": 0,
      "label": null,
      "captions": { "text": "…corrected text…" },   // or {"off": true} or {"items": [[text, a, b]]}
      "effects": [],                                 // [{"type": "...", "on": "source"|"camera", ...}]
      "text": "optional summary shown in the UI",
      "why": "Blick in die Kamera" }
  ]
}
```

## Time

- `in` / `out` are seconds in the clip's `source`. Clip duration on the timeline is
  `(out - in) / speed`, rounded to whole frames.
- Sync: `group_time = source_time + sync.offset`. Sources in the same group are synced;
  a camera frame for source time `t` is at `t + source.offset - camera.offset`.

## Layouts

| layout | picture |
|---|---|
| `full` (`screen-only`) | the source alone; cameras fill the frame via `framing.main`, screens are letterboxed |
| `screen-main` | source full, camera picture-in-picture bottom right (`framing.pip`) |
| `cam-main` | camera full (`framing.main`), source as picture-in-picture |
| `cam-only` | camera only, audio from the source |

`framing` boxes are normalized `[x, y, w, h]`; they are adjusted to the target aspect
ratio around their centre.

## Audio

Each clip contributes its source's audio (`audio_source` overrides), with `fade` in/out
(default 0.02 s). `mute: true` or `speed > 2` gives silence; `speed <= 2` uses atempo.
The whole track then runs through `style.audio.chain` (denoise, compression, −16 LUFS).

## comments.json

```jsonc
{ "round": 3, "comments": [
  { "id": "k4", "author": "user", "text": "…", "status": "open", "round": 2,
    "anchor": { "type": "clip", "clip": "c12", "at": 1.2 },
    // or { "type": "range", "start": 62.0, "end": 80.5, "clips": ["c10","c11"], "version": 7 }
    "replies": [ { "author": "claude", "text": "…", "version": 8 } ] } ] }
```

Status flow: `draft` (UI, not sent) → `open` (sent with a round) → `working` → `done` |
`question` | `wontfix`. A user reply to a done/question comment turns it back into a draft.
