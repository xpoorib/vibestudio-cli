# VibeStudio

**Autonomous professional video, motion graphics and image editing — controlled entirely from the CLI.**

VibeStudio is a free, open-source, zero-cost creative production suite that brings
Premiere-style video editing, After Effects-style motion graphics and
Photoshop-style image compositing to your terminal. Everything runs **locally** —
no cloud, no subscriptions, no API keys, no mandatory GUI.

```
vibe init my-reel --preset instagram-reel-1080x1920-30fps
vibe import clip.mp4
vibe timeline add clip.mp4 --track V1 --start 0
vibe video color-grade --preset cinematic --timeline
vibe motion text create intro.json --text "CODER VIBE" --animation kinetic
vibe render --output reel.mp4 --quality high
```

## Highlights

| Engine | What it does | Powered by |
|---|---|---|
| **VibeEdit** | Multi-track timeline, trim/cut/retime/reverse, 29 real transitions (xfade), chroma key with true alpha, color grades + `.cube` LUTs + tone curves, EBU R128 loudness normalization, subtitles (local Whisper or transcript alignment), scene detection, proxies, **motion tracking** (`video track-motion` makes overlays follow a tracked region) | FFmpeg, OpenCV |
| **VibeMotion** | Compositions with layers, keyframes + easing (linear/in/out/inout/sine/back/bounce/elastic/expo), kinetic typography, glow/blur/shadow/wave/vignette/scanlines/pixelate/outline/chroma-key, layer masks, particles, camera moves, motion blur, blend modes, intro/outro/lower-third/logo-reveal builders | NumPy, Pillow, FFmpeg |
| **VibeImage** | Layered documents, 12 blend modes, masks, adjustments, background removal (optional local `rembg` u2net model, or built-in flood-fill for uniform backgrounds), Instagram-safe thumbnails with guide overlays, batch processing | Pillow, OpenCV |
| **Agent** | `vibe agent "create a 20-second cinematic reel about AI programming"` — plans a storyboard from *your real media*, builds the timeline, adds motion graphics, grades and renders. Rule-based, works offline; optional local Ollama refinement | Local only |
| **VibeSound** | Audio DSP: spectral denoise, parametric EQ, compressor, silence trim, pitch/speed (duration/pitch-preserving), mixdown, tone/noise generation, waveform & spectrogram images, real loudness stats | FFmpeg |
| **VibeVector** | Vector documents exported as **real SVG** (rect/ellipse/polygon/star/line/text, gradients, strokes, opacity, rotation) + a raster renderer for exactly the same SVG subset | XML, Pillow, NumPy |
| **VibeLight** | Photo catalog (JSON, no daemon), star ratings + pick/reject flags, develop presets through the real adjustment pipeline, contact sheets, export/resize, exact + perceptual duplicate detection | Pillow |
| **VibeLayout** | Multi-page documents (title cards, storyboards) rendered through the VibeImage pipeline and exported to a **real multi-page PDF** (or per-page PNGs) | Pillow |
| **VibeEncode** | Preset-driven batch transcoding (Reel 1080, YouTube, WebM, GIF palette, MP3, ProRes) with progress and JSON encode reports — every job re-probed | FFmpeg |
| **VibeBridge** | Project-free media browsing: metadata inventory of any folder (JSON/CSV), full-decode `--verify`, duplicates, contact sheets | ffprobe, Pillow |

## Honesty guarantees

- Every advertised command performs its **actual** function. Renders are validated by re-probing output files.
- No operation fakes success: if FFmpeg failed, you get the error and a non-zero exit code.
- The agent **never invents media** — it works only with assets you imported.
- Subtitle generation without a transcript/Whisper does not fabricate captions; it tells you what it needs.
- Background removal reports which method it used (`rembg` u2net model vs `edge` flood-fill).
- User files are never overwritten without `--force`.

## Install

See [INSTALL.md](INSTALL.md) for Windows / macOS / Linux instructions.

```powershell
# Windows 11 (PowerShell, after installing Python 3.10+)
./scripts/install-windows.ps1
```

## Documentation

- [INSTALL.md](INSTALL.md) — installation & tool setup (ffmpeg/ffprobe/fonts)
- [docs/CLI_REFERENCE.md](docs/CLI_REFERENCE.md) — every command, flag and example
- [docs/PROJECT_FORMAT.md](docs/PROJECT_FORMAT.md) — the JSON project schema
- [docs/WORKFLOWS.md](docs/WORKFLOWS.md) — end-to-end recipes (Reels, tutorials, intros)
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) — how the render pipeline works

## Quick tour

### Project & media
```bash
vibe init my-project --resolution 1080x1920 --fps 30
vibe import interview.mp4          # probes + registers (never copies/modifies)
vibe media list
vibe media verify interview.mp4    # full decode integrity check
vibe project info --media --clips
```

