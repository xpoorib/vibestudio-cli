"""Tests for the six additional engines: VibeSound, VibeVector, VibeLight,
VibeLayout, VibeEncode, VibeBridge. Every render/encode is validated by
probing the produced file."""

import json
from pathlib import Path

import pytest


# ------------------------------------------------------------------ VibeSound

@pytest.fixture()
def tone(tmp_path):
    from vibestudio.sound.dsp import generate
    out = generate(tmp_path / "tone.wav", kind="tone", freq=440.0, duration=2.0)
    return out


def test_generate_tone_is_real_audio(tmp_path):
    from vibestudio.core.media import probe
    from vibestudio.sound.dsp import generate
    out = generate(tmp_path / "a.wav", kind="tone", freq=440.0, duration=1.5)
    info = probe(out)
    assert info.audio is not None
    assert abs(info.duration - 1.5) < 0.1


def test_generate_noise_and_silence(tmp_path):
    from vibestudio.core.media import probe
    from vibestudio.sound.dsp import generate
    noise = generate(tmp_path / "n.wav", kind="noise", duration=1.0)
    sil = generate(tmp_path / "s.wav", kind="silence", duration=1.0)
    assert probe(noise).audio and probe(sil).audio


def test_generate_rejects_bad_params(tmp_path):
    from vibestudio.sound.dsp import generate
    with pytest.raises(Exception):
        generate(tmp_path / "x.wav", kind="tone", freq=0.0)
    with pytest.raises(Exception):
        generate(tmp_path / "x.wav", kind="tone", duration=0)


def test_speed_changes_duration(tone, tmp_path):
    from vibestudio.core.media import probe
    from vibestudio.sound.dsp import speed
    out = speed(tone, tmp_path / "fast.wav", factor=2.0)
    assert abs(probe(out).duration - 1.0) < 0.1  # 2.0s / 2


def test_pitch_keeps_duration(tone, tmp_path):
    from vibestudio.core.media import probe
    from vibestudio.sound.dsp import pitch
    out = pitch(tone, tmp_path / "up.wav", semitones=3.0)
    assert abs(probe(out).duration - 2.0) < 0.1


def test_mix_two_files(tone, tmp_path):
    from vibestudio.core.media import probe
    from vibestudio.sound.dsp import mix
    out = mix([tone, tone], tmp_path / "mix.wav", levels=[1.0, 0.25])
    info = probe(out)
    assert info.audio and abs(info.duration - 2.0) < 0.1


def test_trim_silence_shortens(tone, tmp_path):
    from vibestudio.core.media import probe
    from vibestudio.sound.dsp import trim_silence, generate
    padded = tmp_path / "padded.wav"
    # 0.5s silence + tone + 0.5s silence via amix-free lavfi concat
    from vibestudio.core.ffmpeg import FFmpegRunner
    FFmpegRunner().run(["-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=0.5",
                        "-f", "lavfi", "-i", f"sine=frequency=440:duration=2",
                        "-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono:d=0.5",
                        "-filter_complex",
                        "[0:a][1:a][2:a]concat=n=3:v=0:a=1[out]",
                        "-map", "[out]", "-c:a", "pcm_s16le", str(padded)],
                       capture_progress=False)
    out = trim_silence(padded, tmp_path / "trim.wav")
    dur = probe(out).duration
    assert 1.8 <= dur <= 2.05  # silence stripped, tone kept


def test_audio_stats_reports_loudness(tone):
    from vibestudio.sound.dsp import audio_stats
    st = audio_stats(tone)
    assert st["peak_volume_db"] is not None
    assert st["input_loudness_lufs"] is not None
    assert st["duration"] == pytest.approx(2.0, abs=0.1)


def test_waveform_image(tone, tmp_path):
    from vibestudio.core.media import probe
    from vibestudio.sound.waveform import waveform_image
    out = waveform_image(tone, tmp_path / "wave.png", width=640, height=160)
    info = probe(out)
    assert info.width == 640 and info.height == 160


# ----------------------------------------------------------------- VibeVector

def test_vector_svg_contains_shapes(tmp_path):
    from vibestudio.vector.svg import VectorDoc, write_svg
    doc = VectorDoc.create(400, 300, background="#101014")
    doc.add({"shape": "rect", "x": 10, "y": 10, "w": 100, "h": 50,
             "fill": "#FF0000"})
    doc.add({"shape": "ellipse", "x": 200, "y": 100, "r": 40,
             "fill": ["#22D3EE", "#7C3AED"]})
    doc.add({"shape": "text", "text": "HELLO", "x": 40, "y": 240,
             "size": 32, "fill": "#FFFFFF"})
    svg = write_svg(doc, tmp_path / "out.svg", force=True)
    text = svg.read_text()
    assert "<rect" in text and "<ellipse" in text and "<text" in text
    assert "HELLO" in text and "linearGradient" in text


