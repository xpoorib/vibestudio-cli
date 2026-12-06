# Installing VibeStudio

## Windows 11 (primary target)

### 1. Python 3.10+
Install from https://www.python.org/downloads/ (check *Add python.exe to PATH*)
or:
```powershell
winget install Python.Python.3.12
```

### 2. FFmpeg
VibeStudio finds FFmpeg automatically in this order:
1. `VIBESTUDIO_FFMPEG` / `VIBESTUDIO_FFPROBE` environment variables
2. `ffmpeg` / `ffprobe` on PATH
3. A bundled static FFmpeg via the `imageio-ffmpeg` package (installed automatically)

For best performance install a full build with hardware encoders:
```powershell
winget install Gyan.FFmpeg
```
or download from https://www.gyan.dev/ffmpeg/builds/ and add its `bin` folder to PATH.

ffprobe ships with full builds. If you only have the bundled FFmpeg, VibeStudio
falls back to FFmpeg-based probing (slightly less exact metadata). To get a
static ffprobe quickly:
```
npm install ffprobe-static          # bin/linux/x64/ffprobe | bin/win32/x64/ffprobe.exe
# copy the binary into %LOCALAPPDATA%\VibeStudio\cache\bin\ffprobe.exe
```
or set `VIBESTUDIO_FFPROBE` to any ffprobe.exe you have.

### 3. VibeStudio
```powershell
git clone <this repository>
cd vibestudio-cli
./scripts/install-windows.ps1
```
The script creates a virtualenv, installs dependencies and exposes `vibe` via a
`vibe.cmd` shim. Or do it manually:
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
vibe doctor
```

### 4. Verify
```powershell
vibe doctor
```
All *required* rows must say YES. Optional rows (faster-whisper, rembg) add
local captions and AI background removal:
```powershell
pip install "vibestudio[whisper]"   # local speech-to-text
pip install "vibestudio[rembg]"     # local u2net background matting
```

## macOS
```bash
brew install ffmpeg python
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
vibe doctor
```

## Linux
```bash
sudo apt install ffmpeg python3-venv   # or your distro equivalent
python3 -m venv .venv && source .venv/bin/activate
pip install -e .
vibe doctor
```

## Fonts
Text rendering uses fonts in this order:
1. Bundled DejaVu Sans / Mono (always available)
2. Windows: `C:\Windows\Fonts` (Arial, Segoe UI, Consolas, Impact...)
3. macOS: `/System/Library/Fonts`, `/Library/Fonts`, `~/Library/Fonts`
4. Linux: `/usr/share/fonts`, `~/.fonts`

## Optional: local AI (no cloud, no keys)

| Feature | Extra | Notes |
|---|---|---|
| Subtitle generation | `pip install "vibestudio[whisper]"` | faster-whisper runs 100% locally (first run downloads the model to `~/.cache`) |
| AI background removal | `pip install "vibestudio[rembg]"` | u2net model, downloaded once, runs locally |
| Agent refinement | [Ollama](https://ollama.com) running locally | optional; the agent works without it |

## Troubleshooting

- **`vibe` is not recognized** — activate the virtualenv or add the `vibe.cmd`
  shim directory to PATH.
- **`Required tool 'ffmpeg' not found`** — install FFmpeg (see step 2) or set
  `VIBESTUDIO_FFMPEG` to the binary path.
- **`ffprobe not found` warning** — VibeStudio works via FFmpeg parsing, but
  installing ffprobe gives exact frame counts and stream metadata.
- **Slow exports** — use `--quality preview` while editing; keep `--quality high`
  for the final render. Generate proxies for 4K sources:
  `vibe video proxy big.mp4` then `vibe project set settings.use_proxies true`.
- **Corrupt project.json** — `vibe project recover` restores from autosave/backups.
