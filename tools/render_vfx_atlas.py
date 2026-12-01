import bpy
import bmesh
import math
import random
import mathutils
import numpy as np
import os
import json
import shutil

# ==============================================================================
# Blender 5.2+ 3D VFX Sprite Atlas Renderer (vfx/vfx_atlas.png — 4x4 = 16 tiles)
# Row 0 (0..3):  4 M4A1 A2-Birdcage multi-prong star muzzle flash variants
# Row 1 (4..7):  4 USP .45 compact gas-jet muzzle flash variants
# Row 2 (8..11): 4 Soft wispy barrel smoke puffs (varying curl/density)
# Row 3 (12..15): 5.56 bottleneck brass casing (2 angles) + .45 ACP brass casing (2 angles)
# ==============================================================================

OUT_DIR = os.path.abspath("vfx")
TMP_DIR = os.path.join(OUT_DIR, "_tmp")
if os.path.exists(TMP_DIR):
    shutil.rmtree(TMP_DIR)
os.makedirs(TMP_DIR, exist_ok=True)

TILE = 256
COLS, ROWS = 4, 4

def fresh_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.film_transparent = True
    sc.render.resolution_x = TILE
    sc.render.resolution_y = TILE
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'Standard'
    sc.view_settings.exposure = 0.0

    cam_data = bpy.data.cameras.new("VFX_Cam")
    cam_data.type = 'ORTHO'
    cam_data.ortho_scale = 2.4
    cam_obj = bpy.data.objects.new("VFX_Cam", cam_data)
    sc.collection.objects.link(cam_obj)
    cam_obj.location = (0.0, -4.0, 0.0)
    cam_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    sc.camera = cam_obj
    return sc, cam_obj

def make_flash_mat(name, seed=0.0, temp_shift=0.0):
    mat = bpy.data.materials.new(name)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix_sh = nt.nodes.new("ShaderNodeMixShader")
    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Strength"].default_value = 1.0

    geom = nt.nodes.new("ShaderNodeNewGeometry")
    # True radial distance from world origin (0,0,0) across both core & petals!
    vlen = nt.nodes.new("ShaderNodeVectorMath")
    vlen.operation = 'LENGTH'
    map_r = nt.nodes.new("ShaderNodeMapRange")
    map_r.inputs["From Min"].default_value = 0.0
    map_r.inputs["From Max"].default_value = 1.05
    map_r.inputs["To Min"].default_value = 1.0
    map_r.inputs["To Max"].default_value = 0.0
    map_r.clamp = True

    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 5.2
    noise.inputs["Detail"].default_value = 7.0
    noise.inputs["Roughness"].default_value = 0.62
    noise.inputs["Distortion"].default_value = 1.1
    n_map = nt.nodes.new("ShaderNodeMapRange")
    n_map.inputs["From Min"].default_value = 0.22
    n_map.inputs["From Max"].default_value = 0.80
    n_map.inputs["To Min"].default_value = 0.48
    n_map.inputs["To Max"].default_value = 1.15
    n_map.clamp = True

    math_mul = nt.nodes.new("ShaderNodeMath")
    math_mul.operation = 'MULTIPLY'

    ramp_col = nt.nodes.new("ShaderNodeValToRGB")
    elems = ramp_col.color_ramp.elements
    elems[0].position = 0.08; elems[0].color = (0.96, 0.16, 0.01, 1.0)
    e1 = ramp_col.color_ramp.elements.new(0.45)
    e1.color = (1.0, 0.48 + temp_shift, 0.04, 1.0)
    e2 = ramp_col.color_ramp.elements.new(0.76)
    e2.color = (1.0, 0.84, 0.34, 1.0)
    elems[1].position = 0.92; elems[1].color = (1.0, 0.98, 0.90, 1.0)

    ramp_alpha = nt.nodes.new("ShaderNodeValToRGB")
    ae = ramp_alpha.color_ramp.elements
    ae[0].position = 0.05; ae[0].color = (0, 0, 0, 1)
    ae[1].position = 0.45; ae[1].color = (1, 1, 1, 1)

    nt.links.new(geom.outputs["Position"], noise.inputs["Vector"])
    nt.links.new(geom.outputs["Position"], vlen.inputs[0])
    nt.links.new(vlen.outputs["Value"], map_r.inputs["Value"])
    nt.links.new(noise.outputs["Fac"], n_map.inputs["Value"])
    nt.links.new(map_r.outputs["Result"], math_mul.inputs[0])
    nt.links.new(n_map.outputs["Result"], math_mul.inputs[1])
    nt.links.new(math_mul.outputs["Value"], ramp_col.inputs["Fac"])
    nt.links.new(math_mul.outputs["Value"], ramp_alpha.inputs["Fac"])
    nt.links.new(ramp_col.outputs["Color"], emit.inputs["Color"])
    nt.links.new(ramp_alpha.outputs["Color"], mix_sh.inputs["Fac"])
    nt.links.new(trans.outputs["BSDF"], mix_sh.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])
    return mat

