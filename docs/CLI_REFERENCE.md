# VibeStudio CLI Reference

Global flags (place **before** the subcommand):

| Flag | Effect |
|---|---|
| `--verbose / -v` | debug logging to stderr |
| `--quiet / -q` | errors only |
| `--json` | machine-readable JSON output (before the subcommand) |
| `--project, -p <dir>` | use this project (default: search cwd upward for `project.json`) |

Exit codes: `0` ok · `1` operation failed · `2` bad usage · `3` missing dependency ·
`4` cancelled · `5` invalid/corrupt input · `6` refusing to overwrite.

Every subcommand supports `--help`.

---

## vibe init
```
vibe init <name> [--resolution WxH] [--fps N] [--duration S] [--preset NAME] [--dir PARENT]
```
Creates `<dir>/<name>/project.json` plus the `.vibestudio` workspace.
Presets: `vibe presets list` (e.g. `instagram-reel-1080x1920-30fps`).

## vibe import / vibe media
```
vibe import <file> [--force]
vibe media list
vibe media info <id|name|path>
vibe media verify <id|name|path>       # full decode check (exit 5 on errors)
vibe media remove <id>                 # unregisters; never deletes your file
```
Media can be referenced by id (`media_01`), file name (`clip.mp4`) or stem (`clip`).

## vibe project
```
vibe project info [--media] [--clips]
vibe project validate
vibe project set <dot.key> <value>     # e.g. export.quality max, settings.use_proxies true
vibe project backup
vibe project recover                   # restore from autosave/backups
```

## vibe timeline
```
vibe timeline add <media> --track V1 [--start 0] [--in 0] [--end <sec>]
                   [--duration S] [--speed 0.25..4] [--reverse] [--volume 0..4]
                   [--fade-in S] [--fade-out S] [--opacity 0..1] [--scale F]
                   [--position center|top-right|x,y|x%,y%] [--fit contain|cover]
vibe timeline cut --track V1 --time 5.5          # blade split
vibe timeline trim <clip> [--start S] [--end S] [--shift ±S]
vibe timeline move <clip> [--track V2] [--start S]
vibe timeline remove <clip>
vibe timeline retime <clip> --speed 0.5
vibe timeline list [--track V1]
vibe timeline track add <name> [--kind video|audio|graphics] [--gain F] [--opacity F] [--blend MODE]
vibe timeline track list
```
Track names starting with V/A/G map to video/audio/graphics.
Rules: clips on one track must not overlap (transitions link adjacent clips);
overlays go on additional tracks; images require `--duration`.

## vibe video
```
vibe video transition <clipA> <clipB> --type fade --duration 0.5
vibe video transitions                      # 29 xfade types
vibe video color-grade --preset cinematic (--clip C | --track T | --timeline) [--remove]
vibe video grade-list
vibe video adjust --clip C [--brightness --contrast --saturation --gamma
                                 --hue --temp --sharpen] [--remove]
vibe video lut <file.cube> (--clip C | --track T) [--remove]
vibe video chroma-key <clip> [--color 00FF00] [--similarity 0.3] [--blend 0.03] [--remove]
vibe video speed <clip> --factor 0.5        # 0.25..4
vibe video reverse <clip>
vibe video scenes <media> [--threshold 0.3]
vibe video proxy <media> [--output PATH]
vibe video track-motion <media> --region x,y,w,h [--start 0] [--end T] [--output PATH]
```
Grades: cinematic, dark_tech, neon_cyberpunk, warm_film, cold_steel,
vibrant_pop, bw_noir, high_retention, minimal_tech, ai_showcase.

### subtitles
```
vibe video subtitles generate --source <media> [--transcript file.txt]
                              [--whisper-model small] [--language en]
                              [--output caps.srt] [--burn-in]
vibe video subtitles import <file.srt|.vtt> [--burn-in]
vibe video subtitles style [--font NAME] [--font-size N] [--color #FFF]
                           [--outline-color #000] [--align 2] [--margin-v 60]
vibe video subtitles clear
```
Generation methods (honest): `--transcript` = real silence detection + ordered
alignment; otherwise faster-whisper (if installed). Nothing is invented.

## vibe audio
```
vibe audio normalize (--file F | project-wide) [--target -16] [--analyze-only]
vibe audio extract <media> --output out.(wav|mp3|aac|flac)
vibe audio fade <file> --fade-in 0.5 --fade-out 1 --output out.wav
vibe audio volume <clip> --volume 0.8 [--fade-in S] [--fade-out S]
```
`--target -16 LUFS` matches Instagram/YouTube loudness (EBU R128, two-pass).