### Timeline editing
```bash
vibe timeline add interview.mp4 --track V1 --start 0
vibe timeline cut --track V1 --time 5.5
vibe timeline trim clip_01 --start 2 --end 12
vibe timeline move clip_02 --track V2 --start 1.5 --scale 0.5 --position top-right
vibe timeline retime clip_03 --speed 0.5     # 50% slow motion
vibe video reverse clip_03
```

### Effects
```bash
vibe video transition clip_01 clip_02 --type dissolve --duration 0.8
vibe video color-grade --preset cinematic --timeline
vibe video adjust --clip clip_01 --contrast 1.1 --saturation 0.9 --temp -0.2
vibe video lut clip_01 my_grade.cube
vibe video chroma-key clip_04 --color 00FF00 --similarity 0.3
```

### Audio
```bash
vibe audio volume clip_01 --volume 0.8 --fade-in 0.5 --fade-out 1
vibe audio normalize --file interview.mp4 --target -16
vibe audio extract interview.mp4 --output audio.mp3
```

### Motion graphics
```bash
vibe motion text create title.json --text "CODER VIBE" --animation kinetic
vibe motion preset lower-third lower.json --text "Alex Rivera" --sub "AI Engineer"
vibe motion preset intro intro.json --title "DEV TUBE" --subtitle "weekly builds"
vibe motion add-to-timeline title.json --render title.mp4 --track G1 --start 0
vibe motion keyframe comp.json --layer title --property position 0=540,1600:out 1.5=540,960:out
vibe motion effect add comp.json --layer title --type glow --intensity 0.7
```

### Images
```bash
vibe image remove-background product.png --output transparent.png
vibe image thumbnail photo.jpg --output thumb.png --preset reel --title "EPISODE 1"
vibe image composite bg.png overlay.png --output poster.png --blend-modes '["normal","screen"]'
vibe image batch *.png --output-dir processed --spec '{"aspect":"9:16","resize":[1080,1920]}'
```

### Render
```bash
vibe plan                                   # inspect the staged render plan
vibe render --quality preview               # fast draft (540p, 30fps cap)
vibe export --format mp4 --resolution 1080x1920 --fps 30 --quality high
vibe render --background                    # detached background job
vibe jobs status job_20260101_120000 --wait
vibe render --safe-guides                   # burn in Instagram safe-area guides
```

### Motion tracking
```bash
vibe video track-motion interview.mp4 --region 700,200,220,260
# then set the overlay clip's motion_track in project.json:
#   "motion_track": {"file": ".vibestudio/tracks/media_01_track.json",
#                    "media": "media_01"}
```
The overlay (PiP, logo, caption box) then follows the tracked point through
the whole render — piecewise-linear FFmpeg overlay expressions, no interpolation
library needed.

### New engines (sound / vector / light / layout / encode / bridge)
```bash
vibe sound stats podcast.wav                       # loudness, peaks (real analysis)
vibe sound denoise noisy.wav -o clean.wav --amount 20
vibe sound waveform song.mp3 -o wave.png --mode spectrogram
vibe vector create logo.svg --canvas 1080x1080
vibe vector add logo.svg --shape star --params '{"x":540,"y":540,"r":400,"fill":"#FACC15"}'
vibe vector render logo.svg -o logo.png --scale 2  # SVG stays editable
vibe light catalog ~/Photos && vibe light rate ~/Photos img.jpg --stars 5 --flag pick
vibe light develop ~/Photos img.jpg -o graded.jpg --preset punch
vibe layout create doc.vibelayout --page-size reel && vibe layout title-card doc.vibelayout --title "EP 12"
vibe layout storyboard doc.vibelayout s1.png s2.png s3.png --captions "A|B|C"
vibe layout render doc.vibelayout -o doc.pdf       # real multi-page PDF
vibe encode queue *.mp4 -d out/ --preset reel1080  # Media-Encoder-style batch
vibe bridge scan ~/footage --verify -o inventory.csv
```

### Agent
```bash
vibe agent "Create a high-retention 15 second Instagram Reel about coding" --preview
```

## Performance notes

Designed for a modern laptop without a dedicated GPU (e.g. Intel i5-12xx with
integrated graphics, 16 GB RAM):

- Stage-based pipeline with a **content-hash render cache** — unchanged stages are never recomputed.
- **Streamed processing**: media is never loaded wholly into RAM; frames stream through FFmpeg filters.
- `-crf 12 veryfast` intermediates keep stages fast; final export uses your chosen quality.
- Preview quality caps resolution at 540p and fps at 30 for quick iteration.
- Proxy generation + `settings.use_proxies` for heavy 4K sources.
- Background jobs run detached; polling and cancellation are built in.

## Dependencies

All free & open source: **FFmpeg** (LGPL/GPL builds), **Python 3.10+**,
NumPy, Pillow, OpenCV (headless), jsonschema, imageio-ffmpeg (bundled FFmpeg
fallback). Optional: faster-whisper (local captions), rembg (local AI matting),
Ollama (local LLM agent refinement), Blender (future 3D integration).

## License

MIT. FFmpeg is used as an external program; no Adobe assets or code are included.