def test_vector_rasterize_matches_canvas_scale(tmp_path):
    from vibestudio.core.media import probe
    from vibestudio.vector.svg import VectorDoc, rasterize
    doc = VectorDoc.create(400, 300)
    doc.add({"shape": "star", "x": 200, "y": 150, "r": 100, "inner": 40,
             "points": 5, "fill": "#FACC15"})
    out = rasterize(doc, tmp_path / "r.png", scale=2.0, force=True)
    info = probe(out)
    assert (info.width, info.height) == (800, 600)


def test_vector_rasterize_pixel_check(tmp_path):
    """A filled rect really lands at the requested pixels."""
    import numpy as np
    from PIL import Image
    from vibestudio.vector.svg import VectorDoc, rasterize
    doc = VectorDoc.create(100, 100)
    doc.add({"shape": "rect", "x": 25, "y": 25, "w": 50, "h": 50,
             "fill": "#FF0000"})
    out = rasterize(doc, tmp_path / "r.png", force=True)
    arr = np.asarray(Image.open(out))
    assert tuple(arr[50, 50][:3]) == (255, 0, 0)   # inside
    assert tuple(arr[10, 10][:3]) != (255, 0, 0)   # outside


def test_vector_rejects_unknown_shape(tmp_path):
    from vibestudio.vector.svg import VectorDoc
    doc = VectorDoc.create(100, 100)
    with pytest.raises(Exception):
        doc.add({"shape": "bezier"})
    with pytest.raises(Exception):
        doc.add({"shape": "rect", "w": -1})


# ----------------------------------------------------------------- VibeLight

@pytest.fixture()
def catalog(tmp_path):
    from PIL import Image
    from vibestudio.light.catalog import scan_folder
    folder = tmp_path / "photos"
    folder.mkdir()
    Image.new("RGB", (200, 150), (120, 40, 200)).save(folder / "a.jpg")
    Image.new("RGB", (200, 150), (40, 200, 120)).save(folder / "b.jpg")
    (folder / "copy_a.jpg").write_bytes((folder / "a.jpg").read_bytes())
    return scan_folder(folder)


def test_light_catalog_scans(catalog):
    assert len(catalog["photos"]) == 3
    entry = next(iter(catalog["photos"].values()))
    assert entry["meta"]["width"] == 200


def test_light_rate_and_selection(tmp_path, catalog):
    from vibestudio.light.catalog import load_catalog, rate_photo, selection
    folder = tmp_path / "photos"
    rate_photo(folder, "a.jpg", stars=5, flag="pick")
    rate_photo(folder, "b.jpg", stars=2)
    cat = load_catalog(folder)
    picks = selection(cat, picks_only=True)
    assert len(picks) == 1 and picks[0]["meta"]["name"] == "a.jpg"
    rated = selection(cat, min_stars=2)
    assert len(rated) == 2


def test_light_develop_changes_pixels(tmp_path, catalog):
    import numpy as np
    from PIL import Image
    from vibestudio.light.catalog import develop
    folder = tmp_path / "photos"
    out = develop(folder, "a.jpg", tmp_path / "dev.png", preset="punch")
    assert out.is_file()
    # saturation boost changed the pixels
    src = np.asarray(Image.open(folder / "a.jpg").convert("RGB")).astype(int)
    dev = np.asarray(Image.open(out).convert("RGB")).astype(int)
    assert not np.array_equal(src, dev)


def test_light_develop_rejects_unknown_preset(tmp_path, catalog):
    from vibestudio.light.catalog import develop
    with pytest.raises(Exception):
        develop(tmp_path / "photos", "a.jpg", tmp_path / "x.png",
                preset="nope")


def test_light_duplicates_exact(tmp_path, catalog):
    from vibestudio.light.catalog import find_duplicates
    res = find_duplicates(tmp_path / "photos")
    assert len(res["exact"]) == 1
    names = sorted(Path(p).name for p in res["exact"].popitem()[1])
    assert names == ["a.jpg", "copy_a.jpg"]


def test_light_contact_sheet(tmp_path, catalog):
    from vibestudio.core.media import probe
    from vibestudio.light.catalog import contact_sheet
    out = contact_sheet(tmp_path / "photos", tmp_path / "sheet.jpg")
    info = probe(out)
    assert info.width > 600 and info.height > 300


# ----------------------------------------------------------------- VibeLayout

