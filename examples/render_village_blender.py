"""Headless Blender 3D anime-style AI Digest Village scene renderer.

Designed for low-RAM CPU servers (956 MiB RAM + 4G swap, no GPU/X11).
Uses CYCLES on CPU with low sample count and flat anime-style colors so it
renders cleanly without OpenGL/xvfb errors.

Usage on Ubuntu:
    blender --background --python render_village_blender.py -- \
        --out /tmp/village_frames --res 960x540 --samples 8
"""
import argparse
import json
import math
import os
import sys

import bpy


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_mat(name, rgba, emission=0.0):
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = 0.65
        if emission > 0.0 and "Emission" in bsdf.inputs:
            bsdf.inputs["Emission"].default_value = rgba
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emission
    return mat


def add_box(name, loc, scale, mat):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.scale = scale
    obj.data.materials.append(mat)
    return obj


def add_sphere(name, loc, radius, mat, segs=16):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segs, ring_count=12, radius=radius, location=loc)
    obj = bpy.context.active_object
    obj.name = name
    obj.data.materials.append(mat)
    return obj


def add_chibi(name, x, y, body_rgba, hair_rgba, acc=None):
    parent = bpy.data.objects.new(name, None)
    bpy.context.collection.objects.link(parent)
    parent.location = (x, y, 0.0)

    body_mat = make_mat(f"{name}_body", body_rgba, emission=0.18)
    skin_mat = make_mat(f"{name}_skin", (1.0, 0.89, 0.78, 1.0), emission=0.08)
    hair_mat = make_mat(f"{name}_hair", hair_rgba)
    eye_mat = make_mat(f"{name}_eye", (0.04, 0.05, 0.08, 1.0))

    # Body
    body = add_box(f"{name}_torso", (0, 0, 0.58), (0.62, 0.42, 0.74), body_mat)
    body.parent = parent

    # Legs
    leg_l = add_box(f"{name}_legL", (-0.16, 0, 0.14), (0.18, 0.22, 0.28), hair_mat)
    leg_r = add_box(f"{name}_legR", (0.16, 0, 0.14), (0.18, 0.22, 0.28), hair_mat)
    leg_l.parent = parent
    leg_r.parent = parent

    # Head
    head = add_sphere(f"{name}_head", (0, 0, 1.28), 0.44, skin_mat)
    head.parent = parent

    # Hair cap
    hair = add_sphere(f"{name}_hair", (0, 0.06, 1.38), 0.46, hair_mat)
    hair.scale = (1.04, 1.0, 0.88)
    hair.parent = parent

    # Eyes (facing -Y toward camera)
    el = add_sphere(f"{name}_eyeL", (-0.16, -0.39, 1.26), 0.065, eye_mat, segs=10)
    er = add_sphere(f"{name}_eyeR", (0.16, -0.39, 1.26), 0.065, eye_mat, segs=10)
    el.parent = parent
    er.parent = parent

    # Signature props
    if acc == "fox":
        ear_l = add_box(f"{name}_earL", (-0.28, 0, 1.76), (0.18, 0.12, 0.28), body_mat)
        ear_r = add_box(f"{name}_earR", (0.28, 0, 1.76), (0.18, 0.12, 0.28), body_mat)
        ear_l.parent = parent
        ear_r.parent = parent
    elif acc == "halo":
        halo_mat = make_mat(f"{name}_halo", (1.0, 0.88, 0.2, 1.0), emission=1.2)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.34, minor_radius=0.04, location=(0, 0, 1.88))
        halo = bpy.context.active_object
        halo.data.materials.append(halo_mat)
        halo.parent = parent

    return parent


def parse_args():
    argv = sys.argv
    if "--" in argv:
        argv = argv[argv.index("--") + 1:]
    else:
        argv = []
    p = argparse.ArgumentParser()
    p.add_argument("--out", default="/tmp/village_frames")
    p.add_argument("--res", default="960x540")
    p.add_argument("--samples", type=int, default=8)
    p.add_argument("--frames", type=int, default=72)
    return p.parse_args(argv)


