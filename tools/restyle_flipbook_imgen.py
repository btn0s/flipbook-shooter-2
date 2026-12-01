#!/usr/bin/env python3
"""
Automated Blender-to-Imgen Flipbook Restyler (Pure bpy + numpy, zero external deps!)
Bordered 2x2 contact sheets + Locked Style Anchor + Blender-Guided Hybrid Alpha Matte.

Usage:
  /Applications/Blender.app/Contents/MacOS/Blender --background \
    --python tools/restyle_flipbook_imgen.py -- \
    --src synapse_m4a1 --dst synapse_m4a1_mw --anchor imgen_test/anchor_photoreal_idle.png --label "M4A1 MW (AI)"
"""
import argparse
import concurrent.futures
import json
import os
import shutil
import subprocess
import sys
import time
import bpy
import numpy as np

CELL_W, CELL_H = 640, 360
COLS, ROWS = 6, 6
PER_PAGE = COLS * ROWS
PAGE_W, PAGE_H = CELL_W * COLS, CELL_H * ROWS
BG_F = np.array([0.52, 0.56, 0.60], dtype=np.float32)  # Clean neutral studio grey (zero green spill!)


def load_rgba_td(path, tw=None, th=None):
    """Load PNG/JPG via bpy.data.images into float32 (H, W, 4) top-down [0..1]."""
    img = bpy.data.images.load(os.path.abspath(path), check_existing=False)
    if tw is not None and th is not None and (img.size[0] != tw or img.size[1] != th):
        img.scale(tw, th)
    w, h = img.size[0], img.size[1]
    arr = np.empty(w * h * 4, dtype=np.float32)
    img.pixels.foreach_get(arr)
    bpy.data.images.remove(img)
    return arr.reshape((h, w, 4))[::-1, :, :].copy()


def save_rgba_td(arr, path, alpha=True):
    """Save float32 (H, W, 4 or 3) top-down [0..1] via bpy.data.images."""
    h, w, c = arr.shape
    if c == 3:
        rgba = np.concatenate([arr, np.ones((h, w, 1), dtype=np.float32)], axis=2)
    else:
        rgba = arr
    im = bpy.data.images.new("tmp_save", width=w, height=h, alpha=alpha)
    im.pixels.foreach_set(np.clip(rgba[::-1, :, :], 0.0, 1.0).ravel())
    im.filepath_raw = os.path.abspath(path)
    im.file_format = 'PNG'
    im.save()
    bpy.data.images.remove(im)


def morph_2d(mask_f, radius, mode="max"):
    """Fast separable 2D max/min/mean filter in pure numpy."""
    h, w = mask_f.shape
    pad = radius
    fn = np.maximum if mode == "max" else (np.minimum if mode == "min" else None)
    # Horizontal pass
    p = np.pad(mask_f, ((0, 0), (pad, pad)), mode="edge")
    if fn is not None:
        tmp = p[:, pad:pad + w].copy()
        for d in range(1, radius + 1):
            tmp = fn(tmp, p[:, pad - d:pad - d + w])
            tmp = fn(tmp, p[:, pad + d:pad + d + w])
    else:
        cs = np.cumsum(np.pad(p, ((0, 0), (1, 0))), axis=1)
        tmp = (cs[:, 2 * pad + 1:2 * pad + 1 + w] - cs[:, 0:w]) / (2 * pad + 1)
    # Vertical pass
    p2 = np.pad(tmp, ((pad, pad), (0, 0)), mode="edge")
    if fn is not None:
        out = p2[pad:pad + h, :].copy()
        for d in range(1, radius + 1):
            out = fn(out, p2[pad - d:pad - d + h, :])
            out = fn(out, p2[pad + d:pad + d + h, :])
    else:
        cs2 = np.cumsum(np.pad(p2, ((1, 0), (0, 0))), axis=0)
        out = (cs2[2 * pad + 1:2 * pad + 1 + h, :] - cs2[0:h, :]) / (2 * pad + 1)
    return out


