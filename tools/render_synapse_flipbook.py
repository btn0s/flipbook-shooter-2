import bpy
import math
import mathutils
import os
import json
import sys

# Reusable Blender 5.2+ FPS Weapon Flipbook Reference Rig & Atlas Renderer
# Renders razor-crisp native-alpha (film_transparent=True) pose cycles for any Synapse weapon
# with exact sight-line normalization, camera FOV matching our WebGPU range, and packed RGBA atlases.

OUT_DIR = os.path.abspath("synapse_m4a1")
FRAMES_DIR = os.path.join(OUT_DIR, "frames")
os.makedirs(FRAMES_DIR, exist_ok=True)

CELL_W, CELL_H = 640, 360
COLS, ROWS = 6, 6
PER_PAGE = COLS * ROWS
PAGE_W, PAGE_H = CELL_W * COLS, CELL_H * ROWS

BLEND_PATH = os.path.expanduser("~/dev/data/synapse-guns/v1-blend/wepons.blend")
ARM_NAME = "M4A1"

bpy.ops.wm.open_mainfile(filepath=BLEND_PATH)
arm = bpy.data.objects[ARM_NAME]
keep = set([arm] + list(arm.children_recursive))
for o in bpy.data.objects:
    o.hide_render = o not in keep
    o.hide_viewport = o not in keep

# Reset armature transform and wrap under a normalized GunRoot empty:
# In arm-local space for Synapse v1 M4A1:
#   muzzle = -X (-0.5785), buttstock = +X (+0.2689), right = +Y, up = +Z
#   rear peep sight aperture center ≈ (-0.048, 0.0, 0.168)
# Rotating arm by Rz(-90 deg) maps:
#   -X -> +Y (forward downrange), +Y -> +X (right/ejection port), +Z -> +Z (up)
gun_root = bpy.data.objects.new("GunRoot", None)
bpy.context.scene.collection.objects.link(gun_root)

arm.parent = gun_root
arm.rotation_mode = 'XYZ'
arm.rotation_euler = (0.0, 0.0, math.radians(-90.0))
# Shift arm so rear sight aperture center (-0.048, 0, 0.178) sits at GunRoot origin (0, 0, 0)
# After Rz(-90): local (x, y, z) -> (y, -x, z), so (-0.048, 0, 0.178) -> (0, +0.048, 0.178)
arm.location = (0.0, -0.048, -0.1785)
arm.scale = (1.0, 1.0, 1.0)

gun_root.rotation_mode = 'XYZ'

# First-person Camera at world origin (0, 0, 0) looking straight along +Y (rot X = +90 deg)
cam_data = bpy.data.cameras.new("FPS_Cam")
cam_data.sensor_fit = 'VERTICAL'
cam_data.sensor_height = 24.0
cam_data.lens = 24.0  # crisp AAA weapon viewmodel focal length (~53 deg vFOV)
cam_data.clip_start = 0.015
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("FPS_Cam", cam_data)
bpy.context.scene.collection.objects.link(cam_obj)
cam_obj.location = (0.0, 0.0, 0.0)
cam_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
bpy.context.scene.camera = cam_obj

# Overcast outdoor range lighting (matches range.html hemisphere + soft top sun + subtle rim)
world = bpy.data.worlds.new("RangeOvercast")
bpy.context.scene.world = world
wn = world.node_tree.nodes
wl = world.node_tree.links
wn.clear()
out_w = wn.new("ShaderNodeOutputWorld")
bg_w = wn.new("ShaderNodeBackground")
bg_w.inputs[0].default_value = (0.62, 0.67, 0.73, 1.0)
bg_w.inputs[1].default_value = 1.45
wl.new(bg_w.outputs[0], out_w.inputs[0])

def add_light(name, ltype, energy, color, loc, rot_deg, size=1.0):
    ld = bpy.data.lights.new(name, type=ltype)
    ld.energy = energy
    ld.color = color
    if ltype == 'AREA':
        ld.size = size
    lo = bpy.data.objects.new(name, ld)
    lo.location = loc
    lo.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    bpy.context.scene.collection.objects.link(lo)

