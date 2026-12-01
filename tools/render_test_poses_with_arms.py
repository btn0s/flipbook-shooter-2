import bpy
import bmesh
import math
import mathutils
import os

# Test-frame renderer: Synapse v1 M4A1 + Military Style Mannequin FPS Arms (2-bone analytical IK)
# Renders 5 key poses: IDLE, ADS, WALK, SPRINT (angled), TAC_SPRINT (vertical one-handed)

OUT_DIR = os.path.abspath("synapse_m4a1/arm_test")
os.makedirs(OUT_DIR, exist_ok=True)

WEAPON_BLEND = os.path.expanduser("~/dev/data/synapse-guns/v1-blend/wepons.blend")
MANNEQUIN_GLB = os.path.expanduser("~/dev/data/fab-assets/military-style-mannequins-977933e6/meshes/ODSMannequin/Mannequin/Character/Mesh/SK_Mannequin.glb")
MANNEQUIN_NORM = os.path.expanduser("~/dev/data/fab-assets/military-style-mannequins-977933e6/textures/ODSMannequin/Mannequin/Character/Textures/UE4_Mannequin__normals.png")

bpy.ops.wm.open_mainfile(filepath=WEAPON_BLEND)

# 1. Isolate M4A1 and normalize under GunRoot (+Y forward, +X right, +Z up, sight at origin)
gun_arm = bpy.data.objects["M4A1"]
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
# Rear peep sight aperture at GunRoot origin (0, 0, 0)
gun_arm.location = (0.0, -0.048, -0.1785)
gun_arm.scale = (1.0, 1.0, 1.0)

# 2. Import Military Style Mannequin and isolate ONLY the arms + hands!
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

# Position mannequin facing +Y with eye level at (0, 0, 0) (head was at (0, +0.04, 1.655) facing -Y)
char_arm.rotation_mode = 'XYZ'
char_arm.rotation_euler = (0.0, 0.0, math.radians(180.0))
char_arm.location = (0.0, -0.04, -1.66)
bpy.context.view_layer.update()

# Strip all faces not weighted to arms/hands (keeps clean FPS viewmodel arms with zero torso/head occlusion)
arm_vg_keywords = ("upperarm", "lowerarm", "hand", "thumb", "index", "middle", "ring", "pinky")
keep_vg_indices = {vg.index for vg in char_mesh.vertex_groups if any(k in vg.name.lower() for k in arm_vg_keywords)}
hand_vg_indices = {vg.index for vg in char_mesh.vertex_groups if any(k in vg.name.lower() for k in ("hand", "thumb", "index", "middle", "ring", "pinky"))}

# Split material slots: Slot 0 = Slate-grey tactical sleeve, Slot 1 = Olive-drab tactical glove!
def make_tactical_mat(name, base_rgba, rough, norm_img=None):
    mat = bpy.data.materials.new(name)
    nt = mat.node_tree
    nt.nodes.clear()
    out = nt.nodes.new("ShaderNodeOutputMaterial")
    bsdf = nt.nodes.new("ShaderNodeBsdfPrincipled")
    bsdf.inputs["Base Color"].default_value = base_rgba
    bsdf.inputs["Roughness"].default_value = rough
    bsdf.inputs["Metallic"].default_value = 0.04
    if norm_img is not None:
        tex = nt.nodes.new("ShaderNodeTexImage")
        tex.image = norm_img
        nmap = nt.nodes.new("ShaderNodeNormalMap")
        nmap.inputs["Strength"].default_value = 0.55
        nt.links.new(tex.outputs["Color"], nmap.inputs["Color"])
        nt.links.new(nmap.outputs["Normal"], bsdf.inputs["Normal"])
    nt.links.new(bsdf.outputs["BSDF"], out.inputs["Surface"])
    return mat

norm_img = None
if os.path.exists(MANNEQUIN_NORM):
    norm_img = bpy.data.images.load(MANNEQUIN_NORM)
    norm_img.colorspace_settings.name = 'Non-Color'