def extract_frames(src_dir, manifest):
    frames = []
    pages = {}
    for p in range(manifest["pageCount"]):
        url = manifest["pattern"].replace("{index}", str(p).zfill(manifest["pad"]))
        fp = os.path.abspath(url)
        if not os.path.exists(fp):
            fp = os.path.join(src_dir, f"atlas_{p:02d}.png")
        pages[p] = load_rgba_td(fp)

    fpp = manifest["framesPerPage"]
    cols = manifest["cols"]
    cw, ch = manifest["cellWidth"], manifest["cellHeight"]
    for idx in range(manifest["frameCount"]):
        p = idx // fpp
        loc = idx % fpp
        c = loc % cols
        r = loc // cols
        frames.append(pages[p][r * ch:(r + 1) * ch, c * cw:(c + 1) * cw, :].copy())
    return frames


def composite_on_bg(rgba_f):
    a = rgba_f[:, :, 3:4]
    return rgba_f[:, :, :3] * a + BG_F[None, None, :] * (1.0 - a)


def build_bordered_2x2(quad_frames):
    canvas = np.broadcast_to(BG_F[None, None, :], (CELL_H * 2, CELL_W * 2, 3)).copy()
    for k, fr in enumerate(quad_frames):
        r, c = k // 2, k % 2
        canvas[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W, :] = composite_on_bg(fr)
    # Crisp 6px dark divider lines + 4px outer border to lock Gemini to exact 2x2 quadrants!
    canvas[CELL_H - 3:CELL_H + 3, :, :] = 0.08
    canvas[:, CELL_W - 3:CELL_W + 3, :] = 0.08
    canvas[0:4, :, :] = 0.08
    canvas[-4:, :, :] = 0.08
    canvas[:, 0:4, :] = 0.08
    canvas[:, -4:, :] = 0.08
    return canvas


def run_imgen_edit(sources, prompt, timeout=150):
    cmd = ["imgen", "edit", "--aspect-ratio", "16:9", "--timeout", str(timeout)]
    for s in sources:
        cmd.extend(["--source", os.path.abspath(s)])
    cmd.append(prompt)
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"imgen failed ({proc.returncode}): {proc.stdout}\n{proc.stderr}")
    data = json.loads(proc.stdout)
    if data.get("status") != "completed" or not data.get("outputs"):
        raise RuntimeError(f"imgen incomplete: {data}")
    return data["outputs"][0]["path"]


def compute_quad_iou(styled_rgb, orig_rgba):
    sub = styled_rgb[8:-8, 8:-8, :3]
    bg = np.median(sub[4:36, 4:100, :], axis=(0, 1))
    dist = np.linalg.norm(sub - bg[None, None, :], axis=2)
    gen_fg = dist > 0.055
    src_fg = orig_rgba[8:-8, 8:-8, 3] > 0.5
    inter = (gen_fg & src_fg).sum()
    union = (gen_fg | src_fg).sum()
    return float(inter) / max(1, int(union))


