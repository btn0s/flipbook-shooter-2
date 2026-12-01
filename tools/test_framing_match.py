import bpy
import bmesh
import math
import mathutils
import os

WEAPON_BLEND = os.path.expanduser("~/dev/data/synapse-guns/v1-blend/wepons.blend")
CHAR_GLB = os.path.expanduser("~/dev/data/fab-assets/stylized-character-kit-casual-01-57235005/meshes/SCK_Casual01/Models/Premade_Characters/MESH_PC_03.glb")
OUT_DIR = os.path.abspath("framing_check")
os.makedirs(OUT_DIR, exist_ok=True)

def setup(weapon_name, sight_z, sight_x):
    bpy.ops.wm.open_mainfile(filepath=WEAPON_BLEND)
    gun_arm = bpy.data.objects[weapon_name]
    gun_keep = set([gun_arm] + list(gun_arm.children_recursive))
    for o in list(bpy.data.objects):
        if o not in gun_keep:
            bpy.data.objects.remove(o, do_unlink=True)
    gun_root = bpy.data.objects.new("GunRoot", None)
    bpy.context.scene.collection.objects.link(gun_root)
    gun_root.rotation_mode = 'XYZ'
    gun_arm.parent = gun_root
    gun_arm.rotation_mode = 'XYZ'
    gun_arm.rotation_euler = (0.0, 0.0, math.radians(-90.0))
    gun_arm.location = (0.0, sight_x, -sight_z)
    gun_arm.scale = (1.0, 1.0, 1.0)

    before = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=CHAR_GLB)
    imp = [o for o in bpy.data.objects if o not in before]
    char_arm = next(o for o in imp if o.type == 'ARMATURE')
    char_mesh = max((o for o in imp if o.type == 'MESH'), key=lambda o: len(o.data.vertices))
    for o in imp:
        if o not in (char_arm, char_mesh):
            bpy.data.objects.remove(o, do_unlink=True)
    char_mesh.hide_render = False
    char_mesh.hide_viewport = False

    char_arm.rotation_mode = 'XYZ'
    char_arm.rotation_euler = (0.0, 0.0, math.radians(180.0))
    char_arm.scale = (0.86, 0.86, 0.86)
    char_arm.location = (0.0, -0.04, -1.43)
    bpy.context.view_layer.update()

    arm_kw = ("upperarm", "lowerarm", "hand", "thumb", "index", "middle", "ring", "pinky")
    keep_vg = {vg.index for vg in char_mesh.vertex_groups if any(k in vg.name.lower() for k in arm_kw)}
    hand_slots = {i for i, mt in enumerate(char_mesh.data.materials) if mt and ("MAT_P_" in mt.name or "P_00" in mt.name)}

    def make_mat(name, rgba, rough, nscale=220.0, bstr=0.14):
        mat = bpy.data.materials.new(name)
        nt = mat.node_tree; nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = rough
        bsdf.inputs["Metallic"].default_value = 0.02
        if "Sheen Weight" in bsdf.inputs: bsdf.inputs["Sheen Weight"].default_value = 0.25
        tc = nt.nodes.new("ShaderNodeTexCoord")
        no = nt.nodes.new("ShaderNodeTexNoise"); no.inputs["Scale"].default_value = nscale; no.inputs["Detail"].default_value = 6.0
        bp = nt.nodes.new("ShaderNodeBump"); bp.inputs["Strength"].default_value = bstr; bp.inputs["Distance"].default_value = 0.0015
        nt.links.new(tc.outputs["Object"], no.inputs["Vector"])
        nt.links.new(no.outputs["Fac"], bp.inputs["Height"])
        nt.links.new(bp.outputs["Normal"], bsdf.inputs["Normal"])
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
        return mat

    arm_verts = set()
    for v in char_mesh.data.vertices:
        bg, bw = None, 0.0
        for g in v.groups:
            if g.weight > bw: bw, bg = g.weight, g.group
        if bg in keep_vg and bw > 0.25: arm_verts.add(v.index)

    # Clean straight wrist cuff cut (no zigzag UV seam!): split sleeve vs glove cleanly by bone-space distance from wrist!
    w_r = char_arm.matrix_world @ char_arm.pose.bones["hand_r"].bone.head_local
    e_r = char_arm.matrix_world @ char_arm.pose.bones["lowerarm_r"].bone.head_local
    dir_r = (w_r - e_r).normalized()
    w_l = char_arm.matrix_world @ char_arm.pose.bones["hand_l"].bone.head_local
    e_l = char_arm.matrix_world @ char_arm.pose.bones["lowerarm_l"].bone.head_local
    dir_l = (w_l - e_l).normalized()
    inv_m = char_mesh.matrix_world.inverted()
    # Bisect forearm right at wrist cuff (1.5 cm behind hand bone) so sleeve/glove border is a razor-straight loop!
    bm = bmesh.new()
    bm.from_mesh(char_mesh.data)
    del_f = []
    for f in bm.faces:
        if not any(v.index in arm_verts for v in f.verts): del_f.append(f)
    bmesh.ops.delete(bm, geom=del_f, context='FACES')
    bmesh.ops.remove_doubles(bm, verts=bm.verts, dist=0.00025)
    for w_pt, ax in [(w_r - dir_r * 0.016, dir_r), (w_l - dir_l * 0.016, dir_l)]:
        side_geom = [f for f in bm.faces if ((char_mesh.matrix_world @ f.calc_center_median()) - w_pt).length < 0.22]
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
    char_mesh.data.materials.append(make_mat("TacticalSleeve", (0.045, 0.050, 0.058, 1.0), 0.86, 220.0, 0.12))
    char_mesh.data.materials.append(make_mat("TacticalGlove",  (0.052, 0.072, 0.044, 1.0), 0.88, 260.0, 0.16))
    bm.to_mesh(char_mesh.data); bm.free()
    bpy.context.view_layer.objects.active = char_mesh
    try: bpy.ops.mesh.customdata_custom_splitnormals_clear()
    except Exception: pass
    char_mesh.data.polygons.foreach_set("use_smooth", [True] * len(char_mesh.data.polygons))
    char_mesh.data.update()

    # Wide MWII GoPro-style FPS viewmodel lens: 16mm vertical (~73.7 deg vFOV)!
    cam_data = bpy.data.cameras.new("FPS_Cam")
    cam_data.sensor_fit = 'VERTICAL'
    cam_data.sensor_height = 24.0
    cam_data.lens = 16.0
    cam_data.clip_start = 0.010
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
    bg_w.inputs[1].default_value = 0.85
    wl.new(bg_w.outputs[0], out_w.inputs[0])

    def add_light(name, energy, color, loc, rot_deg, size=1.2):
        ld = bpy.data.lights.new(name, type='AREA')
        ld.energy = energy; ld.color = color; ld.size = size
        lo = bpy.data.objects.new(name, ld)
        lo.location = loc; lo.rotation_euler = tuple(math.radians(a) for a in rot_deg)
        bpy.context.scene.collection.objects.link(lo)

    add_light("KeyTop",     75.0, (0.97, 0.98, 1.0), (-0.6, 0.55, 1.3),  (25, -25, 0),  1.6)
    add_light("DirtBounce", 26.0, (0.85, 0.74, 0.58), (0.0, 0.5, -0.85), (165, 0, 0),   2.0)
    add_light("RimBack",    38.0, (0.84, 0.90, 0.98), (0.7, -0.45, 0.65), (60, 0, 130), 1.0)

    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.film_transparent = True
    sc.render.resolution_x = 960
    sc.render.resolution_y = 540
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'AgX'
    sc.view_settings.exposure = 0.35
    return gun_root, gun_arm, char_arm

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

