import bpy
import bmesh
import math
import mathutils
from bpy_extras.object_utils import world_to_camera_view
import numpy as np
import os
import json
import sys
import shutil

# ==============================================================================
# Unified Armed Blender 5.2+ FPS Flipbook Renderer (6 Weapons: M4A1, AKM, UMP, Shotgun, AWM, USP)
# - Slim continuous organic human arms (MESH_PC_03.glb) with razor-straight wrist cuff
# - 16.5mm Video-M4 pixel-locked optical framing
# - Auto-probed mesh muzzle tip (sub-pixel exact muzzleUV + baked warm bounce light!)
# - Supports v1 (-X forward) & v2 (+Y forward) Synapse packs + pump-action & bolt-action!
# ==============================================================================

BLEND_V1 = os.path.expanduser("~/dev/data/synapse-guns/v1-blend/wepons.blend")
BLEND_V2 = os.path.expanduser("~/dev/data/synapse-guns/v2/weapons_pack_vol2.blend")
CHAR_GLB = os.path.expanduser("~/dev/data/fab-assets/stylized-character-kit-casual-01-57235005/meshes/SCK_Casual01/Models/Premade_Characters/MESH_PC_03.glb")

CELL_W, CELL_H = 640, 360
COLS, ROWS = 6, 6
PER_PAGE = COLS * ROWS
PAGE_W, PAGE_H = CELL_W * COLS, CELL_H * ROWS

def lerp(a, b, t):
    return a + (b - a) * t

def lerp3(a, b, t):
    return (lerp(a[0], b[0], t), lerp(a[1], b[1], t), lerp(a[2], b[2], t))

def lerp_vec(a, b, t):
    return a.lerp(b, t)

def smoothstep(t):
    t = max(0.0, min(1.0, t))
    return t * t * (3.0 - 2.0 * t)

def probe_muzzle_local(gun_arm, gun_mesh):
    """Exact centroid of the frontmost 1.5 cm of barrel vertices in GunRoot space (+Y forward)."""
    M = gun_arm.matrix_local @ gun_mesh.matrix_local
    pts = [M @ v.co for v in gun_mesh.data.vertices]
    max_y = max(p.y for p in pts)
    tip_pts = [p for p in pts if p.y >= max_y - 0.015]
    c = sum(tip_pts, mathutils.Vector((0, 0, 0))) / len(tip_pts)
    return mathutils.Vector((c.x, max_y + 0.012, c.z))

def setup_scene(blend_path, weapon_name, rot_z_deg, sight_y_shift, sight_z_offset):
    bpy.ops.wm.open_mainfile(filepath=blend_path)
    gun_arm = bpy.data.objects[weapon_name]
    gun_keep = set([gun_arm] + list(gun_arm.children_recursive))
    for o in list(bpy.data.objects):
        if o not in gun_keep:
            bpy.data.objects.remove(o, do_unlink=True)

    gun_mesh = max((c for c in gun_arm.children_recursive if c.type == 'MESH'), key=lambda o: len(o.data.vertices))

    gun_root = bpy.data.objects.new("GunRoot", None)
    bpy.context.scene.collection.objects.link(gun_root)
    gun_root.rotation_mode = 'XYZ'

    gun_arm.parent = gun_root
    gun_arm.rotation_mode = 'XYZ'
    gun_arm.rotation_euler = (0.0, 0.0, math.radians(rot_z_deg))
    gun_arm.location = (0.0, sight_y_shift, -sight_z_offset)
    gun_arm.scale = (1.0, 1.0, 1.0)
    bpy.context.view_layer.update()

    muzzle_local = probe_muzzle_local(gun_arm, gun_mesh)

    # Import slim continuous organic human arms (MESH_PC_03.glb)
    before_objs = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=CHAR_GLB)
    imported = [o for o in bpy.data.objects if o not in before_objs]
    char_arm = next(o for o in imported if o.type == 'ARMATURE')
    char_mesh = max((o for o in imported if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    for o in imported:
        if o not in (char_arm, char_mesh):
            bpy.data.objects.remove(o, do_unlink=True)
    char_mesh.hide_render = False
    char_mesh.hide_viewport = False

    char_arm.rotation_mode = 'XYZ'
    char_arm.rotation_euler = (0.0, 0.0, math.radians(180.0))
    char_arm.scale = (0.88, 0.88, 0.88)
    char_arm.location = (-0.01, 0.22, -1.53)
    bpy.context.view_layer.update()

    arm_vg_keywords = ("upperarm", "lowerarm", "hand", "thumb", "index", "middle", "ring", "pinky")
    keep_vg = {vg.index for vg in char_mesh.vertex_groups if any(k in vg.name.lower() for k in arm_vg_keywords)}

    def make_mat(name, rgba, rough, noise_scale=220.0, bump_strength=0.22, cloth_folds=False):
        mat = bpy.data.materials.new(name)
        nt = mat.node_tree; nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = rough
        bsdf.inputs["Metallic"].default_value = 0.0
        if "Sheen Weight" in bsdf.inputs:
            bsdf.inputs["Sheen Weight"].default_value = 0.16
        tex_coord = nt.nodes.new("ShaderNodeTexCoord")
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = noise_scale
        noise.inputs["Detail"].default_value = 8.0
        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = bump_strength
        bump.inputs["Distance"].default_value = 0.004
        nt.links.new(tex_coord.outputs["Object"], noise.inputs["Vector"])
        if cloth_folds:
            wave = nt.nodes.new("ShaderNodeTexWave")
            wave.wave_type = 'BANDS'
            wave.bands_direction = 'DIAGONAL'
            wave.inputs["Scale"].default_value = 14.0
            wave.inputs["Distortion"].default_value = 6.5
            wave.inputs["Detail"].default_value = 4.0
            mix = nt.nodes.new("ShaderNodeMix")
            mix.data_type = 'FLOAT'
            mix.inputs["Factor"].default_value = 0.65
            nt.links.new(tex_coord.outputs["Object"], wave.inputs["Vector"])
            nt.links.new(noise.outputs["Fac"], mix.inputs["A"])
            nt.links.new(wave.outputs["Fac"], mix.inputs["B"])
            nt.links.new(mix.outputs["Result"], bump.inputs["Height"])
        else:
            nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
        return mat

    arm_verts = set()
    sh_r = char_arm.matrix_world @ char_arm.pose.bones["upperarm_r"].bone.head_local
    sh_l = char_arm.matrix_world @ char_arm.pose.bones["upperarm_l"].bone.head_local
    for v in char_mesh.data.vertices:
        best_g, best_w = None, 0.0
        for g in v.groups:
            if g.weight > best_w:
                best_w, best_g = g.weight, g.group
        if best_g in keep_vg and best_w > 0.25:
            vw = char_mesh.matrix_world @ v.co
            # Trim deltoid shoulder cap so upper shoulder never peeks into bottom corners on 33.5mm MW2019 lens
            if (vw - sh_r).length > 0.195 and (vw - sh_l).length > 0.195:
                arm_verts.add(v.index)

    w_r = char_arm.matrix_world @ char_arm.pose.bones["hand_r"].bone.head_local
    e_r = char_arm.matrix_world @ char_arm.pose.bones["lowerarm_r"].bone.head_local
    dir_r = (w_r - e_r).normalized()
    w_l = char_arm.matrix_world @ char_arm.pose.bones["hand_l"].bone.head_local
    e_l = char_arm.matrix_world @ char_arm.pose.bones["lowerarm_l"].bone.head_local
    dir_l = (w_l - e_l).normalized()
    inv_m = char_mesh.matrix_world.inverted()

    bm = bmesh.new()
    bm.from_mesh(char_mesh.data)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if not any(v.index in arm_verts for v in f.verts)], context='FACES')
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.00025)
    for w_pt, ax in [(w_r - dir_r * 0.016, dir_r), (w_l - dir_l * 0.016, dir_l)]:
        side_geom = [f for f in bm.faces if ((char_mesh.matrix_world @ f.calc_center_median()) - w_pt).length < 0.24]
        side_edges = list({e for f in side_geom for e in f.edges})
        side_verts = list({v for f in side_geom for v in f.verts})
        if side_geom:
            bmesh.ops.bisect_plane(
                bm, geom=side_geom + side_edges + side_verts,
                plane_co=inv_m @ w_pt,
                plane_no=(inv_m.to_3x3() @ ax).normalized(),
            )
    for f in bm.faces:
        cw = char_mesh.matrix_world @ f.calc_center_median()
        if (cw - w_r).length < (cw - w_l).length:
            is_glove = (cw - (w_r - dir_r * 0.016)).dot(dir_r) > 0.0
        else:
            is_glove = (cw - (w_l - dir_l * 0.016)).dot(dir_l) > 0.0
        f.material_index = 1 if is_glove else 0
        f.smooth = True

    char_mesh.data.materials.clear()
    char_mesh.data.materials.append(make_mat("TacticalSleeve", (0.015, 0.017, 0.020, 1.0), 0.88, 180.0, 0.34, cloth_folds=True))
    char_mesh.data.materials.append(make_mat("TacticalGlove",  (0.042, 0.048, 0.034, 1.0), 0.84, 260.0, 0.22, cloth_folds=False))

    bm.to_mesh(char_mesh.data); bm.free()
    bpy.context.view_layer.objects.active = char_mesh
    try:
        bpy.ops.mesh.customdata_custom_splitnormals_clear()
    except Exception:
        pass
    char_mesh.data.polygons.foreach_set("use_smooth", [True] * len(char_mesh.data.polygons))
    char_mesh.data.update()

    # Camera: 33.5mm canonical MW2019 viewmodel lens (65.0 deg HFOV — pixel-verified 1:1 with Video M4!)
    cam_data = bpy.data.cameras.new("FPS_Cam")
    cam_data.sensor_fit = 'VERTICAL'
    cam_data.sensor_height = 24.0
    cam_data.lens = 33.5
    cam_data.clip_start = 0.008
    cam_data.clip_end = 50.0
    cam_obj = bpy.data.objects.new("FPS_Cam", cam_data)
    bpy.context.scene.collection.objects.link(cam_obj)
    cam_obj.location = (0.0, 0.0, 0.0)
    cam_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    bpy.context.scene.camera = cam_obj

    world = bpy.data.worlds.new("RangeOvercast")
    bpy.context.scene.world = world
    wn, wl = world.node_tree.nodes, world.node_tree.links
    wn.clear()
    out_w = wn.new("ShaderNodeOutputWorld")
    bg_w = wn.new("ShaderNodeBackground")
    bg_w.inputs[0].default_value = (0.58, 0.64, 0.70, 1.0)
    bg_w.inputs[1].default_value = 0.30
    wl.new(bg_w.outputs[0], out_w.inputs[0])

    def add_light(name, energy, color, loc, rot_deg, size=1.2):
        ld = bpy.data.lights.new(name, type='AREA')
        ld.energy = energy; ld.color = color; ld.size = size
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc; lo.rotation_euler = tuple(math.radians(a) for a in rot_deg)
        bpy.context.scene.collection.objects.link(lo)

    add_light("KeyTop",     105.0, (0.97, 0.98, 1.0), (-0.50, 0.40, 1.20),  (25, -25, 0),  1.4)
    add_light("DirtBounce",  12.0, (0.85, 0.74, 0.58), (0.0, 0.50, -0.85),  (165, 0, 0),   2.0)
    add_light("RimBack",     72.0, (0.86, 0.92, 1.0),  (0.65, -0.35, 0.72), (60, 0, 130),  0.9)

    mz_ld = bpy.data.lights.new("MuzzleBounceLight", type='POINT')
    mz_ld.energy = 0.0
    mz_ld.color = (1.0, 0.56, 0.16)
    mz_ld.shadow_soft_size = 0.08
    mz_lo = bpy.data.objects.new("MuzzleBounceLight", mz_ld)
    bpy.context.scene.collection.objects.link(mz_lo)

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
    sc.view_settings.exposure = -0.25

    return gun_root, gun_arm, gun_mesh, char_arm, cam_obj, mz_lo, muzzle_local