## vibe motion
```
vibe motion comp create <out.json> --resolution 1080x1920 --fps 30 --duration 5
vibe motion comp add-layer <comp.json> --type text --spec '{"text":{"text":"HI"}}'
vibe motion comp info <comp.json>
vibe motion text create <out.json> --text "TITLE" --animation kinetic
                          [--resolution --fps --duration --font-size --color --glow]
vibe motion preset lower-third <out.json> --text "Name" --sub "Role"
vibe motion preset intro <out.json> --title "X" --subtitle "Y" --logo logo.png --style dark_tech
vibe motion preset outro <out.json> --text "Subscribe"
vibe motion preset logo-reveal <out.json> --image logo.png
vibe motion effect <comp.json> --layer L --type glow [--intensity 0.7] [--radius 10]
                                   [--params '{"...": 0}'] [--remove]
vibe motion keyframe <comp.json> --layer L --property position 0=540,1600:out 1.5=540,960
vibe motion render <comp.json> --output out.mp4 [--force]
vibe motion add-to-timeline <comp.json> [--render out.mp4] [--track G1] [--start 0]
                                        [--scale F] [--position POS]
```
Animations: kinetic, pop, fade_in, fade_out, slide_up/down/left/right, spin,
bounce, zoom_in, zoom_out, typewriter.
Easings: linear, in, out, inout, sine, back, bounce, elastic, expo_out.
Layer types: text, shape, image, video, particles, gradient, adjustment.
Effects: glow, blur, shadow, wave, vignette, scanlines, pixelate, outline.
Blend modes: normal, screen, multiply, add, overlay, soft_light, lighten, darken.

## vibe image
```
vibe image composite <imgs bottom->top> --output out.png [--canvas WxH]
                     [--positions '[[x,y],...]'] [--sizes '[[w,h],...]']
                     [--opacities '[1,0.5]'] [--blend-modes '["normal","screen"]']
vibe image adjust <in> --output out --brightness --contrast --saturation --gamma
                  --temp --sharpen --blur --resize WxH --aspect 9:16 --rotate DEG
vibe image remove-background <in> --output out.png [--model auto|rembg|edge] [--tolerance 0.28]
vibe image thumbnail <in> --output out.png [--preset reel|story|feed-square|feed-portrait|profile]
                     [--title "X"] [--subtitle "Y"] [--guides]
vibe image batch <imgs...> --output-dir DIR --spec '{"resize":[1080,1920],"aspect":"9:16"}'
vibe image doc create|add-layer|render|info       # layered .vibeimage documents
```
Document blend modes: normal, multiply, screen, overlay, darken, lighten,
color-dodge, color-burn, hard-light, soft-light, difference, exclusion.
Masks: `--mask '{"shape":"ellipse"}'` or `{"file": "mask.png", "feather": 10}`.

## vibe plan / render / export
```
vibe plan [--output O] [--quality Q] [--resolution WxH] [--fps N] [--json]
vibe render [--output O] [--quality preview|medium|high|max] [--format F] [--codec C]
            [--resolution WxH] [--fps N] [--force] [--background] [--no-cache]
            [--safe-guides [PRESET]]
vibe export --format mp4|mov|mkv|webm|gif|wav|mp3 [--codec h264|h265|vp9|prores|gif|pcm|mp3]
            [--output O] [--resolution WxH] [--fps N] [--quality Q] [--force] [--background]
```
Formats: mp4/h264(+aac), mov, mkv, webm/vp9(+opus), gif (palette), wav/pcm,
mp3. `--quality preview` = 540p/30fps drafts; `max` = crf 14.
`--safe-guides [PRESET]` burns in Instagram safe-area guides (default preset:
instagram-reel-1080x1920-30fps): UI strips dimmed, safe rectangle outlined in
red — render again without the flag for a clean output.

## vibe jobs
```
vibe jobs list
vibe jobs status <id> [--wait] [--timeout S]
vibe jobs cancel <id>
vibe jobs log <id> [--lines 30]
```
Background renders survive the CLI exiting. State lives in
`.vibestudio/jobs/<id>.json`; logs next to it.

## vibe agent
```
vibe agent "<instruction>" [--render] [--preview] [--dry-run] [--no-ollama]
```
Example: `vibe agent "Create a cinematic 20-second Instagram Reel about AI programming" --preview`
The agent invents nothing: it plans from imported media, detects real scenes,
builds the timeline, attaches intro/outro comps, grades, and renders.

