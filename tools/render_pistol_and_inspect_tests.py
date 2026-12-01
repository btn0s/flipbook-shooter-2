import bpy
import bmesh
import math
import mathutils
import os

WEAPON_BLEND = os.path.expanduser("~/dev/data/synapse-guns/v1-blend/wepons.blend")
MANNEQUIN_GLB = os.path.expanduser("~/dev/data/fab-assets/military-style-mannequins-977933e6/meshes/ODSMannequin/Mannequin/Character/Mesh/SK_Mannequin.glb")
MANNEQUIN_NORM = os.path.expanduser("~/dev/data/fab-assets/military-style-mannequins-977933e6/textures/ODSMannequin/Mannequin/Character/Textures/UE4_Mannequin__normals.png")

def setup_scene(weapon_name, sight_z_offset, sight_x_offset):
    bpy.ops.wm.open_mainfile(filepath=WEAPON_BLEND)
    gun_arm = bpy.data.objects[weapon_name]
    gun_keep = set([gun_arm] + list(gun_arm.children_recursive))
    for o in list(bpy.data.objects):
        if o not in gun_keep:
            bpy.data.objects.remove(o, do_unlink=True)

    gun_mesh = next(c for c in gun_arm.children if c.type == 'MESH')

    gun_root = bpy.data.objects.new("GunRoot", None)
    bpy.context.scene.collection.objects.link(gun_root)
    gun_root.rotation_mode = 'XYZ'

    gun_arm.parent = gun_root
    gun_arm.rotation_mode = 'XYZ'
    gun_arm.rotation_euler = (0.0, 0.0, math.radians(-90.0))
    gun_arm.location = (0.0, sight_x_offset, -sight_z_offset)
    gun_arm.scale = (1.0, 1.0, 1.0)

    # Import Military Mannequin arms
    before_objs = set(bpy.data.objects)
    bpy.ops.import_scene.gltf(filepath=MANNEQUIN_GLB)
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
    char_arm.location = (0.0, -0.04, -1.66)
    bpy.context.view_layer.update()

    arm_vg_keywords = ("upperarm", "lowerarm", "hand", "thumb", "index", "middle", "ring", "pinky")
    keep_vg = {vg.index for vg in char_mesh.vertex_groups if any(k in vg.name.lower() for k in arm_vg_keywords)}
    hand_vg = {vg.index for vg in char_mesh.vertex_groups if any(k in vg.name.lower() for k in ("hand", "thumb", "index", "middle", "ring", "pinky"))}

    norm_img = None
    if os.path.exists(MANNEQUIN_NORM):
        norm_img = bpy.data.images.load(MANNEQUIN_NORM)
        norm_img.colorspace_settings.name = 'Non-Color'

    def make_mat(name, rgba, rough):
        mat = bpy.data.materials.new(name)
        nt = mat.node_tree
        nt.nodes.clear()
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = rough
        bsdf.inputs["Metallic"].default_value = 0.04
        if norm_img:
            tex = nt.nodes.new("ShaderNodeTexImage"); tex.image = norm_img
            nmap = nt.nodes.new("ShaderNodeNormalMap"); nmap.inputs["Strength"].default_value = 0.55
            nt.links.new(tex.outputs["Color"], nmap.inputs["Color"])
            nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
        nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
        return mat

    char_mesh.data.materials.clear()
    char_mesh.data.materials.append(make_mat("TacticalSleeve", (0.048, 0.055, 0.064, 1.0), 0.82))
    char_mesh.data.materials.append(make_mat("TacticalGlove",  (0.048, 0.068, 0.040, 1.0), 0.88))

    arm_verts, hand_verts = set(), set()
    for v in char_mesh.data.vertices:
        best_g, best_w = None, 0.0
        for g in v.groups:
            if g.weight > best_w: best_w, best_g = g.weight, g.group
        if best_g in keep_vg and best_w > 0.25: arm_verts.add(v.index)
        if best_g in hand_vg and best_w > 0.35: hand_verts.add(v.index)

    bm = bmesh.new()
    bm.from_mesh(char_mesh.data)
    del_faces = []
    for f in bm.faces:
        if not any(v.index in arm_verts for v in f.verts): del_faces.append(f)
        else: f.material_index = 1 if sum(1 for v in f.verts if v.index in hand_verts) >= len(f.verts) / 2 else 0
    bmesh.ops.delete(bm, geom=del_faces, context='FACES')
    bm.to_mesh(char_mesh.data); bm.free(); char_mesh.data.update()

    # Camera (19mm vertical lens ~64.5 deg vFOV)
    cam_data = bpy.data.cameras.new("FPS_Cam")
    cam_data.sensor_fit = 'VERTICAL'
    cam_data.sensor_height = 24.0
    cam_data.lens = 19.0
    cam_data.clip_start = 0.012
    cam_data.clip_end = 50.0
    cam_obj = bpy.data.objects.new("FPS_Cam", cam_data)
    bpy.context.scene.collection.objects.link(cam_obj)
    cam_obj.location = (0.0, 0.0, 0.0)
    cam_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
    bpy.context.scene.camera = cam_obj

    # Lighting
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

    add_light("KeyTop", 75.0, (0.97, 0.98, 1.0), (-0.6, 0.55, 1.3), (25, -25, 0), 1.6)
    add_light("DirtBounce", 26.0, (0.85, 0.74, 0.58), (0.0, 0.5, -0.85), (165, 0, 0), 2.0)
    add_light("RimBack", 38.0, (0.84, 0.90, 0.98), (0.7, -0.45, 0.65), (60, 0, 130), 1.0)

    sc = bpy.context.scene
    sc.render.engine = 'BLENDER_EEVEE'
    sc.render.film_transparent = True
    sc.render.resolution_x = 960
    sc.render.resolution_y = 540
    sc.render.image_settings.file_format = 'PNG'
    sc.render.image_settings.color_mode = 'RGBA'
    sc.view_settings.view_transform = 'AgX'
    sc.view_settings.exposure = 0.35

    return gun_root, gun_arm, gun_mesh, char_arm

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

