# Example projects

Runnable examples demonstrating the full feature set. Each folder contains
ready-to-edit JSON. Media files are generated on the fly by the example
scripts, so everything works out of the box.

## Contents

- `kinetic-reel/` — a vertical reel: kinetic title intro, two clips with a
  transition, grade, captions, outro. Build it with `scripts/build-kinetic-reel.py`.
- `tutorial-16x9/` — project template for a 1920x1080 programming tutorial.
- `product-showcase/` — background-removal + thumbnail pipeline example.
- `lower-third-comp.json` / `intro-comp.json` — standalone VibeMotion
  compositions to render with `vibe motion render`.

## Try one

```bash
cd examples/kinetic-reel
python build-kinetic-reel.py         # generates media + project
vibe render --quality preview --force
```
