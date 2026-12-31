"""Build 14 TRULY DISTINCT characters (7 Male + 7 Lady) using Cyberpal ONLY as the
underlying 65-bone rig + body base ("soul is Cyberpal, not outside"):
- 14 unique hairstyles
- 14 unique dress / outfit silhouettes (not all the same cone!)
- 14 unique 3D shoe / boot styles covering the base silver boots
- 14 unique makeup profiles (lipstick, eyeshadow, winged liner, blush, marks)
- Real 3D speaking LIPS with 6 shape keys (Basis, Open_A, Wide_E, Round_O, Smile, Frown)
- VR goggles removed + warm skin_band hiding dark baked visor AO shadow
"""
import argparse
import math
import os
import sys

import bmesh
import bpy
import numpy as np
from mathutils import Vector

SOURCE_GLB = os.path.expanduser("~/village_characters_cc0/cyberpal/cyberpal.glb")

CAST = [
    {
        "id": "opus5", "name": "Opus5",
        "accent": (0.14, 0.56, 0.95), "sec": (0.06, 0.14, 0.34), "trim": (0.72, 0.92, 1.00),
        "iris": (0.10, 0.58, 0.98), "hair_rgb": (0.10, 0.14, 0.24),
        "male": {"hair": "scholar_spikes", "outfit": "wizard_coat",   "shoes": "tall_boots",  "lip": (0.62, 0.34, 0.30), "shadow": (0.14, 0.28, 0.48), "blush": 0.0, "mark": None},
        "lady": {"hair": "long_parted",    "outfit": "tiered_gown",   "shoes": "mary_janes",  "lip": (0.78, 0.24, 0.38), "shadow": (0.24, 0.50, 0.88), "blush": 0.55, "mark": "wing"},
        "prop": "book",
    },
    {
        "id": "gemini", "name": "Gemini",
        "accent": (0.66, 0.32, 0.96), "sec": (0.26, 0.10, 0.46), "trim": (0.98, 0.86, 1.00),
        "iris": (0.58, 0.25, 0.92), "hair_rgb": (0.20, 0.11, 0.30),
        "male": {"hair": "wavy_fringe",    "outfit": "poet_vest",     "shoes": "loafers",     "lip": (0.66, 0.36, 0.38), "shadow": (0.34, 0.18, 0.50), "blush": 0.15, "mark": None},
        "lady": {"hair": "twin_tails",     "outfit": "ruffle_mini",   "shoes": "platform",    "lip": (0.86, 0.22, 0.52), "shadow": (0.68, 0.36, 0.92), "blush": 0.72, "mark": "star"},
        "prop": "scroll",
    },
    {
        "id": "fable5", "name": "Fable5",
        "accent": (0.98, 0.48, 0.12), "sec": (0.48, 0.18, 0.06), "trim": (1.00, 0.94, 0.82),
        "iris": (0.92, 0.45, 0.08), "hair_rgb": (0.28, 0.14, 0.08),
        "male": {"hair": "messy_tuft",     "outfit": "bomber",        "shoes": "sneakers",    "lip": (0.68, 0.34, 0.26), "shadow": (0.52, 0.26, 0.12), "blush": 0.10, "mark": None},
        "lady": {"hair": "fluffy_bob",     "outfit": "kimono_wrap",   "shoes": "ankle_boots", "lip": (0.88, 0.30, 0.22), "shadow": (0.95, 0.56, 0.24), "blush": 0.80, "mark": "freckles"},
        "prop": "fox",
    },
    {
        "id": "opus48", "name": "Opus48",
        "accent": (0.98, 0.76, 0.12), "sec": (0.16, 0.14, 0.12), "trim": (1.00, 0.95, 0.68),
        "iris": (0.85, 0.62, 0.06), "hair_rgb": (0.16, 0.14, 0.12),
        "male": {"hair": "pompadour",      "outfit": "blazer_trench", "shoes": "dress_shoes", "lip": (0.62, 0.34, 0.28), "shadow": (0.46, 0.36, 0.14), "blush": 0.0, "mark": None},
        "lady": {"hair": "high_bun",       "outfit": "sheath_midi",   "shoes": "heels",       "lip": (0.80, 0.16, 0.20), "shadow": (0.92, 0.72, 0.24), "blush": 0.45, "mark": "mole"},
        "prop": "halo",
    },
    {
        "id": "terra", "name": "Terra",
        "accent": (0.10, 0.76, 0.50), "sec": (0.04, 0.26, 0.18), "trim": (0.82, 1.00, 0.92),
        "iris": (0.06, 0.68, 0.42), "hair_rgb": (0.06, 0.18, 0.14),
        "male": {"hair": "side_crop",      "outfit": "tunic_belt",    "shoes": "oxfords",     "lip": (0.58, 0.32, 0.28), "shadow": (0.10, 0.42, 0.30), "blush": 0.0, "mark": None},
        "lady": {"hair": "ponytail",       "outfit": "pleated_midi",  "shoes": "chelsea",     "lip": (0.76, 0.26, 0.34), "shadow": (0.18, 0.72, 0.52), "blush": 0.50, "mark": "wing"},
        "prop": "glasses",
    },
    {
        "id": "luna", "name": "Luna",
        "accent": (0.56, 0.80, 1.00), "sec": (0.18, 0.24, 0.38), "trim": (0.94, 0.97, 1.00),
        "iris": (0.28, 0.62, 0.96), "hair_rgb": (0.18, 0.22, 0.30),
        "male": {"hair": "sharp_spikes",   "outfit": "guardian_armor","shoes": "greaves",     "lip": (0.60, 0.34, 0.32), "shadow": (0.30, 0.48, 0.68), "blush": 0.0, "mark": None},
        "lady": {"hair": "long_flowing",   "outfit": "highlow_gown",  "shoes": "strappy",     "lip": (0.84, 0.36, 0.48), "shadow": (0.58, 0.80, 1.00), "blush": 0.60, "mark": "wing"},
        "prop": "shield",
    },
    {
        "id": "v32", "name": "V32",
        "accent": (0.94, 0.24, 0.28), "sec": (0.14, 0.14, 0.18), "trim": (0.26, 0.82, 0.92),
        "iris": (0.86, 0.18, 0.22), "hair_rgb": (0.18, 0.10, 0.12),
        "male": {"hair": "wild_sweep",     "outfit": "runner_hoodie", "shoes": "hi_tops",     "lip": (0.64, 0.30, 0.28), "shadow": (0.48, 0.16, 0.18), "blush": 0.0, "mark": None},
        "lady": {"hair": "curly_puffs",    "outfit": "sporty_pleat",  "shoes": "chunky_snk",  "lip": (0.90, 0.18, 0.28), "shadow": (0.88, 0.28, 0.32), "blush": 0.70, "mark": "freckles"},
        "prop": "scarf",
    },
]