def add_petal_mesh(name, length, width, angle_deg, tilt_deg, mat, jitter=0.0):
    bm = bmesh.new()
    # Sculpted jagged flame teardrop petal along +X in X-Z plane
    segs = 8
    verts_top, verts_bot = [], []
    for i in range(segs + 1):
        t = i / segs
        x = t * length
        # Taper smoothly from hot root to sharp wispy tip
        w = width * math.sin(math.pow(t, 0.65) * math.pi) * (1.0 + math.sin(t * 17.0 + jitter) * 0.18)
        verts_top.append(bm.verts.new((x, 0.0,  w)))
        verts_bot.append(bm.verts.new((x, 0.0, -w)))
    for i in range(segs):
        bm.faces.new((verts_bot[i], verts_bot[i + 1], verts_top[i + 1], verts_top[i]))
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh); bm.free()
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.rotation_euler = (math.radians(tilt_deg), math.radians(angle_deg), 0.0)
    obj.data.materials.append(mat)
    return obj

def render_flash(idx, style, seed):
    sc, _ = fresh_scene()
    rng = random.Random(seed)
    mat_outer = make_flash_mat(f"FlashOuter_{idx}", seed=seed, temp_shift=-0.04)
    mat_core  = make_flash_mat(f"FlashCore_{idx}",  seed=seed + 11, temp_shift=0.14)

    # Central hot core burst
    bpy.ops.mesh.primitive_uv_sphere_add(segments=20, ring_count=12, radius=0.28 if style == "rifle" else 0.24)
    core = bpy.context.active_object
    core.scale = (1.0, 0.3, 1.0)
    core.data.materials.append(mat_core)

    if style == "rifle":
        # M4A1 A2 birdcage 5-port radial star + random secondary sparks/jets
        base_angles = [18, 86, 154, 224, 296]
        for k, ang in enumerate(base_angles):
            a = ang + rng.uniform(-16, 16)
            ln = rng.uniform(0.68, 1.04)
            wd = rng.uniform(0.14, 0.24)
            add_petal_mesh(f"Petal_{k}", ln, wd, a, rng.uniform(-18, 18), mat_outer, jitter=rng.uniform(0, 10))
        # Extra jagged micro-wisps
        for k in range(4):
            add_petal_mesh(f"Wisp_{k}", rng.uniform(0.45, 0.78), rng.uniform(0.06, 0.12),
                           rng.uniform(0, 360), rng.uniform(-20, 20), mat_core, jitter=rng.uniform(0, 10))
    else:
        # USP .45 tighter high-velocity gas jet (3–4 short punchy lobes + hot core)
        for k in range(4):
            a = k * 90 + rng.uniform(-24, 24)
            ln = rng.uniform(0.44, 0.72)
            wd = rng.uniform(0.14, 0.22)
            add_petal_mesh(f"PPetal_{k}", ln, wd, a, rng.uniform(-14, 14), mat_outer, jitter=rng.uniform(0, 10))
        for k in range(3):
            add_petal_mesh(f"PWisp_{k}", rng.uniform(0.32, 0.56), rng.uniform(0.06, 0.10),
                           rng.uniform(0, 360), rng.uniform(-15, 15), mat_core, jitter=rng.uniform(0, 10))

    fp = os.path.join(TMP_DIR, f"tile_{idx:02d}.png")
    sc.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    return fp

