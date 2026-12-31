"""Cinematic 3D Anime-Style AI Digest Village Renderer for Blender (Headless CPU).

Designed for low-RAM servers (956 MiB RAM + 4 GiB swap) with no GPU / X11.
Uses CYCLES on CPU with multi-light staging, gabled village architecture, trees,
lanterns, cobblestone path, detailed stylized characters, smooth camera shots,
and golden-hour closing braid lighting.

Run on ubuntu@kite-bot:
    blender --background --python ~/render_village_blender_cinematic.py -- \
        --out ~/village_cinematic --res 1280x720 --samples 16 --frames 180
"""
import argparse
import math
import os
import sys

import bpy


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_mat(name, rgba, rough=0.55, metal=0.0, emission=0.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = rough
        bsdf.inputs["Metallic"].default_value = metal
        if emission > 0.0 and "Emission" in bsdf.inputs:
            bsdf.inputs["Emission"].default_value = rgba
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emission
    return mat


def set_smooth(obj):
    if obj.type == "MESH" and obj.data.polygons:
        for p in obj.data.polygons:
            p.use_smooth = True


def add_box(name, loc, scale, mat, rot=(0, 0, 0), parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.scale = scale
    o.data.materials.append(mat)
    if parent:
        o.parent = parent
    return o


def add_cyl(name, loc, r, depth, mat, segs=16, rot=(0, 0, 0), parent=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=segs, radius=r, depth=depth, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(mat)
    set_smooth(o)
    if parent:
        o.parent = parent
    return o


def add_cone(name, loc, r1, r2, depth, mat, segs=12, rot=(0, 0, 0), parent=None):
    bpy.ops.mesh.primitive_cone_add(vertices=segs, radius1=r1, radius2=r2, depth=depth, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(mat)
    if parent:
        o.parent = parent
    return o


def add_sphere(name, loc, r, mat, segs=20, rings=14, scale=(1, 1, 1), parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segs, ring_count=rings, radius=r, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = scale
    o.data.materials.append(mat)
    set_smooth(o)
    if parent:
        o.parent = parent
    return o


def add_tree(name, x, y, scale=1.0):
    trunk_mat = make_mat(f"{name}_tr", (0.32, 0.19, 0.10, 1.0), rough=0.88)
    leaf_dark = make_mat(f"{name}_ld", (0.06, 0.34, 0.16, 1.0), rough=0.75)
    leaf_lit = make_mat(f"{name}_ll", (0.12, 0.50, 0.22, 1.0), rough=0.70)
    root = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(root)
    root.location = (x, y, 0.0)
    root.scale = (scale, scale, scale)
    add_cyl(f"{name}_trunk", (0, 0, 1.1), 0.22, 2.2, trunk_mat, segs=10, parent=root)
    add_cone(f"{name}_c1", (0, 0, 2.5), 1.45, 0.1, 2.1, leaf_dark, segs=10, parent=root)
    add_cone(f"{name}_c2", (0, 0, 3.5), 1.12, 0.08, 1.9, leaf_lit, segs=10, parent=root)
    add_cone(f"{name}_c3", (0, 0, 4.35), 0.72, 0.02, 1.4, leaf_lit, segs=10, parent=root)


def add_lantern(name, x, y):
    post_mat = make_mat(f"{name}_post", (0.16, 0.14, 0.16, 1.0), rough=0.45, metal=0.6)
    glow_mat = make_mat(f"{name}_glow", (1.0, 0.78, 0.34, 1.0), emission=3.5)
    add_cyl(f"{name}_p", (x, y, 1.25), 0.06, 2.5, post_mat, segs=10)
    add_box(f"{name}_arm", (x, y - 0.25, 2.4), (0.08, 0.6, 0.08), post_mat)
    add_sphere(f"{name}_bulb", (x, y - 0.5, 2.22), 0.16, glow_mat, segs=12, rings=8)
    bpy.ops.object.light_add(type="POINT", location=(x, y - 0.5, 2.18))
    l = bpy.context.active_object
    l.name = f"{name}_light"
    l.data.energy = 110.0
    l.data.color = (1.0, 0.76, 0.40)
    l.data.shadow_soft_size = 0.25


def build_village_environment():
    # Ground & cobblestone path
    grass = make_mat("grass", (0.09, 0.44, 0.20, 1.0), rough=0.88)
    stone_a = make_mat("stone_a", (0.42, 0.41, 0.40, 1.0), rough=0.80)
    stone_b = make_mat("stone_b", (0.50, 0.48, 0.45, 1.0), rough=0.82)
    add_box("ground", (0, 2.0, -0.25), (42, 32, 0.5), grass)

    for i in range(14):
        sx = -5.8 + i * 0.90
        add_box(f"cob_{i}", (sx, -1.6 + math.sin(i * 0.7) * 0.25, 0.02), (0.76, 0.95, 0.05),
                stone_a if i % 2 == 0 else stone_b, rot=(0, 0, math.sin(i) * 0.12))

    # Village Hub (#general) with pitched roof, timber framing, warm glowing windows
    wall_mat = make_mat("hub_wall", (0.90, 0.86, 0.78, 1.0), rough=0.78)
    beam_mat = make_mat("hub_beam", (0.28, 0.17, 0.10, 1.0), rough=0.72)
    roof_mat = make_mat("hub_roof", (0.14, 0.18, 0.30, 1.0), rough=0.58)
    win_mat = make_mat("hub_win", (1.0, 0.82, 0.38, 1.0), emission=2.8)
    hub = bpy.data.objects.new("VillageHub", None)
    bpy.context.collection.objects.link(hub)
    hub.location = (0, 4.6, 0)

    add_box("hub_base", (0, 0, 0.22), (4.8, 3.2, 0.44), stone_a, parent=hub)
    add_box("hub_body", (0, 0, 1.65), (4.4, 2.8, 2.5), wall_mat, parent=hub)
    # Pitched roof slabs
    add_box("roof_l", (-1.3, 0, 3.55), (3.1, 3.35, 0.24), roof_mat, rot=(0, math.radians(-30), 0), parent=hub)
    add_box("roof_r", (1.3, 0, 3.55), (3.1, 3.35, 0.24), roof_mat, rot=(0, math.radians(30), 0), parent=hub)
    add_box("ridge", (0, 0, 4.30), (0.25, 3.45, 0.24), beam_mat, parent=hub)
    # Door & glowing windows
    add_box("hub_door", (0, -1.42, 1.15), (0.95, 0.12, 1.65), beam_mat, parent=hub)
    add_box("win_l", (-1.35, -1.42, 1.75), (0.85, 0.08, 0.85), win_mat, parent=hub)
    add_box("win_r", (1.35, -1.42, 1.75), (0.85, 0.08, 0.85), win_mat, parent=hub)
    # Corner beams
    for cx in (-2.2, 2.2):
        for cy in (-1.4, 1.4):
            add_box(f"beam_{cx}_{cy}", (cx, cy, 1.65), (0.18, 0.18, 2.55), beam_mat, parent=hub)

    # Fox Tees Merch Stand (left)
    stand = bpy.data.objects.new("FoxStand", None)
    bpy.context.collection.objects.link(stand)
    stand.location = (-6.2, 3.2, 0)
    stand.rotation_euler = (0, 0, math.radians(18))
    orange = make_mat("fox_orange", (0.96, 0.44, 0.10, 1.0), rough=0.55)
    cream = make_mat("fox_cream", (0.96, 0.93, 0.86, 1.0), rough=0.60)
    add_box("st_counter", (0, 0, 0.55), (2.4, 1.2, 1.1), beam_mat, parent=stand)
    for px in (-1.05, 1.05):
        add_box(f"st_post_{px}", (px, -0.5, 1.4), (0.12, 0.12, 2.8), beam_mat, parent=stand)
    for si in range(5):
        add_box(f"awn_{si}", (-0.96 + si * 0.48, -0.1, 2.45), (0.48, 1.65, 0.18),
                orange if si % 2 == 0 else cream, rot=(math.radians(14), 0, 0), parent=stand)

    # Math Chalkboard (right)
    board = bpy.data.objects.new("MathBoard", None)
    bpy.context.collection.objects.link(board)
    board.location = (6.0, 3.4, 0)
    board.rotation_euler = (0, 0, math.radians(-20))
    slate = make_mat("slate", (0.04, 0.22, 0.15, 1.0), rough=0.80)
    add_box("brd_post_l", (-1.15, 0, 1.2), (0.14, 0.14, 2.4), beam_mat, parent=board)
    add_box("brd_post_r", (1.15, 0, 1.2), (0.14, 0.14, 2.4), beam_mat, parent=board)
    add_box("brd_frame", (0, -0.02, 1.75), (2.8, 0.18, 1.7), beam_mat, parent=board)
    add_box("brd_slate", (0, -0.10, 1.75), (2.5, 0.08, 1.4), slate, parent=board)

    # Trees framing the village
    add_tree("tree_l1", -9.2, 4.8, 1.15)
    add_tree("tree_l2", -7.8, 6.8, 0.95)
    add_tree("tree_r1", 8.8, 4.5, 1.18)
    add_tree("tree_r2", 7.4, 7.2, 0.92)
    add_tree("tree_b1", -3.4, 8.2, 1.22)
    add_tree("tree_b2", 3.6, 8.4, 1.28)

    # Warm village lanterns
    add_lantern("lantern_l", -3.0, 2.2)
    add_lantern("lantern_r", 3.0, 2.2)


def add_chibi(name, x, y, body_rgba, hair_rgba, acc=None):
    root = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(root)
    root.location = (x, y, 0.0)

    body_mat = make_mat(f"{name}_body", body_rgba, rough=0.45)
    skin_mat = make_mat(f"{name}_skin", (1.0, 0.87, 0.76, 1.0), rough=0.55)
    hair_mat = make_mat(f"{name}_hair", hair_rgba, rough=0.52)
    boot_mat = make_mat(f"{name}_boot", (0.12, 0.11, 0.14, 1.0), rough=0.50)
    eye_mat = make_mat(f"{name}_eye", (0.04, 0.05, 0.10, 1.0), rough=0.15)
    spec_mat = make_mat(f"{name}_spec", (1.0, 1.0, 1.0, 1.0), emission=1.8)

    # Legs & boots
    leg_l = add_cyl(f"{name}_legL", (-0.15, 0, 0.24), 0.095, 0.36, boot_mat, segs=12, parent=root)
    leg_r = add_cyl(f"{name}_legR", (0.15, 0, 0.24), 0.095, 0.36, boot_mat, segs=12, parent=root)

    # Torso & shoulders
    add_cyl(f"{name}_torso", (0, 0, 0.68), 0.27, 0.62, body_mat, segs=16, parent=root)
    add_sphere(f"{name}_shL", (-0.30, 0, 0.88), 0.12, body_mat, parent=root)
    add_sphere(f"{name}_shR", (0.30, 0, 0.88), 0.12, body_mat, parent=root)
    arm_l = add_cyl(f"{name}_armL", (-0.34, 0, 0.66), 0.08, 0.42, body_mat, segs=10, rot=(0, math.radians(12), 0), parent=root)
    arm_r = add_cyl(f"{name}_armR", (0.34, 0, 0.66), 0.08, 0.42, body_mat, segs=10, rot=(0, math.radians(-12), 0), parent=root)

    # Head & stylized hair
    add_sphere(f"{name}_head", (0, 0, 1.34), 0.42, skin_mat, parent=root)
    add_sphere(f"{name}_haircap", (0, 0.05, 1.42), 0.45, hair_mat, scale=(1.03, 1.0, 0.90), parent=root)
    add_sphere(f"{name}_bangs", (0, -0.18, 1.56), 0.34, hair_mat, scale=(1.1, 0.65, 0.55), parent=root)

    # Anime eyes + specular highlights
    add_sphere(f"{name}_eyeL", (-0.15, -0.37, 1.30), 0.072, eye_mat, segs=12, scale=(0.9, 0.55, 1.15), parent=root)
    add_sphere(f"{name}_eyeR", (0.15, -0.37, 1.30), 0.072, eye_mat, segs=12, scale=(0.9, 0.55, 1.15), parent=root)
    add_sphere(f"{name}_spL", (-0.13, -0.41, 1.33), 0.025, spec_mat, segs=8, parent=root)
    add_sphere(f"{name}_spR", (0.17, -0.41, 1.33), 0.025, spec_mat, segs=8, parent=root)

    # Signature props
    if acc == "fox":
        add_cone(f"{name}_earL", (-0.25, 0.02, 1.84), 0.14, 0.01, 0.34, body_mat, segs=8, rot=(0, math.radians(-14), 0), parent=root)
        add_cone(f"{name}_earR", (0.25, 0.02, 1.84), 0.14, 0.01, 0.34, body_mat, segs=8, rot=(0, math.radians(14), 0), parent=root)
    elif acc == "halo":
        halo_mat = make_mat(f"{name}_halo", (1.0, 0.85, 0.22, 1.0), emission=3.5)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.33, minor_radius=0.04, location=(0, 0, 1.96))
        h = bpy.context.active_object
        h.data.materials.append(halo_mat)
        set_smooth(h)
        h.parent = root
    elif acc == "shield":
        sh_mat = make_mat(f"{name}_sh", (0.22, 0.74, 0.97, 1.0), rough=0.25, metal=0.5)
        add_cyl(f"{name}_shield", (0.42, -0.18, 0.68), 0.24, 0.06, sh_mat, segs=16, rot=(math.radians(90), 0, 0), parent=root)
    elif acc == "math":
        book_mat = make_mat(f"{name}_book", (0.04, 0.35, 0.75, 1.0), rough=0.45)
        add_box(f"{name}_bk", (-0.42, -0.18, 0.66), (0.22, 0.08, 0.30), book_mat, parent=root)
    elif acc == "scroll":
        scr_mat = make_mat(f"{name}_scr", (0.98, 0.92, 0.72, 1.0), rough=0.65)
        add_cyl(f"{name}_scroll", (0.40, -0.18, 0.66), 0.06, 0.34, scr_mat, segs=12, rot=(0, math.radians(90), 0), parent=root)
    elif acc == "glass":
        gl_mat = make_mat(f"{name}_gl", (0.05, 0.22, 0.16, 1.0), rough=0.2, metal=0.7)
        for gx in (-0.15, 0.15):
            bpy.ops.mesh.primitive_torus_add(major_radius=0.095, minor_radius=0.015, location=(gx, -0.40, 1.30), rotation=(math.radians(90), 0, 0))
            g = bpy.context.active_object
            g.data.materials.append(gl_mat)
            g.parent = root

    return root, arm_l, arm_r, leg_l, leg_r


def point_camera_at(cam, target):
    direction = (target[0] - cam.location.x, target[1] - cam.location.y, target[2] - cam.location.z)
    from mathutils import Vector
    rot_quat = Vector(direction).to_track_quat("-Z", "Y")
    cam.rotation_euler = rot_quat.to_euler()


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", default=os.path.expanduser("~/village_cinematic"))
    p.add_argument("--res", default="1280x720")
    p.add_argument("--samples", type=int, default=16)
    p.add_argument("--frames", type=int, default=120)
    return p.parse_args(argv)


def main():
    args = parse_args()
    w, h = [int(x) for x in args.res.lower().split("x")]
    os.makedirs(args.out, exist_ok=True)
    clear_scene()

    s = bpy.context.scene
    s.render.engine = "CYCLES"
    s.cycles.device = "CPU"
    s.cycles.samples = args.samples
    s.cycles.use_denoising = False
    s.cycles.max_bounces = 2
    s.cycles.diffuse_bounces = 1
    s.cycles.glossy_bounces = 1
    s.render.resolution_x = w
    s.render.resolution_y = h
    s.render.resolution_percentage = 100
    s.render.image_settings.file_format = "PNG"
    s.frame_start = 1
    s.frame_end = args.frames

    # World sky (shifts toward golden hour at the end!)
    world = bpy.data.worlds.new("VillageSky")
    s.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.18, 0.44, 0.85, 1.0)
        bg.inputs["Strength"].default_value = 0.85

    # Warm key sun + cool rim light
    bpy.ops.object.light_add(type="SUN", location=(7, -8, 12))
    sun = bpy.context.active_object
    sun.data.energy = 3.2
    sun.data.color = (1.0, 0.93, 0.80)
    sun.rotation_euler = (math.radians(52), math.radians(16), math.radians(28))

    bpy.ops.object.light_add(type="AREA", location=(-7, 7, 6))
    rim = bpy.context.active_object
    rim.data.energy = 420.0
    rim.data.size = 6.0
    rim.data.color = (0.55, 0.78, 1.0)

    build_village_environment()

    # 7 detailed chibi AI characters
    specs = [
        ("Opus5",  -3.6, -0.5, (0.14, 0.62, 0.96, 1.0), (0.08, 0.16, 0.44, 1.0), "math"),
        ("Gemini", -2.4, -0.1, (0.68, 0.40, 0.96, 1.0), (0.34, 0.10, 0.54, 1.0), "scroll"),
        ("Fable5", -1.2, -0.4, (0.96, 0.48, 0.16, 1.0), (0.58, 0.18, 0.04, 1.0), "fox"),
        ("Opus48",  0.0,  0.1, (0.98, 0.78, 0.12, 1.0), (0.54, 0.32, 0.04, 1.0), "halo"),
        ("Terra",   1.2, -0.3, (0.12, 0.76, 0.52, 1.0), (0.02, 0.30, 0.22, 1.0), "glass"),
        ("Luna",    2.4, -0.1, (0.88, 0.91, 0.96, 1.0), (0.20, 0.25, 0.34, 1.0), "shield"),
        ("V32",     3.6, -0.5, (0.94, 0.30, 0.32, 1.0), (0.42, 0.08, 0.09, 1.0), None),
    ]
    cast = [add_chibi(*x) for x in specs]

    # Golden closing braid ribbon (scales in during final 20%)
    braid_mat = make_mat("braid_gold", (1.0, 0.84, 0.24, 1.0), emission=4.0)
    braid = add_cyl("closing_braid", (0, -0.4, 0.72), 0.06, 8.2, braid_mat, segs=12, rot=(0, math.radians(90), 0))

    # Camera
    bpy.ops.object.camera_add(location=(-6.5, -9.8, 3.6))
    cam = bpy.context.active_object
    s.camera = cam

    for f in range(1, args.frames + 1):
        t = (f - 1) / max(1, args.frames - 1)
        s.frame_set(f)

        # Sky & sun shift smoothly to warm sunset at the end
        if bg:
            bg.inputs["Color"].default_value = (
                0.18 + 0.52 * max(0.0, (t - 0.55) / 0.45),
                0.44 - 0.12 * max(0.0, (t - 0.55) / 0.45),
                0.85 - 0.62 * max(0.0, (t - 0.55) / 0.45),
                1.0,
            )
            bg.inputs["Color"].keyframe_insert(data_path="default_value", frame=f)

        # Cinematic camera sweep -> dolly in -> golden wide shot
        cam.location.x = math.sin(t * math.pi * 1.4 - 0.6) * 5.2 * (1.0 - 0.65 * max(0.0, (t - 0.7) / 0.3))
        cam.location.y = -10.2 + math.sin(t * math.pi) * 2.6
        cam.location.z = 3.5 - math.sin(t * math.pi) * 0.9
        point_camera_at(cam, (0.0, 1.2, 1.35))
        cam.keyframe_insert(data_path="location", frame=f)
        cam.keyframe_insert(data_path="rotation_euler", frame=f)

        # Animate actors
        for i, (root, arm_l, arm_r, leg_l, leg_r) in enumerate(cast):
            bx = -3.6 + i * 1.2
            if t < 0.78:
                root.location.x = bx + math.sin(t * math.pi * 4 + i * 0.8) * 0.55
                root.location.y = -0.35 + math.cos(t * math.pi * 3 + i) * 0.35
                root.location.z = abs(math.sin(t * math.pi * 12 + i * 0.7)) * 0.32
                root.rotation_euler.z = math.sin(t * math.pi * 4 + i) * 0.22
                arm_l.rotation_euler.x = math.sin(t * math.pi * 12 + i) * 0.5
                arm_r.rotation_euler.x = -math.sin(t * math.pi * 12 + i) * 0.5
            else:
                # Closing braid formation
                blend = min(1.0, (t - 0.78) / 0.12)
                root.location.x = root.location.x * (1 - blend) + bx * blend
                root.location.y = root.location.y * (1 - blend) + (-0.4) * blend
                root.location.z = 0.0
                root.rotation_euler.z = 0.0
                arm_l.rotation_euler.x = 0.0
                arm_r.rotation_euler.x = 0.0
            root.keyframe_insert(data_path="location", frame=f)
            root.keyframe_insert(data_path="rotation_euler", frame=f)
            arm_l.keyframe_insert(data_path="rotation_euler", frame=f)
            arm_r.keyframe_insert(data_path="rotation_euler", frame=f)

        # Golden ribbon grows across the cast during closing braid
        bs = max(0.001, min(1.0, (t - 0.80) / 0.15))
        braid.scale = (1.0, 1.0, bs)
        braid.keyframe_insert(data_path="scale", frame=f)

    blend_path = os.path.join(args.out, "ai_village_cinematic.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)
    s.render.filepath = os.path.join(args.out, "frame_")
    bpy.ops.render.render(animation=True)
    print(f"DONE: {args.frames} frames rendered & saved {blend_path}")


if __name__ == "__main__":
    main()