# Soft overcast key from top-left-front, warm dirt bounce from below, crisp edge rim from rear-right
add_light("KeyTop", "AREA", 55.0, (0.96, 0.98, 1.0), (-0.7, 0.6, 1.4), (25, -25, 0), size=1.8)
add_light("DirtBounce", "AREA", 22.0, (0.85, 0.74, 0.58), (0.0, 0.5, -0.9), (165, 0, 0), size=2.0)
add_light("RimBack", "AREA", 30.0, (0.82, 0.88, 0.96), (0.8, -0.5, 0.7), (60, 0, 130), size=1.0)

# Render settings: fast EEVEE + transparent film (razor-crisp native alpha!)
sc = bpy.context.scene
sc.render.engine = 'BLENDER_EEVEE'
sc.render.film_transparent = True
sc.render.resolution_x = CELL_W
sc.render.resolution_y = CELL_H
sc.render.resolution_percentage = 100
sc.render.image_settings.file_format = 'PNG'
sc.render.image_settings.color_mode = 'RGBA'
sc.render.image_settings.color_depth = '8'
sc.render.image_settings.compression = 15
sc.view_settings.view_transform = 'AgX'
sc.view_settings.exposure = 0.25

# Pose helper: sets GunRoot transform (in meters & degrees: pitch + = muzzle up, yaw + = muzzle left, roll + = clockwise)
# plus optional rigged bone offsets (mag_drop in m, bolt_back in m, ch_back in m)
def set_pose(loc, rot_deg, mag_drop=0.0, bolt_back=0.0, ch_back=0.0):
    gun_root.location = loc
    # In Blender with +Y forward, +X right, +Z up:
    # rot X (+) pitches muzzle UP, rot Y (+) rolls clockwise, rot Z (+) yaws muzzle LEFT
    gun_root.rotation_euler = (
        math.radians(rot_deg[0]),
        math.radians(rot_deg[1]),
        math.radians(rot_deg[2]),
    )
    for bname in ["M4A1_mag", "M4A1_bolt", "M4A1_reload_handle"]:
        pb = arm.pose.bones.get(bname)
        if pb:
            pb.location = (0.0, 0.0, 0.0)
            pb.rotation_euler = (0.0, 0.0, 0.0)

    # Note: bone local axes may differ from arm-local axes; move in armature space via matrix_basis
    def shift_bone_arm_space(bname, delta_arm):
        pb = arm.pose.bones.get(bname)
        if not pb:
            return
        # Convert delta from armature space into bone rest local space
        rot_inv = pb.bone.matrix_local.to_3x3().inverted()
        pb.location = rot_inv @ mathutils.Vector(delta_arm)

    if abs(mag_drop) > 1e-5:
        shift_bone_arm_space("M4A1_mag", (0.0, 0.0, -mag_drop))
    if abs(bolt_back) > 1e-5:
        shift_bone_arm_space("M4A1_bolt", (bolt_back, 0.0, 0.0))
    if abs(ch_back) > 1e-5:
        shift_bone_arm_space("M4A1_reload_handle", (ch_back, 0.0, 0.0))
    bpy.context.view_layer.update()

def lerp(a, b, t):
    return a + (b - a) * t

def smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)

def lerp3(a, b, t):
    return (lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t))

# Canonical anchored poses (full receiver + sights visible in IDLE/RUN/SPRINT + dead-center ADS peephole)
IDLE_LOC = (0.115, 0.215, -0.068)
IDLE_ROT = (1.2, 2.0, 2.8)

ADS_LOC  = (0.000, 0.125, -0.002)  # Dead-center eye-relief looking through rear peep sight at front A2 post!
ADS_ROT  = (0.0, 0.0, 0.0)

RUN_BASE_LOC = (0.098, 0.220, -0.078)
RUN_BASE_ROT = (-2.0, -9.0, 12.0)

