"""Autonomous editing agent: natural language -> validated CLI operations.

100% local: rule-based intent parser (no AI API required). If Ollama is
running locally it can optionally refine the plan, but the engine works
without any model.

Pipeline (real, verifiable steps - nothing is faked):
  1. parse the instruction (duration, aspect, style, content keywords)
  2. inventory available media in the project (never invents assets)
  3. build a storyboard from real scene detection on the actual media
  4. plan scenes -> clips on the timeline
  5. attach motion graphics (intro/outro/lower thirds) as compositions
  6. add transitions between scenes
  7. set export settings (resolution/fps/quality/normalization)
  8. optionally render preview + validate
  9. render final
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from vibestudio.core.errors import UsageError, ProjectError, InputError
from vibestudio.core.logs import get_logger
from vibestudio.core.media import probe
from vibestudio.rendering.builder import build_plan
from vibestudio.rendering.executor import execute_plan

log = get_logger("vibestudio.agent")


@dataclass
class AgentPlan:
    instruction: str
    style: str = "minimal_tech"
    duration: float = 0.0
    aspect: str = "9:16"
    quality: str = "high"
    fps: float = 30.0
    scenes: list[dict] = field(default_factory=list)
    steps: list[dict] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    media_used: list[str] = field(default_factory=list)
    preview_output: str | None = None
    final_output: str | None = None

    def log_step(self, step: int, action: str, detail: str = "") -> None:
        self.steps.append({"step": step, "action": action, "detail": detail})
        log.info("agent step %d: %s %s", step, action, detail)


STYLE_KEYWORDS = {
    "cinematic": "cinematic", "film": "cinematic", "moody": "dark_tech",
    "dark": "dark_tech", "tech": "dark_tech", "developer": "dark_tech",
    "cyberpunk": "neon_cyberpunk", "neon": "neon_cyberpunk",
    "product": "ai_showcase", "showcase": "ai_showcase",
    "tutorial": "minimal_tech", "minimal": "minimal_tech",
    "clean": "minimal_tech", "pop": "vibrant_pop", "vibrant": "vibrant_pop",
    "retention": "high_retention", "short": "high_retention", "reel": "high_retention",
}

ASPECT_HINTS = {
    "reel": "9:16", "story": "9:16", "vertical": "9:16", "shorts": "9:16",
    "tiktok": "9:16", "instagram": "9:16",
    "landscape": "16:9", "youtube": "16:9", "widescreen": "16:9",
    "square": "1:1",
}


def parse_instruction(text: str) -> dict:
    """Rule-based extraction of duration/aspect/style/content keywords."""
    t = text.lower()
    out: dict = {"style": None, "aspect": None, "duration": None, "keywords": []}

    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:second|sec|s)\b", t)
    if not m:
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:minute|min)\b", t)
        if m:
            out["duration"] = float(m.group(1)) * 60
    else:
        out["duration"] = float(m.group(1))
    if out["duration"] and not (1 <= out["duration"] <= 600):
        raise UsageError(f"Agent: requested duration {out['duration']}s is "
                         "outside the supported 1..600s range.")

    for kw, style in STYLE_KEYWORDS.items():
        if re.search(rf"\b{kw}", t):
            out["style"] = style
            break
    for kw, aspect in ASPECT_HINTS.items():
        if re.search(rf"\b{kw}", t):
            out["aspect"] = aspect
            break
    m = re.search(r"(\d+:\d+)\b", t)
    if m:
        out["aspect"] = m.group(1)

    content_words = re.findall(
        r"\b(?:about|of|for)\s+([a-z0-9][a-z0-9 +\-]{2,40}?)(?:[.,;!?]|$)", t)
    out["keywords"] = [c.strip() for c in content_words]
    return out


def aspect_to_resolution(aspect: str, fps: float) -> tuple[int, int]:
    table = {
        "9:16": (1080, 1920), "1:1": (1080, 1080), "4:5": (1080, 1350),
        "16:9": (1920, 1080),
    }
    if aspect not in table:
        raise UsageError(f"Agent: unsupported aspect {aspect!r} "
                         "(9:16, 1:1, 4:5, 16:9)")
    return table[aspect]


def build_agent_plan(project, instruction: str, *, render_preview: bool = False,
                     render_final: bool = False, dry_run: bool = False) -> AgentPlan:
    """Create and (optionally) execute a full editing plan."""
    parsed = parse_instruction(instruction)
    plan = AgentPlan(instruction=instruction)
    plan.style = parsed["style"] or "minimal_tech"
    plan.aspect = parsed["aspect"] or "9:16"
    plan.duration = parsed["duration"] or 20.0
    plan.fps = project.fps

    # 1. inventory real media -------------------------------------------------
    media_entries = [m for m in project.data.get("media", [])
                     if Path(m["path"]).is_file()]
    video_media = [m for m in media_entries if m["type"] == "video"]
    image_media = [m for m in media_entries if m["type"] == "image"]
    plan.log_step(1, "inventory media",
                  f"{len(video_media)} video(s), {len(image_media)} image(s)")

    if not video_media and not image_media:
        raise ProjectError(
            "Agent: no usable media in the project. The agent never invents "
            "assets - import media first with `vibe import <file>`.",
            hint="vibe import my-video.mp4")

    # 2. scene detection on real video media ----------------------------------
    scenes: list[dict] = []
    from vibestudio.video.scenes import detect_scenes
    for m in video_media[:3]:  # cap analysis cost
        try:
            found = detect_scenes(m["path"], threshold=0.32)
        except Exception as e:
            plan.warnings.append(f"scene detection failed for {m['id']}: {e}")
            found = []
        dur = m.get("duration") or 0
        if not found and dur:
            found = [{"start": 0.0, "end": min(dur, plan.duration)}]
        for s in found:
            scenes.append({"media": m["id"], "start": s["start"], "end": s["end"],
                           "duration": s["end"] - s["start"]})
    if not scenes and image_media:
        for m in image_media:
            scenes.append({"media": m["id"], "start": 0.0,
                           "end": min(3.0, plan.duration / max(1, len(image_media))),
                           "duration": 3.0})
    plan.log_step(2, "scene detection", f"{len(scenes)} scene(s) detected")
    plan.scenes = scenes

    # 3. select scene slices to fill the requested duration -------------------
    picked: list[dict] = []
    total = 0.0
    scene_len = max(1.0, plan.duration / max(1, min(len(scenes), 6)))
    for s in scenes:
        if total >= plan.duration - 0.3:
            break
        take = min(scene_len, s["duration"], plan.duration - total)
        if take < 0.5:
            continue
        picked.append({"media": s["media"], "in": s["start"],
                       "out": s["start"] + take, "duration": take})
        total += take
        plan.media_used.append(s["media"])
    if not picked:
        # fall back to the head of the first media
        m = (video_media or image_media)[0]
        take = min(plan.duration, m.get("duration") or 3.0)
        picked.append({"media": m["id"], "in": 0.0, "out": take, "duration": take})
        total = take
        plan.media_used.append(m["id"])
    plan.log_step(3, "select scenes", f"{len(picked)} clip(s), {total:.1f}s total")

    if dry_run:
        return plan

    # 4. write the timeline ----------------------------------------------------
    project.autosave()
    for kind in ("video", "audio", "graphics"):
        for t in project.data["tracks"][kind]:
            t["clips"] = []
    project.data["transitions"] = []

    res = aspect_to_resolution(plan.aspect, plan.fps)
    project.data["project"]["resolution"] = list(res)
    project.data["project"]["fps"] = plan.fps

    t_cursor = 0.0
    clip_ids: list[str] = []
    for i, p in enumerate(picked):
        entry = project.media_entry_or_error(p["media"])
        clip = {
            "id": project.next_clip_id(),
            "media": entry["id"], "track": "V1", "start": round(t_cursor, 3),
            "in": round(p["in"], 3), "out": round(p["out"], 3),
        }
        project.track("V1")["clips"].append(clip)
        clip_ids.append(clip["id"])
        t_cursor += p["duration"]
    plan.log_step(4, "build timeline", f"{len(clip_ids)} clips on V1")

    # 5. transitions between consecutive clips ---------------------------------
    for a, b in zip(clip_ids, clip_ids[1:]):
        dur = 0.4
        a_clip = project.get_clip(a)
        b_clip = project.get_clip(b)
        a_end = float(a_clip["start"]) + (float(a_clip["out"]) - float(a_clip["in"]))
        # move b to overlap by the transition duration
        b_clip["start"] = round(a_end - dur, 3)
        project.data["transitions"].append({
            "id": f"tr_{len(project.data['transitions']) + 1:02d}",
            "clip_a": a, "clip_b": b, "type": "fade", "duration": dur})
    plan.log_step(5, "add transitions",
                  f"{len(project.data['transitions'])} crossfades")

    # 6. grade + motion graphics ------------------------------------------------
    project.data["effects"] = [
        fx for fx in project.data.get("effects", [])
        if fx.get("target") != "timeline"]
    project.data["effects"].append({
        "id": "fx_agent_grade", "type": "grade", "target": "timeline",
        "params": {"preset": plan.style}})
    plan.log_step(6, "apply grade", plan.style)

    motion_assets: list[Path] = []
    title_text = (parsed["keywords"][0].title() if parsed["keywords"]
                  else project.name.replace("-", " ").title())
    from vibestudio.motion.animations import (build_intro, build_outro,
                                              build_kinetic_title)
    from vibestudio.motion.comp import Comp
    wa = project.workdir() / "agent"
    wa.mkdir(parents=True, exist_ok=True)

    intro_spec = build_intro(title_text, subtitle="", resolution=res,
                             fps=plan.fps, duration=min(3.0, plan.duration * 0.15 + 1),
                             style="dark_tech" if plan.style in ("dark_tech", "minimal_tech")
                             else plan.style)
    intro_file = wa / "intro.json"
    Comp(intro_spec).save(intro_file)
    motion_assets.append(intro_file)

    outro_spec = build_outro("Thanks for watching", resolution=res,
                             fps=plan.fps, duration=2.5)
    outro_file = wa / "outro.json"
    Comp(outro_spec).save(outro_file)
    motion_assets.append(outro_file)
    plan.log_step(7, "generate motion graphics", "intro + outro compositions")

    # comps get prepended/appended as graphics clips
    from vibestudio.core.utils import unique_path
    intro_clip_dur = min(3.0, plan.duration * 0.15 + 1)
    project.data["media"].append({
        "id": "media_comp_intro", "path": str(intro_file), "type": "comp",
        "duration": intro_clip_dur, "imported_at": "agent"})
    project.data["media"].append({
        "id": "media_comp_outro", "path": str(outro_file), "type": "comp",
        "duration": 2.5, "imported_at": "agent"})
    # shift real clips after the intro
    intro_end = intro_clip_dur
    for c in project.track("V1")["clips"]:
        c["start"] = round(float(c["start"]) + intro_end, 3)
    project.track("V1")["clips"].insert(0, {
        "id": "clip_comp_intro", "media": "media_comp_intro", "track": "V1",
        "start": 0.0, "in": 0.0, "out": intro_clip_dur})
    outro_start = max(float(c["start"]) + (float(c["out"]) - float(c["in"]))
                      for c in project.track("V1")["clips"])
    project.track("V1")["clips"].append({
        "id": "clip_comp_outro", "media": "media_comp_outro", "track": "V1",
        "start": outro_start, "in": 0.0, "out": 2.5})
    plan.log_step(8, "attach intro/outro", f"timeline now ends at {outro_start + 2.5:.1f}s")

    # 7. export settings ---------------------------------------------------------
    project.data["project"]["duration"] = round(outro_start + 2.5, 2)
    project.data["export"].update({
        "format": "mp4", "codec": "h264", "quality": plan.quality,
        "normalize_audio": True, "loudness_target": -16.0})
    project.save()

    # 8. preview render ------------------------------------------------------------
    plan.final_output = str(unique_path(project.path.parent / "exports"
                                        / f"{project.name}.mp4"))
    if render_preview:
        preview_path = project.workdir() / "agent" / "preview.mp4"
        preview_plan = build_plan(project, output=preview_path, quality="preview",
                                  force=True)
        report = execute_plan(preview_plan, project)
        plan.preview_output = str(preview_path)
        plan.log_step(9, "render preview",
                      f"{report['executed']} stages, output {preview_path.name}")
        if not Path(preview_path).is_file() or preview_path.stat().st_size == 0:
            raise ProjectError("Agent: preview render failed validation.")
        if render_final:
            final_plan = build_plan(project, output=plan.final_output,
                                    quality=plan.quality, force=True)
            report = execute_plan(final_plan, project)
            from vibestudio.core.media import probe
            info = probe(Path(plan.final_output))
            plan.log_step(10, "render final",
                          f"{info.duration:.1f}s {info.width}x{info.height} "
                          f"@ {info.video.fps:g}")
    elif render_final:
        final_plan = build_plan(project, output=plan.final_output,
                                quality=plan.quality, force=True)
        execute_plan(final_plan, project)
        plan.log_step(10, "render final", plan.final_output)
    else:
        plan.log_step(9, "ready to render",
                      "run `vibe render` or re-run the agent with --render")
    return plan


def try_ollama_refine(instruction: str, plan: AgentPlan) -> dict | None:
    """Optional local LLM refinement via Ollama if it is running.

    Returns None when Ollama is unavailable. The rule-based plan always
    works; this only *adjusts* parameters and its suggestions are validated.
    """
    import urllib.request
    try:
        req = urllib.request.Request(
            "http://127.0.0.1:11434/api/generate",
            data=json.dumps({
                "model": "llama3.2",
                "prompt": (
                    "You are a video editing assistant. Extract JSON with keys "
                    "duration (seconds number), aspect ('9:16'|'1:1'|'16:9'|'4:5'), "
                    f"style from {sorted(set(STYLE_KEYWORDS.values()))} for this "
                    f"request: {instruction!r}. Reply with JSON only."),
                "stream": False,
            }).encode(), headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.loads(r.read().decode())
            text = data.get("response", "")
            m = re.search(r"\{.*\}", text, re.S)
            if not m:
                return None
            sug = json.loads(m.group(0))
            # validate suggestions before applying
            if isinstance(sug.get("duration"), (int, float)) and 1 <= sug["duration"] <= 600:
                plan.duration = float(sug["duration"])
            if sug.get("aspect") in ("9:16", "1:1", "16:9", "4:5"):
                plan.aspect = sug["aspect"]
            if sug.get("style") in set(STYLE_KEYWORDS.values()):
                plan.style = sug["style"]
            return sug
    except Exception as e:
        log.debug("ollama unavailable: %s", e)
        return None
