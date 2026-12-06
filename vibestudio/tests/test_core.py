"""Unit tests: parsing, project system, keyframes, colors, media probing."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vibestudio.core.utils import (parse_time, parse_resolution, parse_color,
                                   parse_position, color_to_rgb_tuple,
                                   fmt_time, human_size, atomic_write_json)
from vibestudio.core.errors import UsageError, ProjectError, InputError
from vibestudio.core.project import Project
from vibestudio.core.media import probe, MediaError
from vibestudio.motion.keyframes import ease, eval_keyframes
from vibestudio.transitions.types import validate_transition_type
from vibestudio.rendering.stages import atempo_chain, QUALITY_SETTINGS
from vibestudio.rendering.builder import clip_timeline_duration
from vibestudio.video.subtitles import (parse_srt, write_srt, fmt_srt_time,
                                        validate_cues)


# ------------------------------------------------------------------ parsing

def test_parse_time_seconds():
    assert parse_time("5.5") == 5.5
    assert parse_time("1:23.5") == 83.5
    assert parse_time("00:01:02.5") == 62.5
    assert parse_time(7) == 7.0
    with pytest.raises(UsageError):
        parse_time("abc")
    with pytest.raises(UsageError):
        parse_time("-3")


def test_parse_resolution():
    assert parse_resolution("1080x1920") == (1080, 1920)
    assert parse_resolution("321x241") == (320, 240)  # forced even
    with pytest.raises(UsageError):
        parse_resolution("1080")
    with pytest.raises(UsageError):
        parse_resolution("axb")


def test_parse_color():
    assert parse_color("#FF0000") == "#FF0000"
    assert parse_color("ff0000") == "#FF0000"
    assert parse_color("white") == "#FFFFFF"
    with pytest.raises(UsageError):
        parse_color("notacolor")


def test_parse_position_named():
    assert parse_position("center", (100, 100), (50, 50)) == (25, 25)
    assert parse_position("top-left", (100, 100), (50, 50)) == (0, 0)
    assert parse_position("bottom-right", (100, 100), (50, 50)) == (50, 50)
    assert parse_position("40,80", (100, 100), (50, 50)) == (40, 80)
    assert parse_position("50%,50%", (100, 100), (50, 50)) == (50, 50)
    with pytest.raises(UsageError):
        parse_position("bogus", (100, 100), (50, 50))


def test_fmt_time_and_size():
    assert fmt_time(62.5).startswith("01:02.5")
    assert "KB" in human_size(2048)


# ------------------------------------------------------------------ keyframes

def test_ease_bounds():
    # elastic/back overshoot by design
    for kind in ("linear", "in", "out", "inout", "sine", "bounce", "expo_out"):
        assert 0.0 <= ease(0.0, kind) <= 1.0 + 1e-9
        assert 0.0 <= ease(1.0, kind) <= 1.0 + 1e-9
        assert 0.0 <= ease(0.5, kind) <= 1.0 + 1e-9
    for kind in ("back", "elastic"):
        assert abs(ease(0.0, kind)) < 1e-9
        assert abs(ease(1.0, kind) - 1.0) < 1e-9


def test_eval_keyframes_interpolation():
    track = [{"t": 0, "v": 0.0, "ease": "linear"},
             {"t": 10, "v": 100.0, "ease": "linear"}]
    assert eval_keyframes(track, 5.0, 0.0) == 50.0
    assert eval_keyframes(track, -5, 0.0) == 0.0      # before first
    assert eval_keyframes(track, 99, 0.0) == 100.0    # after last
    assert eval_keyframes(None, 5, 42) == 42          # no track


def test_eval_keyframes_vector():
    track = [{"t": 0, "v": [0, 0], "ease": "linear"},
             {"t": 2, "v": [10, 20], "ease": "linear"}]
    assert eval_keyframes(track, 1.0, [0, 0]) == (5.0, 10.0)


# ------------------------------------------------------------------ project

def test_project_create_validate(tmp_path):
    p = Project.create(tmp_path / "proj", "demo", (1080, 1920), 30, 10)
    assert (tmp_path / "proj" / "project.json").is_file()
    assert p.resolution == (1080, 1920)
    assert p.name == "demo"
    loaded = Project.load(tmp_path / "proj")
    assert loaded.name == "demo"


def test_project_rejects_bad_schema(tmp_path):
    p = Project.create(tmp_path / "proj", "demo", (640, 360), 30, 5)
    p.data["project"]["fps"] = -10
    with pytest.raises(ProjectError):
        p.validate()


def test_project_recovery_from_autosave(tmp_path):
    p = Project.create(tmp_path / "proj", "demo", (640, 360), 30, 5)
    p.autosave()
    # corrupt the main file
    (tmp_path / "proj" / "project.json").write_text("{invalid json!")
    p2 = Project.load(tmp_path / "proj")
    assert p2.name == "demo"  # recovered from autosave


def test_project_media_and_clips(project):
    entry = project.media_entry_or_error("video_a")
    assert entry["type"] == "video"
    with pytest.raises(ProjectError):
        project.media_entry_or_error("does_not_exist")
    t = project.ensure_track("V2")
    assert project.track("v2")["name"] == "V2"


# ------------------------------------------------------------------ media

def test_probe_video(sample_media):
    info = probe(sample_media["video_a"])
    assert info.duration == pytest.approx(4.0, abs=0.2)
    assert info.width == 320
    assert info.has_audio
    assert info.video.fps == pytest.approx(15, abs=1)


def test_probe_image(sample_media):
    info = probe(sample_media["photo"], backend="ffmpeg")
    assert info.width == 400


def test_probe_missing_file():
    with pytest.raises(MediaError):
        probe("/nonexistent/file.mp4")


def test_probe_corrupt_file(tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"\x00" * 1024)
    with pytest.raises(MediaError):
        probe(bad)


# ------------------------------------------------------------------ stages

def test_atempo_chain_full_range():
    assert atempo_chain(1.0) == []
    for speed in (0.25, 0.5, 1.5, 2.0, 3.0, 4.0):
        chain = atempo_chain(speed)
        assert all(f.startswith("atempo=") for f in chain)
        product = 1.0
        for f in chain:
            product *= float(f.split("=")[1])
        assert product == pytest.approx(speed, rel=0.001)


def test_transition_validation():
    assert validate_transition_type("fade") == "fade"
    with pytest.raises(ValueError):
        validate_transition_type("not-a-transition")


def test_quality_settings_present():
    for q in ("preview", "medium", "high", "max"):
        assert q in QUALITY_SETTINGS


def test_clip_timeline_duration():
    clip = {"in": 1.0, "out": 3.0, "speed": 2.0}
    assert clip_timeline_duration(clip) == pytest.approx(1.0)


# ------------------------------------------------------------------ subtitles

def test_srt_roundtrip():
    cues = [{"start": 0.0, "end": 1.5, "text": "Hello world"},
            {"start": 2.0, "end": 3.25, "text": "Second line"}]
    p = Path("/tmp") / "vibe_test_captions.srt"
    write_srt(cues, p)
    text = p.read_text()
    parsed = parse_srt(text)
    assert len(parsed) == 2
    assert parsed[0]["text"] == "Hello world"
    assert parsed[1]["start"] == pytest.approx(2.0)
    p.unlink(missing_ok=True)


def test_srt_time_format():
    assert fmt_srt_time(3661.5) == "01:01:01,500"


def test_validate_cues_rejects_bad():
    with pytest.raises(Exception):
        validate_cues([{"start": 5, "end": 2, "text": "x"}])


# ------------------------------------------------------------------ atomic json

def test_atomic_write_json(tmp_path):
    f = tmp_path / "data.json"
    atomic_write_json(f, {"a": 1})
    assert json.loads(f.read_text()) == {"a": 1}


# ------------------------------------------------------------------ tracking

def test_track_region_follows_synthetic_box(tmp_path):
    """A synthetic box moving linearly must be followed exactly."""
    import numpy as np
    import subprocess
    import imageio_ffmpeg
    from vibestudio.video.tracking import (track_region, parse_region,
                                           points_to_overlay_expr,
                                           save_track, load_track)

    frames = []
    for i in range(20):  # 2s @ 10fps, box moves +3px/frame in x, +1 in y
        f = np.zeros((120, 160, 3), dtype=np.uint8)
        x = 20 + 3 * i
        y = 15 + i
        f[y:y + 20, x:x + 20] = (255, 80, 30)
        frames.append(f)
    vid = tmp_path / "moving.mp4"
    proc = subprocess.Popen(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-y", "-loglevel", "error",
         "-f", "rawvideo", "-pix_fmt", "bgr24", "-s", "160x120", "-r", "10",
         "-i", "pipe:0", "-c:v", "libx264", "-preset", "ultrafast",
         "-pix_fmt", "yuv420p", str(vid)], stdin=subprocess.PIPE)
    for f in frames:
        proc.stdin.write(f[..., ::-1].tobytes())
    proc.stdin.close()
    proc.wait()

    track = track_region(vid, (20, 15, 20, 20))
    assert track["total_frames"] == 20
    assert track["lost_frames"] == 0
    last = track["points"][-1]
    assert last["x"] == 20 + 3 * 19  # 77
    assert last["y"] == 15 + 19      # 34
    exprs = points_to_overlay_expr(track["points"])
    assert "between(t," in exprs["x_expr"] and "gte(t," in exprs["x_expr"]
    saved = save_track(track, tmp_path / "t.json", force=True)
    assert load_track(saved)["points"][0]["x"] == 20


def test_track_region_rejects_bad_region(tmp_path):
    from vibestudio.video.tracking import track_region, parse_region
    with pytest.raises(Exception):
        parse_region("not,a,region")
    with pytest.raises(Exception):
        parse_region("10,10,0,50")  # zero width


# ------------------------------------------------------------------ curves

def test_curves_filter_builds_valid_ffmpeg_expr():
    from vibestudio.video.color import curves_filter
    f = curves_filter([[0, 0], [128, 110], [255, 255]])
    assert f.startswith("curves=")
    assert "0.5020/0.4314" in f


def test_curves_filter_rejects_bad_points():
    from vibestudio.video.color import curves_filter
    with pytest.raises(Exception):
        curves_filter([[0, 0]])  # single point
    with pytest.raises(Exception):
        curves_filter("nope")


def test_image_curves_darkens_midtones():
    from vibestudio.image.document import apply_adjustments
    from PIL import Image
    import numpy as np
    img = Image.new("RGB", (8, 8), (128, 128, 128))
    out = apply_adjustments(img, {"curves": [[0, 0], [128, 100], [255, 255]]})
    assert np.asarray(out)[4, 4][0] == 100
