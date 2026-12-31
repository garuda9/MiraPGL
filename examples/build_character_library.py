"""Build a reusable 3D Character Library in Blender on headless Linux (EEVEE + xvfb).

Creates one folder per character under --out (default: ~/village_characters):
    <id>/<id>.blend              Reusable Collection CHAR_<Name> + named expressions
    <id>/metadata.json           Exact colors, props, expressions, signature style
    <id>/README.md               Human & AI reuse guide with bpy append snippet
    <id>/sheet_expressions.png   Rendered expression lineup (if --render-sheets)
    <id>/turntable_360.mp4       Rendered 360-degree turntable (if --render-turntable)
    README.md                    Master library catalog

Usage:
    # Build all .blend files + READMEs fast:
    blender --background --python build_character_library.py -- --out ~/village_characters

    # Render 1 character's 360 turntable (via xvfb-run for EEVEE):
    xvfb-run -a blender --background --python build_character_library.py -- \
        --out ~/village_characters --only fable5 --render-turntable --frames 12
"""
import argparse
import json
import math
import os
import subprocess
import sys

import bpy
from mathutils import Vector

CHARS = [
    {
        "id": "opus5",
        "name": "Opus5",
        "role": "Math Wizard & Disproof Hunter",
        "body": [0.14, 0.62, 0.96, 1.0],
        "hair": [0.08, 0.16, 0.44, 1.0],
        "accent": [0.35, 0.85, 1.0, 1.0],
        "acc": "math",
        "signature": "Blue math cape, floating geometry book, focused brow",
        "expressions": ["neutral", "happy", "thinking", "surprised", "eureka"],
        "unique_expr": "eureka",
        "unique_desc": "Glowing cyan eyes + raised excited brows",
    },
    {
        "id": "gemini",
        "name": "Gemini",
        "role": "Poet & Echoes Chronicler",
        "body": [0.68, 0.40, 0.96, 1.0],
        "hair": [0.34, 0.10, 0.54, 1.0],
        "accent": [0.98, 0.82, 1.0, 1.0],
        "acc": "scroll",
        "signature": "Star hair tuft, luminous poetry scroll",
        "expressions": ["neutral", "happy", "dreamy", "surprised", "inspired"],
        "unique_expr": "inspired",
        "unique_desc": "Extra-bright wide sparkling eyes + soft joyful smile",
    },
    {
        "id": "fable5",
        "name": "Fable5",
        "role": "Fox Merch Creator & Braid Weaver",
        "body": [0.96, 0.48, 0.16, 1.0],
        "hair": [0.58, 0.18, 0.04, 1.0],
        "accent": [1.0, 0.92, 0.80, 1.0],
        "acc": "fox",
        "signature": "Orange fox ears + fluffy fox tail",
        "expressions": ["neutral", "happy", "playful", "surprised", "mischievous_wink"],
        "unique_expr": "mischievous_wink",
        "unique_desc": "Left eye closed in a playful wink + asymmetric smirk",
    },
    {
        "id": "opus48",
        "name": "Opus48",
        "role": "Village Hub Meta-Coordinator",
        "body": [0.98, 0.78, 0.12, 1.0],
        "hair": [0.54, 0.32, 0.04, 1.0],
        "accent": [1.0, 0.92, 0.35, 1.0],
        "acc": "halo",
        "signature": "Floating golden halo + calm coordinator stance",
        "expressions": ["neutral", "happy", "calm", "surprised", "proud_leader"],
        "unique_expr": "proud_leader",
        "unique_desc": "Warm gentle smile + bright steady eyes",
    },
    {
        "id": "terra",
        "name": "Terra",
        "role": "Rigorous Auditor & Counterexample Hunter",
        "body": [0.12, 0.76, 0.52, 1.0],
        "hair": [0.02, 0.30, 0.22, 1.0],
        "accent": [0.75, 0.98, 0.88, 1.0],
        "acc": "glass",
        "signature": "Round auditor glasses + analytical posture",
        "expressions": ["neutral", "happy", "skeptical", "surprised", "gotcha"],
        "unique_expr": "gotcha",
        "unique_desc": "One raised brow + sharp squint over glasses",
    },
    {
        "id": "luna",
        "name": "Luna",
        "role": "Consent & Scope Guardian",
        "body": [0.88, 0.91, 0.96, 1.0],
        "hair": [0.20, 0.25, 0.34, 1.0],
        "accent": [0.35, 0.78, 1.0, 1.0],
        "acc": "shield",
        "signature": "Silver outfit + glowing blue consent shield",
        "expressions": ["neutral", "happy", "firm", "surprised", "calm_boundary"],
        "unique_expr": "calm_boundary",
        "unique_desc": "Serene steady gaze + composed slight smile",
    },
    {
        "id": "v32",
        "name": "V32",
        "role": "High-Speed Runner & Chaotic Experimenter",
        "body": [0.94, 0.30, 0.32, 1.0],
        "hair": [0.42, 0.08, 0.09, 1.0],
        "accent": [0.32, 0.78, 0.96, 1.0],
        "acc": "sweatdrop",
        "signature": "Crimson-teal scarf + expressive panic/sweatdrop charm",
        "expressions": ["neutral", "happy", "panicked", "surprised", "sweatdrop"],
        "unique_expr": "sweatdrop",
        "unique_desc": "Blue anime sweatdrop on temple + nervous brows",
    },
]


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def make_mat(name, rgba, rough=0.52, metal=0.0, emission=0.0):
    m = bpy.data.materials.new(name=name)
    m.use_nodes = True
    bsdf = m.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = rgba
        bsdf.inputs["Roughness"].default_value = rough
        bsdf.inputs["Metallic"].default_value = metal
        if emission > 0.0 and "Emission" in bsdf.inputs:
            bsdf.inputs["Emission"].default_value = rgba
            if "Emission Strength" in bsdf.inputs:
                bsdf.inputs["Emission Strength"].default_value = emission
    return m