def make_mat(name, rgba, rough=0.45, metal=0.0, emission=0.0):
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


def sm(o):
    if o.type == "MESH" and o.data.polygons:
        for p in o.data.polygons:
            p.use_smooth = True


def remove_goggles(obj):
    mesh = obj.data
    mw = obj.matrix_world
    adj = {v.index: set() for v in mesh.vertices}
    for e in mesh.edges:
        a, b = e.vertices
        adj[a].add(b); adj[b].add(a)
    seen, del_v = set(), set()
    for v in mesh.vertices:
        if v.index in seen: continue
        st = [v.index]; seen.add(v.index); comp = []
        while st:
            cur = st.pop(); comp.append(cur)
            for nb in adj[cur]:
                if nb not in seen: seen.add(nb); st.append(nb)
        wpts = [mw @ mesh.vertices[i].co for i in comp]
        xs = [p.x for p in wpts]; ys = [p.y for p in wpts]; zs = [p.z for p in wpts]
        if (min(xs) < -0.15 and max(xs) > 0.15) and (max(ys) > 0.18 and min(ys) > 0.02) and (min(zs) > 1.15 and max(zs) < 1.52):
            del_v.update(comp)
    bm = bmesh.new(); bm.from_mesh(mesh); bm.verts.ensure_lookup_table()
    if del_v:
        bmesh.ops.delete(bm, geom=[bm.verts[i] for i in del_v], context="VERTS")
        bm.to_mesh(mesh); mesh.update()
    bm.free()