SPRINT_BASE_LOC = (0.045, 0.245, -0.075)
SPRINT_BASE_ROT = (-3.0, -14.0, 36.0)

TAC_BASE_LOC = (0.045, 0.220, -0.088)
TAC_BASE_ROT = (30.0, -20.0, 32.0)

# Build clip frame definitions
clip_specs = []
all_frame_defs = []

def add_clip(cid, name, loop, frames_list, events=None, color="#f0a848"):
    start = len(all_frame_defs)
    for fdef in frames_list:
        all_frame_defs.append(fdef)
    end = len(all_frame_defs) - 1
    ev_out = []
    for ev in (events or []):
        ev_out.append({"frame": start + ev["local"], "type": ev["type"], "label": ev["label"]})
    clip_specs.append({
        "id": cid, "name": name, "start": start, "end": end,
        "loop": loop, "reverse": False, "color": color, "events": ev_out,
    })

# 1. IDLE (1 crisp static keyframe — camera juice handles breathing!)
add_clip("idle", "Idle (Hipfire)", "hold", [
    {"loc": IDLE_LOC, "rot": IDLE_ROT},
], color="#46c97d")

# 2. ADS_IN (5 frames IDLE -> ADS; reversed for ADS_OUT, last frame = ADS hold!)
ads_frames = []
for i in range(6):
    t = smoothstep(i / 5.0)
    # Slight arc lift mid-transition for weighty shouldering feel
    arc = math.sin(t * math.pi)
    loc = lerp3(IDLE_LOC, ADS_LOC, t)
    loc = (loc[0], loc[1] - arc * 0.015, loc[2] + arc * 0.010)
    rot = lerp3(IDLE_ROT, ADS_ROT, t)
    rot = (rot[0] + arc * 1.5, rot[1] - arc * 5.0, rot[2])
    ads_frames.append({"loc": loc, "rot": rot})
add_clip("ads_in", "ADS Transition", "once", ads_frames, color="#38bdf8")

# 3. RUN (8-frame figure-8 low-ready jog loop)
run_frames = []
for i in range(8):
    ph = (i / 8.0) * math.tau
    loc = (
        RUN_BASE_LOC[0] + math.cos(ph) * 0.022,
        RUN_BASE_LOC[1] + math.sin(ph * 2.0) * 0.010,
        RUN_BASE_LOC[2] - abs(math.sin(ph)) * 0.024,
    )
    rot = (
        RUN_BASE_ROT[0] + math.sin(ph * 2.0) * 2.4,
        RUN_BASE_ROT[1] + math.cos(ph) * 5.0,
        RUN_BASE_ROT[2] + math.cos(ph) * 3.5,
    )
    run_frames.append({"loc": loc, "rot": rot})
add_clip("run", "Run (Low-Ready)", "loop", run_frames, color="#22d3ee")

# 4. SPRINT (8-frame across-chest sprint cycle)
sprint_frames = []
for i in range(8):
    ph = (i / 8.0) * math.tau
    loc = (
        SPRINT_BASE_LOC[0] + math.cos(ph) * 0.034,
        SPRINT_BASE_LOC[1] + math.sin(ph * 2.0) * 0.016,
        SPRINT_BASE_LOC[2] + math.sin(ph * 2.0) * 0.026,
    )
    rot = (
        SPRINT_BASE_ROT[0] + math.sin(ph * 2.0) * 4.5,
        SPRINT_BASE_ROT[1] + math.cos(ph) * 7.5,
        SPRINT_BASE_ROT[2] + math.cos(ph) * 5.5,
    )
    sprint_frames.append({"loc": loc, "rot": rot})
add_clip("sprint", "Sprint", "loop", sprint_frames, color="#f59e0b")

