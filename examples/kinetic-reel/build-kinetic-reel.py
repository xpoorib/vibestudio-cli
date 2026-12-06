#!/usr/bin/env python3
"""Build the kinetic-reel example: generates demo media, a motion intro and a
complete project.json timeline. Run from this folder, then `vibe render`."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).parent


def generate_media() -> None:
    from vibestudio.core.ffmpeg import FFmpegRunner
    runner = FFmpegRunner()
    runner.run(["-f", "lavfi", "-i",
                "testsrc2=duration=6:size=1080x1920:rate=30",
                "-f", "lavfi", "-i", "sine=frequency=440:duration=6",
                "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(HERE / "clip_a.mp4")],
               capture_progress=False)
    runner.run(["-f", "lavfi", "-i",
                "gradients=duration=5:size=1080x1920:rate=30:c0=#2323aa:c1=#aa2323",
                "-f", "lavfi", "-i", "sine=frequency=660:duration=5",
                "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-shortest", str(HERE / "clip_b.mp4")],
               capture_progress=False)


def build() -> None:
    from vibestudio.motion.animations import build_kinetic_title
    from vibestudio.motion.comp import Comp
    from vibestudio.core.project import Project

    generate_media()

    comp = Comp(build_kinetic_title("CODER VIBE", resolution=(1080, 1920),
                                    fps=30, duration=2.5, font_size=110))
    comp.save(HERE / "title-intro.json")

    if (HERE / "project.json").exists():
        (HERE / "project.json").unlink()
    p = Project.create(HERE / ".build", "kinetic-reel", (1080, 1920), 30.0, 0.0)
    p.add_media(HERE / "clip_a.mp4")
    p.add_media(HERE / "clip_b.mp4")
    p.add_media(HERE / "title-intro.json")

    v1 = p.track("V1")
    # intro comp on the base track, then the two clips
    v1["clips"] = [
        {"id": "clip_01", "media": "media_03", "track": "V1",
         "start": 0.0, "in": 0.0, "out": 2.5},
        {"id": "clip_02", "media": "media_01", "track": "V1",
         "start": 2.1, "in": 0.0, "out": 2.9},
        {"id": "clip_03", "media": "media_02", "track": "V1",
         "start": 4.6, "in": 0.0, "out": 4.6},
    ]
    p.data["transitions"] = [
        {"id": "tr_01", "clip_a": "clip_01", "clip_b": "clip_02",
         "type": "fade", "duration": 0.4},
        {"id": "tr_02", "clip_a": "clip_02", "clip_b": "clip_03",
         "type": "smoothup", "duration": 0.4},
    ]
    p.data["effects"] = [{"id": "fx_01", "type": "grade", "target": "timeline",
                          "params": {"preset": "high_retention"}}]
    p.data["project"]["duration"] = 9.2
    # media paths are absolute; write the finished project into the example dir
    p.path = HERE / "project.json"
    p.save()
    print("Example project ready in", HERE)
    print("Next: vibe render --quality preview --force")


if __name__ == "__main__":
    sys.exit(build())