def reset_pose(arm):
    for pb in arm.pose.bones:
        pb.rotation_mode = 'QUATERNION'
        pb.rotation_quaternion = mathutils.Quaternion((1, 0, 0, 0))
        pb.location = (0, 0, 0)
    bpy.context.view_layer.update()

def set_bone_world_rot_delta(char_arm, pb_name, delta_q):
    bpy.context.view_layer.update()
    pb = char_arm.pose.bones[pb_name]
    mw = char_arm.matrix_world @ pb.matrix
    new_rot = (delta_q @ mw.to_quaternion()).normalized()
    new_mw = mathutils.Matrix.Translation(mw.translation) @ new_rot.to_matrix().to_4x4()
    pb.matrix = char_arm.matrix_world.inverted() @ new_mw
    bpy.context.view_layer.update()

def shift_bone_arm_space(gun_arm, bname, delta_arm):
    if not bname:
        return
    pb = gun_arm.pose.bones.get(bname)
    if not pb:
        return
    rot_inv = pb.bone.matrix_local.to_3x3().inverted()
    pb.location = rot_inv @ mathutils.Vector(delta_arm)

def solve_arm_ik(
    char_arm, side, palm_center_world, pole_world,
    desired_fwd_world, desired_palm_world,
    curl_amount=1.0, index_curl=None, thumb_dir_world=None,
    palm_fwd_offset=0.052, palm_normal_offset=0.020
):
    ub, lb, hb = f"upperarm_{side}", f"lowerarm_{side}", f"hand_{side}"
    mid, idx, pnk = f"middle_01_{side}", f"index_01_{side}", f"pinky_01_{side}"

    des_fwd = desired_fwd_world.normalized()
    des_palm = desired_palm_world.normalized()
    des_side = des_palm.cross(des_fwd)
    des_side = mathutils.Vector((0, 0, 1)) if des_side.length < 1e-4 else des_side.normalized()
    des_palm = des_fwd.cross(des_side).normalized()

    target_world = palm_center_world - des_fwd * palm_fwd_offset - des_palm * palm_normal_offset

    bpy.context.view_layer.update()
    S = (char_arm.matrix_world @ char_arm.pose.bones[ub].matrix).translation.copy()
    E = (char_arm.matrix_world @ char_arm.pose.bones[lb].matrix).translation.copy()
    W = (char_arm.matrix_world @ char_arm.pose.bones[hb].matrix).translation.copy()
    L1, L2 = (E - S).length, (W - E).length

    to_T = target_world - S
    d = max(abs(L1 - L2) + 0.02, min((L1 + L2) * 0.992, to_T.length))
    dir_ST = to_T.normalized()
    pole_vec = pole_world - S
    pole_ortho = pole_vec - dir_ST * pole_vec.dot(dir_ST)
    pole_ortho = mathutils.Vector((0, 0, -1)) if pole_ortho.length < 1e-4 else pole_ortho.normalized()

    cos_a = max(-1.0, min(1.0, (L1*L1 + d*d - L2*L2) / (2.0 * L1 * d)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a*cos_a))
    E_new = S + dir_ST * (L1 * cos_a) + pole_ortho * (L1 * sin_a)
    W_new = S + dir_ST * d

    set_bone_world_rot_delta(char_arm, ub, (E - S).normalized().rotation_difference((E_new - S).normalized()))
    E_now = (char_arm.matrix_world @ char_arm.pose.bones[lb].matrix).translation
    W_now = (char_arm.matrix_world @ char_arm.pose.bones[hb].matrix).translation
    set_bone_world_rot_delta(char_arm, lb, (W_now - E_now).normalized().rotation_difference((W_new - E_now).normalized()))

    H_now = (char_arm.matrix_world @ char_arm.pose.bones[hb].matrix).translation
    M_now = (char_arm.matrix_world @ char_arm.pose.bones[mid].matrix).translation
    I_now = (char_arm.matrix_world @ char_arm.pose.bones[idx].matrix).translation
    P_now = (char_arm.matrix_world @ char_arm.pose.bones[pnk].matrix).translation

    cur_fwd = (M_now - H_now).normalized()
    palm_sign = -1.0 if side == 'r' else 1.0
    cur_palm = (cur_fwd.cross((I_now - P_now).normalized()) * palm_sign).normalized()
    cur_side = cur_palm.cross(cur_fwd).normalized()
    M_cur = mathutils.Matrix((
        (cur_fwd.x, cur_palm.x, cur_side.x),
        (cur_fwd.y, cur_palm.y, cur_side.y),
        (cur_fwd.z, cur_palm.z, cur_side.z),
    ))
    M_des = mathutils.Matrix((
        (des_fwd.x, des_palm.x, des_side.x),
        (des_fwd.y, des_palm.y, des_side.y),
        (des_fwd.z, des_palm.z, des_side.z),
    ))
    set_bone_world_rot_delta(char_arm, hb, (M_des @ M_cur.inverted()).to_quaternion())

    bpy.context.view_layer.update()
    H_p = (char_arm.matrix_world @ char_arm.pose.bones[hb].matrix).translation
    M_p = (char_arm.matrix_world @ char_arm.pose.bones[mid].matrix).translation
    I_p = (char_arm.matrix_world @ char_arm.pose.bones[idx].matrix).translation
    P_p = (char_arm.matrix_world @ char_arm.pose.bones[pnk].matrix).translation
    fwd_p = (M_p - H_p).normalized()
    palm_p = (fwd_p.cross((I_p - P_p).normalized()) * palm_sign).normalized()
    curl_axis = fwd_p.cross(palm_p).normalized()

    idx_angs = index_curl if index_curl is not None else ((78, 86, 60) if side == 'l' else (36, 46, 28))
    for fname, angs in [
        ("index",  idx_angs),
        ("middle", (80, 90, 64)),
        ("ring",   (82, 92, 66)),
        ("pinky",  (84, 92, 66)),
    ]:
        for seg, deg in enumerate(angs, start=1):
            bname = f"{fname}_0{seg}_{side}"
            if bname in char_arm.pose.bones:
                set_bone_world_rot_delta(char_arm, bname, mathutils.Quaternion(curl_axis, math.radians(deg * curl_amount)))

    t1_name, t2_name, t3_name = f"thumb_01_{side}", f"thumb_02_{side}", f"thumb_03_{side}"
    if t1_name in char_arm.pose.bones and t3_name in char_arm.pose.bones:
        bpy.context.view_layer.update()
        T1 = (char_arm.matrix_world @ char_arm.pose.bones[t1_name].matrix).translation
        T3 = (char_arm.matrix_world @ char_arm.pose.bones[t3_name].matrix).translation
        cur_tdir = (T3 - T1).normalized()
        des_tdir = thumb_dir_world.normalized() if thumb_dir_world is not None else (fwd_p * 0.72 + palm_p * 0.68).normalized()
        set_bone_world_rot_delta(char_arm, t1_name, cur_tdir.rotation_difference(des_tdir))
        bend_axis = des_tdir.cross(palm_p)
        if bend_axis.length > 1e-4:
            bend_axis.normalize()
            set_bone_world_rot_delta(char_arm, t2_name, mathutils.Quaternion(bend_axis, math.radians(16.0)))
            set_bone_world_rot_delta(char_arm, t3_name, mathutils.Quaternion(bend_axis, math.radians(14.0)))