# 5. TAC_SPRINT (8-frame MWII muzzle-high tactical sprint cycle)
tac_frames = []
for i in range(8):
    ph = (i / 8.0) * math.tau
    loc = (
        TAC_BASE_LOC[0] + math.cos(ph) * 0.032,
        TAC_BASE_LOC[1] + math.sin(ph * 2.0) * 0.014,
        TAC_BASE_LOC[2] + math.sin(ph * 2.0) * 0.028,
    )
    rot = (
        TAC_BASE_ROT[0] + math.sin(ph * 2.0) * 5.0,
        TAC_BASE_ROT[1] + math.cos(ph) * 8.0,
        TAC_BASE_ROT[2] + math.cos(ph) * 4.5,
    )
    tac_frames.append({"loc": loc, "rot": rot})
add_clip("tac_sprint", "Tactical Sprint", "loop", tac_frames, color="#ef4444")

# 6. FIRE (3 frames: hipfire kick + bolt reciprocating back)
fire_frames = [
    {"loc": (IDLE_LOC[0], IDLE_LOC[1] - 0.032, IDLE_LOC[2] + 0.008), "rot": (IDLE_ROT[0] + 4.5, IDLE_ROT[1] + 2.5, IDLE_ROT[2] - 0.8), "bolt": 0.065},
    {"loc": (IDLE_LOC[0], IDLE_LOC[1] - 0.016, IDLE_LOC[2] + 0.004), "rot": (IDLE_ROT[0] + 2.2, IDLE_ROT[1] + 1.0, IDLE_ROT[2]), "bolt": 0.025},
    {"loc": IDLE_LOC, "rot": IDLE_ROT, "bolt": 0.0},
]
add_clip("fire", "Fire (Hipfire)", "once", fire_frames, color="#fb923c")

# 7. FIRE_ADS (3 frames: tight ADS kick + bolt back)
fire_ads_frames = [
    {"loc": (ADS_LOC[0], ADS_LOC[1] - 0.024, ADS_LOC[2] + 0.004), "rot": (2.8, 1.4, 0.0), "bolt": 0.065},
    {"loc": (ADS_LOC[0], ADS_LOC[1] - 0.010, ADS_LOC[2] + 0.001), "rot": (1.2, 0.5, 0.0), "bolt": 0.025},
    {"loc": ADS_LOC, "rot": ADS_ROT, "bolt": 0.0},
]
add_clip("fire_ads", "Fire (ADS)", "once", fire_ads_frames, color="#fb923c")

# 8. RELOAD (16 frames: cant rifle, drop mag, seat fresh mag, rack charging handle + bolt, settle)
RL_LOC = (0.045, 0.235, -0.055)
RL_ROT = (16.0, -26.0, 22.0)
reload_frames = []
for i in range(16):
    if i < 3:
        t = smoothstep(i / 2.5)
        loc, rot = lerp3(IDLE_LOC, RL_LOC, t), lerp3(IDLE_ROT, RL_ROT, t)
        mag, bolt, ch = 0.0, 0.0, 0.0
    elif i < 6:
        t = smoothstep((i - 2) / 3.0)
        loc = (RL_LOC[0], RL_LOC[1], RL_LOC[2] - math.sin(t * math.pi) * 0.012)
        rot = (RL_ROT[0] + t * 3.0, RL_ROT[1] - t * 4.0, RL_ROT[2])
        mag, bolt, ch = t * 0.30, 0.0, 0.0
    elif i < 10:
        t = smoothstep((i - 6) / 3.0)
        loc = (RL_LOC[0], RL_LOC[1], RL_LOC[2] + (1.0 - t) * 0.006)
        rot = (RL_ROT[0] + (1.0 - t) * 3.0, RL_ROT[1] - (1.0 - t) * 4.0, RL_ROT[2])
        mag, bolt, ch = (1.0 - t) * 0.30, 0.0, 0.0
    elif i < 13:
        # Rack charging handle + bolt back & release
        t = smoothstep((i - 9) / 2.0) if i < 12 else 0.0
        loc = (RL_LOC[0] + 0.015, RL_LOC[1] - t * 0.014, RL_LOC[2] + 0.008)
        rot = (RL_ROT[0] - 4.0, RL_ROT[1] + 10.0, RL_ROT[2] - 4.0)
        mag, bolt, ch = 0.0, t * 0.065, t * 0.075
    else:
        t = smoothstep((i - 12) / 3.0)
        loc, rot = lerp3((RL_LOC[0] + 0.015, RL_LOC[1], RL_LOC[2] + 0.008), IDLE_LOC, t), lerp3((RL_ROT[0] - 4.0, RL_ROT[1] + 10.0, RL_ROT[2] - 4.0), IDLE_ROT, t)
        mag, bolt, ch = 0.0, 0.0, 0.0
    reload_frames.append({"loc": loc, "rot": rot, "mag": mag, "bolt": bolt, "ch": ch})