def solve_arm_ik(char_arm, side, palm_center_world, pole_world, desired_fwd_world, desired_palm_world, curl_amount=1.0, index_curl=None, thumb_dir_world=None, palm_fwd_offset=0.052, palm_normal_offset=0.020):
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
    M_cur = mathutils.Matrix(((cur_fwd.x, cur_palm.x, cur_side.x),(cur_fwd.y, cur_palm.y, cur_side.y),(cur_fwd.z, cur_palm.z, cur_side.z)))
    M_des = mathutils.Matrix(((des_fwd.x, des_palm.x, des_side.x),(des_fwd.y, des_palm.y, des_side.y),(des_fwd.z, des_palm.z, des_side.z)))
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
    for fname, angs in [("index", idx_angs), ("middle", (80, 90, 64)), ("ring", (82, 92, 66)), ("pinky", (84, 92, 66))]:
        for seg, deg in enumerate(angs, start=1):
            bname = f"{fname}_0{seg}_{side}"
            if bname in char_arm.pose.bones:
                set_bone_world_rot_delta(char_arm, bname, mathutils.Quaternion(curl_axis, math.radians(deg * curl_amount)))
    t1, t2, t3 = f"thumb_01_{side}", f"thumb_02_{side}", f"thumb_03_{side}"
    if t1 in char_arm.pose.bones and t3 in char_arm.pose.bones:
        bpy.context.view_layer.update()
        T1 = (char_arm.matrix_world @ char_arm.pose.bones[t1].matrix).translation
        T3 = (char_arm.matrix_world @ char_arm.pose.bones[t3].matrix).translation
        des_tdir = thumb_dir_world.normalized() if thumb_dir_world is not None else (fwd_p * 0.72 + palm_p * 0.68).normalized()
        set_bone_world_rot_delta(char_arm, t1, (T3 - T1).normalized().rotation_difference(des_tdir))
        bend_axis = des_tdir.cross(palm_p)
        if bend_axis.length > 1e-4:
            bend_axis.normalize()
            set_bone_world_rot_delta(char_arm, t2, mathutils.Quaternion(bend_axis, math.radians(16.0)))
            set_bone_world_rot_delta(char_arm, t3, mathutils.Quaternion(bend_axis, math.radians(14.0)))