def solve_arm_ik(
    char_arm, side, palm_center_world, pole_world,
    desired_fwd_world, desired_palm_world,
    curl_amount=1.0, index_curl=None, thumb_dir_world=None,
    palm_fwd_offset=0.058, palm_normal_offset=0.022
):
    """
    Place hand so its PALM CENTER lands accurately at palm_center_world!
    Computes wrist target = palm_center_world - des_fwd * palm_fwd_offset - des_palm * palm_normal_offset.
    """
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

    idx_angs = index_curl if index_curl is not None else ((68, 78, 50) if side == 'l' else (36, 46, 28))
    for fname, angs in [
        ("index",  idx_angs),
        ("middle", (74, 84, 58)),
        ("ring",   (78, 86, 60)),
        ("pinky",  (80, 88, 62)),
    ]:
        for seg, deg in enumerate(angs, start=1):
            bname = f"{fname}_0{seg}_{side}"
            if bname in char_arm.pose.bones:
                set_bone_world_rot_delta(char_arm, bname, mathutils.Quaternion(curl_axis, math.radians(deg * curl_amount)))

    # Steer thumb explicitly toward thumb_dir_world (using actual thumb_01 -> thumb_03 geometry!)
    t1_name, t2_name, t3_name = f"thumb_01_{side}", f"thumb_02_{side}", f"thumb_03_{side}"
    if t1_name in char_arm.pose.bones and t3_name in char_arm.pose.bones:
        bpy.context.view_layer.update()
        T1 = (char_arm.matrix_world @ char_arm.pose.bones[t1_name].matrix).translation
        T3 = (char_arm.matrix_world @ char_arm.pose.bones[t3_name].matrix).translation
        cur_tdir = (T3 - T1).normalized()
        des_tdir = thumb_dir_world.normalized() if thumb_dir_world is not None else (fwd_p * 0.72 + palm_p * 0.68).normalized()
        set_bone_world_rot_delta(char_arm, t1_name, cur_tdir.rotation_difference(des_tdir))
        # Subtle natural bend at thumb knuckle 2 & tip 3 inward toward palm
        bend_axis = des_tdir.cross(palm_p)
        if bend_axis.length > 1e-4:
            bend_axis.normalize()
            set_bone_world_rot_delta(char_arm, t2_name, mathutils.Quaternion(bend_axis, math.radians(18.0)))
            set_bone_world_rot_delta(char_arm, t3_name, mathutils.Quaternion(bend_axis, math.radians(16.0)))