def render_smoke(idx, seed):
    sc, _ = fresh_scene()
    mat = bpy.data.materials.new(f"Smoke_{idx}")
    nt = mat.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    mix_sh = nt.nodes.new("ShaderNodeMixShader")
    trans = nt.nodes.new("ShaderNodeBsdfTransparent")
    emit = nt.nodes.new("ShaderNodeEmission")
    emit.inputs["Color"].default_value = (0.76, 0.78, 0.80, 1.0)
    emit.inputs["Strength"].default_value = 0.85

    tc = nt.nodes.new("ShaderNodeTexCoord")
    mapping = nt.nodes.new("ShaderNodeMapping")
    mapping.inputs["Location"].default_value = (seed * 1.7, seed * 0.9, seed * 2.3)
    grad = nt.nodes.new("ShaderNodeTexGradient")
    grad.gradient_type = 'SPHERICAL'
    noise = nt.nodes.new("ShaderNodeTexNoise")
    noise.inputs["Scale"].default_value = 2.6 + (idx % 4) * 0.4
    noise.inputs["Detail"].default_value = 8.0
    noise.inputs["Roughness"].default_value = 0.62
    noise.inputs["Distortion"].default_value = 1.6

    mul = nt.nodes.new("ShaderNodeMath"); mul.operation = 'MULTIPLY'
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    re = ramp.color_ramp.elements
    re[0].position = 0.14; re[0].color = (0, 0, 0, 1)
    re[1].position = 0.72; re[1].color = (0.72, 0.72, 0.72, 1)

    nt.links.new(tc.outputs["Object"], grad.inputs["Vector"])
    nt.links.new(tc.outputs["Object"], mapping.inputs["Vector"])
    nt.links.new(mapping.outputs["Vector"], noise.inputs["Vector"])
    nt.links.new(grad.outputs["Fac"], mul.inputs[0])
    nt.links.new(noise.outputs["Fac"], mul.inputs[1])
    nt.links.new(mul.outputs["Value"], ramp.inputs["Fac"])
    nt.links.new(ramp.outputs["Color"], mix_sh.inputs["Fac"])
    nt.links.new(trans.outputs["BSDF"], mix_sh.inputs[1])
    nt.links.new(emit.outputs["Emission"], mix_sh.inputs[2])
    nt.links.new(mix_sh.outputs["Shader"], out.inputs["Surface"])

    bpy.ops.mesh.primitive_plane_add(size=2.1)
    pl = bpy.context.active_object
    pl.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    pl.data.materials.append(mat)

    fp = os.path.join(TMP_DIR, f"tile_{idx:02d}.png")
    sc.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    return fp