mat_sleeve = make_tactical_mat("TacticalSleeve", (0.048, 0.055, 0.064, 1.0), 0.82, norm_img)
mat_glove  = make_tactical_mat("TacticalGlove",  (0.048, 0.068, 0.040, 1.0), 0.88, norm_img)

char_mesh.data.materials.clear()
char_mesh.data.materials.append(mat_sleeve)
char_mesh.data.materials.append(mat_glove)

# Identify vertex membership before entering bmesh
arm_verts = set()
hand_verts = set()
for v in char_mesh.data.vertices:
    best_g = None
    best_w = 0.0
    for g in v.groups:
        if g.weight > best_w:
            best_w = g.weight
            best_g = g.group
    if best_g in keep_vg_indices and best_w > 0.25:
        arm_verts.add(v.index)
    if best_g in hand_vg_indices and best_w > 0.35:
        hand_verts.add(v.index)

bm = bmesh.new()
bm.from_mesh(char_mesh.data)
del_faces = []
for f in bm.faces:
    if not any(v.index in arm_verts for v in f.verts):
        del_faces.append(f)
    else:
        if sum(1 for v in f.verts if v.index in hand_verts) >= len(f.verts) / 2:
            f.material_index = 1
        else:
            f.material_index = 0
bmesh.ops.delete(bm, geom=del_faces, context='FACES')
bm.to_mesh(char_mesh.data)
bm.free()
char_mesh.data.update()

# 3. Exact Analytical 2-Bone IK Solver (works cleanly regardless of glTF bone tail orientation!)
def reset_arm_pose():
    for pb in char_arm.pose.bones:
        pb.rotation_mode = 'QUATERNION'
        pb.rotation_quaternion = mathutils.Quaternion((1, 0, 0, 0))
        pb.location = (0, 0, 0)
    bpy.context.view_layer.update()

def set_pose_bone_world_rot_delta(pb_name, delta_world_quat):
    """Apply a world-space rotation delta around pb's current world head position."""
    bpy.context.view_layer.update()
    pb = char_arm.pose.bones[pb_name]
    mw = char_arm.matrix_world @ pb.matrix
    cur_rot = mw.to_quaternion()
    new_rot = (delta_world_quat @ cur_rot).normalized()
    # Convert target world matrix back into pose bone matrix
    new_mw = mathutils.Matrix.Translation(mw.translation) @ new_rot.to_matrix().to_4x4()
    pb.matrix = char_arm.matrix_world.inverted() @ new_mw
    bpy.context.view_layer.update()