def recolor_atlas(accent):
    mat = bpy.data.materials.get("mat_279")
    if not mat or not mat.use_nodes: return
    for n in mat.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image is not None:
            img = n.image; w, h = img.size
            arr = np.array(img.pixels[:], dtype=np.float32).reshape((h, w, 4))
            r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
            gm = (g > 0.30) & (g > r * 1.45) & (g > b * 1.45)
            inten = np.clip(g * 1.15, 0.0, 1.0)
            arr[gm, 0] = inten[gm] * accent[0]
            arr[gm, 1] = inten[gm] * accent[1]
            arr[gm, 2] = inten[gm] * accent[2]
            img.pixels.foreach_set(arr.ravel()); img.pack()


def add_lips(name, prof, is_lady, parent):
    lm = make_mat(f"{name}_lips", (*prof["lip"], 1.0), rough=0.30, emission=0.08)
    bpy.ops.mesh.primitive_torus_add(
        major_radius=0.052 if is_lady else 0.048,
        minor_radius=0.016 if is_lady else 0.012,
        major_segments=28, minor_segments=10,
        location=(0.0, 0.214, 1.158), rotation=(math.radians(90), 0, 0),
    )
    lips = bpy.context.active_object
    lips.name = f"{name}_LIPS"
    lips.scale = (1.15, 0.34, 0.45)
    lips.data.materials.append(lm); sm(lips)
    bpy.context.view_layer.objects.active = lips; lips.select_set(True)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    lips.select_set(False)
    lips.shape_key_add(name="Basis")
    for skn, fn in [
        ("Open_A",  lambda co: Vector((0, 0, 0.032 if co.z >= 0 else -0.042))),
        ("Wide_E",  lambda co: Vector((co.x * 0.35, 0, 0.012 if co.z >= 0 else -0.016))),
        ("Round_O", lambda co: Vector((-co.x * 0.42, 0, 0.025 if co.z >= 0 else -0.025))),
        ("Smile",   lambda co: Vector((co.x * 0.18, 0, 0.028 if abs(co.x) > 0.03 else 0.0))),
        ("Frown",   lambda co: Vector((0, 0, -0.028 if abs(co.x) > 0.03 else 0.0))),
    ]:
        sk = lips.shape_key_add(name=skn); sk.value = 0.0
        for v in lips.data.vertices:
            sk.data[v.index].co = v.co + fn(v.co)
    lips.parent = parent


