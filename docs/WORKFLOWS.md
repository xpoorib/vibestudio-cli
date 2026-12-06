# Workflows

## 1. Instagram Reel from raw footage

```bash
mkdir reel && cd reel
vibe init reel --preset instagram-reel-1080x1920-30fps
vibe import ~/Videos/raw.mp4

# find the good parts
vibe video scenes raw.mp4 --threshold 0.25

# build the timeline (adjust starts to your scenes)
vibe timeline add raw.mp4 --track V1 --start 0 --in 3 --end 8
vibe timeline add raw.mp4 --track V1 --start 4.6 --in 20 --end 26
vibe timeline add raw.mp4 --track V1 --start 10.4 --in 40 --end 48
vibe video transition clip_01 clip_02 --type smoothup --duration 0.4
vibe video transition clip_02 clip_03 --type slideleft --duration 0.4

# look & sound
vibe video color-grade --preset high_retention --timeline
vibe audio normalize --target -16          # project-wide at export

# titles
vibe motion text create intro.json --text "CODER VIBE" --animation kinetic
vibe motion add-to-timeline intro.json --render intro.mp4 --track G1 --start 0

# captions (local)
printf "Line one.\nLine two.\nLine three.\n" > script.txt
vibe video subtitles generate --source raw.mp4 --transcript script.txt --burn-in

# draft, check, export
vibe render --quality preview --force
vibe export --format mp4 --quality high --output reel-final.mp4
```

## 2. Programming tutorial (16:9)

```bash
vibe init tutorial --resolution 1920x1080 --fps 30
vibe import screen-recording.mp4
vibe import voiceover.mp3
vibe timeline add screen-recording.mp4 --track V1 --start 0
vibe timeline add voiceover.mp3 --track A1 --start 0.5
vibe video adjust --clip clip_01 --sharpen 0.6
vibe video color-grade --preset minimal_tech --track V1
vibe motion preset lower-third lt.json --text "Building a CLI video editor"
vibe motion add-to-timeline lt.json --render lt.mp4 --track G1 --start 1
vibe export --format mp4 --quality max --output tutorial-final.mp4
```

## 3. Product showcase with background removal

```bash
vibe init showcase --preset ai-product-showcase
vibe import product-photo.png
vibe image remove-background product-photo.png --output cutout.png
vibe image thumbnail cutout.png --output thumb.png --preset feed-square \
    --title "NEW GADGET" --subtitle "ships tomorrow"
vibe motion preset logo-reveal reveal.json --image logo.png
vibe motion add-to-timeline reveal.json --render reveal.mp4 --track G1 --start 0
```

## 4. Batch processing a photo set

```bash
vibe image batch photos/*.jpg --output-dir insta \
    --spec '{"aspect":"4:5","resize":[1080,1350],"contrast":1.08,"sharpen":0.4}'
```

## 5. Fast iteration with proxies & preview

```bash
vibe video proxy 4k-footage.mp4
vibe project set settings.use_proxies true
vibe render --quality preview --force     # 540p draft in seconds
vibe render --quality high --force        # final (full res)
```

## 6. Long render in the background

```bash
vibe render --output final.mp4 --quality max --background
vibe jobs status job_20260101_120000 --wait
vibe jobs log job_20260101_120000 --lines 50
```

## 7. Autonomous edit

```bash
vibe import a.mp4 && vibe import b.mp4
vibe agent "Create a high-retention 15 second vertical reel about programming" --preview
vibe project info --clips          # inspect what it did
vibe render --quality high --force # final render
```