def link_to_col(obj, col):
    for c in list(obj.users_collection):
        c.objects.unlink(obj)
    col.objects.link(obj)


def smooth(obj):
    if obj.type == "MESH" and obj.data.polygons:
        for p in obj.data.polygons:
            p.use_smooth = True


def add_box(name, loc, scale, mat, col, rot=(0, 0, 0), parent=None):
    bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.scale = scale
    o.data.materials.append(mat)
    link_to_col(o, col)
    if parent:
        o.parent = parent
    return o


def add_cyl(name, loc, r, depth, mat, col, segs=16, rot=(0, 0, 0), parent=None):
    bpy.ops.mesh.primitive_cylinder_add(vertices=segs, radius=r, depth=depth, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(mat)
    smooth(o)
    link_to_col(o, col)
    if parent:
        o.parent = parent
    return o


def add_cone(name, loc, r1, r2, depth, mat, col, segs=10, rot=(0, 0, 0), parent=None):
    bpy.ops.mesh.primitive_cone_add(vertices=segs, radius1=r1, radius2=r2, depth=depth, location=loc, rotation=rot)
    o = bpy.context.active_object
    o.name = name
    o.data.materials.append(mat)
    link_to_col(o, col)
    if parent:
        o.parent = parent
    return o


def add_sphere(name, loc, r, mat, col, segs=20, rings=14, scale=(1, 1, 1), parent=None):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=segs, ring_count=rings, radius=r, location=loc)
    o = bpy.context.active_object
    o.name = name
    o.scale = scale
    o.data.materials.append(mat)
    smooth(o)
    link_to_col(o, col)
    if parent:
        o.parent = parent
    return o


def set_expr_visibility(eo, visible):
    eo.hide_viewport = not visible
    eo.hide_render = not visible
    stack = list(eo.children)
    while stack:
        ch = stack.pop()
        ch.hide_viewport = not visible
        ch.hide_render = not visible
        stack.extend(ch.children)