def render_brass(idx, is_pistol, rot_deg):
    sc, cam = fresh_scene()
    cam.data.ortho_scale = 1.55

    # Warm reflective range studio lighting for gleaming metallic brass!
    world = bpy.data.worlds.new("BrassWorld")
    sc.world = world
    wn, wl = world.node_tree.nodes, world.node_tree.links
    wn.clear()
    ow = wn.new("ShaderNodeOutputWorld"); bg = wn.new("ShaderNodeBackground")
    bg.inputs[0].default_value = (0.45, 0.48, 0.52, 1.0); bg.inputs[1].default_value = 1.0
    wl.new(bg.outputs[0], ow.inputs[0])
    for name, en, col, loc in [
        ("Key", 180.0, (1.0, 0.94, 0.80), (-1.5, -2.5, 2.0)),
        ("Rim", 140.0, (0.85, 0.92, 1.0), ( 2.0, -1.5, -1.5)),
    ]:
        ld = bpy.data.lights.new(name, type='AREA'); ld.energy = en; ld.color = col; ld.size = 2.0
        lo = bpy.data.objects.new(name, ld); lo.location = loc
        lo.rotation_euler = (math.radians(65), 0, math.radians(-30 if loc[0] < 0 else 30))
        sc.collection.objects.link(lo)

    mat = bpy.data.materials.new(f"Brass_{idx}")
    nt = mat.node_tree; nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = (0.86, 0.66, 0.24, 1.0)
    bsdf.inputs["Metallic"].default_value = 0.94
    bsdf.inputs["Roughness"].default_value = 0.24
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])

    # Lathe actual brass casing profile (5.56 bottleneck vs stubby .45 ACP!)
    bm = bmesh.new()
    if is_pistol:
        profile = [(-0.34, 0.14), (-0.34, 0.18), (-0.28, 0.18), (-0.25, 0.15), (-0.22, 0.175), (0.34, 0.175), (0.34, 0.145), (0.28, 0.145)]
    else:
        profile = [(-0.56, 0.10), (-0.56, 0.13), (-0.50, 0.13), (-0.47, 0.105), (-0.44, 0.13), (0.14, 0.125), (0.28, 0.088), (0.52, 0.088), (0.52, 0.070)]
    segs = 24
    rings = []
    for z, r in profile:
        ring = [bm.verts.new((math.cos(a) * r, math.sin(a) * r, z)) for a in [i * math.tau / segs for i in range(segs)]]
        rings.append(ring)
    for k in range(len(rings) - 1):
        for i in range(segs):
            ni = (i + 1) % segs
            bm.faces.new((rings[k][i], rings[k][ni], rings[k + 1][ni], rings[k + 1][i]))
    bm.faces.new(rings[0][::-1])
    for f in bm.faces: f.smooth = True
    mesh = bpy.data.meshes.new("BrassMesh")
    bm.to_mesh(mesh); bm.free()
    obj = bpy.data.objects.new("Brass", mesh)
    sc.collection.objects.link(obj)
    obj.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    obj.data.materials.append(mat)

    fp = os.path.join(TMP_DIR, f"tile_{idx:02d}.png")
    sc.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    return fp

tile_paths = []
for i in range(4): tile_paths.append(render_flash(i, "rifle", 101 + i * 17))
for i in range(4): tile_paths.append(render_flash(4 + i, "pistol", 205 + i * 23))
for i in range(4): tile_paths.append(render_smoke(8 + i, 31 + i * 13))
tile_paths.append(render_brass(12, False, (22, 62, 15)))
tile_paths.append(render_brass(13, False, (-28, 78, -20)))
tile_paths.append(render_brass(14, True,  (24, 58, 12)))
tile_paths.append(render_brass(15, True,  (-25, 74, -18)))

# Pack 4x4 atlas (1024x1024 RGBA)
page_w, page_h = TILE * COLS, TILE * ROWS
atlas = np.zeros((page_h, page_w, 4), dtype=np.float32)
for idx, fp in enumerate(tile_paths):
    img = bpy.data.images.load(fp, check_existing=False)
    px = np.empty(TILE * TILE * 4, dtype=np.float32)
    img.pixels.foreach_get(px)
    bpy.data.images.remove(img)
    tile = px.reshape((TILE, TILE, 4))
    col = idx % COLS
    row = idx // COLS
    y_bot = (ROWS - 1 - row) * TILE
    x_lft = col * TILE
    atlas[y_bot:y_bot + TILE, x_lft:x_lft + TILE, :] = tile

out_img = bpy.data.images.new("VFXAtlas", width=page_w, height=page_h, alpha=True)
out_img.pixels.foreach_set(atlas.ravel())
out_fp = os.path.join(OUT_DIR, "vfx_atlas.png")
out_img.filepath_raw = out_fp
out_img.file_format = 'PNG'
out_img.save()
bpy.data.images.remove(out_img)

manifest = {
    "atlas": "vfx/vfx_atlas.png",
    "width": page_w,
    "height": page_h,
    "cols": COLS,
    "rows": ROWS,
    "tiles": {
        "flash_rifle":  [0, 1, 2, 3],
        "flash_pistol": [4, 5, 6, 7],
        "smoke":        [8, 9, 10, 11],
        "brass_rifle":  [12, 13],
        "brass_pistol": [14, 15],
    },
}
with open(os.path.join(OUT_DIR, "manifest.json"), "w") as f:
    json.dump(manifest, f, indent=2)

shutil.rmtree(TMP_DIR, ignore_errors=True)
print("SAVED_VFX_ATLAS", out_fp)