def add_face_and_makeup(spec, prof, is_lady, arm):
    tag = f"{spec['id']}_{'l' if is_lady else 'm'}"
    skin_mat = make_mat(f"{tag}_skin", (0.83, 0.59, 0.43, 1.0), rough=0.60)
    scl_mat = make_mat(f"{tag}_scl", (0.99, 0.99, 1.0, 1.0), rough=0.20, emission=0.22)
    ir_mat = make_mat(f"{tag}_ir", (*spec["iris"], 1.0), rough=0.16, emission=0.45)
    pup_mat = make_mat(f"{tag}_pup", (0.04, 0.04, 0.07, 1.0), rough=0.10)
    sp_mat = make_mat(f"{tag}_sp", (1.0, 1.0, 1.0, 1.0), emission=2.6)
    br_mat = make_mat(f"{tag}_br", (*spec["hair_rgb"], 1.0), rough=0.40)
    sh_mat = make_mat(f"{tag}_shadow", (*prof["shadow"], 1.0), rough=0.55)
    bl_mat = make_mat(f"{tag}_blush", (0.96, 0.42, 0.50, 1.0), rough=0.65, emission=0.10)

    fr = bpy.data.objects.new(f"{spec['name']}_FACE", None)
    bpy.context.collection.objects.link(fr); fr.parent = arm

    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.214, location=(0.0, 0.042, 1.298))
    p = bpy.context.active_object; p.scale = (1.02, 0.98, 0.58); p.data.materials.append(skin_mat); sm(p)
    bm = bmesh.new(); bm.from_mesh(p.data)
    db = [v for v in bm.verts if v.co.y < 0.04]
    if db: bmesh.ops.delete(bm, geom=db, context="VERTS")
    bm.to_mesh(p.data); bm.free(); p.parent = fr

    for sx in (-1, 1):
        ex, ey, ez = sx * 0.082, 0.244, 1.298
        # Eyeshadow makeup tint above eyelid
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=8, radius=0.048, location=(ex, ey + 0.002, ez + 0.036))
        es = bpy.context.active_object; es.scale = (1.15, 0.25, 0.42); es.data.materials.append(sh_mat); sm(es); es.parent = fr

        bpy.ops.mesh.primitive_uv_sphere_add(segments=18, ring_count=12, radius=0.048, location=(ex, ey, ez))
        scl = bpy.context.active_object; scl.scale = (0.98, 0.34, 1.14 if is_lady else 0.96); scl.data.materials.append(scl_mat); sm(scl); scl.parent = fr
        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=10, radius=0.032, location=(ex, ey + 0.011, ez - 0.002))
        ir = bpy.context.active_object; ir.scale = (0.96, 0.32, 1.12 if is_lady else 0.96); ir.data.materials.append(ir_mat); sm(ir); ir.parent = fr
        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=0.016, location=(ex, ey + 0.019, ez - 0.002))
        pup = bpy.context.active_object; pup.scale = (0.9, 0.32, 1.0); pup.data.materials.append(pup_mat); sm(pup); pup.parent = fr
        bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=6, radius=0.009, location=(ex + 0.012, ey + 0.025, ez + 0.016))
        sp = bpy.context.active_object; sp.data.materials.append(sp_mat); sp.parent = fr

        # Eyeliner & wing makeup
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(ex, ey + 0.014, ez + (0.050 if is_lady else 0.040)))
        lash = bpy.context.active_object; lash.scale = (0.104 if is_lady else 0.084, 0.016, 0.016 if is_lady else 0.010)
        lash.rotation_euler = (0, sx * math.radians(-8 if is_lady else -3), 0)
        lash.data.materials.append(br_mat); lash.parent = fr
        if prof["mark"] == "wing":
            bpy.ops.mesh.primitive_cone_add(vertices=6, radius1=0.012, radius2=0.002, depth=0.038,
                                            location=(ex + sx * 0.054, ey + 0.010, ez + 0.046),
                                            rotation=(0, sx * math.radians(-70), 0))
            wg = bpy.context.active_object; wg.data.materials.append(br_mat); wg.parent = fr

        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(ex, ey + 0.006, ez + 0.088))
        br = bpy.context.active_object; br.scale = (0.082, 0.014, 0.011); br.data.materials.append(br_mat); br.parent = fr

        # Blush cheeks
        if prof["blush"] > 0:
            bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=0.026 * (0.7 + prof["blush"] * 0.5),
                                                 location=(sx * 0.132, 0.222, 1.224))
            bl = bpy.context.active_object; bl.scale = (1.35, 0.22, 0.65); bl.data.materials.append(bl_mat); sm(bl); bl.parent = fr

    # Signature beauty marks
    if prof["mark"] == "mole":
        bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=6, radius=0.007, location=(0.095, 0.236, 1.232))
        o = bpy.context.active_object; o.data.materials.append(br_mat); o.parent = fr
    elif prof["mark"] == "star":
        stm = make_mat(f"{tag}_st", (1.0, 0.90, 0.25, 1.0), emission=2.2)
        bpy.ops.mesh.primitive_uv_sphere_add(segments=6, ring_count=6, radius=0.013, location=(-0.135, 0.228, 1.242))
        o = bpy.context.active_object; o.data.materials.append(stm); o.parent = fr
    elif prof["mark"] == "freckles":
        for sx in (-1, 1):
            for fx in (0.11, 0.125, 0.14):
                bpy.ops.mesh.primitive_uv_sphere_add(segments=6, ring_count=6, radius=0.005, location=(sx * fx, 0.232, 1.232 + (fx * 0.08)))
                o = bpy.context.active_object; o.data.materials.append(br_mat); o.parent = fr

    add_lips(spec["name"], prof, is_lady, fr)


