# VibeStudio Project Format (project.json)

Projects are plain, hand-editable JSON files. Schema: `vibestudio/schemas/project.schema.json`.
Validate any edit with `vibe project validate`; recover with `vibe project recover`.

```json
{
  "schema_version": 1,
  "project": {
    "name": "Coder Vibe Reel",
    "resolution": [1080, 1920],
    "fps": 30,
    "duration": 20,
    "created_at": "2026-01-01T12:00:00",
    "modified_at": "2026-01-01T12:03:00"
  },

  "media": [
    {
      "id": "media_01",
      "path": "C:/Footage/interview.mp4",
      "type": "video",
      "duration": 42.318,
      "width": 1920, "height": 1080, "fps": 29.97,
      "codec": "h264", "has_audio": true,
      "size": 18462720,
      "imported_at": "2026-01-01T12:01:00"
    },
    {
      "id": "media_comp_intro",
      "path": ".vibestudio/agent/intro.json",
      "type": "comp",
      "duration": 3.0
    }
  ],

  "tracks": {
    "video": [
      { "name": "V1", "clips": [
        {
          "id": "clip_01", "media": "media_01", "track": "V1",
          "start": 0.0, "in": 2.0, "out": 10.0,
          "speed": 1.0, "reversed": false,
          "volume": 1.0, "fade_in": 0.0, "fade_out": 0.5,
          "effects": [{"type": "chroma-key", "params": {"color": "#00FF00"}}]
        }
      ]},
      { "name": "V2", "clips": [
        { "id": "clip_02", "media": "media_02", "track": "V2",
          "start": 1.5, "in": 0, "out": 3, "duration": 3,
          "scale": 0.5, "position": "top-right", "opacity": 1.0 }
      ]}
    ],
    "audio":  [ { "name": "A1", "clips": [] } ],
    "graphics": [ { "name": "G1", "clips": [] } ]
  },

  "transitions": [
    { "id": "tr_01", "clip_a": "clip_01", "clip_b": "clip_02",
      "type": "dissolve", "duration": 0.8 }
  ],

  "effects": [
    { "id": "fx_01", "type": "grade", "target": "timeline",
      "params": {"preset": "cinematic"} }
  ],

  "subtitles": {
    "cues": [ {"start": 0.4, "end": 1.8, "text": "Hello"} ],
    "style": {"font_size": 20, "color": "#FFFFFF", "align": 2, "margin_v": 60},
    "burn_in": true
  },

  "export": {
    "format": "mp4", "codec": "h264", "quality": "high",
    "resolution": null, "fps": null,
    "audio_codec": "aac", "audio_bitrate": "192k",
    "normalize_audio": true, "loudness_target": -16.0
  },

  "settings": { "use_proxies": false, "enable_cache": true, "cache_max_mb": 4096 },

  "history": [ {"at": "...", "action": "timeline.add", "detail": {"clip": "clip_01"}} ]
}
```

## Semantics

- **Tracks.** The first video track (`V1`) is the *base*: it becomes a continuous
  stream (black fillers fill gaps, xfade joins transitions). Every other
  video/graphics track contributes overlay units composited bottom→top at
  absolute positions (`position` + `scale`).
- **Clips.** `start` = timeline position (s); `in`/`out` = source range (s);
  timeline length = `(out-in)/speed`. Images use `duration`.
- **Transitions.** Link two *adjacent* clips on the same track; `clip_b.start`
  must equal `clip_a_end - duration` (the CLI auto-shifts adjacent clips).
- **Effects targets.** `grade`/`lut`/`eq` can target a clip id, a track name, or
  `timeline` (applied at export). `chroma-key` lives on a clip and generates a
  real alpha channel through the pipeline (FFV1 intermediates preserve it).
- **Media types.** `video | audio | image | comp | unknown`. `comp` points at a
  VibeMotion composition JSON rendered on demand during the pipeline.
- **Motion tracking.** `vibe video track-motion` follows a region with OpenCV
  template matching (`TM_SQDIFF_NORMED`; flat targets fall back to color-blob
  tracking) and saves per-frame points to `.vibestudio/tracks/*.json`. Attach a
  track to an overlay clip with a `motion_track` object to make it follow the
  tracked point: `"motion_track": {"file": ".vibestudio/tracks/x.json",
  "media": "media_01"}` — points are mapped from source pixel space to the
  canvas and become piecewise-linear `overlay` x/y expressions.
- **Curves.** `eq`/`grade` params accept `"curves": [[in,out], ...]` (0–255
  control points, `channel` optional: all|r|g|b) rendered through the FFmpeg
  `curves` filter; the image engine uses an equivalent numpy LUT.

## Workspace layout (`.vibestudio/`)

```
.vibestudio/
  project.autosave.json      written before risky ops; used for recovery
  backups/project-*.json     rotating timestamped backups (keep 5)
  logs/vibe.log              debug log
  cache/stages/<hash>.<ext>  content-addressed render stage cache
  proxies/                   proxy media
  jobs/                      background job state + payloads + logs
  tmp/                       stage work files (safe to delete)
  subtitles/  agent/         generated assets
```
Everything except `project.json` is disposable working data; deleting
`.vibestudio/` never loses your edit decisions (only caches).