add_clip("reload", "Reload (Rigged Mag + CH)", "once", reload_frames, events=[
    {"local": 4, "type": "mag_out", "label": "Mag Out"},
    {"local": 9, "type": "mag_in", "label": "Mag Seat"},
    {"local": 12, "type": "ammo_refill", "label": "Bolt Release"},
], color="#eab308")

# 9. EQUIP (6 frames from low off-screen into IDLE; reversed for HOLSTER)
EQ_LOC = (0.14, 0.28, -0.34)
EQ_ROT = (-38.0, 12.0, 8.0)
equip_frames = []
for i in range(6):
    t = smoothstep(i / 5.0)
    equip_frames.append({"loc": lerp3(EQ_LOC, IDLE_LOC, t), "rot": lerp3(EQ_ROT, IDLE_ROT, t)})
add_clip("equip", "Equip", "once", equip_frames, color="#a78bfa")

# Derived reverse clips: ads_out & holster
ads_spec = next(c for c in clip_specs if c["id"] == "ads_in")
clip_specs.append({
    "id": "ads_hold", "name": "ADS Hold", "start": ads_spec["end"], "end": ads_spec["end"],
    "loop": "hold", "reverse": False, "color": "#38bdf8", "events": [],
})
clip_specs.append({
    "id": "ads_out", "name": "ADS Exit", "start": ads_spec["start"], "end": ads_spec["end"],
    "loop": "once", "reverse": True, "color": "#38bdf8", "events": [],
})
eq_spec = next(c for c in clip_specs if c["id"] == "equip")
clip_specs.append({
    "id": "holster", "name": "Holster", "start": eq_spec["start"], "end": eq_spec["end"],
    "loop": "once", "reverse": True, "color": "#94a3b8", "events": [],
})
clip_specs.append({
    "id": "holstered", "name": "Holstered", "start": -1, "end": -1,
    "loop": "hold", "reverse": False, "color": "#64748b", "events": [],
})

total_frames = len(all_frame_defs)
print(f"Rendering {total_frames} Synapse {ARM_NAME} flipbook frames at {CELL_W}x{CELL_H} RGBA...")

frame_paths = []
for idx, fdef in enumerate(all_frame_defs):
    set_pose(
        fdef["loc"], fdef["rot"],
        mag_drop=fdef.get("mag", 0.0),
        bolt_back=fdef.get("bolt", 0.0),
        ch_back=fdef.get("ch", 0.0),
    )
    out_fp = os.path.join(FRAMES_DIR, f"frame_{idx:03d}.png")
    sc.render.filepath = out_fp
    bpy.ops.render.render(write_still=True)
    frame_paths.append(out_fp)

# Pack into 3840x2160 RGBA atlas sheets using numpy via Blender's image API (zero external deps!)
import numpy as np

