"""CLI integration tests: init/import/timeline/effects/plan/export/agent."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from vibestudio.cli.main import main
from vibestudio.core.media import probe
from vibestudio.rendering.builder import build_plan


@pytest.fixture
def cli_project(tmp_path, sample_media, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert main(["init", "demo", "--resolution", "320x240", "--fps", "15"]) == 0
    monkeypatch.chdir(tmp_path / "demo")
    for m in ("video_a", "video_b", "green", "photo", "product", "tone"):
        assert main(["import", str(sample_media[m])]) == 0
    return tmp_path / "demo"


def test_doctor(tmp_path, capsys):
    assert main(["doctor"]) == 0


def test_project_info(cli_project, capsys):
    assert main(["project", "info"]) == 0
    out = capsys.readouterr().out
    assert "demo" in out


def test_project_info_json(cli_project, capsys):
    assert main(["--json", "project", "info", "--media", "--clips"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["media_count"] == 6
    assert data["name"] == "demo"


def test_import_duplicate_rejected(cli_project, sample_media, capsys):
    rc = main(["import", str(sample_media["video_a"])])
    assert rc != 0


def test_import_corrupt_file_rejected(cli_project, tmp_path):
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"\x11" * 512)
    assert main(["import", str(bad)]) != 0


def test_timeline_add_and_overlap(cli_project):
    assert main(["timeline", "add", "video_a", "--track", "V1", "--start", "0"]) == 0
    # overlapping add must fail
    assert main(["timeline", "add", "video_b", "--track", "V1",
                 "--start", "1"]) != 0
    # another track is fine
    assert main(["timeline", "add", "video_b", "--track", "V2",
                 "--start", "0"]) == 0


def test_timeline_cut_and_trim(cli_project):
    main(["timeline", "add", "video_a", "--track", "V1", "--start", "0"])
    assert main(["timeline", "cut", "--track", "V1", "--time", "2"]) == 0
    assert main(["timeline", "trim", "clip_02", "--end", "3.0"]) == 0
    assert main(["timeline", "retime", "clip_01", "--speed", "0.5"]) == 0


def test_timeline_image_requires_duration(cli_project):
    assert main(["timeline", "add", "photo", "--track", "V1"]) != 0
    assert main(["timeline", "add", "photo", "--track", "V1",
                 "--duration", "2"]) == 0


def test_transition_requires_overlap(cli_project):
    main(["timeline", "add", "video_a", "--track", "V1", "--start", "0"])
    main(["timeline", "add", "video_b", "--track", "V1", "--start", "4"])
    rc = main(["video", "transition", "clip_01", "clip_02", "--type", "fade",
               "--duration", "0.5"])
    assert rc == 0  # adjacent clips are auto-shifted
    data = json.loads(Path(cli_project / "project.json").read_text())
    assert len(data["transitions"]) == 1
    assert data["transitions"][0]["type"] == "fade"
    # clip_b was shifted to 3.5
    clips = data["tracks"]["video"][0]["clips"]
    assert clips[1]["start"] == pytest.approx(3.5)


def test_color_grade_validation(cli_project):
    assert main(["video", "color-grade", "--preset", "cinematic",
                 "--timeline"]) == 0
    assert main(["video", "color-grade", "--preset", "nope",
                 "--timeline"]) != 0
    assert main(["video", "adjust", "--clip", "nope",
                 "--brightness", "0.1"]) != 0


def test_chroma_key(cli_project):
    main(["timeline", "add", "green", "--track", "V1", "--start", "0"])
    assert main(["video", "chroma-key", "clip_01", "--color",
                 "00FF00", "--similarity", "0.3"]) == 0


def test_speed_bounds(cli_project):
    main(["timeline", "add", "video_a", "--track", "V1", "--start", "0"])
    assert main(["video", "speed", "clip_01", "--factor", "10"]) != 0
    assert main(["video", "speed", "clip_01", "--factor", "0.5"]) == 0


def test_audio_volume_and_fades(cli_project):
    main(["timeline", "add", "video_a", "--track", "V1", "--start", "0"])
    assert main(["audio", "volume", "clip_01", "--volume", "0.5",
                 "--fade-in", "0.5", "--fade-out", "1.0"]) == 0


def test_plan_empty_timeline_fails(cli_project):
    assert main(["plan"]) != 0


def test_plan_with_clips(cli_project, capsys):
    main(["timeline", "add", "video_a", "--track", "V1", "--start", "0"])
    main(["timeline", "add", "photo", "--track", "V2", "--start", "1",
          "--duration", "1", "--scale", "0.4", "--position", "top-right"])
    assert main(["plan"]) == 0
    out = capsys.readouterr().out
    assert "clip_video" in out
    assert "compose" in out
    assert "export" in out


def test_subtitles_import_and_burn(cli_project):
    srt = cli_project.parent / "caps.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello\n\n"
                   "2\n00:00:01,000 --> 00:00:02,000\nWorld\n")
    assert main(["video", "subtitles", "import", str(srt), "--burn-in"]) == 0
    assert main(["video", "subtitles", "style", "--font-size", "14"]) == 0


def test_agent_dry_run(cli_project, capsys):
    rc = main(["agent", "create a 8 second vertical reel about coding",
               "--dry-run", "--no-ollama"])
    assert rc == 0
    out = capsys.readouterr().out
    assert "inventory media" in out


def test_motion_text_create_and_render(cli_project):
    comp = cli_project / "assets" / "title.json"
    out = cli_project / "assets" / "title.mp4"
    assert main(["motion", "text", "create", str(comp), "--text", "HI",
                 "--resolution", "320x240", "--fps", "15", "--duration", "1.5",
                 "--font-size", "40", "--force"]) == 0
    assert main(["motion", "render", str(comp), "--output", str(out),
                 "--force"]) == 0
    info = probe(out)
    assert info.duration == pytest.approx(1.5, abs=0.3)


def test_motion_keyframes(cli_project):
    comp = cli_project / "kf.json"
    main(["motion", "comp", "create", str(comp), "--resolution", "320x240",
          "--fps", "15", "--duration", "2", "--force"])
    assert main(["motion", "comp", "add-layer", str(comp), "--type", "text",
                 "--name", "t1", "--spec",
                 '{"text": {"text": "MOVE", "font_size": 30}, "position": "center"}']) == 0
    assert main(["motion", "keyframe", str(comp), "--layer", "t1",
                 "--property", "position", "0=20,120:linear", "2=300,120:out"]) == 0
    # invalid easing rejected
    assert main(["motion", "keyframe", str(comp), "--layer", "t1",
                 "--property", "scale", "0=1:warp", "1=2"]) != 0


def test_image_adjust_and_composite(cli_project, sample_media, tmp_path):
    out = tmp_path / "adj.png"
    assert main(["image", "adjust", str(sample_media["photo"]),
                 "--output", str(out), "--contrast", "1.2", "--force"]) == 0
    assert out.is_file()


def test_image_remove_background(cli_project, sample_media, tmp_path):
    out = tmp_path / "cut.png"
    assert main(["image", "remove-background", str(sample_media["product"]),
                 "--output", str(out), "--model", "edge", "--force"]) == 0
    from PIL import Image
    img = Image.open(out)
    assert img.mode == "RGBA"
    alpha = img.getchannel("A")
    # white background must be removed, red square kept
    assert alpha.getpixel((5, 5)) == 0
    assert alpha.getpixel((150, 150)) > 200


def test_image_thumbnail(cli_project, sample_media, tmp_path):
    out = tmp_path / "thumb.png"
    assert main(["image", "thumbnail", str(sample_media["photo"]),
                 "--output", str(out), "--preset", "reel", "--title", "T",
                 "--force"]) == 0
    img = probe(out)
    assert (img.width, img.height) == (1080, 1920)


def test_image_batch(cli_project, sample_media, tmp_path):
    outdir = tmp_path / "batched"
    assert main(["image", "batch", str(sample_media["photo"]),
                 str(sample_media["product"]), "--output-dir", str(outdir),
                 "--spec", '{"resize": [100, 100]}', "--force"]) == 0
    assert len(list(outdir.glob("*.png"))) == 2


def test_overwrite_protection(cli_project, sample_media, tmp_path):
    out = tmp_path / "exists.png"
    out.write_text("user data")
    assert main(["image", "adjust", str(sample_media["photo"]),
                 "--output", str(out)]) != 0
    assert out.read_text() == "user data"  # untouched
    assert main(["image", "adjust", str(sample_media["photo"]),
                 "--output", str(out), "--force"]) == 0