def solve_arm_ik(side, target_world, pole_world, desired_fwd_world, desired_up_world, curl_amount=1.0, thumb_c_clamp=False):
    """
    side: 'l' or 'r'
    target_world: desired world position of wrist (hand_{side})
    pole_world: desired world direction/point for elbow bend
    desired_fwd_world: direction fingers should point (hand -> middle_01)
    desired_up_world: direction back-of-hand / thumb-side should face
    """
    ub_name = f"upperarm_{side}"
    lb_name = f"lowerarm_{side}"
    hb_name = f"hand_{side}"
    mid_name = f"middle_01_{side}"
    idx_name = f"index_01_{side}"
    pnk_name = f"pinky_01_{side}"

    bpy.context.view_layer.update()
    S = (char_arm.matrix_world @ char_arm.pose.bones[ub_name].matrix).translation.copy()
    E = (char_arm.matrix_world @ char_arm.pose.bones[lb_name].matrix).translation.copy()
    W = (char_arm.matrix_world @ char_arm.pose.bones[hb_name].matrix).translation.copy()

    L1 = (E - S).length
    L2 = (W - E).length

    to_T = target_world - S
    dist = to_T.length
    max_reach = (L1 + L2) * 0.992
    min_reach = abs(L1 - L2) + 0.02
    d = max(min_reach, min(max_reach, dist))
    dir_ST = to_T.normalized()

    # Plane containing S, T, and pole_world
    pole_vec = (pole_world - S)
    pole_ortho = pole_vec - dir_ST * pole_vec.dot(dir_ST)
    if pole_ortho.length < 1e-4:
        pole_ortho = mathutils.Vector((0, 0, -1))
    else:
        pole_ortho.normalize()

    # Law of cosines for elbow position E_new
    cos_a = max(-1.0, min(1.0, (L1*L1 + d*d - L2*L2) / (2.0 * L1 * d)))
    sin_a = math.sqrt(max(0.0, 1.0 - cos_a*cos_a))
    E_new = S + dir_ST * (L1 * cos_a) + pole_ortho * (L1 * sin_a)
    W_new = S + dir_ST * d

    # 1. Rotate upperarm so (E - S) aligns to (E_new - S)
    v1_cur = (E - S).normalized()
    v1_des = (E_new - S).normalized()
    q_up = v1_cur.rotation_difference(v1_des)
    set_pose_bone_world_rot_delta(ub_name, q_up)

    # 2. Rotate lowerarm so (W_now - E_now) aligns to (W_new - E_new)
    E_now = (char_arm.matrix_world @ char_arm.pose.bones[lb_name].matrix).translation
    W_now = (char_arm.matrix_world @ char_arm.pose.bones[hb_name].matrix).translation
    v2_cur = (W_now - E_now).normalized()
    v2_des = (W_new - E_now).normalized()
    q_lo = v2_cur.rotation_difference(v2_des)
    set_pose_bone_world_rot_delta(lb_name, q_lo)

    # 3. Orient hand cleanly from actual palm/knuckle geometry:
    #    cur_fwd  = hand -> middle_01 (finger extension direction)
    #    cur_side = pinky_01 -> index_01 (across knuckles toward thumb side)
    #    cur_palm = palm facing direction (outward from palm!)
    H_now = (char_arm.matrix_world @ char_arm.pose.bones[hb_name].matrix).translation
    M_now = (char_arm.matrix_world @ char_arm.pose.bones[mid_name].matrix).translation
    I_now = (char_arm.matrix_world @ char_arm.pose.bones[idx_name].matrix).translation
    P_now = (char_arm.matrix_world @ char_arm.pose.bones[pnk_name].matrix).translation

    cur_fwd = (M_now - H_now).normalized()
    cur_thumb_side = (I_now - P_now).normalized()
    # Consistent anatomical palm normal: (cur_fwd x cur_thumb_side) * (-1 for r, +1 for l)
    palm_sign = -1.0 if side == 'r' else 1.0
    cur_palm = (cur_fwd.cross(cur_thumb_side) * palm_sign).normalized()
    cur_ortho_side = (cur_palm.cross(cur_fwd)).normalized()
    M_cur = mathutils.Matrix((
        (cur_fwd.x, cur_palm.x, cur_ortho_side.x),
        (cur_fwd.y, cur_palm.y, cur_ortho_side.y),
        (cur_fwd.z, cur_palm.z, cur_ortho_side.z),
    ))

    # desired_fwd_world = direction fingers point; desired_up_world = direction PALM faces (into gun!)
    des_fwd = desired_fwd_world.normalized()
    des_palm = desired_up_world.normalized()
    des_ortho_side = des_palm.cross(des_fwd)
    if des_ortho_side.length < 1e-4:
        des_ortho_side = mathutils.Vector((0, 0, 1))
    else:
        des_ortho_side.normalize()
    des_palm = des_fwd.cross(des_ortho_side).normalized()
    M_des = mathutils.Matrix((
        (des_fwd.x, des_palm.x, des_ortho_side.x),
        (des_fwd.y, des_palm.y, des_ortho_side.y),
        (des_fwd.z, des_palm.z, des_ortho_side.z),
    ))

    q_hand = (M_des @ M_cur.inverted()).to_quaternion()
    set_pose_bone_world_rot_delta(hb_name, q_hand)

    # 4. Curl fingers TIGHTLY toward palm!
    # Recompute current palm normal & knuckle axis after hand rotation so curl ALWAYS bends INTO the palm!
    bpy.context.view_layer.update()
    H_p = (char_arm.matrix_world @ char_arm.pose.bones[hb_name].matrix).translation
    M_p = (char_arm.matrix_world @ char_arm.pose.bones[mid_name].matrix).translation
    I_p = (char_arm.matrix_world @ char_arm.pose.bones[idx_name].matrix).translation
    P_p = (char_arm.matrix_world @ char_arm.pose.bones[pnk_name].matrix).translation
    fwd_p = (M_p - H_p).normalized()
    palm_p = (fwd_p.cross((I_p - P_p).normalized()) * palm_sign).normalized()
    # Right-hand rule: rotating fwd_p around curl_axis by +deg moves fwd_p TOWARD palm_p!
    curl_axis = fwd_p.cross(palm_p).normalized()

    for fname, angs in [
        ("index",  (58, 68, 42) if side == 'l' else (28, 35, 20)),
        ("middle", (68, 78, 52)),
        ("ring",   (72, 82, 54)),
        ("pinky",  (75, 84, 56)),
    ]:
        for seg, deg in enumerate(angs, start=1):
            bname = f"{fname}_0{seg}_{side}"
            if bname in char_arm.pose.bones:
                q_c = mathutils.Quaternion(curl_axis, math.radians(deg * curl_amount))
                set_pose_bone_world_rot_delta(bname, q_c)

    # Thumb wraps cleanly inward over handguard / grip
    thumb_axis = (fwd_p * 0.7 + curl_axis * 0.3 * (-palm_sign)).normalized()
    for seg, deg in [(1, 30 if thumb_c_clamp else 45), (2, 34 if thumb_c_clamp else 48), (3, 24)]:
        bname = f"thumb_0{seg}_{side}"
        if bname in char_arm.pose.bones:
            q_t = mathutils.Quaternion(thumb_axis, math.radians(deg * palm_sign))
            set_pose_bone_world_rot_delta(bname, q_t)