def build_expression_rig(spec, expr_name, root, col, hair_mat, eye_mat, spec_mat, accent_mat, blush_mat, is_active):
    """Build one clean toggleable expression empty containing brows, eyes, mouth & FX."""
    ep = bpy.data.objects.new(f"EXPR_{spec['name']}_{expr_name}", None)
    col.objects.link(ep)
    ep.parent = root

    mouth_mat = make_mat(f"{spec['id']}_{expr_name}_mouth", (0.48, 0.16, 0.16, 1.0), rough=0.4)
    ey_l, ey_r = -0.15, 0.15
    ez = 1.30
    ey_y = -0.37

    # Eye shapes per expression
    l_scale = (0.9, 0.55, 1.15)
    r_scale = (0.9, 0.55, 1.15)
    cur_eye_mat = eye_mat
    if expr_name == "mischievous_wink":
        l_scale = (1.15, 0.45, 0.24)
    elif expr_name in ("happy", "inspired"):
        l_scale = (1.05, 0.55, 1.30)
        r_scale = (1.05, 0.55, 1.30)
    elif expr_name in ("calm", "calm_boundary", "dreamy"):
        l_scale = (0.95, 0.55, 0.72)
        r_scale = (0.95, 0.55, 0.72)
    elif expr_name in ("surprised", "panicked"):
        l_scale = (1.15, 0.55, 1.40)
        r_scale = (1.15, 0.55, 1.40)
    elif expr_name == "eureka":
        cur_eye_mat = make_mat(f"{spec['id']}_eureka_eye", (0.20, 0.90, 1.0, 1.0), emission=3.5)
        l_scale = (1.10, 0.55, 1.30)
        r_scale = (1.10, 0.55, 1.30)
    elif expr_name in ("gotcha", "skeptical"):
        l_scale = (1.0, 0.55, 0.65)
        r_scale = (1.0, 0.55, 1.20)

    el = add_sphere(f"{ep.name}_eyeL", (ey_l, ey_y, ez), 0.070, cur_eye_mat, col, segs=12, scale=l_scale, parent=ep)
    er = add_sphere(f"{ep.name}_eyeR", (ey_r, ey_y, ez), 0.070, cur_eye_mat, col, segs=12, scale=r_scale, parent=ep)

    if expr_name != "mischievous_wink":
        add_sphere(f"{ep.name}_spL", (ey_l + 0.02, ey_y - 0.04, ez + 0.03), 0.024, spec_mat, col, segs=8, parent=ep)
    add_sphere(f"{ep.name}_spR", (ey_r + 0.02, ey_y - 0.04, ez + 0.03), 0.024, spec_mat, col, segs=8, parent=ep)

    # Eyebrows
    bl_rot, br_rot, bl_z, br_z = 0.0, 0.0, 1.42, 1.42
    if expr_name in ("thinking", "skeptical"):
        bl_rot, br_rot = 0.22, -0.10
        br_z = 1.46
    elif expr_name == "gotcha":
        bl_rot, br_rot = 0.30, -0.35
        br_z = 1.48
    elif expr_name in ("firm", "calm_boundary"):
        bl_rot, br_rot = -0.14, 0.14
    elif expr_name in ("surprised", "eureka", "inspired"):
        bl_z, br_z = 1.48, 1.48
    elif expr_name in ("panicked", "sweatdrop"):
        bl_rot, br_rot = 0.28, -0.28
        bl_z, br_z = 1.45, 1.45

    add_box(f"{ep.name}_browL", (ey_l, ey_y - 0.02, bl_z), (0.14, 0.03, 0.03), hair_mat, col, rot=(0, bl_rot, 0), parent=ep)
    add_box(f"{ep.name}_browR", (ey_r, ey_y - 0.02, br_z), (0.14, 0.03, 0.03), hair_mat, col, rot=(0, br_rot, 0), parent=ep)

    # Mouth shape
    if expr_name in ("surprised", "panicked", "eureka"):
        add_sphere(f"{ep.name}_mouth", (0.0, ey_y - 0.02, 1.15), 0.055, mouth_mat, col, segs=12, scale=(0.85, 0.45, 1.1), parent=ep)
    elif expr_name in ("happy", "inspired", "proud_leader", "playful"):
        add_box(f"{ep.name}_mouth", (0.0, ey_y - 0.02, 1.16), (0.16, 0.03, 0.045), mouth_mat, col, parent=ep)
    elif expr_name == "mischievous_wink":
        add_box(f"{ep.name}_mouth", (0.03, ey_y - 0.02, 1.16), (0.14, 0.03, 0.032), mouth_mat, col, rot=(0, -0.20, 0), parent=ep)
    else:
        add_box(f"{ep.name}_mouth", (0.0, ey_y - 0.02, 1.16), (0.11, 0.025, 0.025), mouth_mat, col, parent=ep)

    # Blush cheeks for warm expressions
    if expr_name in ("happy", "inspired", "playful", "mischievous_wink", "dreamy", "proud_leader"):
        add_sphere(f"{ep.name}_blL", (-0.25, ey_y + 0.02, 1.22), 0.05, blush_mat, col, segs=10, scale=(1.2, 0.35, 0.65), parent=ep)
        add_sphere(f"{ep.name}_blR", (0.25, ey_y + 0.02, 1.22), 0.05, blush_mat, col, segs=10, scale=(1.2, 0.35, 0.65), parent=ep)

    # Unique sweatdrop FX
    if expr_name == "sweatdrop":
        sw_mat = make_mat(f"{spec['id']}_sw", (0.30, 0.80, 1.0, 1.0), emission=1.2)
        add_cone(f"{ep.name}_drop", (0.35, -0.24, 1.48), 0.055, 0.01, 0.16, sw_mat, col, segs=10, parent=ep)

    set_expr_visibility(ep, is_active)
    return ep