def guided_alpha_extract(styled_rgb, orig_rgba, is_bordered_quad=True):
    """
    Blender-guided hybrid alpha matting:
    - Core (Blender alpha eroded 2px): opaque 1.0 (zero holes inside gun metal / dark sleeves)
    - Outer (>7px outside Blender silhouette): transparent 0.0 (zero hallucinations / border lines!)
    - Edge band: smooth color-distance matte + edge color decontamination!
    """
    orig_a = orig_rgba[:, :, 3]
    core_a = morph_2d(orig_a, 2, "min") > 0.65
    allow_a = morph_2d(orig_a, 7, "max") > 0.12

    rgb_f = styled_rgb[:, :, :3].copy()
    if is_bordered_quad:
        rgb_f[0:5, :, :] = rgb_f[5:6, :, :]
        rgb_f[-5:, :, :] = rgb_f[-6:-5, :, :]
        rgb_f[:, 0:5, :] = rgb_f[:, 5:6, :]
        rgb_f[:, -5:, :] = rgb_f[:, -6:-5, :]

    sky_mask = (~allow_a)
    sky_band = sky_mask[10:70, 10:180]
    if sky_band.sum() > 100:
        bg = np.median(rgb_f[10:70, 10:180, :][sky_band], axis=0)
    else:
        bg = np.median(rgb_f[10:40, 10:90, :], axis=(0, 1))

    dist = np.linalg.norm(rgb_f - bg[None, None, :], axis=2)
    a_col = np.clip((dist - 0.035) / 0.055, 0.0, 1.0)
    soft_allow = morph_2d(morph_2d(orig_a, 4, "max"), 2, "mean")

    final_a = np.where(core_a, 1.0, np.where(allow_a, np.maximum(orig_a * 0.90, a_col * soft_allow), 0.0))
    final_a = np.clip((final_a - 0.06) / 0.90, 0.0, 1.0)

    fringe = (final_a > 0.02) & (final_a < 0.85)
    decontam = rgb_f.copy()
    if fringe.any():
        af = final_a[fringe, None]
        decontam[fringe] = np.clip((rgb_f[fringe] - bg[None, :] * (1.0 - af)) / np.maximum(af, 0.28), 0.0, 1.0)

    return np.concatenate([decontam, final_a[:, :, None]], axis=2).astype(np.float32)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else sys.argv[1:]
    ap = argparse.ArgumentParser()
    ap.add_argument("--src", required=True)
    ap.add_argument("--dst", required=True)
    ap.add_argument("--anchor", required=True)
    ap.add_argument("--label", default="M4A1 MW (AI)")
    ap.add_argument("--workers", type=int, default=2)
    args = ap.parse_args(argv)

    src_dir = os.path.abspath(args.src)
    dst_dir = os.path.abspath(args.dst)
    work_dir = os.path.join(dst_dir, "_work")
    os.makedirs(work_dir, exist_ok=True)

    with open(os.path.join(src_dir, "manifest.json")) as f:
        manifest = json.load(f)

    frames = extract_frames(src_dir, manifest)
    n_frames = len(frames)
    by_id = {c["id"]: c for c in manifest["clips"]}
    fire_flash_frames = {by_id["fire"]["start"], by_id["fire_ads"]["start"]}

    # Pre-write all 18 bordered 2x2 inputs on main thread (bpy.data.images is main-thread only!)
    chunks = []
    for ci, i in enumerate(range(0, n_frames, 4)):
        idxs = list(range(i, min(i + 4, n_frames)))
        pad_frames = [frames[j] for j in idxs]
        while len(pad_frames) < 4:
            pad_frames.append(frames[0])
        grid_path = os.path.join(work_dir, f"in_chunk_{ci:02d}.png")
        save_rgba_td(build_bordered_2x2(pad_frames), grid_path, alpha=False)
        chunks.append((ci, idxs, grid_path))

    print(f"[restyle] {n_frames} frames -> {len(chunks)} bordered 2x2 chunks (workers={args.workers})", flush=True)

    base_prompt_2x2 = (
        "Restyle Image 1 (a bordered 2x2 first-person shooter sprite sheet) to match the EXACT photorealistic "
        "Modern Warfare 2019 visual style, materials, and lighting of Image 2. "
        "CRITICAL RULES: "
        "1) STRICTLY preserve the EXACT 2x2 black divider lines and the EXACT gun position, barrel angle, sight alignment, "
        "scale, and hand placement inside every single panel of Image 1 — do NOT shift, zoom, rotate, or add/move hands! "
        "2) Only upgrade surface materials to match Image 2: dark charcoal tactical combat-shirt sleeves with realistic cloth "
        "wrinkles and black velcro wrist cuff tabs, worn sage-olive Mechanix tactical shooting gloves with stitching and finger seams, "
        "and deeply detailed matte-black anodized aluminum rifle metal with subtle edge wear. "
        "3) Keep the flat uniform solid neutral grey background inside every panel completely plain and untouched."
    )
    flash_addon = (
        " 4) Notice that some panels have warm golden-orange muzzle-flash illumination across the barrel and handguard — "
        "PRESERVE that warm orange muzzle-flash lighting on those exact panels!"
    )
    single_prompt = (
        "Restyle Image 1 (a single 3D Blender first-person weapon viewmodel frame) to match the EXACT photorealistic "
        "Modern Warfare 2019 visual style, materials, and lighting of Image 2. "
        "CRITICAL: Follow ONLY the pose, camera framing, gun position, angle, and hand silhouette of Image 1 pixel-for-pixel — "
        "do NOT copy Image 2's pose or add extra hands! Upgrade sleeves to wrinkled dark charcoal velcro-cuff combat sleeves, "
        "hands to worn sage-olive Mechanix tactical gloves, and rifle to detailed matte-black anodized metal on a plain flat neutral grey background."
    )

    # Only pass the IDLE style anchor for near-IDLE clips; Sprint/Tac-Sprint/Equip use single-source 2x2 so the model never copies IDLE's horizontal pose!
    no_anchor_frames = set()
    for cid in ("sprint", "tac_sprint", "equip"):
        if cid in by_id:
            no_anchor_frames.update(range(by_id[cid]["start"], by_id[cid]["end"] + 1))

    t0 = time.time()
    # Pass 1: Fan out all 18 bordered 2x2 imgen calls across threads (pure subprocess I/O, thread-safe!)
    chunk_artifacts = {}
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        def job(ci, idxs, gpath):
            has_flash = any(j in fire_flash_frames for j in idxs)
            use_anchor = not any(j in no_anchor_frames for j in idxs)
            if use_anchor:
                p = base_prompt_2x2 + (flash_addon if has_flash else "")
                art = run_imgen_edit([gpath, args.anchor], p)
            else:
                p = (
                    "Restyle each of the 4 bordered panels in this 2x2 first-person shooter sprite sheet into AAA photorealistic "
                    "Call of Duty Modern Warfare 2019 graphics. CRITICAL: STRICTLY preserve the EXACT 2x2 black divider lines "
                    "and the EXACT gun position, barrel angle, scale, and hand placement inside every single panel — "
                    "even when lowered diagonally, held vertically one-handed, or peeking from the bottom border! "
                    "Upgrade sleeves to wrinkled dark charcoal velcro-cuff combat sleeves, hands to worn sage-olive Mechanix tactical gloves, "
                    "and rifle to matte-black anodized aluminum on a plain flat neutral grey background."
                ) + (flash_addon if has_flash else "")
                art = run_imgen_edit([gpath], p)
            print(f"  [chunk {ci:02d}/{len(chunks)-1:02d}] completed ({idxs}, anchor={use_anchor})", flush=True)
            return ci, art
        futs = [ex.submit(job, ci, idxs, gpath) for ci, idxs, gpath in chunks]
        for fut in concurrent.futures.as_completed(futs):
            ci, art = fut.result()
            chunk_artifacts[ci] = art

    # Evaluate IoU on main thread; queue single-frame 2-source fallback for any frame with IoU < 0.78!
    quad_rgbs = {}
    quad_ious = {}
    fallback_frames = []
    for ci, idxs, _ in chunks:
        out_arr = load_rgba_td(chunk_artifacts[ci], CELL_W * 2, CELL_H * 2)
        for k, fidx in enumerate(idxs):
            r, c = k // 2, k % 2
            q = out_arr[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W, :3]
            iou = compute_quad_iou(q, frames[fidx])
            quad_rgbs[fidx] = (q, True)
            quad_ious[fidx] = iou
            if iou < 0.78:
                sf_path = os.path.join(work_dir, f"in_single_{fidx:03d}.png")
                save_rgba_td(composite_on_bg(frames[fidx]), sf_path, alpha=False)
                fallback_frames.append((fidx, sf_path))

    if fallback_frames:
        print(f"[restyle] Running single-frame 2-source fallback on {len(fallback_frames)} low-IoU frames: {[f[0] for f in fallback_frames]}", flush=True)
        fb_arts = {}
        with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
            def fb_job(fidx, sf_path):
                sp = single_prompt + (flash_addon if fidx in fire_flash_frames else "")
                return fidx, run_imgen_edit([sf_path, args.anchor], sp)
            futs = [ex.submit(fb_job, fi, sp) for fi, sp in fallback_frames]
            for fut in concurrent.futures.as_completed(futs):
                fi, art = fut.result()
                fb_arts[fi] = art
        for fidx, _ in fallback_frames:
            s_arr = load_rgba_td(fb_arts[fidx], CELL_W, CELL_H)[:, :, :3]
            s_iou = compute_quad_iou(s_arr, frames[fidx])
            print(f"  [fallback {fidx:03d}] chunk_IoU={quad_ious[fidx]:.3f} -> single_IoU={s_iou:.3f}", flush=True)
            if s_iou > quad_ious[fidx]:
                quad_rgbs[fidx] = (s_arr, False)
                quad_ious[fidx] = s_iou

    # Guided hybrid alpha extraction for all 71 frames
    restyled_rgba = [None] * n_frames
    for fidx in range(n_frames):
        q, is_quad = quad_rgbs[fidx]
        restyled_rgba[fidx] = guided_alpha_extract(q, frames[fidx], is_bordered_quad=is_quad)

    mean_iou = sum(quad_ious.values()) / n_frames
    min_iou = min(quad_ious.values())
    print(f"[restyle] Silhouette Lock Summary: mean_IoU={mean_iou:.3f}, min_IoU={min_iou:.3f}", flush=True)

    # Pack into 2x 3840x2160 RGBA atlases
    page_count = (n_frames + PER_PAGE - 1) // PER_PAGE
    for p in range(page_count):
        page = np.zeros((PAGE_H, PAGE_W, 4), dtype=np.float32)
        base = p * PER_PAGE
        cnt = min(PER_PAGE, n_frames - base)
        for loc in range(cnt):
            c = loc % COLS
            r = loc // COLS
            page[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W, :] = restyled_rgba[base + loc]
        save_rgba_td(page, os.path.join(dst_dir, f"atlas_{p:02d}.png"), alpha=True)

    out_manifest = dict(manifest)
    dst_rel = os.path.basename(dst_dir)
    out_manifest["label"] = args.label
    out_manifest["pattern"] = f"{dst_rel}/atlas_{{index}}.png"
    with open(os.path.join(dst_dir, "manifest.json"), "w") as f:
        json.dump(out_manifest, f, indent=2)

    qa_picks = [
        by_id["idle"]["start"],
        by_id["ads_hold"]["start"],
        by_id["walk"]["start"] + 2,
        by_id["sprint"]["start"] + 2,
        by_id["tac_sprint"]["start"] + 2,
        by_id["fire"]["start"],
        by_id["reload"]["start"] + 4,
        by_id["reload"]["start"] + 12,
        by_id["inspect_mag"]["start"] + 5,
    ]
    qa = np.full((CELL_H * 3, CELL_W * 3, 3), [0.62, 0.68, 0.74], dtype=np.float32)
    for k, fidx in enumerate(qa_picks):
        r, c = k // 3, k % 3
        fr = restyled_rgba[fidx]
        a = fr[:, :, 3:4]
        qa[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W, :] = fr[:, :, :3] * a + qa[r * CELL_H:(r + 1) * CELL_H, c * CELL_W:(c + 1) * CELL_W, :] * (1.0 - a)
    save_rgba_td(qa, os.path.join(dst_dir, "preview_sheet.png"), alpha=False)

    shutil.rmtree(work_dir, ignore_errors=True)
    print(f"DONE_RESTYLE {dst_rel} in {time.time() - t0:.1f}s -> {dst_dir}/preview_sheet.png", flush=True)


if __name__ == "__main__":
    main()