def compute_mag_rest_info(gun_arm, gun_mesh, mag_bone_name):
    if not mag_bone_name or mag_bone_name not in gun_mesh.vertex_groups:
        return None, None, mathutils.Vector((0.0, 0.05, -0.14))
    vg = gun_mesh.vertex_groups[mag_bone_name]
    M_arm_to_gr = gun_arm.matrix_local
    M_mesh_to_gr = M_arm_to_gr @ gun_mesh.matrix_local
    pts = [M_mesh_to_gr @ v.co for v in gun_mesh.data.vertices if any(g.group == vg.index and g.weight > 0.5 for g in v.groups)]
    if not pts:
        return None, None, mathutils.Vector((0.0, 0.05, -0.14))
    centroid_gr = sum(pts, mathutils.Vector((0, 0, 0))) / len(pts)
    bone = gun_arm.data.bones[mag_bone_name]
    bone_mw_gr = M_arm_to_gr @ bone.matrix_local
    return bone_mw_gr.to_3x3(), centroid_gr - bone_mw_gr.translation, centroid_gr

def place_mag_upright_world(gun_arm, mag_bone_name, rest_rot_gr, head_to_centroid_gr, target_centroid_world, world_euler_deg):
    if not mag_bone_name or rest_rot_gr is None:
        return
    bpy.context.view_layer.update()
    R_des = mathutils.Euler(tuple(math.radians(a) for a in world_euler_deg), 'XYZ').to_matrix()
    bone_head_world = target_centroid_world - (R_des @ head_to_centroid_gr)
    bone_rot_world = (R_des @ rest_rot_gr).to_4x4()
    target_mw = mathutils.Matrix.Translation(bone_head_world) @ bone_rot_world
    pb = gun_arm.pose.bones[mag_bone_name]
    pb.matrix = gun_arm.matrix_world.inverted() @ target_mw
    bpy.context.view_layer.update()

def project_uv(scene, cam_obj, world_pt):
    co = world_to_camera_view(scene, cam_obj, world_pt)
    return [round(float(co.x), 4), round(float(1.0 - co.y), 4)]

# ==============================================================================
# 6 Weapon Definitions (M4A1, AKM, UMP .45, Pump Shotgun, AWM Sniper, USP .45)
# ==============================================================================