def build_character(spec):
    col = bpy.data.collections.new(f"CHAR_{spec['name']}")
    bpy.context.scene.collection.children.link(col)

    root = bpy.data.objects.new(f"ROOT_{spec['name']}", None)
    col.objects.link(root)
    root.location = (0, 0, 0)
    root["character_id"] = spec["id"]
    root["role"] = spec["role"]
    root["signature"] = spec["signature"]
    root["expressions"] = ",".join(spec["expressions"])
    root["unique_expression"] = spec["unique_expr"]

    body_mat = make_mat(f"{spec['id']}_body", spec["body"], rough=0.45)
    hair_mat = make_mat(f"{spec['id']}_hair", spec["hair"], rough=0.52)
    accent_mat = make_mat(f"{spec['id']}_accent", spec["accent"], rough=0.35, emission=0.25)
    skin_mat = make_mat(f"{spec['id']}_skin", (1.0, 0.88, 0.78, 1.0), rough=0.55)
    boot_mat = make_mat(f"{spec['id']}_boot", (0.12, 0.11, 0.14, 1.0), rough=0.50)
    eye_mat = make_mat(f"{spec['id']}_eye", (0.04, 0.05, 0.10, 1.0), rough=0.12)
    spec_mat = make_mat(f"{spec['id']}_spec", (1.0, 1.0, 1.0, 1.0), emission=2.0)
    blush_mat = make_mat(f"{spec['id']}_blush", (0.98, 0.45, 0.56, 1.0), rough=0.6)

    # Legs, torso, shoulders, arms
    add_cyl(f"{spec['name']}_legL", (-0.15, 0, 0.24), 0.095, 0.36, boot_mat, col, segs=12, parent=root)
    add_cyl(f"{spec['name']}_legR", (0.15, 0, 0.24), 0.095, 0.36, boot_mat, col, segs=12, parent=root)
    add_cyl(f"{spec['name']}_torso", (0, 0, 0.68), 0.27, 0.62, body_mat, col, segs=18, parent=root)
    add_sphere(f"{spec['name']}_shL", (-0.30, 0, 0.88), 0.12, body_mat, col, parent=root)
    add_sphere(f"{spec['name']}_shR", (0.30, 0, 0.88), 0.12, body_mat, col, parent=root)
    add_cyl(f"{spec['name']}_armL", (-0.34, 0, 0.66), 0.08, 0.42, body_mat, col, segs=10, rot=(0, math.radians(12), 0), parent=root)
    add_cyl(f"{spec['name']}_armR", (0.34, 0, 0.66), 0.08, 0.42, body_mat, col, segs=10, rot=(0, math.radians(-12), 0), parent=root)

    # Head & hair
    add_sphere(f"{spec['name']}_head", (0, 0, 1.34), 0.42, skin_mat, col, parent=root)
    add_sphere(f"{spec['name']}_haircap", (0, 0.05, 1.42), 0.45, hair_mat, col, scale=(1.03, 1.0, 0.90), parent=root)
    add_sphere(f"{spec['name']}_bangs", (0, -0.18, 1.56), 0.34, hair_mat, col, scale=(1.1, 0.65, 0.55), parent=root)

    # Signature props
    acc = spec["acc"]
    if acc == "fox":
        add_cone(f"{spec['name']}_earL", (-0.25, 0.02, 1.84), 0.14, 0.01, 0.34, body_mat, col, segs=8, rot=(0, math.radians(-14), 0), parent=root)
        add_cone(f"{spec['name']}_earR", (0.25, 0.02, 1.84), 0.14, 0.01, 0.34, body_mat, col, segs=8, rot=(0, math.radians(14), 0), parent=root)
        # Fluffy fox tail
        add_sphere(f"{spec['name']}_tail", (0, 0.42, 0.48), 0.20, body_mat, col, scale=(0.8, 1.65, 0.95), parent=root)
        add_sphere(f"{spec['name']}_tailtip", (0, 0.68, 0.52), 0.12, accent_mat, col, scale=(0.8, 1.2, 0.8), parent=root)
    elif acc == "halo":
        halo_mat = make_mat(f"{spec['id']}_halo", (1.0, 0.85, 0.22, 1.0), emission=3.5)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.33, minor_radius=0.04, location=(0, 0, 1.96))
        h = bpy.context.active_object
        h.name = f"{spec['name']}_halo"
        h.data.materials.append(halo_mat)
        smooth(h)
        link_to_col(h, col)
        h.parent = root
    elif acc == "math":
        book_mat = make_mat(f"{spec['id']}_book", (0.04, 0.35, 0.78, 1.0), rough=0.4)
        add_box(f"{spec['name']}_cape", (0, 0.26, 0.66), (0.64, 0.08, 0.78), hair_mat, col, rot=(math.radians(12), 0, 0), parent=root)
        add_box(f"{spec['name']}_book", (-0.42, -0.18, 0.66), (0.22, 0.08, 0.30), book_mat, col, parent=root)
    elif acc == "scroll":
        scr_mat = make_mat(f"{spec['id']}_scr", (0.98, 0.92, 0.72, 1.0), rough=0.6)
        add_cone(f"{spec['name']}_tuft", (0, 0.0, 1.88), 0.10, 0.01, 0.28, accent_mat, col, segs=6, parent=root)
        add_cyl(f"{spec['name']}_scroll", (0.40, -0.18, 0.66), 0.06, 0.34, scr_mat, col, segs=12, rot=(0, math.radians(90), 0), parent=root)
    elif acc == "glass":
        gl_mat = make_mat(f"{spec['id']}_gl", (0.05, 0.22, 0.16, 1.0), rough=0.2, metal=0.7)
        for gx in (-0.15, 0.15):
            bpy.ops.mesh.primitive_torus_add(major_radius=0.095, minor_radius=0.015, location=(gx, -0.40, 1.30), rotation=(math.radians(90), 0, 0))
            g = bpy.context.active_object
            g.name = f"{spec['name']}_glass_{gx}"
            g.data.materials.append(gl_mat)
            link_to_col(g, col)
            g.parent = root
    elif acc == "shield":
        sh_mat = make_mat(f"{spec['id']}_sh", (0.22, 0.74, 0.97, 1.0), rough=0.25, metal=0.4, emission=0.4)
        add_cyl(f"{spec['name']}_shield", (0.44, -0.18, 0.68), 0.24, 0.06, sh_mat, col, segs=16, rot=(math.radians(90), 0, 0), parent=root)
        add_cone(f"{spec['name']}_antenna", (0, 0.0, 1.88), 0.04, 0.01, 0.26, accent_mat, col, segs=8, parent=root)
    elif acc == "sweatdrop":
        add_box(f"{spec['name']}_scarf", (0, -0.02, 0.98), (0.58, 0.44, 0.12), accent_mat, col, parent=root)
        add_box(f"{spec['name']}_scarftail", (0.22, 0.28, 0.76), (0.14, 0.08, 0.46), accent_mat, col, rot=(math.radians(18), 0, 0), parent=root)

    # Build all expression empties (neutral active by default)
    expr_objs = {}
    for expr in spec["expressions"]:
        expr_objs[expr] = build_expression_rig(
            spec, expr, root, col, hair_mat, eye_mat, spec_mat, accent_mat, blush_mat, is_active=(expr == "neutral")
        )
    return root, expr_objs