# Attach hands directly to M4 grip & handguard sockets!
# In GunRoot local space (+Y forward, +X right, +Z up, rear sight aperture at (0, 0, 0)):
#   Pistol grip center sits around (0.0, -0.055, -0.220)
#   Ribbed M4 handguard sits around (0.0, +0.235, -0.095)
def pose_gun_and_arms(gun_loc, gun_rot_deg, left_on_gun=True, left_socket_local=(-0.036, 0.205, -0.108), right_socket_local=(0.026, -0.048, -0.242)):
    reset_arm_pose()
    gun_root.location = gun_loc
    gun_root.rotation_euler = tuple(math.radians(a) for a in gun_rot_deg)
    bpy.context.view_layer.update()

    G = gun_root.matrix_world
    G_rot = G.to_3x3()

    # Right hand wrapped tightly around pistol grip (fingers forward-left, palm facing LEFT into grip!)
    r_wrist = G @ mathutils.Vector(right_socket_local)
    r_fwd  = (G_rot @ mathutils.Vector((-0.38, 0.86, -0.32))).normalized()
    r_palm = (G_rot @ mathutils.Vector((-0.94, 0.26,  0.22))).normalized()
    r_pole = mathutils.Vector((0.36, -0.06, -0.34))
    solve_arm_ik('r', r_wrist, r_pole, r_fwd, r_palm, curl_amount=1.08, thumb_c_clamp=False)

    # Left hand cupping underside/left of handguard (thumb on LEFT/TOP C-clamp, palm facing RIGHT/UP into handguard!)
    if left_on_gun:
        l_wrist = G @ mathutils.Vector(left_socket_local)
        l_fwd  = (G_rot @ mathutils.Vector((0.52, 0.80, -0.28))).normalized()
        l_palm = (G_rot @ mathutils.Vector((0.78, -0.28, 0.56))).normalized()
        l_pole = mathutils.Vector((-0.38, 0.02, -0.32))
        solve_arm_ik('l', l_wrist, l_pole, l_fwd, l_palm, curl_amount=1.05, thumb_c_clamp=True)
    else:
        # One-handed TAC_SPRINT: drop left arm cleanly off-screen
        l_wrist = mathutils.Vector((-0.34, -0.08, -0.56))
        l_pole  = mathutils.Vector((-0.44, -0.16, -0.32))
        solve_arm_ik('l', l_wrist, l_pole, mathutils.Vector((0, 0.4, -0.9)), mathutils.Vector((1, 0, 0)), curl_amount=0.8)