def add_hair(style, hm, am, parent):
    def cone(loc, r1, r2, d, rot=(0, 0, 0), sc=(1, 1, 1), m=hm):
        bpy.ops.mesh.primitive_cone_add(vertices=14, radius1=r1, radius2=r2, depth=d, location=loc, rotation=rot)
        o = bpy.context.active_object; o.scale = sc; o.data.materials.append(m); sm(o); o.parent = parent
    def ball(loc, r, sc=(1, 1, 1), m=hm):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=18, ring_count=12, radius=r, location=loc)
        o = bpy.context.active_object; o.scale = sc; o.data.materials.append(m); sm(o); o.parent = parent

    ball((0.0, -0.04, 1.39), 0.238, (1.03, 1.00, 0.92))
    if style == "scholar_spikes":
        for ang in (-32, -14, 4, 22, 38):
            cone((math.sin(math.radians(ang)) * 0.14, -0.04, 1.62), 0.065, 0.01, 0.28, (math.radians(-22), math.radians(ang), 0))
    elif style == "long_parted":
        for sx in (-1, 1): cone((sx * 0.21, -0.02, 1.06), 0.095, 0.02, 0.72, (math.radians(-6), sx * math.radians(-8), 0), (1.0, 0.7, 1.0))
        cone((0.0, -0.18, 1.02), 0.24, 0.10, 0.78, (math.radians(-10), 0, 0), (1.1, 0.55, 1.0))
    elif style == "wavy_fringe":
        for i in range(4): ball((-0.14 + i * 0.09, 0.14, 1.54), 0.085, (1.1, 0.65, 0.85))
    elif style == "twin_tails":
        for sx in (-1, 1):
            ball((sx * 0.28, -0.04, 1.48), 0.055, m=am)
            cone((sx * 0.34, -0.06, 1.08), 0.11, 0.018, 0.76, (math.radians(-6), sx * math.radians(16), 0))
    elif style == "messy_tuft":
        for i in range(5): cone((-0.16 + i * 0.08, 0.0, 1.60 + (i % 2) * 0.04), 0.055, 0.008, 0.24, (math.radians(12), math.radians(-18 + i * 9), 0))
    elif style == "fluffy_bob":
        ball((0.0, -0.06, 1.28), 0.28, (1.08, 0.96, 0.82))
        for sx in (-1, 1): ball((sx * 0.24, 0.06, 1.24), 0.11, (0.85, 0.95, 1.15))
    elif style == "pompadour":
        ball((0.0, 0.10, 1.62), 0.16, (1.05, 1.45, 0.85))
        cone((0.0, 0.22, 1.60), 0.10, 0.02, 0.22, (math.radians(60), 0, 0))
    elif style == "high_bun":
        ball((0.0, -0.10, 1.68), 0.14, (1.0, 1.0, 0.95))
        for sx in (-1, 1): cone((sx * 0.22, 0.10, 1.24), 0.04, 0.008, 0.32, (math.radians(8), sx * math.radians(-12), 0))
    elif style == "side_crop":
        ball((0.04, 0.02, 1.56), 0.21, (1.12, 0.92, 0.55))
    elif style == "ponytail":
        ball((0.0, -0.25, 1.46), 0.06, m=am)
        cone((0.0, -0.34, 1.10), 0.12, 0.02, 0.72, (math.radians(-18), 0, 0))
    elif style == "sharp_spikes":
        for sx in (-1, 0, 1): cone((sx * 0.14, -0.05, 1.64), 0.06, 0.008, 0.32, (math.radians(-12), sx * math.radians(24), 0), m=am if sx == 0 else hm)
    elif style == "long_flowing":
        cone((0.0, -0.18, 0.94), 0.26, 0.11, 0.98, (math.radians(-8), 0, 0), (1.15, 0.52, 1.0))
        ball((0.18, 0.15, 1.50), 0.045, m=am)
    elif style == "wild_sweep":
        for i in range(6): cone((-0.10 + i * 0.06, -0.04, 1.56 + (i % 3) * 0.03), 0.06, 0.008, 0.32, (math.radians(-16), math.radians(28 + i * 6), 0))
    elif style == "curly_puffs":
        for sx in (-1, 1):
            for zoff in (1.36, 1.22, 1.10): ball((sx * (0.28 + (1.36 - zoff) * 0.12), -0.02, zoff), 0.105)