def compute_mag_rest_info(gun_arm, gun_mesh, mag_bone_name):
    """
    Compute the magazine bone's rest orientation in identity GunRoot space (+Y fwd, +X right, +Z up)
    AND the exact vector from bone head to magazine mesh centroid in identity GunRoot space!
    """
    vg = gun_mesh.vertex_groups[mag_bone_name]
    # GunRoot identity transform for gun_arm: Rz(-90)
    M_arm_to_gunroot = gun_arm.matrix_local
    M_mesh_to_gunroot = M_arm_to_gunroot @ gun_mesh.matrix_local
    pts = [M_mesh_to_gunroot @ v.co for v in gun_mesh.data.vertices if any(g.group == vg.index and g.weight > 0.5 for g in v.groups)]
    centroid_gr = sum(pts, mathutils.Vector((0, 0, 0))) / len(pts)

    bone = gun_arm.data.bones[mag_bone_name]
    bone_mw_gr = M_arm_to_gunroot @ bone.matrix_local
    bone_head_gr = bone_mw_gr.translation
    # Offset from bone head to mesh centroid expressed in bone-local frame
    head_to_centroid_gr = centroid_gr - bone_head_gr
    return bone_mw_gr.to_3x3(), head_to_centroid_gr

def place_mag_upright_world(gun_arm, mag_bone_name, rest_rot_gr, head_to_centroid_gr, target_centroid_world, world_euler_deg):
    """
    Place the magazine so its ACTUAL MESH CENTROID lands at target_centroid_world,
    and world_euler_deg=(0,0,0) keeps the magazine 100% UPRIGHT (feed lips +Z, front +Y)!
    """
    bpy.context.view_layer.update()
    R_des = mathutils.Euler(tuple(math.radians(a) for a in world_euler_deg), 'XYZ').to_matrix()
    # In world space, offset from bone head to centroid is R_des @ head_to_centroid_gr
    bone_head_world = target_centroid_world - (R_des @ head_to_centroid_gr)
    bone_rot_world = (R_des @ rest_rot_gr).to_4x4()
    target_mw = mathutils.Matrix.Translation(bone_head_world) @ bone_rot_world
    pb = gun_arm.pose.bones[mag_bone_name]
    pb.matrix = gun_arm.matrix_world.inverted() @ target_mw
    bpy.context.view_layer.update()

# ==============================================================================
# PART 1: M4A1 INSPECT_MAG (canted M4 on right, upright STANAG mag in left hand!)
# ==============================================================================
gun_root, gun_arm, gun_mesh, char_arm = setup_scene("M4A1", sight_z_offset=0.1785, sight_x_offset=-0.048)
m4_mag_rot_gr, m4_mag_offset_gr = compute_mag_rest_info(gun_arm, gun_mesh, "M4A1_mag")

reset_pose(gun_arm)
reset_pose(char_arm)

# Cant M4A1 on right showing open magwell & receiver cleanly (raised slightly so right hand on grip shows!)
gun_root.location = (0.145, 0.305, -0.018)
gun_root.rotation_euler = tuple(math.radians(a) for a in (28.0, -26.0, 26.0))
bpy.context.view_layer.update()

G = gun_root.matrix_world
G_rot = G.to_3x3()

