# flipbook-shooter-2

Discrete-frame WebGPU flipbook FPS controller and firing range (`range.html`), pairing pre-rendered / AI-restyled 2D weapon sprite atlases with a live 3D WebGPU firing range, spring-driven viewmodel juice, synthesized WebAudio SFX, and sprite-based Blender VFX.

## Project Status

**Current state:** Playable, playtest-verified WebGPU firing range with 8 switchable weapon packs, full keyboard/mouse + gamepad controls, and a proven Blender → `imgen` AI-restyle pipeline.

### Done & Verified
- **WebGPU firing range ([range.html](range.html))**: Live 3D range (terrain, cover, steel reactive targets, hitmarkers, recoil/sway/breathing springs, crouch `C`/`Ctrl`/`B`, Q/E lean, Walk → Sprint → Tac-Sprint, holster `X`, inspect mag `I`/`F`, reload `R`, chorded mouse ADS+Fire via `mousedown`/`mouseup`).
- **6-weapon Blender armed pack roster (`synapse_*`)**: Canonical MW2019 `65.0°` HFOV (`33.5 mm` lens) framing verified against the live-action reference (`framing_check/post_render_mw65_compare.png`), auto-probed `muzzleUV`/`ejectUV` sockets, forward C-clamp grip, baked muzzle bounce lighting, diagonal reload + bolt-slap, and hero inspect poses:
  - `1: M4 AI` (`synapse_m4a1_mw/` — **71/71 frames AI-restyled** via `tools/restyle_flipbook_imgen.py`, default weapon)
  - `2: AKM` (`synapse_akm/` — Blender 3D render, 71f)
  - `3: UMP` (`synapse_ump/` — Blender 3D render, 71f)
  - `4: M870` (`synapse_shotgun/` — Blender 3D render, 71f; 10-pellet spread, double flash, 2-stroke pump SFX, red 12ga shell ejection)
  - `5: AWM` (`synapse_awm/` — Blender 3D render, 71f; 2-stage raise into 4× optical mil-dot scope overlay with live sway/recoil)
  - `6: USP` (`synapse_usp/` — Blender 3D render, 71f; two-hand sidearm poses)
  - `7: M4 3D` (`synapse_m4a1/` — un-restyled Blender baseline, 71f)
  - `8: Video` (`flipbook_rgba/` — keyed real-life MWII M4 footage from `source.mp4` via `tools/build_video_flipbook.swift`)
- **Blender VFX atlas (`vfx/`)**: Pixel-locked muzzle flashes, warm bounce light, large ejected brass & red shotgun shells, tracers, smoke, and target sparks (`tools/render_vfx_atlas.py`).
- **Automated playtest capture**: 27.4 s 1280×720 H.264 playtest verified in [playtest_recording.mp4](playtest_recording.mp4) and [playtest_keyframes.png](playtest_keyframes.png) via `tools/record_playtest.py`.
- **Standalone reference clip viewer ([index.html](index.html))**: Scrubs the original 2,013-frame `source.mp4` atlas (`atlases/` + `manifest.json` + `clips.json`).

### Remaining / Next Up
- **AI-restyle remaining 5 Blender weapons** (`synapse_akm`, `synapse_ump`, `synapse_shotgun`, `synapse_awm`, `synapse_usp`) using `tools/restyle_flipbook_imgen.py` to match `synapse_m4a1_mw` visual fidelity.
- **External asset dependency for re-rendering**: `tools/render_armed_flipbooks.py` reads the weapon mesh blend from `/Users/btnorris/dev/data/synapse-guns/v1-blend/wepons.blend` (not vendored in this repo); all rendered PNG atlases and manifests are committed.

## Run Locally

```bash
PORT=5388 node server.mjs
# Firing range: http://127.0.0.1:5388/range.html
# Reference clip player: http://127.0.0.1:5388/index.html
```

## Pipelines & Non-Obvious Gotchas

Read the target script before editing; key invariants that are easy to break:

- **Blender flipbook rendering (`tools/render_armed_flipbooks.py`)**: Keep camera at `65.0°` HFOV (`33.5 mm` lens) so rear receivers never clip the right frame edge; run with Blender's bundled Python (system `python3` lacks `numpy`/`PIL`).
- **AI restyling (`tools/restyle_flipbook_imgen.py`)**:
  - Pass **absolute paths** to `imgen --source` (the daemon runs from its own cwd).
  - Use default `gemini-3.1-flash-image` over solid neutral grey + Blender-guided hybrid alpha matting (bordered 2×2 contact sheets).
  - Use style-anchor lock only on near-IDLE clips; use **single-source** bordered 2×2 chunks for extreme-angle clips (`SPRINT`, `TAC_SPRINT`, `EQUIP`) to prevent pose bleed.
- **Playtest recording (`tools/record_playtest.py`)**:
  - Uses Playwright (`/opt/homebrew/opt/python@3.14/bin/python3.14`) + Chrome Metal WebGPU + CDP `Page.startScreencast` piped to `/opt/homebrew/bin/ffmpeg`.
  - Always pump the event loop with `page.wait_for_timeout(...)` (never `time.sleep`) while recording, and hold LMB for ~100 ms (`tap_fire`) so single-shot weapons register across a `requestAnimationFrame` tick.
- **Chorded mouse input (`range.html`)**: Keep `mousedown`/`mouseup` (not `pointerdown`/`pointerup`) on `#gpuCanvas` so LMB fires while RMB (ADS) is held.
- **Visual QA**: Always inspect rendered `preview_sheet.png` / `playtest_keyframes.png` before calling any render, restyle, or recording task done.