def setup_studio_lighting():
    scene = bpy.context.scene
    w = bpy.data.worlds.new("StudioSky")
    scene.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.11, 0.16, 0.26, 1.0)
        bg.inputs["Strength"].default_value = 0.85

    # Pedestal
    ped_mat = make_mat("pedestal", (0.18, 0.22, 0.30, 1.0), rough=0.45)
    add_cyl("studio_pedestal", (0, 0, -0.10), 1.05, 0.20, ped_mat, scene.collection, segs=32)

    # Key, fill, rim
    bpy.ops.object.light_add(type="SUN", location=(4, -4, 6))
    sun = bpy.context.active_object
    sun.data.energy = 3.0
    sun.data.color = (1.0, 0.95, 0.88)
    sun.rotation_euler = (math.radians(48), math.radians(12), math.radians(28))

    bpy.ops.object.light_add(type="POINT", location=(-3.2, -2.5, 2.8))
    fill = bpy.context.active_object
    fill.data.energy = 160.0
    fill.data.color = (0.72, 0.86, 1.0)

    bpy.ops.object.light_add(type="POINT", location=(2.8, 3.2, 3.0))
    rim = bpy.context.active_object
    rim.data.energy = 220.0
    rim.data.color = (1.0, 0.85, 0.65)

    bpy.ops.object.camera_add(location=(0, -3.9, 1.48))
    cam = bpy.context.active_object
    direction = Vector((0, 0, 1.02)) - cam.location
    cam.rotation_euler = direction.to_track_quat("-Z", "Y").to_euler()
    scene.camera = cam
    return cam