# Right hand palm firmly centered on M4A1 pistol grip (behind trigger at y=-0.116 -> grip center y=-0.148, z=-0.238)
m4_grip_center = G @ mathutils.Vector((0.004, -0.148, -0.236))
r_fwd  = (G_rot @ mathutils.Vector((-0.14, 0.92, -0.36))).normalized()
r_palm = (G_rot @ mathutils.Vector((-0.96, 0.16,  0.22))).normalized()
r_thumb = (G_rot @ mathutils.Vector((-0.30, 0.88, 0.36))).normalized()
solve_arm_ik(
    char_arm, 'r', m4_grip_center, mathutils.Vector((0.34, -0.14, -0.38)),
    r_fwd, r_palm, curl_amount=1.12, index_curl=(38, 46, 26), thumb_dir_world=r_thumb,
    palm_fwd_offset=0.056, palm_normal_offset=0.022
)

# Detached STANAG mag held UPRIGHT in lower-left foreground (feed lips UP +Z, tilted slightly back toward eye!)
mag_center = mathutils.Vector((-0.105, 0.320, -0.062))
place_mag_upright_world(gun_arm, "M4A1_mag", m4_mag_rot_gr, m4_mag_offset_gr, mag_center, (-20.0, 12.0, -62.0))

# Left hand wrapped firmly around lower half of STANAG mag (clean palm clearance so zero clipping!)
l_palm_target = mag_center + mathutils.Vector((-0.012, -0.008, -0.042))
l_fwd   = mathutils.Vector((0.52, 0.80, 0.30)).normalized()
l_palm  = mathutils.Vector((0.82, -0.45, 0.36)).normalized()
l_thumb = mathutils.Vector((0.36, 0.56, 0.74)).normalized()
solve_arm_ik(
    char_arm, 'l', l_palm_target, mathutils.Vector((-0.36, -0.04, -0.38)),
    l_fwd, l_palm, curl_amount=1.14, index_curl=(76, 84, 54), thumb_dir_world=l_thumb,
    palm_fwd_offset=0.054, palm_normal_offset=0.036
)

out_m4_mag = os.path.abspath("synapse_m4a1/arm_test/test_inspect_mag.png")
bpy.context.scene.render.filepath = out_m4_mag
bpy.ops.render.render(write_still=True)
print("Rendered", out_m4_mag)

# ==============================================================================
# PART 2: SYNAPSE USP PISTOL — 6 ARMED TEST KEYFRAMES!
# ==============================================================================
USP_DIR = os.path.abspath("synapse_usp/arm_test")
os.makedirs(USP_DIR, exist_ok=True)

gun_root, gun_arm, gun_mesh, char_arm = setup_scene("usp", sight_z_offset=0.0465, sight_x_offset=0.065)
usp_mag_rot_gr, usp_mag_offset_gr = compute_mag_rest_info(gun_arm, gun_mesh, "Magazine")

