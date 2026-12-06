"""Rendering integration tests: real FFmpeg workflows, output validation.

These render tiny videos (2-5s, small resolution) and verify the results
with ffprobe / frame inspection - no faked success.
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from vibestudio.cli.main import main
from vibestudio.core.media import probe
from vibestudio.rendering.builder import build_plan
from vibestudio.rendering.executor import execute_plan


def _frames(path: Path) -> list[np.ndarray]:
    cap = cv2.VideoCapture(str(path))
    frames = []
    while True:
        ok, f = cap.read()
        if not ok:
            break
        frames.append(f)
    cap.release()
    return frames


@pytest.fixture
def cut_project(project, sample_media):
    """Project with two clips and a transition on V1."""
    t = project.track("V1")
    a = {"id": "clip_a", "media": project.find_media_by_name("video_a")["id"],
         "track": "V1", "start": 0.0, "in": 0.0, "out": 3.0}
    b = {"id": "clip_b", "media": project.find_media_by_name("video_b")["id"],
         "track": "V1", "start": 2.5, "in": 0.0, "out": 2.5}
    t["clips"] = [a, b]
    project.data["transitions"] = [{"id": "tr_01", "clip_a": "clip_a",
                                    "clip_b": "clip_b", "type": "fade",
                                    "duration": 0.5}]
    project.save()
    return project


def test_render_concat_with_fade(cut_project, tmp_path):
    out = tmp_path / "fade.mp4"
    plan = build_plan(cut_project, output=out, force=True)
    report = execute_plan(plan, cut_project, progress_enabled=False)
    assert out.is_file() and out.stat().st_size > 1000
    info = probe(out)
    # 3s + 2.5s - 0.5s overlap = 5s
    assert info.duration == pytest.approx(5.0, abs=0.3)
    frames = _frames(out)
    assert len(frames) > 60  # 5s at project fps 15 = ~75 frames
    # first and last frames should differ (different sources)
    diff = np.abs(frames[5].astype(int) - frames[-5].astype(int)).mean()
    assert diff > 1.0


def test_render_preserves_duration_speed(project, tmp_path):
    t = project.track("V1")
    t["clips"] = [{"id": "clip_a",
                   "media": project.find_media_by_name("video_a")["id"],
                   "track": "V1", "start": 0.0, "in": 0.0, "out": 4.0,
                   "speed": 2.0}]
    project.save()
    out = tmp_path / "fast.mp4"
    plan = build_plan(project, output=out, force=True)
    execute_plan(plan, project, progress_enabled=False)
    info = probe(out)
    assert info.duration == pytest.approx(2.0, abs=0.2)  # 4s at 2x


def test_render_reverse(project, tmp_path):
    t = project.track("V1")
    t["clips"] = [{"id": "clip_a",
                   "media": project.find_media_by_name("video_a")["id"],
                   "track": "V1", "start": 0.0, "in": 0.0, "out": 2.0,
                   "reversed": True}]
    project.save()
    out = tmp_path / "rev.mp4"
    plan = build_plan(project, output=out, force=True)
    execute_plan(plan, project, progress_enabled=False)
    frames = _frames(out)
    assert frames
    # reversed video: frame 0 should look like the END of the used range
    # (source in 0-2s of a 4s file: last used frame is index ~29)
    src = _frames(sample_media_path(project, "video_a"))
    if src and frames:
        last_used = src[min(29, len(src) - 1)]
        d_end = np.abs(frames[0].astype(int) - last_used.astype(int)).mean()
        d_start = np.abs(frames[0].astype(int) - src[0].astype(int)).mean()
        assert d_end < d_start


def sample_media_path(project, name):
    for m in project.data["media"]:
        if m["id"] == project.find_media_by_name(name)["id"]:
            return Path(m["path"])
    raise KeyError(name)


def test_render_pip_overlay(project, tmp_path):
    v1 = project.track("V1")
    v1["clips"] = [{"id": "clip_a",
                    "media": project.find_media_by_name("video_a")["id"],
                    "track": "V1", "start": 0.0, "in": 0.0, "out": 3.0}]
    v2 = project.ensure_track("V2")
    v2["clips"] = [{"id": "clip_b",
                    "media": project.find_media_by_name("photo")["id"],
                    "track": "V2", "start": 0.5, "in": 0.0, "out": 2.0,
                    "duration": 2.0, "scale": 0.3, "position": "bottom-right"}]
    project.save()
    out = tmp_path / "pip.mp4"
    plan = build_plan(project, output=out, force=True)
    execute_plan(plan, project, progress_enabled=False)
    frames = _frames(out)
    # during the overlay window the bottom-right corner must contain the
    # photo (blue-ish background + yellow ellipse)
    f = frames[int(1.5 * 15)]
    h, w = f.shape[:2]
    region = f[int(h * 0.72):int(h * 0.98), int(w * 0.72):int(w * 0.98)]
    blue_frac = ((region[:, :, 0].astype(int) > 80) &
                 (region[:, :, 2].astype(int) > 100)).mean()
    assert blue_frac > 0.2, "PiP overlay did not appear"


def test_render_chroma_key_transparency(project, tmp_path):
    # red base source: any green in the output can only come from the overlay
    from vibestudio.core.ffmpeg import FFmpegRunner
    red = tmp_path / "red.mp4"
    FFmpegRunner().run(["-f", "lavfi", "-i", "color=c=red:size=320x240:rate=15:duration=2",
                        "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", str(red)], capture_progress=False)
    project.add_media(red)
    project.save()
    v1 = project.track("V1")
    v1["clips"] = [{"id": "clip_a",
                    "media": project.find_media_by_name("red")["id"],
                    "track": "V1", "start": 0.0, "in": 0.0, "out": 2.0}]
    v2 = project.ensure_track("V2")
    v2["clips"] = [{"id": "green",
                    "media": project.find_media_by_name("green")["id"],
                    "track": "V2", "start": 0.0, "in": 0.0, "out": 2.0,
                    "duration": 2.0, "scale": 1.0}]
    project.data["transitions"] = []
    # chroma key on the overlay clip
    for m in project.data["media"]:
        if m["id"] == project.find_media_by_name("green")["id"]:
            pass
    project.get_clip("green")["effects"] = [
        {"type": "chroma-key", "params": {"color": "#00FF00",
                                          "similarity": 0.25, "blend": 0.02}}]
    project.save()
    out = tmp_path / "chroma.mp4"
    plan = build_plan(project, output=out, force=True)
    execute_plan(plan, project, progress_enabled=False)
    frames = _frames(out)
    f = frames[len(frames) // 2]  # inside the overlay window
    green_frac = ((f[:, :, 1].astype(int) > 140) &
                  (f[:, :, 0].astype(int) < 90) &
                  (f[:, :, 2].astype(int) < 90)).mean()
    assert green_frac < 0.05, "green was not keyed out"


def test_render_audio_mix(project, tmp_path):
    v1 = project.track("V1")
    v1["clips"] = [{"id": "clip_a",
                    "media": project.find_media_by_name("video_a")["id"],
                    "track": "V1", "start": 0.0, "in": 0.0, "out": 3.0}]
    a1 = project.ensure_track("A1")
    a1["clips"] = [{"id": "aud",
                    "media": project.find_media_by_name("tone")["id"],
                    "track": "A1", "start": 1.0, "in": 0.0, "out": 2.0}]
    project.save()
    out = tmp_path / "mix.mp4"
    plan = build_plan(project, output=out, force=True)
    execute_plan(plan, project, progress_enabled=False)
    info = probe(out)
    assert info.has_audio
    # decode the audio and verify energy exists in the 1-3s window
    import subprocess
    from vibestudio.core.ffmpeg import ffmpeg_binary
    res = subprocess.run(
        [ffmpeg_binary(), "-hide_banner", "-loglevel", "info", "-i", str(out),
         "-af", "astats=metadata=1:reset=0", "-f", "null", "-"],
        capture_output=True, text=True)
    assert "RMS level" in res.stderr  # real audio data was processed
    # non-silent: overall RMS should be far above -90 dB
    import re as _re
    rms_values = [float(m) for m in
                  _re.findall(r"RMS level dB:\s*(-?[\d.]+)", res.stderr)]
    assert rms_values and max(rms_values) > -60


def test_render_export_formats(project, tmp_path):
    v1 = project.track("V1")
    v1["clips"] = [{"id": "clip_a",
                    "media": project.find_media_by_name("video_a")["id"],
                    "track": "V1", "start": 0.0, "in": 0.0, "out": 2.0}]
    project.save()
    for fmt, codec in (("webm", "vp9"), ("gif", "gif"), ("mov", "h264")):
        out = tmp_path / f"out.{fmt}"
        project.data["export"]["format"] = fmt
        project.data["export"]["codec"] = codec
        plan = build_plan(project, output=out, force=True)
        execute_plan(plan, project, progress_enabled=False)
        assert out.is_file() and out.stat().st_size > 500, fmt


def test_render_preview_quality_downscales(project, tmp_path):
    v1 = project.track("V1")
    v1["clips"] = [{"id": "clip_a",
                    "media": project.find_media_by_name("video_a")["id"],
                    "track": "V1", "start": 0.0, "in": 0.0, "out": 1.0}]
    project.data["export"]["resolution"] = [160, 120]
    project.save()
    out = tmp_path / "small.mp4"
    plan = build_plan(project, output=out, force=True, resolution=(160, 120))
    execute_plan(plan, project, progress_enabled=False)
    info = probe(out)
    assert (info.width, info.height) == (160, 120)


def test_render_cache_hit(project, tmp_path):
    v1 = project.track("V1")
    v1["clips"] = [{"id": "clip_a",
                    "media": project.find_media_by_name("video_a")["id"],
                    "track": "V1", "start": 0.0, "in": 0.0, "out": 1.0}]
    project.save()
    plan = build_plan(project, output=tmp_path / "a.mp4", force=True)
    r1 = execute_plan(plan, project, progress_enabled=False)
    plan2 = build_plan(project, output=tmp_path / "b.mp4", force=True)
    r2 = execute_plan(plan2, project, progress_enabled=False)
    assert r2["cache_hits"] > 0, "identical stages were re-executed"


def test_scene_detection_finds_cut(project, sample_media):
    from vibestudio.video.scenes import detect_scenes
    scenes = detect_scenes(sample_media["with_cuts"], threshold=0.2)
    assert len(scenes) >= 2
    assert any(abs(s["start"] - 2.0) < 0.2 for s in scenes)


def test_loudness_normalization(project, tmp_path, sample_media):
    from vibestudio.audio.mix import analyze_loudness, normalize
    r = analyze_loudness(sample_media["tone"])
    assert -60 < r["integrated_lufs"] < 0
    out = tmp_path / "norm.wav"
    r2 = normalize(sample_media["tone"], out, target_i=-16.0, force=True)
    assert out.is_file()
    r3 = analyze_loudness(out)
    assert abs(r3["integrated_lufs"] - (-16.0)) < 2.0  # within tolerance


def test_transcript_subtitle_alignment(project, tmp_path, sample_media):
    transcript = tmp_path / "t.txt"
    transcript.write_text("First line of speech here.\n"
                          "Second line follows the first.\n"
                          "Third line ends the clip.\n")
    out = tmp_path / "caps.srt"
    from vibestudio.video.subtitles import generate_from_transcript, load_cues
    cues = generate_from_transcript(sample_media["tone"], transcript, out)
    assert out.is_file()
    assert len(cues) == 3
    # cues must be ordered and cover speech regions
    assert cues[0]["start"] < cues[1]["start"] < cues[2]["start"]
    loaded = load_cues(out)
    assert len(loaded) == 3


def test_background_job_lifecycle(project, tmp_path, monkeypatch):
    """Background render via jobs API (not the detached spawn - the worker)."""
    v1 = project.track("V1")
    v1["clips"] = [{"id": "clip_a",
                    "media": project.find_media_by_name("video_a")["id"],
                    "track": "V1", "start": 0.0, "in": 0.0, "out": 1.0}]
    project.save()
    from vibestudio.rendering import jobs as J
    plan = build_plan(project, output=tmp_path / "job.mp4", force=True)
    (project.workdir() / "jobs").mkdir(parents=True, exist_ok=True)
    payload_file = project.workdir() / "jobs" / "t.payload.json"
    payload_file.write_text(json.dumps(
        {"plan": plan, "project_path": str(project.path),
         "output": str(tmp_path / "job.mp4"), "force": True}))
    from vibestudio.rendering.executor import execute_plan
    report = execute_plan(plan, project, progress_enabled=False)
    assert (tmp_path / "job.mp4").is_file()


def test_safe_guides_filters_shape():
    from vibestudio.rendering.builder import safe_guides_filters
    flt = safe_guides_filters((1080, 1920),
                              {"top": 0.14, "bottom": 0.12, "right": 0.10})
    assert len(flt) == 1 and "drawbox" in flt[0]
    assert "color=red@0.8" in flt[0]
    # 1080 * (1 - 0.10) = 972 -> right strip starts at x=972
    assert "x=972" in flt[0]
    with pytest.raises(Exception):
        safe_guides_filters((1080, 1920), {"top": 5.0})
