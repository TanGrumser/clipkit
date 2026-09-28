from clipkit import comments as cm
from clipkit.captions import align_text, apply_replacements, chunk
from clipkit.project import Project, map_time, resolve, timeline, upgrade, validate
from clipkit.render.audio import clip_music_level

EDIT = {
    "output": {"fps": 30},
    "sources": {
        "scr": {"kind": "screen", "sync": {"group": "scr", "offset": 0}},
        "cam": {"kind": "camera", "sync": {"group": "scr", "offset": 5.157}},
        "other": {"kind": "screen"},
    },
    "clips": [
        {"id": "c01", "source": "scr", "in": 10.0, "out": 12.5, "layout": "screen-main", "camera": "cam"},
        {"id": "c02", "source": "scr", "in": 20.0, "out": 50.0, "speed": 5, "layout": "full"},
    ],
}


def test_map_time_follows_sync_offsets():
    # cam time = scr time - 5.157 (camera started 5.157 s after the screen recording)
    assert abs(map_time(EDIT, "scr", 10.0, "cam") - 4.843) < 1e-9
    assert abs(map_time(EDIT, "cam", 4.843, "scr") - 10.0) < 1e-9


def test_timeline_is_frame_exact_and_respects_speed():
    tl = timeline(EDIT)
    assert tl[0]["frames"] == 75 and tl[1]["frames"] == 180
    assert tl[1]["start"] == tl[0]["end"] == 2.5


def test_validate_reports_unsynced_camera():
    bad = {**EDIT, "clips": [{"id": "c01", "source": "other", "in": 0, "out": 1, "camera": "cam"}]}
    assert any("not synced" in e for e in validate(bad))
    assert validate(EDIT) == []


def test_align_text_keeps_timings_and_fixes_words():
    words = [["we", 0.0, 0.2], ["as", 0.2, 0.4], ["a", 0.4, 0.5], ["cube", 0.5, 0.8], ["me", 0.8, 1.0],
             ["posted.", 1.0, 1.4]]
    out = align_text(words, "we as acubemy posted.")
    assert [w[0] for w in out] == ["we", "as", "acubemy", "posted."]
    assert out[0][1] == 0.0 and out[-1][2] == 1.4
    assert 0.4 <= out[2][1] < out[2][2] <= 1.0


def test_replacements_and_chunking():
    words = apply_replacements([["Akubami", 0, 0.5], ["rocks.", 0.5, 1.0], ["Next", 2.0, 2.3]],
                               {r"(?i)^akubami$": "acubemy"})
    ev = chunk(words, max_chars=26)
    assert ev[0][2] == "acubemy rocks" and ev[1][2] == "Next"


def test_comment_round_flow():
    data = {"round": 1, "comments": []}
    cm.add(data, "zu lang", {"type": "clip", "clip": "c01", "at": 1}, "main")
    n, ids = cm.submit_round(data)
    assert n == 1 and ids == ["k1"] and data["round"] == 2
    cm.reply(data, "k1", "gekürzt", "done", version=4)
    c = data["comments"][0]
    assert c["status"] == "done" and c["replies"][0]["version"] == 4


def test_general_comment_anchor():
    assert "general" in cm.describe_anchor(EDIT, {"type": "general"})


def test_upgrade_and_resolve_variants():
    raw = upgrade({"title": "t", "sources": EDIT["sources"], "output": {"fps": 30, "width": 1920, "height": 1080},
                   "clips": EDIT["clips"], "version": 4, "captions": {"enabled": True}})
    assert raw["active"] == "main" and raw["variants"]["main"]["version"] == 4
    raw["variants"]["main"]["captions"] = {"enabled": False}
    r = resolve(raw, "main")
    assert r["captions"]["enabled"] is False and r["clips"] is raw["variants"]["main"]["clips"]


def test_fork_and_versions(tmp_path):
    p = Project(tmp_path)
    raw = upgrade({"title": "t", "sources": EDIT["sources"], "output": {"fps": 30, "width": 1920, "height": 1080},
                   "clips": [dict(c) for c in EDIT["clips"]]})
    p.save_raw(raw, note="init")
    p.fork(raw, "main", "youtube")
    raw = p.load_raw()
    raw["variants"]["youtube"]["clips"].pop(0)
    bumped = p.save_raw(raw, note="drop intro")
    assert bumped == {"youtube": 2}
    assert len(p.load("main")["clips"]) == 2 and len(p.load("youtube")["clips"]) == 1
    assert p.save_raw(p.load_raw()) == {}


def test_music_levels():
    assert clip_music_level({"mute": True}) == "full"
    assert clip_music_level({"speed": 5}) == "full"
    assert clip_music_level({}) == "duck"
    assert clip_music_level({"music": "off"}) == "off"