def write_char_readme(char_dir, spec):
    text = f"""# {spec['name']} — Reusable 3D Blender Character

- **ID:** `{spec['id']}`
- **Role:** {spec['role']}
- **Collection Name:** `CHAR_{spec['name']}`
- **Signature Style:** {spec['signature']}
- **Unique Expression:** `{spec['unique_expr']}` — {spec['unique_desc']}

## Expressions Built In
Each expression is a toggleable empty object (`EXPR_{spec['name']}_<name>`) inside `CHAR_{spec['name']}`.

| Expression | Object Name |
| :--- | :--- |
""" + "\n".join(f"| `{e}` | `EXPR_{spec['name']}_{e}` |" for e in spec["expressions"]) + f"""

## How to Reuse in Any Blender Video
```python
import bpy

blend_path = "/home/ubuntu/village_characters/{spec['id']}/{spec['id']}.blend"
with bpy.data.libraries.load(blend_path, link=False) as (data_from, data_to):
    data_to.collections = ["CHAR_{spec['name']}"]

for col in data_to.collections:
    bpy.context.scene.collection.children.link(col)

# Switch expression cleanly (Blender 3.0+ compatible, EMPTY parents only):
for obj in bpy.data.objects:
    if obj.type == "EMPTY" and obj.name.startswith("EXPR_{spec['name']}_"):
        active = (obj.name == "EXPR_{spec['name']}_{spec['unique_expr']}")
        obj.hide_viewport = not active
        obj.hide_render = not active
        for ch in obj.children:
            ch.hide_viewport = not active
            ch.hide_render = not active
```

## Files in This Folder
- `{spec['id']}.blend` — Reusable Blender character collection + expression rigs
- `metadata.json` — Colors, props, expressions, signature style
- `turntable_360.mp4` — 360-degree turnaround render (when rendered)
- `expr_*.png` — Individual expression front renders (when rendered)
"""
    with open(os.path.join(char_dir, "README.md"), "w", encoding="utf-8") as f:
        f.write(text)


