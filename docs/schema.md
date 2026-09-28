# edit.json

```jsonc
{
  "schema": 2,
  "title": "Reddit – Games & Plugins",
  "active": "youtube",                 // default variant for the CLI and the UI
  "style": { },                        // shared overrides of DEFAULT_STYLE (clipkit/project.py)
  "captions": {                        // shared caption defaults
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
  "variants": {
    "youtube": {
      "version": 4,                    // bumped by clipkit on every change (don't edit)
      "forked_from": { "variant": "reddit", "version": 21 },
      "output": { "width": 3840, "height": 2160, "fps": 30 },
      "captions": { "enabled": false },          // overrides the shared captions
      "style": { },                              // overrides the shared style
      "music": [ { "file": "track.mp3", "gain": -16, "duck": -12, "ramp": 0.4,
                   "fade_in": 1.0, "fade_out": 2.0, "start": 0 } ],
      "clips": [
        { "id": "c12", "source": "scr4", "in": 128.4, "out": 131.95,
          "layout": "cam-main", "camera": "cam2",
          "speed": 1, "mute": false, "fade": 0.02, "gain": 0,
          "music": "duck",                               // duck | full | off
          "label": null,
          "captions": { "text": "…corrected text…" },   // or {"off": true} or {"items": [[text, a, b]]}
          "overlays": [ { "text": "Only available in the browser", "start": 0, "end": 3, "position": "top" } ],
          "effects": [],                                 // [{"type": "...", "on": "source"|"camera", ...}]
          "text": "optional summary shown in the UI",
          "why": "Blick in die Kamera" }
      ]
    }
  }
}
```

Variants are independent timelines sharing the sources. `clipkit fork NAME` duplicates the
active one; the UI can switch between them and duplicate as well. A file with the old
single-timeline layout (schema 1) is upgraded on load into a variant called `main`.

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
The voice track runs through `style.audio.voice` (denoise, compression). Music tracks are
looped, shaped by a per-clip level envelope (`duck` = `duck` dB, `full`, `off`, ramps of
`ramp` s) and mixed in; the mix runs through `style.audio.master` (−16 LUFS).

## comments.json

```jsonc
{ "round": 3, "comments": [
  { "id": "k4", "author": "user", "text": "…", "status": "open", "round": 2,
    "variant": "youtube",
    "anchor": { "type": "clip", "clip": "c12", "at": 1.2 },
    // or { "type": "range", "start": 62.0, "end": 80.5, "clips": ["c10","c11"], "version": 7,
    //      "from": {"clip": "c10", "at": 2.1}, "to": {"clip": "c11", "at": 4.0} }
    // or { "type": "general" }
    "replies": [ { "author": "claude", "text": "…", "version": 8 } ] } ] }
```

Status flow: `draft` (UI, not sent) → `open` (sent with a round) → `working` → `done` |
`question` | `wontfix`. A user reply to a done/question comment turns it back into a draft.
