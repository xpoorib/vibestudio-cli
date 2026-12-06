"""Shared pytest fixtures: temp projects, generated media, CLI runner."""

from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).parent.parent.parent
sys.path.insert(0, str(REPO_ROOT))

from vibestudio.core.ffmpeg import FFmpegRunner, ffmpeg_binary  # noqa: E402


@pytest.fixture(scope="session")
def ffmpeg():
    return ffmpeg_binary()


@pytest.fixture(scope="session")
def sample_media(tmp_path_factory):
    """Small generated test media (deterministic lavfi sources)."""
    d = tmp_path_factory.mktemp("media")
    runner = FFmpegRunner()

    def gen(name: str, vsrc: str, asrc: str | None, dur: float, size="320x240",
            rate=15) -> Path:
        out = d / name
        sep = ":" if "=" in vsrc else "="
        v = f"{vsrc}{sep}duration={dur}:size={size}:rate={rate}"
        args = ["-f", "lavfi", "-i", v]
        if asrc:
            args += ["-f", "lavfi", "-i", f"{asrc}:duration={dur}"]
        args += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
        if asrc:
            args += ["-c:a", "aac", "-shortest"]
        args += [str(out)]
        runner.run(args, capture_progress=False)
        return out

    media = {
        "video_a": gen("video_a.mp4", "testsrc2", "sine=frequency=440", 4.0),
        "video_b": gen("video_b.mp4", "smptebars", "sine=frequency=660", 3.0),
        "green": gen("green.mp4", "color=c=green", "sine=frequency=880", 2.0),
        "with_cuts": d / "cuts.mp4",
    }
    # a file with a hard scene cut
    runner.run(["-f", "lavfi", "-i", "testsrc=duration=2:size=320x240:rate=15",
                "-f", "lavfi", "-i", "smptebars=duration=2:size=320x240:rate=15",
                "-filter_complex", "concat=n=2:v=1:a=0",
                "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
                str(media["with_cuts"])], capture_progress=False)

    # still images
    from PIL import Image, ImageDraw
    img = Image.new("RGB", (400, 400), (40, 60, 120))
    dr = ImageDraw.Draw(img)
    dr.ellipse([120, 120, 280, 280], fill=(230, 180, 40))
    img.save(d / "photo.png")
    media["photo"] = d / "photo.png"

    uniform = Image.new("RGB", (300, 300), (255, 255, 255))
    dr2 = ImageDraw.Draw(uniform)
    dr2.rectangle([100, 100, 200, 200], fill=(200, 30, 30))
    uniform.save(d / "product.png")
    media["product"] = d / "product.png"

    # audio only
    runner.run(["-f", "lavfi", "-i", "sine=frequency=440:duration=3",
                "-c:a", "libmp3lame", str(d / "tone.mp3")], capture_progress=False)
    media["tone"] = d / "tone.mp3"
    return media


@pytest.fixture
def project_dir(tmp_path):
    """An initialized project directory."""
    from vibestudio.core.project import Project
    return tmp_path / "test-project"


@pytest.fixture
def project(project_dir, sample_media):
    from vibestudio.core.project import Project
    p = Project.create(project_dir, "test-project", (320, 240), 15.0, 0.0)
    for key in ("video_a", "video_b", "green", "photo", "product", "tone"):
        p.add_media(sample_media[key])
    p.save()
    return p


@pytest.fixture
def vibe():
    """CLI runner: returns a callable args->exit code."""
    from vibestudio.cli.main import main

    def run(*argv: str) -> int:
        return main(list(argv))

    return run