WEAPONS = {
    "m4a1": {
        "blend": BLEND_V1, "arm_name": "M4A1", "rot_z": -90.0, "back_axis": (1, 0, 0),
        "label": "M4A1 Carbine", "category": "rifle", "out_dir": "synapse_m4a1",
        "mag_size": 30, "fire_rate": 0.092, "flash_style": "rifle",
        "sight_y": -0.048, "sight_z": 0.1785,
        "mag_bone": "M4A1_mag", "bolt_bone": "M4A1_bolt", "ch_bone": "M4A1_reload_handle",
        "bolt_travel": 0.065, "ch_travel": 0.075, "pump_on_fire": False, "cclamp": True,
        "eject_local":   (0.025, 0.020, -0.118),
        "grip_local":    (0.006, -0.140, -0.228),
        "support_local": (-0.012, 0.355, -0.096),
        "rack_local":    (-0.028, 0.048, -0.124),
        "poses": {
            # Pixel-verified 33.5mm (65° HFOV) canonical MW2019 match on Video M4 (zero back-side crop!)
            "idle":        ((0.114, 0.352, -0.020), (-0.5,  -1.8,  0.6)),
            "ads":         ((0.000, 0.255, -0.002), ( 0.0,   0.0,  0.0)),
            "walk":        ((0.112, 0.354, -0.023), (-0.8,  -2.4,  1.2)),
            "sprint":      ((0.055, 0.415, -0.125), ( 3.0, -18.0, 38.0)),
            "tac_sprint":  ((0.185, 0.445, -0.105), (72.0, -10.0,  2.0)),
            "reload":      ((0.126, 0.372,  0.024), (22.0,  48.0, 38.0)),
            "slap":        ((0.064, 0.365, -0.022), ( 2.0,   8.0,  6.0)),
            "inspect":     ((0.180, 0.405,  0.026), (32.0,  46.0, 34.0)),
            "equip_low":   ((0.128, 0.410, -0.340), (-34.0,  6.0,  4.0)),
        },
        "inspect_mag_pos": (-0.058, 0.485, -0.065),
        "inspect_mag_rot": (-32.0,  22.0, -24.0),
        "inspect_l_off":   (-0.014, -0.010, -0.036),
        "inspect_l_norm":  0.032,
        "reload_drop_pos": (-0.048, 0.405, -0.300),
        "reload_drop_rot": (-10.0,  36.0, -18.0),
        "fire_kick_hip":   ((0.0, -0.026, 0.006), (3.4, 1.4, -0.4)),
        "fire_kick_ads":   ((0.0, -0.018, 0.003), (1.9, 0.8,  0.0)),
        "bounce_energy":   290.0,
    },
    "akm": {
        "blend": BLEND_V2, "arm_name": "akm", "rot_z": 0.0, "back_axis": (0, -1, 0),
        "label": "AKM 7.62", "category": "rifle", "out_dir": "synapse_akm",
        "mag_size": 30, "fire_rate": 0.105, "flash_style": "rifle",
        "sight_y": -0.120, "sight_z": 0.068,
        "mag_bone": "Akm_Mag", "bolt_bone": "Akm_charging_handle", "ch_bone": "Akm_charging_handle",
        "bolt_travel": 0.085, "ch_travel": 0.085, "pump_on_fire": False, "cclamp": True,
        "eject_local":   (0.032, 0.045, -0.026),
        "grip_local":    (0.018, -0.185, -0.175),
        "support_local": (-0.014, 0.275, -0.064),
        "rack_local":    (0.024,  0.090, -0.058),
        "poses": {
            "idle":        ((0.110, 0.415, -0.028), (-0.5,  -1.8,  0.6)),
            "ads":         ((0.000, 0.435, -0.010), ( 0.0,   0.0,  0.0)),
            "walk":        ((0.108, 0.417, -0.031), (-0.8,  -2.4,  1.2)),
            "sprint":      ((0.055, 0.460, -0.128), ( 3.0, -18.0, 38.0)),
            "tac_sprint":  ((0.188, 0.485, -0.108), (72.0, -10.0,  2.0)),
            "reload":      ((0.122, 0.455, -0.022), (20.0,  46.0, 38.0)),
            "slap":        ((0.048, 0.435, -0.028), ( 4.0,  22.0, 14.0)),
            "inspect":     ((0.178, 0.460,  0.018), (32.0,  44.0, 32.0)),
            "equip_low":   ((0.128, 0.460, -0.340), (-34.0,  6.0,  4.0)),
        },
        "inspect_mag_pos": (-0.062, 0.495, -0.068),
        "inspect_mag_rot": (-32.0,  24.0, -24.0),
        "inspect_l_off":   (-0.014, -0.010, -0.038),
        "inspect_l_norm":  0.034,
        "reload_drop_pos": (-0.052, 0.425, -0.305),
        "reload_drop_rot": (-10.0,  36.0, -18.0),
        "fire_kick_hip":   ((0.0, -0.030, 0.009), (4.4, 1.8, -0.6)),
        "fire_kick_ads":   ((0.0, -0.020, 0.005), (2.6, 1.0,  0.0)),
        "bounce_energy":   330.0,
    },
    "ump": {
        "blend": BLEND_V2, "arm_name": "UMP", "rot_z": 0.0, "back_axis": (0, -1, 0),
        "label": "UMP .45 SMG", "category": "smg", "out_dir": "synapse_ump",
        "mag_size": 25, "fire_rate": 0.082, "flash_style": "pistol",
        "sight_y": 0.060, "sight_z": 0.114,
        "mag_bone": "Magazine", "bolt_bone": "charging_handle", "ch_bone": "charging_handle",
        "bolt_travel": 0.060, "ch_travel": 0.065, "pump_on_fire": False, "cclamp": True,
        "eject_local":   (0.026, 0.140, -0.052),
        "grip_local":    (0.018, -0.052, -0.205),
        "support_local": (-0.014, 0.280, -0.096),
        "rack_local":    (-0.030, 0.235, -0.064),
        "poses": {
            "idle":        ((0.104, 0.365, -0.026), (-0.5,  -1.8,  0.6)),
            "ads":         ((0.000, 0.275, -0.002), ( 0.0,   0.0,  0.0)),
            "walk":        ((0.102, 0.367, -0.029), (-0.8,  -2.4,  1.2)),
            "sprint":      ((0.048, 0.415, -0.118), ( 2.5, -18.0, 36.0)),
            "tac_sprint":  ((0.178, 0.435, -0.095), (70.0, -10.0,  2.0)),
            "reload":      ((0.112, 0.410, -0.022), (20.0,  46.0, 38.0)),
            "slap":        ((0.058, 0.375, -0.024), ( 2.0,   8.0,  6.0)),
            "inspect":     ((0.168, 0.415,  0.018), (30.0,  44.0, 32.0)),
            "equip_low":   ((0.118, 0.420, -0.340), (-34.0,  6.0,  4.0)),
        },
        "inspect_mag_pos": (-0.060, 0.490, -0.068),
        "inspect_mag_rot": (-30.0,  22.0, -24.0),
        "inspect_l_off":   (-0.012, -0.010, -0.036),
        "inspect_l_norm":  0.032,
        "reload_drop_pos": (-0.050, 0.415, -0.300),
        "reload_drop_rot": (-10.0,  36.0, -18.0),
        "fire_kick_hip":   ((0.0, -0.018, 0.006), (2.8, 1.2, -0.4)),
        "fire_kick_ads":   ((0.0, -0.012, 0.003), (1.6, 0.6,  0.0)),
        "bounce_energy":   220.0,
    },
    "shotgun": {
        "blend": BLEND_V1, "arm_name": "Armature", "rot_z": -90.0, "back_axis": (1, 0, 0),
        "label": "M870 Shotgun", "category": "shotgun", "out_dir": "synapse_shotgun",
        "mag_size": 8, "fire_rate": 0.68, "flash_style": "rifle",
        "sight_y": -0.140, "sight_z": 0.078,
        "mag_bone": None, "bolt_bone": "Pump_action", "ch_bone": "Pump_action",
        "bolt_travel": 0.095, "ch_travel": 0.095, "pump_on_fire": True, "cclamp": False,
        "eject_local":   (0.028, 0.045, -0.035),
        "grip_local":    (0.020, -0.175, -0.155),
        "support_local": (-0.012, 0.255, -0.084),
        "rack_local":    (-0.012, 0.255, -0.084),
        "poses": {
            "idle":        ((0.110, 0.405, -0.030), (-0.5,  -1.8,  0.6)),
            "ads":         ((0.000, 0.405, -0.008), ( 0.0,   0.0,  0.0)),
            "walk":        ((0.108, 0.407, -0.033), (-0.8,  -2.4,  1.2)),
            "sprint":      ((0.055, 0.455, -0.125), ( 3.0, -18.0, 38.0)),
            "tac_sprint":  ((0.188, 0.480, -0.105), (72.0, -10.0,  2.0)),
            "reload":      ((0.118, 0.445, -0.018), (22.0,  50.0, 36.0)),
            "slap":        ((0.080, 0.420, -0.028), ( 4.0,  10.0, 10.0)),
            "inspect":     ((0.162, 0.450,  0.012), (28.0,  46.0, 30.0)),
            "equip_low":   ((0.128, 0.460, -0.340), (-34.0,  6.0,  4.0)),
        },
        "inspect_mag_pos": (-0.058, 0.450, -0.085),
        "inspect_mag_rot": (0.0, 0.0, 0.0),
        "inspect_l_off":   (0.0, 0.0, 0.0),
        "inspect_l_norm":  0.024,
        "reload_drop_pos": (-0.058, 0.415, -0.290),
        "reload_drop_rot": (0.0, 0.0, 0.0),
        "fire_kick_hip":   ((0.0, -0.056, 0.022), (11.5, 2.8, -1.0)),
        "fire_kick_ads":   ((0.0, -0.042, 0.014), ( 8.2, 1.6,  0.0)),
        "bounce_energy":   450.0,
    },
    "awm": {
        "blend": BLEND_V2, "arm_name": "AWM_sk", "rot_z": 0.0, "back_axis": (0, -1, 0),
        "label": "AWM .338 Sniper", "category": "sniper", "out_dir": "synapse_awm",
        "mag_size": 5, "fire_rate": 0.92, "flash_style": "rifle",
        "sight_y": 0.079, "sight_z": 0.1305,
        "mag_bone": "Magazine", "bolt_bone": "Bolt", "ch_bone": "Bolt",
        "bolt_travel": 0.090, "ch_travel": 0.090, "pump_on_fire": False, "cclamp": True,
        "eject_local":   (0.030, 0.115, -0.056),
        "grip_local":    (0.020, -0.082, -0.180),
        "support_local": (-0.014, 0.280, -0.126),
        "rack_local":    (0.024,  0.140, -0.088),
        "poses": {
            "idle":        ((0.116, 0.378, -0.026), (-0.5,  -1.8,  0.6)),
            "ads":         ((0.000, 0.235,  0.000), ( 0.0,   0.0,  0.0)),
            "walk":        ((0.114, 0.380, -0.029), (-0.8,  -2.4,  1.2)),
            "sprint":      ((0.058, 0.440, -0.128), ( 3.0, -18.0, 38.0)),
            "tac_sprint":  ((0.192, 0.465, -0.105), (72.0, -10.0,  2.0)),
            "reload":      ((0.125, 0.430, -0.022), (18.0,  46.0, 36.0)),
            "slap":        ((0.058, 0.410, -0.028), ( 4.0,  20.0, 12.0)),
            "inspect":     ((0.178, 0.435,  0.015), (28.0,  44.0, 30.0)),
            "equip_low":   ((0.132, 0.445, -0.340), (-34.0,  6.0,  4.0)),
        },
        "inspect_mag_pos": (-0.060, 0.485, -0.068),
        "inspect_mag_rot": (-30.0,  22.0, -24.0),
        "inspect_l_off":   (-0.012, -0.010, -0.032),
        "inspect_l_norm":  0.030,
        "reload_drop_pos": (-0.052, 0.420, -0.300),
        "reload_drop_rot": (-10.0,  36.0, -18.0),
        "fire_kick_hip":   ((0.0, -0.044, 0.015), (8.2, 2.2, -0.8)),
        "fire_kick_ads":   ((0.0, -0.032, 0.010), (5.5, 1.2,  0.0)),
        "bounce_energy":   390.0,
    },
    "usp": {
        "blend": BLEND_V1, "arm_name": "usp", "rot_z": -90.0, "back_axis": (1, 0, 0),
        "label": "USP .45 Sidearm", "category": "pistol", "out_dir": "synapse_usp",
        "mag_size": 12, "fire_rate": 0.145, "flash_style": "pistol",
        "sight_y": 0.065, "sight_z": 0.0465,
        "mag_bone": "Magazine", "bolt_bone": "slide", "ch_bone": "slide",
        "bolt_travel": 0.042, "ch_travel": 0.042, "pump_on_fire": False, "cclamp": False,
        "eject_local":   (0.018, 0.072, -0.015),
        "grip_local":    (0.005, 0.012, -0.084),
        "support_local": (-0.008, 0.044, -0.098),
        "rack_local":    (-0.022, 0.035, -0.024),
        "poses": {
            "idle":        ((0.068, 0.355, -0.042), (-0.4,  -1.4,  1.2)),
            "ads":         ((0.000, 0.355, -0.002), ( 0.0,   0.0,  0.0)),
            "walk":        ((0.066, 0.357, -0.045), (-0.7,  -2.0,  1.8)),
            "sprint":      ((0.046, 0.435, -0.098), (-4.0, -16.0, 32.0)),
            "tac_sprint":  ((0.165, 0.445, -0.082), (66.0, -10.0,  3.0)),
            "reload":      ((0.098, 0.430, -0.025), (18.0,  42.0, 32.0)),
            "slap":        ((0.055, 0.415, -0.028), ( 4.0,  18.0, 12.0)),
            "inspect":     ((0.132, 0.435,  0.005), (26.0,  42.0, 28.0)),
            "equip_low":   ((0.108, 0.455, -0.340), (-38.0,  6.0,  4.0)),
        },
        "inspect_mag_pos": (-0.058, 0.465, -0.056),
        "inspect_mag_rot": (-28.0,  20.0, -24.0),
        "inspect_l_off":   (-0.010, -0.008, -0.032),
        "inspect_l_norm":  0.028,
        "reload_drop_pos": (-0.050, 0.415, -0.285),
        "reload_drop_rot": (-10.0,  32.0, -18.0),
        "fire_kick_hip":   ((0.0, -0.020, 0.010), (7.5, 1.5, -0.6)),
        "fire_kick_ads":   ((0.0, -0.014, 0.005), (4.8, 0.8,  0.0)),
        "bounce_energy":   180.0,
    },
}