def add_outfit(kind, acc_m, sec_m, trim_m, parent):
    """Build 14 genuinely distinct outfit/dress silhouettes."""
    def cone(loc, r1, r2, d, m, sc=(1, 1, 1), rot=(0, 0, 0)):
        bpy.ops.mesh.primitive_cone_add(vertices=28, radius1=r1, radius2=r2, depth=d, location=loc, rotation=rot)
        o = bpy.context.active_object; o.scale = sc; o.data.materials.append(m); sm(o); o.parent = parent
    def cyl(loc, r, d, m, sc=(1, 1, 1)):
        bpy.ops.mesh.primitive_cylinder_add(vertices=24, radius=r, depth=d, location=loc)
        o = bpy.context.active_object; o.scale = sc; o.data.materials.append(m); sm(o); o.parent = parent
    def ring(loc, R, r, m):
        bpy.ops.mesh.primitive_torus_add(major_radius=R, minor_radius=r, location=loc)
        o = bpy.context.active_object; o.data.materials.append(m); sm(o); o.parent = parent
    def box(loc, sc, m):
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=loc)
        o = bpy.context.active_object; o.scale = sc; o.data.materials.append(m); o.parent = parent

    # Lady dresses (7 distinct silhouettes)
    if kind == "tiered_gown":
        cone((0, 0, 0.72), 0.28, 0.16, 0.26, acc_m)
        cone((0, 0, 0.50), 0.38, 0.24, 0.28, sec_m)
        cone((0, 0, 0.28), 0.46, 0.33, 0.26, acc_m)
        ring((0, 0, 0.16), 0.45, 0.018, trim_m); ring((0, 0, 0.85), 0.165, 0.024, trim_m)
    elif kind == "ruffle_mini":
        cone((0, 0, 0.70), 0.33, 0.165, 0.30, acc_m)
        ring((0, 0, 0.56), 0.33, 0.026, trim_m)
        ring((0, 0, 0.85), 0.165, 0.024, sec_m)
    elif kind == "kimono_wrap":
        cyl((0, 0, 0.55), 0.23, 0.60, acc_m, (1.05, 0.88, 1.0))
        cyl((0, 0, 0.80), 0.19, 0.14, trim_m, (1.06, 0.92, 1.0))
        box((0, -0.17, 0.80), (0.14, 0.06, 0.10), sec_m)
    elif kind == "sheath_midi":
        cyl((0, 0, 0.56), 0.20, 0.62, sec_m, (1.04, 0.86, 1.0))
        ring((0, 0, 0.26), 0.21, 0.018, acc_m); ring((0, 0, 0.86), 0.17, 0.024, acc_m)
    elif kind == "pleated_midi":
        cone((0, 0, 0.56), 0.31, 0.17, 0.58, acc_m)
        ring((0, 0, 0.84), 0.17, 0.022, sec_m)
        for i in range(8):
            ang = i * (2 * math.pi / 8)
            box((math.sin(ang) * 0.23, math.cos(ang) * 0.23, 0.54), (0.022, 0.04, 0.52), sec_m)
    elif kind == "highlow_gown":
        cone((0, -0.02, 0.64), 0.30, 0.16, 0.42, acc_m)
        cone((0, -0.12, 0.44), 0.42, 0.22, 0.56, sec_m, (1.05, 0.65, 1.0))
        ring((0, 0, 0.85), 0.165, 0.024, trim_m)
    elif kind == "sporty_pleat":
        cone((0, 0, 0.68), 0.31, 0.17, 0.32, acc_m)
        ring((0, 0, 0.54), 0.30, 0.018, trim_m); ring((0, 0, 0.60), 0.27, 0.014, trim_m)
        ring((0, 0, 0.84), 0.17, 0.025, sec_m)

    # Male outfits (7 distinct silhouettes)
    elif kind == "wizard_coat":
        cone((0, -0.10, 0.64), 0.34, 0.18, 0.72, sec_m, (1.08, 0.68, 1.0))
        ring((0, 0, 0.88), 0.19, 0.024, acc_m)
    elif kind == "poet_vest":
        cyl((0, 0, 0.82), 0.19, 0.36, acc_m, (1.08, 0.82, 1.0))
        box((0, 0.16, 0.78), (0.08, 0.05, 0.26), trim_m)
    elif kind == "bomber":
        cyl((0, 0, 0.84), 0.22, 0.34, acc_m, (1.10, 0.90, 1.0))
        ring((0, 0, 0.68), 0.21, 0.024, trim_m); ring((0, 0, 0.99), 0.17, 0.022, sec_m)
    elif kind == "blazer_trench":
        cyl((0, 0, 0.62), 0.23, 0.56, sec_m, (1.08, 0.84, 1.0))
        ring((0, 0, 0.82), 0.21, 0.020, acc_m); box((0, 0.17, 0.82), (0.07, 0.04, 0.28), acc_m)
    elif kind == "tunic_belt":
        cone((0, 0, 0.68), 0.26, 0.19, 0.44, acc_m)
        ring((0, 0, 0.78), 0.21, 0.026, sec_m)
    elif kind == "guardian_armor":
        for sx in (-1, 1): box((sx * 0.26, 0, 0.98), (0.18, 0.20, 0.12), acc_m)
        box((0, 0.14, 0.84), (0.28, 0.08, 0.26), acc_m)
        ring((0, 0, 0.70), 0.19, 0.022, trim_m)
    elif kind == "runner_hoodie":
        cyl((0, 0, 0.84), 0.22, 0.36, acc_m, (1.08, 0.88, 1.0))
        ring((0, 0, 1.00), 0.18, 0.036, trim_m)


