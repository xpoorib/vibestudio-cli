# VibeStudio Architecture

```
vibestudio/
  cli/          vibe command (argparse subcommands, exit codes, JSON output)
  core/         errors, utils, logging, progress, ffmpeg runner, media probe,
                fonts, platforms, project (JSON model + recovery)
  video/        color grades/LUTs, chroma key, subtitles, scenes, proxy
  audio/        loudness analysis + EBU R128 normalization, extraction
  motion/       compositions, keyframes/easing, layer renderers, effects,
                animation presets, frame renderer -> FFmpeg pipe
  image/        document model, ops, engine (composites, thumbnails, batch)
  effects/      (shared filter helpers live in video/ and motion/)
  transitions/  xfade/acrossfade catalog
  timeline/     (timeline semantics implemented in rendering/builder.py)
  rendering/    stages (ffmpeg arg builders), builder (project->plan),
                executor (cache + execution), cache, jobs (background)
  agent/        rule-based NL editing engine (+ optional Ollama)
  presets/      project presets, grade presets
  schemas/      JSON schema for projects and compositions
  assets/fonts  bundled DejaVu fonts
  tests/        unit + integration (real FFmpeg renders, probed outputs)
```

## The render pipeline

`vibe render` never encodes "one big filter graph". It builds a **staged plan**:

1. **Per-clip stages** — every clip is normalized independently:
   - trim (`-ss/-t`), speed (`setpts` + `atempo` chain), reverse
   - fit-to-canvas scale (+ pad for base clips), rotation
   - clip effects (grades/LUTs/eq via `eq`,`colorbalance`,`curves`,`unsharp`,
     `vignette`; chroma key via `chromakey` into a **real alpha channel**)
   - audio: trim, speed, volume, fades, 48 kHz stereo PCM
2. **Per-track stages** — clip streams join via `concat` / `xfade`
   (`acrossfade` for audio) with silence/black fillers for gaps. Inputs are
   normalized to a common timebase (`settb=AVTB,fps`) because xfade requires it.
3. **Compose** — black canvas + one `overlay` per unit at its absolute window
   (`enable='between(t,...)'`), opacity via `colorchannelmixer`, full-canvas
   blend modes via `blend`.
4. **Mix** — per-track wavs delayed to absolute time (`adelay`), summed with
   `amix`, padded to timeline length.
5. **Export** — single encode to the destination with real encoder settings
   (h264/h265/vp9/prores + aac/opus/pcm), optional two-pass EBU R128
   `loudnorm`, burned-in subtitles (`subtitles` filter + libass), scaling/fps
   conversion, `+faststart`.

**Caching.** Each stage spec (full JSON, including resolved input file
*content hashes* and the FFmpeg version) is SHA-1'd. Stage outputs live in
`.vibestudio/cache/stages/<hash>.<ext>`; identical stages are never re-run.
The final export is always executed and then **validated by re-probing**.

**Alpha correctness.** H.264 intermediates cannot store alpha, so clips with
alpha-generating effects (chroma key) render to FFV1/Matroska `yuva420p`
intermediates; the compose stage overlays them with true transparency. Keyed
*base* clips composite over black (single chain, no alpha needed).

**Memory.** Media is streamed (no full-file decodes); motion-graphics frames
are piped raw into FFmpeg one at a time; audio intermediates are PCM only for
short per-clip segments.

## Motion engine

`Comp` (JSON, schema-validated) → per frame: expand animation presets into
keyframes → for each visible layer: render layer (Pillow/NumPy/opencv) →
apply effects → transform (scale/rotate around anchor) → alpha-composite at
position (or blend) → optional deterministic motion blur (sub-frame
supersampling averaged) → camera transform. Frames stream into an FFmpeg
rawvideo pipe (x264 CRF 12).

## Determinism & honesty

- Same inputs + same code ⇒ same cache keys ⇒ reproducible renders.
- Particle systems are seeded (`seed` param) and time-continuous.
- The agent only plans from real probed media; scene detection is real FFmpeg
  analysis; every generated file is probed after writing.
- Failures raise typed errors (`VibeError` hierarchy) with hints and stable
  exit codes; nothing prints success for a failed operation.