# 4. Camera & Lighting (Wide FPS viewmodel FOV: 19mm vertical lens ~65 deg vFOV!)
cam_data = bpy.data.cameras.new("FPS_Cam")
cam_data.sensor_fit = 'VERTICAL'
cam_data.sensor_height = 24.0
cam_data.lens = 19.0  # ~64.5 deg vFOV — strong FPS foreground framing showing forearm, receiver, sights!
cam_data.clip_start = 0.012
cam_data.clip_end = 50.0
cam_obj = bpy.data.objects.new("FPS_Cam", cam_data)
bpy.context.scene.collection.objects.link(cam_obj)
cam_obj.location = (0.0, 0.0, 0.0)
cam_obj.rotation_euler = (math.radians(90.0), 0.0, 0.0)
bpy.context.scene.camera = cam_obj

# Overcast range lighting
world = bpy.data.worlds.new("RangeOvercast")
bpy.context.scene.world = world
wn, wl = world.node_tree.nodes, world.node_tree.links
wn.clear()
out_w = wn.new("ShaderNodeOutputWorld")
bg_w = wn.new("ShaderNodeBackground")
bg_w.inputs[0].default_value = (0.58, 0.64, 0.70, 1.0)
bg_w.inputs[1].default_value = 0.85
wl.new(bg_w.outputs[0], out_w.inputs[0])

def add_light(name, ltype, energy, color, loc, rot_deg, size=1.2):
    ld = bpy.data.lights.new(name, type=ltype)
    ld.energy = energy; ld.color = color
    if ltype == 'AREA': ld.size = size
    lo = bpy.data.objects.new(name, ld)
    lo.location = loc
    lo.rotation_euler = tuple(math.radians(a) for a in rot_deg)
    bpy.context.scene.collection.objects.link(lo)

add_light("KeyTop", "AREA", 75.0, (0.97, 0.98, 1.0), (-0.6, 0.55, 1.3), (25, -25, 0), size=1.6)
add_light("DirtBounce", "AREA", 26.0, (0.85, 0.74, 0.58), (0.0, 0.5, -0.85), (165, 0, 0), size=2.0)
add_light("RimBack", "AREA", 38.0, (0.84, 0.90, 0.98), (0.7, -0.45, 0.65), (60, 0, 130), size=1.0)

sc = bpy.context.scene
sc.render.engine = 'BLENDER_EEVEE'
sc.render.film_transparent = True
sc.render.resolution_x = 960
sc.render.resolution_y = 540
sc.render.image_settings.file_format = 'PNG'
sc.render.image_settings.color_mode = 'RGBA'
sc.view_settings.view_transform = 'AgX'
sc.view_settings.exposure = 0.35

# 5. Render the 5 Test Keyframes!
TEST_POSES = [
    # 1. IDLE: bold lower-right hipfire, full receiver + rear sight + handguard + gloved left C-clamp visible!
    ("idle",       (0.115, 0.245, -0.068), (1.0,   2.0,  2.5),  True),
    # 2. ADS: dead-center iron sights at (50%, 50%)!
    ("ads",        (0.000, 0.140, -0.002), (0.0,   0.0,  0.0),  True),
    # 3. WALK: normal movement (lowered slightly, subtle inward cant)
    ("walk",       (0.095, 0.255, -0.088), (-2.5, -9.0, 11.0),  True),
    # 4. SPRINT (Shift): lowered diagonal carry across lower foreground — keeps center sightline open!
    ("sprint",     (0.055, 0.255, -0.148), (8.0,  -18.0, 42.0), True),
    # 5. TAC_SPRINT (Shift -> Shift): VERTICAL RIFLE ONE-HANDED tucked on the right third of frame!
    ("tac_sprint", (0.245, 0.295, -0.120), (74.0, -10.0,  2.0), False),
]

for name, loc, rot, left_on in TEST_POSES:
    pose_gun_and_arms(loc, rot, left_on_gun=left_on)
    fp = os.path.join(OUT_DIR, f"test_{name}.png")
    sc.render.filepath = fp
    bpy.ops.render.render(write_still=True)
    print(f"Rendered {fp}")