# Verified from mesh probe in USP GunRoot space (rear sight at (0,0,0)):
#   USP pistol grip (magwell) spans x[-0.013,0.013], y[-0.006,0.050], z[-0.140,-0.039]
#   -> Grip palm center is (0.000, +0.020, -0.084)
def pose_usp(loc, rot_deg, mode="two_hand"):
    reset_pose(gun_arm)
    reset_pose(char_arm)
    gun_root.location = loc
    gun_root.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    bpy.context.view_layer.update()

    G = gun_root.matrix_world
    G_rot = G.to_3x3()

    # Right hand firmly seated on USP grip panel:
    # r_fwd aimed gently straight-forward/down along forearm so wrist stays natural (no exposed ball socket!)
    # and right index finger stays tucked cleanly along the RIGHT side of frame/trigger guard!
    r_grip = G @ mathutils.Vector((0.005, 0.018, -0.084))
    r_fwd  = (G_rot @ mathutils.Vector((-0.08, 0.94, -0.34))).normalized()
    r_palm = (G_rot @ mathutils.Vector((-0.96, -0.06, 0.26))).normalized()
    r_thumb = (G_rot @ mathutils.Vector((-0.18, 0.96, 0.22))).normalized()
    r_idx_curl = (58, 66, 40) if mode in ("one_hand_tac", "inspect_mag") else (42, 50, 30)
    solve_arm_ik(
        char_arm, 'r', r_grip, mathutils.Vector((0.26, -0.04, -0.44)),
        r_fwd, r_palm, curl_amount=1.18, index_curl=r_idx_curl, thumb_dir_world=r_thumb,
        palm_fwd_offset=0.054, palm_normal_offset=0.020
    )

    if mode == "two_hand":
        # Modern thumbs-forward support grip: natural wrist alignment, left palm wraps left grip panel, left thumb forward!
        l_grip = G @ mathutils.Vector((-0.010, 0.038, -0.092))
        l_fwd  = (G_rot @ mathutils.Vector((0.28, 0.90, -0.34))).normalized()
        l_palm = (G_rot @ mathutils.Vector((0.92, -0.24, 0.30))).normalized()
        l_thumb = (G_rot @ mathutils.Vector((0.06, 0.98, 0.18))).normalized()
        solve_arm_ik(
            char_arm, 'l', l_grip, mathutils.Vector((-0.26, -0.04, -0.44)),
            l_fwd, l_palm, curl_amount=1.18, index_curl=(78, 86, 58), thumb_dir_world=l_thumb,
            palm_fwd_offset=0.056, palm_normal_offset=0.024
        )
    elif mode == "one_hand_tac":
        # Vertical one-handed pistol TAC_SPRINT tucked on the right third — left arm dropped out of frame!
        solve_arm_ik(
            char_arm, 'l', mathutils.Vector((-0.34, -0.08, -0.56)), mathutils.Vector((-0.44, -0.16, -0.32)),
            mathutils.Vector((0, 0.4, -0.9)), mathutils.Vector((1, 0, 0)), curl_amount=0.8
        )
    elif mode == "inspect_mag":
        # Left hand holds detached USP magazine UPRIGHT in lower-left foreground (top 60% & feed lips cleanly visible!)
        mag_center = mathutils.Vector((-0.092, 0.305, -0.058))
        place_mag_upright_world(gun_arm, "Magazine", usp_mag_rot_gr, usp_mag_offset_gr, mag_center, (-18.0, 14.0, -58.0))
        l_palm_target = mag_center + mathutils.Vector((-0.008, -0.006, -0.034))
        l_fwd   = mathutils.Vector((0.52, 0.80, 0.30)).normalized()
        l_palm  = mathutils.Vector((0.84, -0.42, 0.34)).normalized()
        l_thumb = mathutils.Vector((0.36, 0.56, 0.74)).normalized()
        solve_arm_ik(
            char_arm, 'l', l_palm_target, mathutils.Vector((-0.34, -0.04, -0.38)),
            l_fwd, l_palm, curl_amount=1.14, index_curl=(76, 84, 56), thumb_dir_world=l_thumb,
            palm_fwd_offset=0.052, palm_normal_offset=0.030
        )

USP_POSES = [
    ("idle",        (0.095, 0.345, -0.070), (1.0,   2.0,  4.0),  "two_hand"),
    ("ads",         (0.000, 0.295, -0.002), (0.0,   0.0,  0.0),  "two_hand"),
    ("walk",        (0.082, 0.355, -0.090), (-2.5, -7.0, 10.0),  "two_hand"),
    ("sprint",      (0.058, 0.345, -0.105), (-4.0, -16.0, 34.0), "two_hand"),
    ("tac_sprint",  (0.220, 0.320, -0.092), (68.0, -10.0,  4.0), "one_hand_tac"),
    ("inspect_mag", (0.125, 0.320, -0.046), (26.0, -28.0, 26.0), "inspect_mag"),
]

for name, loc, rot, mode in USP_POSES:
    pose_usp(loc, rot, mode)
    fp = os.path.join(USP_DIR, f"test_{name}.png")
    bpy.context.scene.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    print("Rendered", fp)