# 1. M4A1 IDLE & ADS matching Video M4 bold close framing + clean under-handguard C-clamp!
gun_root, gun_arm, char_arm = setup("M4A1", 0.1785, -0.048)
for name, loc, rot in [
    ("m4_idle", (0.118, 0.145, -0.062), (0.0, 2.0, 0.8)),
    ("m4_ads",  (0.000, 0.105, -0.002), (0.0, 0.0, 0.0)),
]:
    reset_pose(gun_arm); reset_pose(char_arm)
    gun_root.location = loc; gun_root.rotation_euler = tuple(math.radians(a) for a in rot)
    bpy.context.view_layer.update()
    G = gun_root.matrix_world; G_rot = G.to_3x3()
    # Right hand on pistol grip
    solve_arm_ik(char_arm, 'r', G @ mathutils.Vector((0.004, -0.148, -0.236)), mathutils.Vector((0.34, -0.14, -0.40)),
                 (G_rot @ mathutils.Vector((-0.14, 0.92, -0.36))).normalized(),
                 (G_rot @ mathutils.Vector((-0.96, 0.16,  0.22))).normalized(),
                 curl_amount=1.12, index_curl=(38, 46, 26), thumb_dir_world=(G_rot @ mathutils.Vector((-0.30, 0.88, 0.36))).normalized())
    # Left hand cupping UNDER the M4 handguard (z=-0.144, palm facing UP + right, fingers tucked cleanly under/right, thumb along left!)
    solve_arm_ik(char_arm, 'l', G @ mathutils.Vector((-0.016, 0.235, -0.144)), mathutils.Vector((-0.28, 0.04, -0.44)),
                 (G_rot @ mathutils.Vector((0.36, 0.92, -0.10))).normalized(),
                 (G_rot @ mathutils.Vector((0.32, -0.06, 0.94))).normalized(),
                 curl_amount=1.22, index_curl=(86, 94, 68), thumb_dir_world=(G_rot @ mathutils.Vector((0.08, 0.99, 0.10))).normalized(),
                 palm_fwd_offset=0.048, palm_normal_offset=0.022)
    fp = os.path.join(OUT_DIR, f"{name}.png")
    bpy.context.scene.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    print("Rendered", fp)

# 2. USP IDLE & ADS with slim MESH_PC_03 sleeves + tight thumbs-forward grip (zero stray fingers!)
gun_root, gun_arm, char_arm = setup("usp", 0.0465, 0.065)
for name, loc, rot in [
    ("usp_idle", (0.084, 0.205, -0.054), (0.8, 2.0, 4.0)),
    ("usp_ads",  (0.000, 0.195, -0.002), (0.0, 0.0, 0.0)),
]:
    reset_pose(gun_arm); reset_pose(char_arm)
    gun_root.location = loc; gun_root.rotation_euler = tuple(math.radians(a) for a in rot)
    bpy.context.view_layer.update()
    G = gun_root.matrix_world; G_rot = G.to_3x3()
    # Right hand firmly wrapped around backstrap, fingers curled tightly onto frontstrap (zero poke-out on left!)
    solve_arm_ik(char_arm, 'r', G @ mathutils.Vector((0.005, 0.012, -0.084)), mathutils.Vector((0.28, 0.02, -0.44)),
                 (G_rot @ mathutils.Vector((-0.08, 0.96, -0.26))).normalized(),
                 (G_rot @ mathutils.Vector((-0.94, -0.22, 0.24))).normalized(),
                 curl_amount=1.28, index_curl=(72, 82, 56), thumb_dir_world=(G_rot @ mathutils.Vector((0.24, 0.95, -0.18))).normalized(),
                 palm_fwd_offset=0.052, palm_normal_offset=0.016)
    # Left support hand tight over left grip panel & right knuckles, ALL fingers curled tightly, thumb pressed INWARD along frame!
    solve_arm_ik(char_arm, 'l', G @ mathutils.Vector((-0.008, 0.044, -0.098)), mathutils.Vector((-0.26, 0.04, -0.44)),
                 (G_rot @ mathutils.Vector((0.40, 0.82, -0.40))).normalized(),
                 (G_rot @ mathutils.Vector((0.86, -0.44, 0.26))).normalized(),
                 curl_amount=1.28, index_curl=(88, 96, 70), thumb_dir_world=(G_rot @ mathutils.Vector((0.28, 0.95, -0.14))).normalized(),
                 palm_fwd_offset=0.052, palm_normal_offset=0.018)
    fp = os.path.join(OUT_DIR, f"{name}.png")
    bpy.context.scene.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    print("Rendered", fp)