def render_weapon_pack(wkey):
    cfg = WEAPONS[wkey]
    out_dir = os.path.abspath(cfg["out_dir"])
    frames_dir = os.path.join(out_dir, "_tmp_frames")
    if os.path.exists(frames_dir):
        shutil.rmtree(frames_dir)
    os.makedirs(frames_dir, exist_ok=True)

    gun_root, gun_arm, gun_mesh, char_arm, cam_obj, mz_lo, muzzle_local = setup_scene(
        cfg["blend"], cfg["arm_name"], cfg["rot_z"], cfg["sight_y"], cfg["sight_z"]
    )
    mag_rot_gr, mag_offset_gr, mag_centroid_gr = compute_mag_rest_info(gun_arm, gun_mesh, cfg["mag_bone"])

    is_pistol = (cfg["category"] == "pistol")
    has_mag = cfg["mag_bone"] is not None
    back_ax = mathutils.Vector(cfg["back_axis"])
    P = cfg["poses"]
    sc = bpy.context.scene

    def apply_frame(fdef):
        reset_pose(gun_arm)
        reset_pose(char_arm)

        gun_root.location = fdef["loc"]
        gun_root.rotation_euler = tuple(math.radians(a) for a in fdef["rot"])
        bpy.context.view_layer.update()

        G = gun_root.matrix_world
        G_rot = G.to_3x3()

        # Reciprocating bolt / slide / charging handle / shotgun pump forend
        bolt_frac = fdef.get("bolt", 0.0)
        ch_frac = fdef.get("ch", 0.0)
        pump_back = 0.0
        if bolt_frac > 1e-4:
            shift_bone_arm_space(gun_arm, cfg["bolt_bone"], tuple(back_ax * (bolt_frac * cfg["bolt_travel"])))
            if cfg["pump_on_fire"]:
                pump_back = bolt_frac * cfg["bolt_travel"]
        if ch_frac > 1e-4 and cfg["ch_bone"] != cfg["bolt_bone"]:
            shift_bone_arm_space(gun_arm, cfg["ch_bone"], tuple(back_ax * (ch_frac * cfg["ch_travel"])))
        elif ch_frac > 1e-4 and cfg["ch_bone"] == cfg["bolt_bone"]:
            shift_bone_arm_space(gun_arm, cfg["bolt_bone"], tuple(back_ax * (max(bolt_frac, ch_frac) * cfg["bolt_travel"])))
            if cfg["pump_on_fire"]:
                pump_back = max(bolt_frac, ch_frac) * cfg["bolt_travel"]

        # Baked real muzzle-flash warm point light on fire peak frames!
        flash_amt = fdef.get("flash", 0.0)
        muzzle_world = G @ muzzle_local
        mz_lo.location = muzzle_world + (G_rot @ mathutils.Vector((0.0, 0.035, 0.01)))
        mz_lo.data.energy = cfg["bounce_energy"] * flash_amt

        # Detached magazine placement
        mag_mode = fdef.get("mag_mode", "seated")
        mag_world_center = G @ mag_centroid_gr
        if mag_mode == "world" and has_mag:
            mag_world_center = mathutils.Vector(fdef["mag_pos"])
            place_mag_upright_world(
                gun_arm, cfg["mag_bone"], mag_rot_gr, mag_offset_gr,
                mag_world_center, fdef["mag_rot"]
            )
        elif mag_mode == "world" and not has_mag:
            mag_world_center = mathutils.Vector(fdef["mag_pos"])

        # --- RIGHT HAND IK ---
        r_grip = G @ mathutils.Vector(cfg["grip_local"])
        lmode = fdef.get("lmode", "gun")
        if is_pistol:
            r_fwd   = (G_rot @ mathutils.Vector((-0.08, 0.96, -0.26))).normalized()
            r_palm  = (G_rot @ mathutils.Vector((-0.94, -0.22, 0.24))).normalized()
            r_thumb = (G_rot @ mathutils.Vector((0.24, 0.95, -0.18))).normalized()
            r_pole  = mathutils.Vector((0.28, 0.02, -0.44))
            solve_arm_ik(
                char_arm, 'r', r_grip, r_pole, r_fwd, r_palm,
                curl_amount=1.28, index_curl=(72, 82, 56), thumb_dir_world=r_thumb,
                palm_fwd_offset=0.052, palm_normal_offset=0.016
            )
        else:
            r_fwd   = (G_rot @ mathutils.Vector((-0.14, 0.92, -0.36))).normalized()
            r_palm  = (G_rot @ mathutils.Vector((-0.96, 0.16,  0.22))).normalized()
            r_thumb = (G_rot @ mathutils.Vector((-0.30, 0.88, 0.36))).normalized()
            r_pole  = mathutils.Vector((0.34, -0.14, -0.40))
            solve_arm_ik(
                char_arm, 'r', r_grip, r_pole, r_fwd, r_palm,
                curl_amount=1.12, index_curl=(38, 46, 26), thumb_dir_world=r_thumb,
                palm_fwd_offset=0.052, palm_normal_offset=0.020
            )

        # --- LEFT HAND IK ---
        if lmode == "gun":
            sup = mathutils.Vector(cfg["support_local"]) + mathutils.Vector((0.0, -pump_back, 0.0))
            l_grip = G @ sup
            if is_pistol:
                l_fwd   = (G_rot @ mathutils.Vector((0.40, 0.82, -0.40))).normalized()
                l_palm  = (G_rot @ mathutils.Vector((0.86, -0.44, 0.26))).normalized()
                l_thumb = (G_rot @ mathutils.Vector((0.28, 0.95, -0.14))).normalized()
                solve_arm_ik(
                    char_arm, 'l', l_grip, mathutils.Vector((-0.30, 0.02, -0.44)),
                    l_fwd, l_palm, curl_amount=1.28, index_curl=(88, 96, 70), thumb_dir_world=l_thumb,
                    palm_fwd_offset=0.052, palm_normal_offset=0.018
                )
            elif cfg.get("cclamp", False):
                # Forward high MW2019 C-clamp grip (flush on handguard, thumb riding high at 10:30!)
                l_fwd   = (G_rot @ mathutils.Vector((0.46, 0.84, 0.28))).normalized()
                l_palm  = (G_rot @ mathutils.Vector((0.82, -0.32, 0.48))).normalized()
                l_thumb = (G_rot @ mathutils.Vector((0.30, 0.92, 0.24))).normalized()
                solve_arm_ik(
                    char_arm, 'l', l_grip, mathutils.Vector((-0.34, 0.16, -0.46)),
                    l_fwd, l_palm, curl_amount=1.22, index_curl=(84, 92, 66), thumb_dir_world=l_thumb,
                    palm_fwd_offset=0.048, palm_normal_offset=0.018
                )
            else:
                # Shotgun pump forend cradle grip (palm cradling ribbed pump from left-underneath)
                l_fwd   = (G_rot @ mathutils.Vector((0.38, 0.90, 0.08))).normalized()
                l_palm  = (G_rot @ mathutils.Vector((0.46, -0.14, 0.88))).normalized()
                l_thumb = (G_rot @ mathutils.Vector((0.14, 0.96, 0.22))).normalized()
                solve_arm_ik(
                    char_arm, 'l', l_grip, mathutils.Vector((-0.44, 0.02, -0.44)),
                    l_fwd, l_palm, curl_amount=1.22, index_curl=(86, 94, 68), thumb_dir_world=l_thumb,
                    palm_fwd_offset=0.048, palm_normal_offset=0.022
                )
        elif lmode == "off":
            solve_arm_ik(
                char_arm, 'l', mathutils.Vector((-0.34, -0.08, -0.58)), mathutils.Vector((-0.44, -0.16, -0.34)),
                mathutils.Vector((0, 0.4, -0.9)), mathutils.Vector((1, 0, 0)), curl_amount=0.8
            )
        elif lmode == "mag":
            l_off = mathutils.Vector(cfg["inspect_l_off"])
            l_palm_target = mag_world_center + l_off
            l_fwd   = mathutils.Vector((0.46, 0.76, 0.44)).normalized()
            l_palm  = mathutils.Vector((0.82, -0.46, 0.34)).normalized()
            l_thumb = mathutils.Vector((0.30, 0.56, 0.77)).normalized()
            solve_arm_ik(
                char_arm, 'l', l_palm_target, mathutils.Vector((-0.40, -0.04, -0.42)),
                l_fwd, l_palm, curl_amount=1.15, index_curl=(76, 84, 56), thumb_dir_world=l_thumb,
                palm_fwd_offset=0.046, palm_normal_offset=cfg["inspect_l_norm"]
            )
        elif lmode == "slap":
            # MW2019 compact gloved palm bolt-slap / HK-slap on centered weapon!
            rack_off = fdef.get("rack_back", 0.0)
            slap_pos = G @ (mathutils.Vector(cfg["rack_local"]) + mathutils.Vector((0.0, -rack_off, 0.0)))
            l_fwd   = (G_rot @ mathutils.Vector((0.26, 0.72, 0.64))).normalized()
            l_palm  = (G_rot @ mathutils.Vector((0.96, -0.22, -0.16))).normalized()
            l_thumb = (G_rot @ mathutils.Vector((0.14, 0.92, 0.36))).normalized()
            solve_arm_ik(
                char_arm, 'l', slap_pos, mathutils.Vector((-0.36, 0.14, -0.44)),
                l_fwd, l_palm, curl_amount=0.38, index_curl=(28, 30, 18), thumb_dir_world=l_thumb,
                palm_fwd_offset=0.048, palm_normal_offset=0.018
            )
        elif lmode == "rack":
            rack_off = fdef.get("rack_back", 0.0)
            rack_pos = G @ (mathutils.Vector(cfg["rack_local"]) + mathutils.Vector((0.0, -rack_off, 0.0)))
            l_fwd   = (G_rot @ mathutils.Vector((0.76, 0.60, -0.24))).normalized()
            l_palm  = (G_rot @ mathutils.Vector((0.68, -0.52, -0.52))).normalized()
            l_thumb = (G_rot @ mathutils.Vector((0.45, 0.72, 0.52))).normalized()
            solve_arm_ik(
                char_arm, 'l', rack_pos, mathutils.Vector((-0.36, 0.02, -0.36)),
                l_fwd, l_palm, curl_amount=1.12, index_curl=(74, 82, 54), thumb_dir_world=l_thumb,
                palm_fwd_offset=0.048, palm_normal_offset=0.024
            )

        bpy.context.view_layer.update()
        eject_world = G @ mathutils.Vector(cfg["eject_local"])
        return project_uv(sc, cam_obj, muzzle_world), project_uv(sc, cam_obj, eject_world)

    # Build clip definitions (71 discrete frames; shotgun/sniper fire includes pump/bolt cycle!)
    clip_specs = []
    all_frames = []

    def add_clip(cid, name, loop, frames_list, events=None, color="#f0a848"):
        start = len(all_frames)
        all_frames.extend(frames_list)
        end = len(all_frames) - 1
        ev_out = [{"frame": start + ev["local"], "type": ev["type"], "label": ev["label"]} for ev in (events or [])]
        clip_specs.append({
            "id": cid, "name": name, "start": start, "end": end,
            "loop": loop, "reverse": False, "color": color, "events": ev_out,
        })

    idle_loc, idle_rot = P["idle"]
    ads_loc,  ads_rot  = P["ads"]
    walk_loc, walk_rot = P["walk"]
    spr_loc,  spr_rot  = P["sprint"]
    tac_loc,  tac_rot  = P["tac_sprint"]
    rl_loc,   rl_rot   = P["reload"]
    slap_loc, slap_rot = P["slap"]
    ins_loc,  ins_rot  = P["inspect"]
    eq_loc,   eq_rot   = P["equip_low"]

    # 1. IDLE
    add_clip("idle", "Idle (Hipfire)", "hold", [
        {"loc": idle_loc, "rot": idle_rot, "lmode": "gun"},
    ], color="#46c97d")

    # 2. ADS_IN (6 frames IDLE -> dead-center ADS)
    ads_frames = []
    for i in range(6):
        t = smoothstep(i / 5.0)
        arc = math.sin(t * math.pi)
        loc = lerp3(idle_loc, ads_loc, t)
        loc = (loc[0], loc[1] - arc * 0.010, loc[2] + arc * 0.008)
        rot = lerp3(idle_rot, ads_rot, t)
        rot = (rot[0] + arc * 1.4, rot[1] - arc * 3.5, rot[2])
        ads_frames.append({"loc": loc, "rot": rot, "lmode": "gun"})
    add_clip("ads_in", "ADS Transition", "once", ads_frames, color="#38bdf8")

    # 3. WALK (tight subtle wobble off IDLE)
    walk_frames = []
    for i in range(8):
        ph = (i / 8.0) * math.tau
        loc = (
            walk_loc[0] + math.cos(ph) * 0.006,
            walk_loc[1] + math.sin(ph * 2.0) * 0.003,
            walk_loc[2] - abs(math.sin(ph)) * 0.007,
        )
        rot = (
            walk_rot[0] + math.sin(ph * 2.0) * 1.0,
            walk_rot[1] + math.cos(ph) * 1.6,
            walk_rot[2] + math.cos(ph) * 0.9,
        )
        walk_frames.append({"loc": loc, "rot": rot, "lmode": "gun"})
    add_clip("walk", "Walk (WASD)", "loop", walk_frames, color="#22d3ee")

    # 4. SPRINT (lowered diagonal carry)
    sprint_frames = []
    for i in range(8):
        ph = (i / 8.0) * math.tau
        loc = (
            spr_loc[0] + math.cos(ph) * 0.026,
            spr_loc[1] + math.sin(ph * 2.0) * 0.010,
            spr_loc[2] + math.sin(ph * 2.0) * 0.016,
        )
        rot = (
            spr_rot[0] + math.sin(ph * 2.0) * 3.6,
            spr_rot[1] + math.cos(ph) * 6.0,
            spr_rot[2] + math.cos(ph) * 4.2,
        )
        sprint_frames.append({"loc": loc, "rot": rot, "lmode": "gun"})
    add_clip("sprint", "Sprint (Shift)", "loop", sprint_frames, color="#f59e0b")

    # 5. TAC_SPRINT (vertical one-handed carry tucked in right third)
    tac_frames = []
    for i in range(8):
        ph = (i / 8.0) * math.tau
        loc = (
            tac_loc[0] + math.cos(ph) * 0.018,
            tac_loc[1] + math.sin(ph * 2.0) * 0.008,
            tac_loc[2] + math.sin(ph * 2.0) * 0.022,
        )
        rot = (
            tac_rot[0] + math.sin(ph * 2.0) * 4.2,
            tac_rot[1] + math.cos(ph) * 5.0,
            tac_rot[2] + math.cos(ph) * 2.8,
        )
        tac_frames.append({"loc": loc, "rot": rot, "lmode": "off"})
    add_clip("tac_sprint", "Tac-Sprint (1-Hand)", "loop", tac_frames, color="#ef4444")

    # 6. FIRE & 7. FIRE_ADS (shotgun pumps forend back+fwd!)
    fk_l, fk_r = cfg["fire_kick_hip"]
    fa_l, fa_r = cfg["fire_kick_ads"]
    if cfg["pump_on_fire"]:
        add_clip("fire", "Fire + Pump", "once", [
            {"loc": tuple(idle_loc[k] + fk_l[k] for k in range(3)), "rot": tuple(idle_rot[k] + fk_r[k] for k in range(3)), "bolt": 0.0, "flash": 1.0, "lmode": "gun"},
            {"loc": tuple(idle_loc[k] + fk_l[k] * 0.45 for k in range(3)), "rot": tuple(idle_rot[k] + fk_r[k] * 0.55 for k in range(3)), "bolt": 1.0, "flash": 0.15, "lmode": "gun"},
            {"loc": idle_loc, "rot": idle_rot, "bolt": 0.0, "flash": 0.0, "lmode": "gun"},
        ], color="#fb923c")
        add_clip("fire_ads", "Fire + Pump (ADS)", "once", [
            {"loc": tuple(ads_loc[k] + fa_l[k] for k in range(3)), "rot": tuple(ads_rot[k] + fa_r[k] for k in range(3)), "bolt": 0.0, "flash": 1.0, "lmode": "gun"},
            {"loc": tuple(ads_loc[k] + fa_l[k] * 0.45 for k in range(3)), "rot": tuple(ads_rot[k] + fa_r[k] * 0.55 for k in range(3)), "bolt": 1.0, "flash": 0.15, "lmode": "gun"},
            {"loc": ads_loc, "rot": ads_rot, "bolt": 0.0, "flash": 0.0, "lmode": "gun"},
        ], color="#fb923c")
    else:
        add_clip("fire", "Fire (Hipfire)", "once", [
            {"loc": tuple(idle_loc[k] + fk_l[k] for k in range(3)), "rot": tuple(idle_rot[k] + fk_r[k] for k in range(3)), "bolt": 1.0, "flash": 1.0, "lmode": "gun"},
            {"loc": tuple(idle_loc[k] + fk_l[k] * 0.45 for k in range(3)), "rot": tuple(idle_rot[k] + fk_r[k] * 0.45 for k in range(3)), "bolt": 0.4, "flash": 0.2, "lmode": "gun"},
            {"loc": idle_loc, "rot": idle_rot, "bolt": 0.0, "flash": 0.0, "lmode": "gun"},
        ], color="#fb923c")
        add_clip("fire_ads", "Fire (ADS)", "once", [
            {"loc": tuple(ads_loc[k] + fa_l[k] for k in range(3)), "rot": tuple(ads_rot[k] + fa_r[k] for k in range(3)), "bolt": 1.0, "flash": 1.0, "lmode": "gun"},
            {"loc": tuple(ads_loc[k] + fa_l[k] * 0.40 for k in range(3)), "rot": tuple(ads_rot[k] + fa_r[k] * 0.40 for k in range(3)), "bolt": 0.35, "flash": 0.2, "lmode": "gun"},
            {"loc": ads_loc, "rot": ads_rot, "bolt": 0.0, "flash": 0.0, "lmode": "gun"},
        ], color="#fb923c")

    def seated_mag_world(loc, rot_deg):
        M = mathutils.Matrix.Translation(loc) @ mathutils.Euler(tuple(math.radians(a) for a in rot_deg), 'XYZ').to_matrix().to_4x4()
        return M @ mag_centroid_gr

    # 8. RELOAD (16 frames)
    rl_seated_w = seated_mag_world(rl_loc, rl_rot)
    drop_pos = mathutils.Vector(cfg["reload_drop_pos"])
    drop_rot = cfg["reload_drop_rot"]
    reload_frames = []
    for i in range(16):
        if i <= 2:
            t = smoothstep(i / 2.0)
            loc, rot = lerp3(idle_loc, rl_loc, t), lerp3(idle_rot, rl_rot, t)
            reload_frames.append({"loc": loc, "rot": rot, "lmode": "gun" if i == 0 else "mag", "mag_mode": "seated"})
        elif i <= 6:
            t = smoothstep((i - 2) / 4.0)
            mpos = lerp_vec(rl_seated_w, drop_pos, t)
            mrot = lerp3(rl_rot, drop_rot, t)
            loc = (rl_loc[0], rl_loc[1], rl_loc[2] - math.sin(t * math.pi) * 0.010)
            rot = (rl_rot[0] + t * 4.0, rl_rot[1] - t * 4.0, rl_rot[2])
            reload_frames.append({"loc": loc, "rot": rot, "lmode": "mag", "mag_mode": "world", "mag_pos": tuple(mpos), "mag_rot": mrot})
        elif i <= 10:
            t = smoothstep((i - 6) / 4.0)
            mpos = lerp_vec(drop_pos, rl_seated_w, t)
            mrot = lerp3(drop_rot, rl_rot, t)
            bump = 0.010 if i == 10 else 0.0
            loc = (rl_loc[0], rl_loc[1], rl_loc[2] + bump)
            rot = (rl_rot[0] + (1.0 - t) * 4.0 - bump * 180.0, rl_rot[1] - (1.0 - t) * 4.0, rl_rot[2])
            reload_frames.append({"loc": loc, "rot": rot, "lmode": "mag", "mag_mode": "seated" if i == 10 else "world", "mag_pos": tuple(mpos), "mag_rot": mrot})
        elif i <= 13:
            t_slap = smoothstep((i - 10) / 2.0)
            base_loc = lerp3(rl_loc, slap_loc, t_slap)
            base_rot = lerp3(rl_rot, slap_rot, t_slap)
            pull = 1.0 if i == 12 else (0.35 if i == 11 else 0.0)
            use_slap = (wkey in ("m4a1", "ump"))
            reload_frames.append({
                "loc": (base_loc[0], base_loc[1] - pull * 0.010, base_loc[2]),
                "rot": base_rot,
                "lmode": "gun" if cfg["pump_on_fire"] else ("slap" if use_slap else "rack"),
                "bolt": pull, "ch": pull,
                "rack_back": pull * cfg["ch_travel"], "mag_mode": "seated",
            })
        else:
            t = smoothstep((i - 13) / 2.0)
            loc = lerp3(slap_loc, idle_loc, t)
            rot = lerp3(slap_rot, idle_rot, t)
            reload_frames.append({"loc": loc, "rot": rot, "lmode": "gun", "mag_mode": "seated"})

    end_lbl = "Pump Rack" if cfg["pump_on_fire"] else ("Slide Release" if is_pistol else ("HK Slap" if wkey == "ump" else ("Bolt Cycle" if wkey == "awm" else "Bolt Slap")))
    add_clip("reload", "Reload", "once", reload_frames, events=[
        {"local": 4,  "type": "mag_out",     "label": "Shell Feed" if not has_mag else "Mag Out"},
        {"local": 10, "type": "mag_in",      "label": "Shell Seated" if not has_mag else "Mag Seat"},
        {"local": 13, "type": "ammo_refill", "label": end_lbl},
    ], color="#eab308")

    # 9. INSPECT_MAG (12 frames)
    ins_seated_w = seated_mag_world(ins_loc, ins_rot)
    ins_mag_pos = mathutils.Vector(cfg["inspect_mag_pos"])
    ins_mag_rot = cfg["inspect_mag_rot"]
    mid_out_pos = ins_seated_w + mathutils.Vector((-0.025, -0.015, -0.085))
    inspect_frames = []
    for i in range(12):
        if i <= 1:
            t = smoothstep((i + 1) / 2.0)
            loc, rot = lerp3(idle_loc, ins_loc, t), lerp3(idle_rot, ins_rot, t)
            inspect_frames.append({"loc": loc, "rot": rot, "lmode": "gun" if (i == 0 or not has_mag) else "mag", "mag_mode": "seated"})
        elif i == 2:
            inspect_frames.append({"loc": ins_loc, "rot": ins_rot, "lmode": "gun" if not has_mag else "mag", "mag_mode": "world" if has_mag else "seated", "mag_pos": tuple(mid_out_pos), "mag_rot": lerp3(ins_rot, ins_mag_rot, 0.45)})
        elif i <= 7:
            ph = ((i - 3) / 4.0) * math.pi
            t_in = smoothstep(min(1.0, (i - 2) / 1.5))
            mpos = lerp_vec(mid_out_pos, ins_mag_pos, t_in) + mathutils.Vector((0.0, 0.0, math.sin(ph) * 0.008))
            mrot = (ins_mag_rot[0] - math.sin(ph) * 8.0, ins_mag_rot[1] + math.cos(ph) * 9.0, ins_mag_rot[2] + math.sin(ph) * 10.0)
            loc = (ins_loc[0] + math.sin(ph) * 0.006, ins_loc[1], ins_loc[2] + math.sin(ph) * 0.005)
            rot = (ins_rot[0], ins_rot[1] - math.sin(ph) * (12.0 if not has_mag else 3.0), ins_rot[2])
            inspect_frames.append({"loc": loc, "rot": rot, "lmode": "gun" if not has_mag else "mag", "mag_mode": "world" if has_mag else "seated", "mag_pos": tuple(mpos), "mag_rot": mrot})
        elif i <= 10:
            t = smoothstep((i - 7) / 3.0)
            mpos = lerp_vec(ins_mag_pos, ins_seated_w, t) if i < 10 else ins_seated_w
            mrot = lerp3(ins_mag_rot, ins_rot, t)
            bump = 0.010 if i == 10 else 0.0
            loc = (ins_loc[0], ins_loc[1], ins_loc[2] + bump)
            inspect_frames.append({"loc": loc, "rot": ins_rot, "lmode": "gun" if not has_mag else "mag", "mag_mode": "seated" if (i == 10 or not has_mag) else "world", "mag_pos": tuple(mpos), "mag_rot": mrot})
        else:
            loc, rot = lerp3(ins_loc, idle_loc, 0.65), lerp3(ins_rot, idle_rot, 0.65)
            inspect_frames.append({"loc": loc, "rot": rot, "lmode": "gun", "mag_mode": "seated"})

    add_clip("inspect_mag", "Inspect", "once", inspect_frames, events=[
        {"local": 2,  "type": "mag_out", "label": "Mag Check"},
        {"local": 10, "type": "mag_in",  "label": "Mag Reseated" if has_mag else "Ready"},
    ], color="#c084fc")

    # 10. EQUIP
    equip_frames = []
    for i in range(6):
        t = smoothstep(i / 5.0)
        equip_frames.append({"loc": lerp3(eq_loc, idle_loc, t), "rot": lerp3(eq_rot, idle_rot, t), "lmode": "gun"})
    add_clip("equip", "Equip", "once", equip_frames, color="#a78bfa")

    # Derived hold/reverse clips
    ads_spec = next(c for c in clip_specs if c["id"] == "ads_in")
    clip_specs.append({"id": "ads_hold",  "name": "ADS Hold",  "start": ads_spec["end"],   "end": ads_spec["end"],   "loop": "hold", "reverse": False, "color": "#38bdf8", "events": []})
    clip_specs.append({"id": "ads_out",   "name": "ADS Exit",  "start": ads_spec["start"], "end": ads_spec["end"],   "loop": "once", "reverse": True,  "color": "#38bdf8", "events": []})
    eq_spec = next(c for c in clip_specs if c["id"] == "equip")
    clip_specs.append({"id": "holster",   "name": "Holster",   "start": eq_spec["start"],  "end": eq_spec["end"],    "loop": "once", "reverse": True,  "color": "#94a3b8", "events": []})
    clip_specs.append({"id": "holstered", "name": "Holstered", "start": -1,                "end": -1,                "loop": "hold", "reverse": False, "color": "#64748b", "events": []})

    total_frames = len(all_frames)
    print(f"[{wkey}] Rendering {total_frames} armed RGBA frames (muzzle_local={tuple(round(x,3) for x in muzzle_local)})...")
    frame_paths = []
    frame_muzzle_uvs = []
    frame_eject_uvs = []
    for idx, fdef in enumerate(all_frames):
        m_uv, e_uv = apply_frame(fdef)
        frame_muzzle_uvs.append(m_uv)
        frame_eject_uvs.append(e_uv)
        fp = os.path.join(frames_dir, f"frame_{idx:03d}.png")
        sc.render.filepath = fp
        bpy.ops.render.render(write_still=True)
        frame_paths.append(fp)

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
            col = local % COLS
            row = local // COLS
            y_bot = (ROWS - 1 - row) * CELL_H
            x_lft = col * CELL_W
            page_arr[y_bot:y_bot + CELL_H, x_lft:x_lft + CELL_W, :] = tile

        out_img = bpy.data.images.new(f"Atlas_{wkey}_{p:02d}", width=PAGE_W, height=PAGE_H, alpha=True)
        out_img.pixels.foreach_set(page_arr.ravel())
        out_fp = os.path.join(out_dir, f"atlas_{p:02d}.png")
        out_img.filepath_raw = out_fp
        out_img.file_format = 'PNG'
        out_img.save()
        bpy.data.images.remove(out_img)
        print(f"[{wkey}] Packed {cfg['out_dir']}/atlas_{p:02d}.png ({cnt} frames)")

    by_id = {c["id"]: c for c in clip_specs}
    sockets = {
        "hip": {
            "muzzleUV": frame_muzzle_uvs[by_id["fire"]["start"]],
            "ejectUV":  frame_eject_uvs[by_id["fire"]["start"]],
        },
        "ads": {
            "muzzleUV": frame_muzzle_uvs[by_id["fire_ads"]["start"]],
            "ejectUV":  frame_eject_uvs[by_id["fire_ads"]["start"]],
        },
    }
    print(f"[{wkey}] Sockets: hip={sockets['hip']} ads={sockets['ads']}")

    manifest = {
        "weapon": cfg["arm_name"],
        "label": cfg["label"],
        "category": cfg["category"],
        "armed": True,
        "flashStyle": cfg["flash_style"],
        "source": cfg["blend"],
        "fps": 15,
        "magSize": cfg["mag_size"],
        "fireRate": cfg["fire_rate"],
        "sockets": sockets,
        "frameCount": total_frames,
        "cellWidth": CELL_W,
        "cellHeight": CELL_H,
        "cols": COLS,
        "rows": ROWS,
        "framesPerPage": PER_PAGE,
        "pageWidth": PAGE_W,
        "pageHeight": PAGE_H,
        "pageCount": page_count,
        "pattern": f"{cfg['out_dir']}/atlas_{{index}}.png",
        "pad": 2,
        "clips": clip_specs,
    }
    with open(os.path.join(out_dir, "manifest.json"), "w") as f:
        json.dump(manifest, f, indent=2)

    qa_picks = [
        by_id["idle"]["start"],
        by_id["ads_in"]["end"],
        by_id["walk"]["start"] + 2,
        by_id["sprint"]["start"] + 2,
        by_id["tac_sprint"]["start"] + 2,
        by_id["fire"]["start"],
        by_id["reload"]["start"] + 4,
        by_id["reload"]["start"] + 12,
        by_id["inspect_mag"]["start"] + 5,
    ]
    pw, ph = CELL_W * 3, CELL_H * 3
    sheet = np.zeros((ph, pw, 4), dtype=np.float32)
    sheet[:, :, 0] = 0.62; sheet[:, :, 1] = 0.68; sheet[:, :, 2] = 0.74; sheet[:, :, 3] = 1.0
    for k, fidx in enumerate(qa_picks):
        img = bpy.data.images.load(frame_paths[fidx], check_existing=False)
        px = np.empty(CELL_W * CELL_H * 4, dtype=np.float32)
        img.pixels.foreach_get(px)
        bpy.data.images.remove(img)
        tile = px.reshape((CELL_H, CELL_W, 4))
        a = tile[:, :, 3:4]
        col = k % 3
        row = k // 3
        y_bot = (2 - row) * CELL_H
        x_lft = col * CELL_W
        bg = sheet[y_bot:y_bot + CELL_H, x_lft:x_lft + CELL_W, :3]
        sheet[y_bot:y_bot + CELL_H, x_lft:x_lft + CELL_W, :3] = tile[:, :, :3] * a + bg * (1.0 - a)

    qa_img = bpy.data.images.new(f"QA_{wkey}", width=pw, height=ph, alpha=False)
    qa_img.pixels.foreach_set(sheet.ravel())
    qa_fp = os.path.join(out_dir, "preview_sheet.png")
    qa_img.filepath_raw = qa_fp
    qa_img.file_format = 'PNG'
    qa_img.save()
    bpy.data.images.remove(qa_img)
    print(f"[{wkey}] Saved {cfg['out_dir']}/preview_sheet.png")

    shutil.rmtree(frames_dir, ignore_errors=True)

if __name__ == "__main__":
    targets = ["m4a1", "akm", "ump", "shotgun", "awm", "usp"]
    if "--" in sys.argv:
        args = [a for a in sys.argv[sys.argv.index("--") + 1:] if a in WEAPONS]
        if args:
            targets = args

    for wk in targets:
        render_weapon_pack(wk)
    print("DONE_ALL_FLIPBOOKS")