def test_layout_pdf_export(tmp_path):
    from vibestudio.layout.document import LayoutDoc, title_card, export
    doc = LayoutDoc.create((1080, 1920))
    title_card(doc, title="TEST", subtitle="sub", style="dark_tech")
    title_card(doc, title="PAGE2", style="minimal")
    out = export(doc, tmp_path / "doc.pdf", fmt="pdf", force=True)
    assert out.stat().st_size > 1000
    # real PDF magic
    assert out.read_bytes()[:5] == b"%PDF-"


def test_layout_png_export_pages(tmp_path):
    from vibestudio.layout.document import (LayoutDoc, title_card, export)
    doc = LayoutDoc.create((600, 800))
    title_card(doc, title="A")
    title_card(doc, title="B")
    export(doc, tmp_path / "p.png", fmt="png", force=True)
    assert (tmp_path / "p-01.png").is_file()
    assert (tmp_path / "p-02.png").is_file()


def test_layout_storyboard_pages(tmp_path):
    from PIL import Image
    from vibestudio.layout.document import LayoutDoc, storyboard
    img1 = tmp_path / "s1.png"
    img2 = tmp_path / "s2.png"
    Image.new("RGB", (400, 300), (255, 0, 0)).save(img1)
    Image.new("RGB", (400, 300), (0, 255, 0)).save(img2)
    doc = LayoutDoc.create((1080, 1920))
    n = storyboard(doc, [img1, img2], captions=["One", "Two"])
    assert n == 2 and len(doc.data["pages"]) == 2


def test_layout_rejects_bad_element(tmp_path):
    from vibestudio.layout.document import LayoutDoc
    doc = LayoutDoc.create((600, 800))
    with pytest.raises(Exception):
        doc.add_element(0, {"type": "hologram"})


# ----------------------------------------------------------------- VibeEncode

@pytest.fixture()
def sample_video(tmp_path):
    from vibestudio.core.ffmpeg import FFmpegRunner
    out = tmp_path / "in.mp4"
    FFmpegRunner().run(["-f", "lavfi", "-i",
                        "testsrc2=size=320x240:rate=15:duration=2",
                        "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
                        "-c:v", "libx264", "-preset", "ultrafast",
                        "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
                        str(out)], capture_progress=False)
    return out


def test_encode_reel_preset_real(tmp_path, sample_video):
    from vibestudio.core.media import probe
    from vibestudio.encode.queue import transcode
    r = transcode(sample_video, tmp_path / "reel.mp4", preset="reel1080",
                  force=True)
    info = probe(r["output"])
    assert (info.width, info.height) == (1080, 1920)
    assert abs(info.duration - 2.0) < 0.2


def test_encode_mp3_audio_only(tmp_path, sample_video):
    from vibestudio.core.media import probe
    from vibestudio.encode.queue import transcode
    r = transcode(sample_video, tmp_path / "a.mp3", preset="mp3", force=True)
    info = probe(r["output"])
    assert info.audio is not None and info.video is None


def test_encode_queue_report(tmp_path, sample_video):
    from vibestudio.encode.queue import run_queue
    report = run_queue([sample_video, sample_video], tmp_path / "out",
                       preset="hd720fast", force=True)
    assert len(report["jobs"]) == 2
    rep_files = list((tmp_path / "out").glob("encode-report-*.json"))
    assert rep_files and json.loads(rep_files[0].read_text())["jobs"][0]["output"]


def test_encode_rejects_unknown_preset(tmp_path, sample_video):
    from vibestudio.encode.queue import transcode
    with pytest.raises(Exception):
        transcode(sample_video, tmp_path / "x.mp4", preset="beta")


# ----------------------------------------------------------------- VibeBridge

def test_bridge_scan_inventory(tmp_path, sample_video):
    from PIL import Image
    from vibestudio.bridge.browse import scan
    Image.new("RGB", (100, 80), (10, 200, 90)).save(tmp_path / "img.png")
    inv = scan(tmp_path, verify=True)
    kinds = {Path(e["path"]).name: e["kind"] for e in inv["files"]}
    assert kinds["in.mp4"] == "video"
    assert kinds["img.png"] == "image"
    entry = next(e for e in inv["files"] if e["name"] == "in.mp4")
    assert entry["duration"] == pytest.approx(2.0, abs=0.2)


def test_bridge_scan_csv(tmp_path, sample_video):
    from vibestudio.bridge.browse import scan, save_inventory
    inv = scan(tmp_path)
    out = save_inventory(inv, tmp_path / "inv.csv", force=True)
    text = out.read_text()
    assert text.splitlines()[0].startswith("path,kind")
    assert "in.mp4" in text


def test_bridge_scan_missing_folder(tmp_path):
    from vibestudio.bridge.browse import scan
    with pytest.raises(Exception):
        scan(tmp_path / "missing")
