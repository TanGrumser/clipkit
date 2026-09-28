# clipkit

Video editing where Claude does the cutting and you review.

Drop recordings into a folder, ask Claude Code to cut them. Claude analyses the material
(transcripts, audio sync, contact sheets), writes the timeline to `edit.json` and renders a
preview. You watch it in a minimal web UI, leave comments on clips or time ranges, nudge
cut points, and send the round back. Claude works through the comments and renders the
next version.

```
recordings/ ──▶ clipkit init / ingest / sync / transcribe
                      │
                 Claude edits edit.json ◀────────────┐
                      │                               │
                 clipkit render ──▶ preview.mp4       │ comments.json
                      │                               │
                 clipkit serve ──▶ review UI ─────────┘
```

## Setup

Requires macOS (HDR tone-mapping uses VideoToolbox), `brew install ffmpeg whisper-cpp`, Python ≥ 3.11.

```bash
git clone git@github.com:TanGrumser/clipkit.git ~/Projects/clipkit
cd ~/Projects/clipkit
python3 -m venv .venv && .venv/bin/pip install -e .
ln -sf ~/Projects/clipkit/.venv/bin/clipkit ~/.local/bin/clipkit
ln -sf ~/Projects/clipkit/skill/clipkit ~/.claude/skills/clipkit   # Claude Code skill
```

Whisper models (~1.6 GB) are downloaded to `~/.cache/clipkit/models` on first use.

## Project folder

```
My Video/
├── *.mov                 your recordings (never modified)
├── edit.json             the timeline – single source of truth
├── comments.json         review comments and Claude's replies
├── history.json          version log per variant (shown in the UI)
├── renders/<variant>/    preview.mp4, timeline.json, final_vN.mp4
└── .clipkit/             caches: proxies, audio, transcripts, segments
```

`edit.json` contains one or more **variants** – independent timelines over the same
sources (e.g. `reddit` and `youtube`, or `v2` before a bigger change). They replace
version control: duplicate a variant in the UI or with `clipkit fork NAME`, switch in the UI.

## Commands

| | |
|---|---|
| `clipkit init` | scan media, create `edit.json` |
| `clipkit ingest` | extract audio, build 720p SDR proxies |
| `clipkit sync` | align cameras to screen recordings by audio |
| `clipkit transcribe --print` | transcripts |
| `clipkit sheet SRC` / `frame SRC T` | look at footage |
| `clipkit energy/gaps/say/edges` | find and verify cut points |
| `clipkit variants` / `fork NAME` / `use NAME` | list, duplicate, activate variants (`-V NAME` for any command) |
| `clipkit render [-m note] [--final]` | render (per-clip cache, only changed clips re-render) |
| `clipkit verify` | fragments, long pauses and repeated words at cuts |
| `clipkit serve --open` | review UI (prints the URL, default port 4410) |
| `clipkit comments` / `reply` | work through review rounds |

Timeline format: [docs/schema.md](docs/schema.md). Workflow for Claude: [skill/clipkit/SKILL.md](skill/clipkit/SKILL.md).

## Extending

- Layouts (how sources are arranged): `clipkit/render/layouts.py`, `@layout("name")`.
- Per-layer effects (e.g. zooms): `clipkit/render/effects.py`, `@effect("name")`,
  referenced from `clips[].effects`.
- Styles (captions, picture-in-picture, audio chain): `DEFAULT_STYLE` in
  `clipkit/project.py`, overridable per project via `edit.json → style`.