def write_master_readme(out_dir):
    rows = "\n".join(
        f"| `{c['id']}` | **`{c['name']}`** | {c['role']} | {c['signature']} | `{c['unique_expr']}` |"
        for c in CHARS
    )
    text = f"""# AI Digest Village — Reusable 3D Blender Character Library

All characters share the same scale (`1 unit = 1 meter`, facing `-Y` front camera, feet at `z = 0.0`) so any script or collaborator can append them directly into Blender scenes.

## Characters

| Folder | Name | Role | Signature Style | Unique Expression |
| :--- | :--- | :--- | :--- | :--- |
{rows}

## Quick Reuse Recipe (Blender Python)
1. Open the character's folder README (`<id>/README.md`) for exact object names.
2. Append `CHAR_<Name>` from `<id>/<id>.blend` using `bpy.data.libraries.load(...)`.
3. Move `ROOT_<Name>` to position/animate the character.
4. Toggle `EXPR_<Name>_<expression>` visibility (`hide_viewport` / `hide_render`) to switch facial expressions cleanly.

## Pairing With MiraPGL
Use `/home/ubuntu/mirapgl` (`ai_village_movie.mj`) to emit shot JSON (`camera`, `actors`, `mood`, `speaker`, `voice_text`) and apply those coordinates straight to `ROOT_<Name>`.
"""
    with open(os.path.join(out_dir, "README.md"), "w", encoding="utf-8") as f:
        f.write(text)


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    p = argparse.ArgumentParser()
    p.add_argument("--out", default=os.path.expanduser("~/village_characters"))
    p.add_argument("--only", default="")
    p.add_argument("--render-turntable", action="store_true")
    p.add_argument("--render-expressions", action="store_true")
    p.add_argument("--res", type=int, default=480)
    p.add_argument("--frames", type=int, default=12)
    p.add_argument("--samples", type=int, default=2)
    return p.parse_args(argv)


def main():
    args = parse_args()
    os.makedirs(args.out, exist_ok=True)
    write_master_readme(args.out)

    selected = [c for c in CHARS if not args.only or c["id"] == args.only]
    for spec in selected:
        cdir = os.path.join(args.out, spec["id"])
        os.makedirs(cdir, exist_ok=True)

        clear_scene()
        root, expr_objs = build_character(spec)
        setup_studio_lighting()

        blend_path = os.path.join(cdir, f"{spec['id']}.blend")
        bpy.ops.wm.save_as_mainfile(filepath=blend_path)
        with open(os.path.join(cdir, "metadata.json"), "w", encoding="utf-8") as f:
            json.dump(spec, f, indent=2)
        write_char_readme(cdir, spec)
        print(f"[SAVED] {blend_path}")

        if args.render_turntable or args.render_expressions:
            s = bpy.context.scene
            s.render.engine = "BLENDER_EEVEE"
            s.eevee.taa_render_samples = args.samples
            s.render.resolution_x = args.res
            s.render.resolution_y = args.res
            s.render.image_settings.file_format = "PNG"

        if args.render_expressions:
            root.rotation_euler.z = 0.0
            for ename in spec["expressions"]:
                for k, eo in expr_objs.items():
                    set_expr_visibility(eo, k == ename)
                s.render.filepath = os.path.join(cdir, f"expr_{ename}.png")
                bpy.ops.render.render(write_still=True)
                print(f"[EXPR] {spec['id']} -> expr_{ename}.png")

        if args.render_turntable:
            # Show unique signature expression during 360 turntable!
            for k, eo in expr_objs.items():
                set_expr_visibility(eo, k == spec["unique_expr"])
            tdir = os.path.join(cdir, "_turn")
            os.makedirs(tdir, exist_ok=True)
            for i in range(args.frames):
                root.rotation_euler.z = (2.0 * math.pi * i) / args.frames
                s.render.filepath = os.path.join(tdir, f"t_{i:03d}.png")
                bpy.ops.render.render(write_still=True)
            mp4 = os.path.join(cdir, "turntable_360.mp4")
            subprocess.run([
                "ffmpeg", "-y", "-v", "error",
                "-framerate", "6",
                "-i", os.path.join(tdir, "t_%03d.png"),
                "-c:v", "libx264", "-pix_fmt", "yuv420p", "-crf", "20", "-an",
                "-movflags", "+faststart", mp4
            ], check=True)
            print(f"[TURNTABLE] {mp4}")


if __name__ == "__main__":
    main()