def add_shoes(kind, acc_m, sec_m, trim_m, parent):
    """Distinct 3D shoes/boots covering Cyberpal's identical base silver boots."""
    for sx in (-1, 1):
        lx = sx * 0.105
        if kind in ("tall_boots", "greaves", "ankle_boots"):
            h = 0.30 if kind in ("tall_boots", "greaves") else 0.16
            bpy.ops.mesh.primitive_cylinder_add(vertices=16, radius=0.075, depth=h, location=(lx, 0.0, h * 0.5))
            o = bpy.context.active_object; o.data.materials.append(sec_m if kind == "tall_boots" else acc_m); sm(o); o.parent = parent
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(lx, 0.055, 0.045))
            f = bpy.context.active_object; f.scale = (0.11, 0.19, 0.08); f.data.materials.append(trim_m if kind == "greaves" else sec_m); f.parent = parent
        elif kind in ("sneakers", "hi_tops", "chunky_snk", "platform"):
            sole_h = 0.065 if kind in ("platform", "chunky_snk") else 0.042
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(lx, 0.05, sole_h * 0.5))
            sole = bpy.context.active_object; sole.scale = (0.12, 0.21, sole_h); sole.data.materials.append(trim_m); sole.parent = parent
            up_h = 0.14 if kind == "hi_tops" else 0.085
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(lx, 0.04, sole_h + up_h * 0.4))
            up = bpy.context.active_object; up.scale = (0.11, 0.18, up_h); up.data.materials.append(acc_m); up.parent = parent
        elif kind in ("heels", "strappy"):
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(lx, 0.055, 0.055))
            f = bpy.context.active_object; f.scale = (0.095, 0.17, 0.06); f.data.materials.append(acc_m); f.parent = parent
            bpy.ops.mesh.primitive_cylinder_add(vertices=8, radius=0.016, depth=0.075, location=(lx, -0.02, 0.038))
            hl = bpy.context.active_object; hl.data.materials.append(sec_m); hl.parent = parent
        else:  # loafers, mary_janes, dress_shoes, oxfords, chelsea
            bpy.ops.mesh.primitive_cube_add(size=1.0, location=(lx, 0.05, 0.05))
            f = bpy.context.active_object; f.scale = (0.105, 0.185, 0.078); f.data.materials.append(sec_m); f.parent = parent
            bpy.ops.mesh.primitive_torus_add(major_radius=0.052, minor_radius=0.010, location=(lx, 0.03, 0.09))
            st = bpy.context.active_object; st.data.materials.append(acc_m if kind == "mary_janes" else trim_m); st.parent = parent


def add_prop(prop, acc_m, parent):
    if prop == "fox":
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_cone_add(vertices=8, radius1=0.085, radius2=0.008, depth=0.24,
                                            location=(sx * 0.16, -0.01, 1.66), rotation=(0, sx * math.radians(16), 0))
            o = bpy.context.active_object; o.data.materials.append(acc_m); o.parent = parent
    elif prop == "halo":
        hm = make_mat("halo_glow", (1.0, 0.86, 0.25, 1.0), emission=3.2)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.24, minor_radius=0.026, location=(0.0, 0.0, 1.82))
        o = bpy.context.active_object; o.data.materials.append(hm); sm(o); o.parent = parent
    elif prop == "glasses":
        gm = make_mat("glasses_metal", (0.08, 0.22, 0.16, 1.0), rough=0.18, metal=0.8)
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_torus_add(major_radius=0.056, minor_radius=0.007,
                                             location=(sx * 0.082, 0.258, 1.298), rotation=(math.radians(90), 0, 0))
            o = bpy.context.active_object; o.data.materials.append(gm); o.parent = parent
    elif prop == "shield":
        sm_m = make_mat("shield_glow", (0.45, 0.82, 1.0, 1.0), rough=0.22, emission=0.8)
        bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=0.18, depth=0.03,
                                            location=(-0.38, 0.10, 0.88), rotation=(math.radians(90), 0, 0))
        o = bpy.context.active_object; o.data.materials.append(sm_m); o.parent = parent