## vibe presets / vibe doctor
```
vibe presets list | show <name> | grades | motion
vibe doctor                              # dependency + capability report
```

## vibe sound (VibeSound - Audition-style)
```
vibe sound generate out.wav --type tone|noise|silence|sweep [--freq 440] [--duration 5]
vibe sound denoise <src> -o out.wav [--amount 18] [--floor -42] [--no-track]
vibe sound eq <src> -o out.wav [--bass 4] [--treble -2] [--bands '[{"type":"peak","f":1000,"g":-3,"q":1}]']
vibe sound compress <src> -o out.wav [--threshold -18] [--ratio 4] [--attack 20] [--release 250] [--makeup 0]
vibe sound trim-silence <src> -o out.wav [--threshold -45]
vibe sound pitch <src> -o out.wav --semitones 2       # duration preserved
vibe sound speed <src> -o out.wav --factor 1.5        # pitch preserved
vibe sound mix f1.wav f2.wav -o out.wav [--levels 1,0.5]
vibe sound waveform <src> -o img.png [--mode waveform|spectrogram] [--size 1600x320]
vibe sound stats <src> [--json]                       # real volumedetect + EBU R128
```

## vibe vector (VibeVector - Illustrator-style)
```
vibe vector create out.svg --canvas 1080x1080 [--background #FFF]
vibe vector add doc.svg --shape rect|ellipse|polygon|star|line|polyline --params '{"x":..,"fill":"#FF0055"}'
vibe vector add-text doc.svg --text "HI" --x 40 --y 100 --size 48 [--fill #111] [--rotation 15]
vibe vector export doc.svg -o out.svg                 # real SVG (XML) output
vibe vector render doc.svg -o out.png [--scale 2]     # rasterizes the same subset
vibe vector info doc.svg
```
Shapes accept `fill` as one color or a two-color linear-gradient list, plus
`stroke`, `stroke_width`, `opacity`, `rotation`. The raster renderer supports
exactly the SVG subset this engine writes (honest output).

## vibe light (VibeLight - Lightroom-style)
```
vibe light catalog <folder> [--recursive]              # .vibe-light/catalog.json
vibe light list <folder> [--min-stars N] [--picks-only] [--json]
vibe light rate <folder> <image> --stars 0..5 [--flag pick|reject] [--clear-flag]
vibe light presets
vibe light develop <folder> <image> -o out.jpg --preset natural|punch|warm|cool|moody|bw|reel_pop [--params '{}']
vibe light batch-develop <folder> -d out/ --preset warm [--min-stars 3] [--picks-only]
vibe light contact-sheet <folder> -o sheet.jpg [--cols 4] [--tile 320]
vibe light export <folder> <image> -o out.jpg [--max-side 1080] [--quality 90]
vibe light duplicates <folder> [--json]                # exact + perceptual hashes
```

## vibe layout (VibeLayout - InDesign-style)
```
vibe layout create doc.vibelayout --page-size reel|story|post|hd|a4|WxH
vibe layout title-card doc.vibelayout --title "T" --subtitle "S" [--style dark_tech|neon|minimal|warm]
vibe layout add-text doc.vibelayout --text "..." --position x,y|center [--size 54] [--color #FFF]
vibe layout add-image doc.vibelayout image.jpg --position 0,0 [--fit 800x300]
vibe layout storyboard doc.vibelayout img1 img2 ... [--captions "c1|c2"]
vibe layout render doc.vibelayout -o out.pdf [--format pdf|png]
```
Multi-page documents rendered through the real VibeImage layer pipeline;
PDF output is a real multi-page PDF.

## vibe encode (VibeEncode - Media Encoder-style)
```
vibe encode presets
vibe encode file <src> -o out.mp4 --preset reel1080|youtube1080|hd720fast|webm|gif|mp3|prores
vibe encode queue f1 f2 ... -d out/ --preset reel1080 [--force] [--json]
```
Each job is a real FFmpeg encode validated by re-probing; queue writes an
`encode-report-*.json` next to the outputs.

## vibe bridge (VibeBridge - Bridge-style)
```
vibe bridge scan <folder> [--no-recursive] [--verify] [-o inventory.json|csv] [--json]
vibe bridge duplicates <folder> [--json]
vibe bridge contact-sheet <folder> -o sheet.jpg [--cols 4]
```
`--verify` decodes every media file end-to-end (real integrity check).