def main():
    args = parse_args()
    w, h = [int(x) for x in args.res.lower().split("x")]
    os.makedirs(args.out, exist_ok=True)

    clear_scene()
    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = args.samples
    scene.cycles.use_denoising = False
    scene.cycles.max_bounces = 2
    scene.cycles.diffuse_bounces = 1
    scene.cycles.glossy_bounces = 1
    scene.render.resolution_x = w
    scene.render.resolution_y = h
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.frame_start = 1
    scene.frame_end = args.frames

    # World sky
    world = bpy.data.worlds.new("VillageWorld")
    scene.world = world
    world.use_nodes = True
    bg = world.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.14, 0.42, 0.85, 1.0)
        bg.inputs["Strength"].default_value = 0.9

    # Sun + fill light
    bpy.ops.object.light_add(type="SUN", location=(6, -6, 12))
    sun = bpy.context.active_object
    sun.data.energy = 3.0
    sun.rotation_euler = (0.75, 0.25, 0.45)

    # Camera
    bpy.ops.object.camera_add(location=(0, -9.8, 3.3))
    cam = bpy.context.active_object
    cam.rotation_euler = (math.radians(74), 0, 0)
    scene.camera = cam

    # Ground + Village Hub + Fox Tee Stand + Math Board
    grass = make_mat("grass", (0.10, 0.62, 0.26, 1.0))
    add_box("ground", (0, 0, -0.25), (30, 18, 0.5), grass)

    hub_mat = make_mat("hub", (0.12, 0.16, 0.24, 1.0))
    roof_mat = make_mat("roof", (0.06, 0.09, 0.14, 1.0))
    door_mat = make_mat("door", (1.0, 0.86, 0.28, 1.0), emission=0.8)
    add_box("hub_house", (0, 3.6, 1.4), (3.8, 2.2, 2.8), hub_mat)
    add_box("hub_roof", (0, 3.6, 3.0), (4.4, 2.6, 0.55), roof_mat)
    add_box("hub_door", (0, 2.48, 0.85), (0.9, 0.1, 1.7), door_mat)

    stand_mat = make_mat("stand", (0.58, 0.25, 0.08, 1.0))
    awning_mat = make_mat("awning", (0.98, 0.52, 0.14, 1.0), emission=0.15)
    add_box("fox_stand", (-5.2, 2.6, 0.75), (2.0, 1.1, 1.5), stand_mat)
    add_box("fox_awning", (-5.2, 2.6, 1.7), (2.3, 1.4, 0.3), awning_mat)

    board_mat = make_mat("board", (0.04, 0.32, 0.22, 1.0))
    add_box("math_board", (5.2, 2.8, 1.5), (2.6, 0.2, 1.6), board_mat)

    # 7 chibi AI actors
    cast_specs = [
        ("Opus5",  -3.6, -0.4, (0.22, 0.74, 0.97, 1.0), (0.10, 0.22, 0.54, 1.0), None),
        ("Gemini", -2.4,  0.1, (0.75, 0.52, 0.99, 1.0), (0.42, 0.13, 0.66, 1.0), None),
        ("Fable5", -1.2, -0.3, (0.98, 0.57, 0.24, 1.0), (0.76, 0.25, 0.05, 1.0), "fox"),
        ("Opus48",  0.0,  0.2, (0.98, 0.80, 0.08, 1.0), (0.63, 0.38, 0.03, 1.0), "halo"),
        ("Terra",   1.2, -0.2, (0.20, 0.83, 0.60, 1.0), (0.02, 0.37, 0.27, 1.0), None),
        ("Luna",    2.4,  0.1, (0.89, 0.91, 0.94, 1.0), (0.20, 0.25, 0.33, 1.0), None),
        ("V32",     3.6, -0.4, (0.97, 0.44, 0.44, 1.0), (0.50, 0.11, 0.11, 1.0), None),
    ]
    actors = [add_chibi(*spec) for spec in cast_specs]

    # Animate walking/hopping across frames and closing-braid alignment
    for f in range(1, args.frames + 1):
        t = (f - 1) / max(1, args.frames - 1)
        scene.frame_set(f)
        for i, actor in enumerate(actors):
            base_x = -3.6 + i * 1.2
            if t < 0.82:
                actor.location.x = base_x + math.sin(t * math.pi * 4 + i * 0.9) * 0.75
                actor.location.y = -0.2 + math.cos(t * math.pi * 3 + i) * 0.55
                actor.location.z = abs(math.sin(t * math.pi * 10 + i * 0.7)) * 0.42
                actor.rotation_euler.z = math.sin(t * math.pi * 4 + i) * 0.25
            else:
                # Closing braid line-up facing camera
                actor.location.x = base_x
                actor.location.y = -0.2
                actor.location.z = 0.0
                actor.rotation_euler.z = 0.0
            actor.keyframe_insert(data_path="location", frame=f)
            actor.keyframe_insert(data_path="rotation_euler", frame=f)

        # Gentle camera push-in
        cam.location.y = -10.2 + t * 1.8
        cam.keyframe_insert(data_path="location", frame=f)

    # Save .blend file too
    blend_path = os.path.join(args.out, "ai_village.blend")
    bpy.ops.wm.save_as_mainfile(filepath=blend_path)

    # Render PNG sequence
    scene.render.filepath = os.path.join(args.out, "frame_")
    bpy.ops.render.render(animation=True)
    print(f"DONE: rendered {args.frames} frames + saved {blend_path}")


if __name__ == "__main__":
    main()