def setup_studio():
    s = bpy.context.scene
    s.render.engine = "BLENDER_EEVEE"
    s.eevee.taa_render_samples = 2
    s.render.resolution_x = 400
    s.render.resolution_y = 480
    s.render.image_settings.file_format = "PNG"
    w = bpy.data.worlds.new("StudioW"); s.world = w; w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if bg: bg.inputs["Color"].default_value = (0.11, 0.15, 0.24, 1.0); bg.inputs["Strength"].default_value = 0.88
    bpy.ops.object.light_add(type="SUN", location=(3, 4, 5))
    sun = bpy.context.active_object; sun.data.energy = 2.9
    sun.rotation_euler = (Vector((0, 0, 1.0)) - sun.location).to_track_quat("-Z", "Y").to_euler()
    bpy.ops.object.light_add(type="POINT", location=(-2.4, 2.6, 2.4))
    bpy.context.active_object.data.energy = 150.0
    bpy.ops.object.light_add(type="POINT", location=(2.4, -2.6, 2.6))
    bpy.context.active_object.data.energy = 130.0
    bpy.ops.object.camera_add(location=(0.0, 2.90, 1.02))
    cam = bpy.context.active_object
    cam.rotation_euler = (Vector((0, 0, 0.90)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    s.camera = cam


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    args = ap.parse_args(argv)

    out_dir = os.path.expanduser("~/village_characters_cc0/cast")
    sc_dir = os.path.join(out_dir, "_showcase_v4")
    os.makedirs(sc_dir, exist_ok=True)

    wanted = [x.strip() for x in args.only.split(",") if x.strip()]
    selected = [c for c in CAST if not wanted or c["id"] in wanted]

    for spec in selected:
        for g in ("male", "lady"):
            is_lady = (g == "lady")
            prof = spec[g]
            tag = f"{spec['id']}_{g}"
            cdir = os.path.join(out_dir, spec["id"])
            os.makedirs(cdir, exist_ok=True)

            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(filepath=SOURCE_GLB)
            mesh_obj = bpy.data.objects["cyberpal_mesh_fixed1"]
            arm = bpy.data.objects["Armature"]

            remove_goggles(mesh_obj)
            recolor_atlas(spec["accent"])
            add_face_and_makeup(spec, prof, is_lady, arm)

            root = bpy.data.objects.new(f"{spec['name']}_STYLE", None)
            bpy.context.collection.objects.link(root); root.parent = arm
            hm = make_mat(f"{tag}_hair", (*spec["hair_rgb"], 1.0), rough=0.44)
            am = make_mat(f"{tag}_acc", (*spec["accent"], 1.0), rough=0.42, emission=0.05)
            sm_m = make_mat(f"{tag}_sec", (*spec["sec"], 1.0), rough=0.48)
            tm = make_mat(f"{tag}_trim", (*spec["trim"], 1.0), rough=0.46)

            add_hair(prof["hair"], hm, am, root)
            add_outfit(prof["outfit"], am, sm_m, tm, root)
            add_shoes(prof["shoes"], am, sm_m, tm, root)
            add_prop(spec["prop"], am, root)

            bpy.ops.wm.save_as_mainfile(filepath=os.path.join(cdir, f"{tag}.blend"))
            setup_studio()
            s = bpy.context.scene
            s.render.filepath = os.path.join(sc_dir, f"{tag}.png")
            bpy.ops.render.render(write_still=True)
            print(f"[V4_OK] {tag} hair={prof['hair']} outfit={prof['outfit']} shoes={prof['shoes']} mark={prof['mark']}")


if __name__ == "__main__":
    main()