page_count = (total_frames + PER_PAGE - 1) // PER_PAGE
for p in range(page_count):
    page_arr = np.zeros((PAGE_H, PAGE_W, 4), dtype=np.float32)
    base = p * PER_PAGE
    cnt = min(PER_PAGE, total_frames - base)
    for local in range(cnt):
        img = bpy.data.images.load(frame_paths[base + local], check_existing=False)
        px = np.empty(CELL_W * CELL_H * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        bpy.data.images.remove(img)
        tile = px.reshape((CELL_H, CELL_W, 4))
        # Blender image pixels are bottom-up; row 0 of atlas is TOP of PNG -> y_flip!
        col = local % COLS
        row = local // COLS
        # Top-down row -> bottom-up slice in Blender image array
        y_bot = (ROWS - 1 - row) * CELL_H
        x_lft = col * CELL_W
        page_arr[y_bot:y_bot + CELL_H, x_lft:x_lft + CELL_W, :] = tile

    out_img = bpy.data.images.new(f"Atlas_{p:02d}", width=PAGE_W, height=PAGE_H, alpha=True)
    out_img.pixels.foreach_set(page_arr.ravel())
    out_img.filepath_raw = os.path.join(OUT_DIR, f"atlas_{p:02d}.png")
    out_img.file_format = 'PNG'
    out_img.save()
    bpy.data.images.remove(out_img)
    print(f"Packed synapse_m4a1/atlas_{p:02d}.png ({cnt} frames)")

# Save manifest.json
manifest = {
    "weapon": ARM_NAME,
    "source": BLEND_PATH,
    "fps": 15,
    "magSize": 30,
    "frameCount": total_frames,
    "cellWidth": CELL_W,
    "cellHeight": CELL_H,
    "cols": COLS,
    "rows": ROWS,
    "framesPerPage": PER_PAGE,
    "pageWidth": PAGE_W,
    "pageHeight": PAGE_H,
    "pageCount": page_count,
    "pattern": "synapse_m4a1/atlas_{index}.png",
    "pad": 2,
    "clips": clip_specs,
}
with open(os.path.join(OUT_DIR, "manifest.json"), "w") as f:
    json.dump(manifest, f, indent=2)

# Also build a crisp 3x2 keyframe preview board (IDLE, ADS, RUN, SPRINT, TAC_SPRINT, RELOAD) on overcast sky
key_indices = [
    ("IDLE", next(c["start"] for c in clip_specs if c["id"] == "idle")),
    ("ADS", next(c["end"] for c in clip_specs if c["id"] == "ads_in")),
    ("RUN", next(c["start"] + 2 for c in clip_specs if c["id"] == "run")),
    ("SPRINT", next(c["start"] + 2 for c in clip_specs if c["id"] == "sprint")),
    ("TAC SPRINT", next(c["start"] + 2 for c in clip_specs if c["id"] == "tac_sprint")),
    ("RELOAD", next(c["start"] + 5 for c in clip_specs if c["id"] == "reload")),
]
pw, ph = CELL_W * 3, CELL_H * 2
sheet = np.zeros((ph, pw, 4), dtype=np.float32)
# Soft overcast sky background so edges & sight aperture pop cleanly
sheet[:, :, 0] = 0.68
sheet[:, :, 1] = 0.73
sheet[:, :, 2] = 0.79
sheet[:, :, 3] = 1.0
for k, (lbl, fidx) in enumerate(key_indices):
    img = bpy.data.images.load(frame_paths[fidx], check_existing=False)
    px = np.empty(CELL_W * CELL_H * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    tile = px.reshape((CELL_H, CELL_W, 4))
    a = tile[:, :, 3:4]
    col = k % 3
    row = k // 3
    y_bot = (1 - row) * CELL_H
    x_lft = col * CELL_W
    bg_slice = sheet[y_bot:y_bot + CELL_H, x_lft:x_lft + CELL_W, :3]
    sheet[y_bot:y_bot + CELL_H, x_lft:x_lft + CELL_W, :3] = tile[:, :, :3] * a + bg_slice * (1.0 - a)

p_img = bpy.data.images.new("PreviewSheet", width=pw, height=ph, alpha=False)
p_img.pixels.foreach_set(sheet.ravel())
p_img.filepath_raw = os.path.join(OUT_DIR, "preview_sheet.png")
p_img.file_format = 'PNG'
p_img.save()
bpy.data.images.remove(p_img)
print("Saved synapse_m4a1/preview_sheet.png")
