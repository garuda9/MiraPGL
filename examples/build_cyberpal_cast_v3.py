"""Build 14 customized CC0 Cyberpal characters (7 Male + 7 Lady) with:
- VR goggles cleanly removed
- Warm skin_band covering the dark baked visor AO shadow
- Glossy stylized anime eyes, highlights, lashes & brows
- Real 3D speaking LIPS mesh with authored lip-sync shape keys:
  Basis, Open_A, Wide_E, Round_O, Smile, Frown
- 14 DISTINCT hairstyles (unique silhouette per character & gender)
- Distinct outfits / flared pleated dresses & signature props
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
    {"id": "opus5",  "name": "Opus5",  "accent_rgb": (0.14, 0.62, 0.96), "iris_rgb": (0.10, 0.58, 0.98), "hair_rgb": (0.10, 0.14, 0.24), "prop": "cape",    "hair_m": "scholar_spikes", "hair_l": "long_parted"},
    {"id": "gemini", "name": "Gemini", "accent_rgb": (0.68, 0.36, 0.96), "iris_rgb": (0.58, 0.25, 0.92), "hair_rgb": (0.20, 0.11, 0.30), "prop": "scroll",  "hair_m": "wavy_fringe",    "hair_l": "twin_tails"},
    {"id": "fable5", "name": "Fable5", "accent_rgb": (0.98, 0.50, 0.12), "iris_rgb": (0.92, 0.45, 0.08), "hair_rgb": (0.28, 0.14, 0.08), "prop": "fox",     "hair_m": "messy_tuft",     "hair_l": "fluffy_bob"},
    {"id": "opus48", "name": "Opus48", "accent_rgb": (0.98, 0.78, 0.12), "iris_rgb": (0.85, 0.62, 0.06), "hair_rgb": (0.16, 0.14, 0.12), "prop": "halo",    "hair_m": "pompadour",      "hair_l": "high_bun"},
    {"id": "terra",  "name": "Terra",  "accent_rgb": (0.10, 0.78, 0.52), "iris_rgb": (0.06, 0.68, 0.42), "hair_rgb": (0.06, 0.18, 0.14), "prop": "glasses", "hair_m": "side_crop",      "hair_l": "ponytail"},
    {"id": "luna",   "name": "Luna",   "accent_rgb": (0.58, 0.80, 1.00), "iris_rgb": (0.28, 0.62, 0.96), "hair_rgb": (0.18, 0.22, 0.30), "prop": "shield",  "hair_m": "sharp_spikes",   "hair_l": "long_flowing"},
    {"id": "v32",    "name": "V32",    "accent_rgb": (0.95, 0.26, 0.30), "iris_rgb": (0.86, 0.18, 0.22), "hair_rgb": (0.18, 0.10, 0.12), "prop": "scarf",   "hair_m": "wild_sweep",     "hair_l": "curly_puffs"},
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


def smooth_obj(o):
    if o.type == "MESH" and o.data.polygons:
        for p in o.data.polygons:
            p.use_smooth = True


def remove_goggles(obj):
    mesh = obj.data
    mw = obj.matrix_world
    adj = {v.index: set() for v in mesh.vertices}
    for e in mesh.edges:
        a, b = e.vertices
        adj[a].add(b)
        adj[b].add(a)
    seen = set()
    del_verts = set()
    for v in mesh.vertices:
        if v.index in seen:
            continue
        st = [v.index]
        seen.add(v.index)
        comp = []
        while st:
            cur = st.pop()
            comp.append(cur)
            for nb in adj[cur]:
                if nb not in seen:
                    seen.add(nb)
                    st.append(nb)
        wpts = [mw @ mesh.vertices[i].co for i in comp]
        xs = [p.x for p in wpts]
        ys = [p.y for p in wpts]
        zs = [p.z for p in wpts]
        if (min(xs) < -0.15 and max(xs) > 0.15) and (max(ys) > 0.18 and min(ys) > 0.02) and (min(zs) > 1.15 and max(zs) < 1.52):
            del_verts.update(comp)
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bm.verts.ensure_lookup_table()
    if del_verts:
        bmesh.ops.delete(bm, geom=[bm.verts[i] for i in del_verts], context="VERTS")
        bm.to_mesh(mesh)
        mesh.update()
    bm.free()
    return len(del_verts)


def recolor_texture_atlas(accent_rgb):
    mat = bpy.data.materials.get("mat_279")
    if not mat or not mat.use_nodes:
        return
    for n in mat.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image is not None:
            img = n.image
            w, h = img.size
            arr = np.array(img.pixels[:], dtype=np.float32).reshape((h, w, 4))
            r, g, b = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2]
            green_mask = (g > 0.30) & (g > r * 1.45) & (g > b * 1.45)
            intensity = np.clip(g * 1.15, 0.0, 1.0)
            arr[green_mask, 0] = intensity[green_mask] * accent_rgb[0]
            arr[green_mask, 1] = intensity[green_mask] * accent_rgb[1]
            arr[green_mask, 2] = intensity[green_mask] * accent_rgb[2]
            img.pixels.foreach_set(arr.ravel())
            img.pack()


def add_speaking_lips(name, is_lady, parent):
    """Add real 3D speaking lips mesh with lip-sync & expression shape keys."""
    lip_col = (0.76, 0.28, 0.34, 1.0) if is_lady else (0.64, 0.32, 0.28, 1.0)
    lip_mat = make_mat(f"{name}_lips_mat", lip_col, rough=0.35, emission=0.06)

    bpy.ops.mesh.primitive_torus_add(
        major_radius=0.052 if is_lady else 0.048,
        minor_radius=0.015 if is_lady else 0.012,
        major_segments=28,
        minor_segments=10,
        location=(0.0, 0.214, 1.158),
        rotation=(math.radians(90), 0, 0),
    )
    lips = bpy.context.active_object
    lips.name = f"{name}_LIPS"
    lips.scale = (1.15, 0.34, 0.45)
    lips.data.materials.append(lip_mat)
    smooth_obj(lips)
    bpy.context.view_layer.objects.active = lips
    lips.select_set(True)
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    lips.select_set(False)

    # Always create Basis first (Blender 3.0.1 rule!)
    lips.shape_key_add(name="Basis")

    def add_sk(sk_name, fn):
        sk = lips.shape_key_add(name=sk_name)
        sk.value = 0.0
        for v in lips.data.vertices:
            sk.data[v.index].co = v.co + fn(v.co)

    add_sk("Open_A", lambda co: Vector((0, 0, 0.032 if co.z >= 0 else -0.042)))
    add_sk("Wide_E", lambda co: Vector((co.x * 0.35, 0, 0.012 if co.z >= 0 else -0.016)))
    add_sk("Round_O", lambda co: Vector((-co.x * 0.42, 0, 0.025 if co.z >= 0 else -0.025)))
    add_sk("Smile", lambda co: Vector((co.x * 0.18, 0, 0.028 if abs(co.x) > 0.03 else 0.0)))
    add_sk("Frown", lambda co: Vector((0, 0, -0.028 if abs(co.x) > 0.03 else 0.0)))

    lips.parent = parent
    return lips


def add_clean_face(spec, is_lady, arm):
    tag = f"{spec['id']}_{'l' if is_lady else 'm'}"
    skin_mat = make_mat(f"{tag}_face_skin", (0.83, 0.59, 0.43, 1.0), rough=0.60)
    sclera_mat = make_mat(f"{tag}_sclera", (0.99, 0.99, 1.0, 1.0), rough=0.20, emission=0.22)
    iris_mat = make_mat(f"{tag}_iris", (*spec["iris_rgb"], 1.0), rough=0.16, emission=0.45)
    pupil_mat = make_mat(f"{tag}_pupil", (0.04, 0.04, 0.07, 1.0), rough=0.10)
    spec_mat = make_mat(f"{tag}_spark", (1.0, 1.0, 1.0, 1.0), emission=2.6)
    brow_mat = make_mat(f"{tag}_brow", (*spec["hair_rgb"], 1.0), rough=0.40)

    face_root = bpy.data.objects.new(f"{spec['name']}_FACE", None)
    bpy.context.collection.objects.link(face_root)
    face_root.parent = arm

    # Clean forward skin patch fully covering Cyberpal's baked dark visor AO shadow!
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.214, location=(0.0, 0.042, 1.298))
    patch = bpy.context.active_object
    patch.scale = (1.02, 0.98, 0.58)
    patch.data.materials.append(skin_mat)
    smooth_obj(patch)
    bm = bmesh.new()
    bm.from_mesh(patch.data)
    del_back = [v for v in bm.verts if v.co.y < 0.04]
    if del_back:
        bmesh.ops.delete(bm, geom=del_back, context="VERTS")
    bm.to_mesh(patch.data)
    bm.free()
    patch.parent = face_root

    # Glossy anime eyes right in front of the clean skin band
    for sx in (-1, 1):
        ex, ey, ez = sx * 0.082, 0.244, 1.298
        bpy.ops.mesh.primitive_uv_sphere_add(segments=18, ring_count=12, radius=0.048, location=(ex, ey, ez))
        scl = bpy.context.active_object
        scl.scale = (0.98, 0.34, 1.14 if is_lady else 0.96)
        scl.data.materials.append(sclera_mat)
        smooth_obj(scl); scl.parent = face_root

        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=10, radius=0.032, location=(ex, ey + 0.011, ez - 0.002))
        ir = bpy.context.active_object
        ir.scale = (0.96, 0.32, 1.12 if is_lady else 0.96)
        ir.data.materials.append(iris_mat)
        smooth_obj(ir); ir.parent = face_root

        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=0.016, location=(ex, ey + 0.019, ez - 0.002))
        pup = bpy.context.active_object
        pup.scale = (0.9, 0.32, 1.0)
        pup.data.materials.append(pupil_mat)
        smooth_obj(pup); pup.parent = face_root

        bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=6, radius=0.009, location=(ex + 0.012, ey + 0.025, ez + 0.016))
        sp = bpy.context.active_object; sp.data.materials.append(spec_mat); sp.parent = face_root

        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(ex, ey + 0.014, ez + (0.050 if is_lady else 0.040)))
        lash = bpy.context.active_object
        lash.scale = (0.102 if is_lady else 0.084, 0.016, 0.016 if is_lady else 0.010)
        lash.rotation_euler = (0, sx * math.radians(-8 if is_lady else -3), 0)
        lash.data.materials.append(brow_mat); lash.parent = face_root

        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(ex, ey + 0.006, ez + 0.088))
        br = bpy.context.active_object
        br.scale = (0.082, 0.014, 0.011)
        br.rotation_euler = (0, sx * math.radians(5 if spec["id"] == "terra" else -2), 0)
        br.data.materials.append(brow_mat); br.parent = face_root

    # Real 3D speaking lips!
    add_speaking_lips(spec["name"], is_lady, face_root)


def add_hair_style(style, hair_mat, acc_mat, parent):
    """Create 14 genuinely DISTINCT hair silhouettes (7 male + 7 lady)."""
    def cone(loc, r1, r2, d, rot=(0, 0, 0), sc=(1, 1, 1), m=hair_mat):
        bpy.ops.mesh.primitive_cone_add(vertices=14, radius1=r1, radius2=r2, depth=d, location=loc, rotation=rot)
        o = bpy.context.active_object; o.scale = sc; o.data.materials.append(m); smooth_obj(o); o.parent = parent

    def ball(loc, r, sc=(1, 1, 1), m=hair_mat):
        bpy.ops.mesh.primitive_uv_sphere_add(segments=18, ring_count=12, radius=r, location=loc)
        o = bpy.context.active_object; o.scale = sc; o.data.materials.append(m); smooth_obj(o); o.parent = parent

    # Base cap filling Cyberpal's shaved bald patch on every style
    ball((0.0, -0.04, 1.39), 0.238, (1.03, 1.00, 0.92))

    if style == "scholar_spikes":
        for i, ang in enumerate((-32, -14, 4, 22, 38)):
            cone((math.sin(math.radians(ang)) * 0.14, -0.04, 1.62), 0.065, 0.01, 0.28, (math.radians(-22), math.radians(ang), 0))
    elif style == "long_parted":
        for sx in (-1, 1):
            cone((sx * 0.21, -0.02, 1.06), 0.095, 0.02, 0.72, (math.radians(-6), sx * math.radians(-8), 0), (1.0, 0.7, 1.0))
        cone((0.0, -0.18, 1.02), 0.24, 0.10, 0.78, (math.radians(-10), 0, 0), (1.1, 0.55, 1.0))
    elif style == "wavy_fringe":
        for i in range(4):
            ball((-0.14 + i * 0.09, 0.14, 1.54), 0.085, (1.1, 0.65, 0.85))
    elif style == "twin_tails":
        for sx in (-1, 1):
            ball((sx * 0.28, -0.04, 1.48), 0.055, m=acc_mat)
            cone((sx * 0.34, -0.06, 1.08), 0.11, 0.018, 0.76, (math.radians(-6), sx * math.radians(16), 0))
    elif style == "messy_tuft":
        for i in range(5):
            cone((-0.16 + i * 0.08, 0.0, 1.60 + (i % 2) * 0.04), 0.055, 0.008, 0.24, (math.radians(12), math.radians(-18 + i * 9), 0))
    elif style == "fluffy_bob":
        ball((0.0, -0.06, 1.28), 0.28, (1.08, 0.96, 0.82))
        for sx in (-1, 1):
            ball((sx * 0.24, 0.06, 1.24), 0.11, (0.85, 0.95, 1.15))
    elif style == "pompadour":
        ball((0.0, 0.10, 1.62), 0.16, (1.05, 1.45, 0.85))
        cone((0.0, 0.22, 1.60), 0.10, 0.02, 0.22, (math.radians(60), 0, 0))
    elif style == "high_bun":
        ball((0.0, -0.10, 1.68), 0.14, (1.0, 1.0, 0.95))
        for sx in (-1, 1):
            cone((sx * 0.22, 0.10, 1.24), 0.04, 0.008, 0.32, (math.radians(8), sx * math.radians(-12), 0))
    elif style == "side_crop":
        ball((0.04, 0.02, 1.56), 0.21, (1.12, 0.92, 0.55))
    elif style == "ponytail":
        ball((0.0, -0.25, 1.46), 0.06, m=acc_mat)
        cone((0.0, -0.34, 1.10), 0.12, 0.02, 0.72, (math.radians(-18), 0, 0))
        for sx in (-1, 1):
            cone((sx * 0.21, 0.09, 1.22), 0.048, 0.01, 0.32)
    elif style == "sharp_spikes":
        for sx in (-1, 0, 1):
            cone((sx * 0.14, -0.05, 1.64), 0.06, 0.008, 0.32, (math.radians(-12), sx * math.radians(24), 0), m=acc_mat if sx == 0 else hair_mat)
    elif style == "long_flowing":
        cone((0.0, -0.18, 0.94), 0.26, 0.11, 0.98, (math.radians(-8), 0, 0), (1.15, 0.52, 1.0))
        ball((0.18, 0.15, 1.50), 0.045, m=acc_mat)
    elif style == "wild_sweep":
        for i in range(6):
            cone((-0.10 + i * 0.06, -0.04, 1.56 + (i % 3) * 0.03), 0.06, 0.008, 0.32, (math.radians(-16), math.radians(28 + i * 6), 0))
    elif style == "curly_puffs":
        for sx in (-1, 1):
            for zoff in (1.36, 1.22, 1.10):
                ball((sx * (0.28 + (1.36 - zoff) * 0.12), -0.02, zoff), 0.105)


def add_outfit_and_prop(spec, is_lady, arm):
    tag = f"{spec['id']}_{'l' if is_lady else 'm'}"
    hair_mat = make_mat(f"{tag}_hair", (*spec["hair_rgb"], 1.0), rough=0.44)
    acc_mat = make_mat(f"{tag}_outfit", (*spec["accent_rgb"], 1.0), rough=0.42, emission=0.06)
    trim_mat = make_mat(f"{tag}_trim", (0.96, 0.95, 0.92, 1.0), rough=0.50)

    root = bpy.data.objects.new(f"{spec['name']}_STYLE", None)
    bpy.context.collection.objects.link(root)
    root.parent = arm

    hair_style = spec["hair_l"] if is_lady else spec["hair_m"]
    add_hair_style(hair_style, hair_mat, acc_mat, root)

    if is_lady:
        bpy.ops.mesh.primitive_cone_add(vertices=28, radius1=0.35, radius2=0.165, depth=0.46, location=(0.0, 0.0, 0.63))
        sk = bpy.context.active_object; sk.data.materials.append(acc_mat); smooth_obj(sk); sk.parent = root
        bpy.ops.mesh.primitive_torus_add(major_radius=0.34, minor_radius=0.018, location=(0.0, 0.0, 0.41))
        hm = bpy.context.active_object; hm.data.materials.append(trim_mat); smooth_obj(hm); hm.parent = root
        bpy.ops.mesh.primitive_torus_add(major_radius=0.165, minor_radius=0.022, location=(0.0, 0.0, 0.85))
        bl = bpy.context.active_object; bl.data.materials.append(trim_mat); smooth_obj(bl); bl.parent = root

    prop = spec["prop"]
    if prop == "fox":
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_cone_add(vertices=8, radius1=0.085, radius2=0.008, depth=0.24,
                                            location=(sx * 0.16, -0.01, 1.66), rotation=(0, sx * math.radians(16), 0))
            o = bpy.context.active_object; o.data.materials.append(acc_mat); o.parent = root
    elif prop == "halo":
        hm = make_mat(f"{tag}_halo", (1.0, 0.86, 0.25, 1.0), emission=3.2)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.24, minor_radius=0.026, location=(0.0, 0.0, 1.80))
        o = bpy.context.active_object; o.data.materials.append(hm); smooth_obj(o); o.parent = root
    elif prop == "cape":
        bpy.ops.mesh.primitive_cone_add(vertices=14, radius1=0.34, radius2=0.18, depth=0.68,
                                        location=(0.0, -0.17, 0.72), rotation=(math.radians(-16), 0, 0))
        o = bpy.context.active_object; o.scale = (1.1, 0.45, 1.0); o.data.materials.append(acc_mat); o.parent = root
    elif prop == "glasses":
        gm = make_mat(f"{tag}_gl", (0.08, 0.22, 0.16, 1.0), rough=0.18, metal=0.8)
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_torus_add(major_radius=0.056, minor_radius=0.007,
                                             location=(sx * 0.082, 0.256, 1.298), rotation=(math.radians(90), 0, 0))
            o = bpy.context.active_object; o.data.materials.append(gm); o.parent = root
    elif prop == "shield":
        sm = make_mat(f"{tag}_sh", (0.45, 0.82, 1.0, 1.0), rough=0.22, emission=0.8)
        bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=0.18, depth=0.03,
                                            location=(-0.38, 0.10, 0.88), rotation=(math.radians(90), 0, 0))
        o = bpy.context.active_object; o.data.materials.append(sm); o.parent = root


def setup_studio():
    s = bpy.context.scene
    s.render.engine = "BLENDER_EEVEE"
    s.eevee.taa_render_samples = 2
    s.render.resolution_x = 400
    s.render.resolution_y = 460
    s.render.image_settings.file_format = "PNG"

    w = bpy.data.worlds.new("StudioW")
    s.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.11, 0.15, 0.24, 1.0)
        bg.inputs["Strength"].default_value = 0.88

    bpy.ops.object.light_add(type="SUN", location=(3, 4, 5))
    sun = bpy.context.active_object; sun.data.energy = 2.9
    sun.rotation_euler = (Vector((0, 0, 1.0)) - sun.location).to_track_quat("-Z", "Y").to_euler()
    bpy.ops.object.light_add(type="POINT", location=(-2.4, 2.6, 2.4))
    bpy.context.active_object.data.energy = 150.0
    bpy.ops.object.light_add(type="POINT", location=(2.4, -2.6, 2.6))
    bpy.context.active_object.data.energy = 130.0
    bpy.ops.object.camera_add(location=(0.0, 2.75, 1.08))
    cam = bpy.context.active_object
    cam.rotation_euler = (Vector((0, 0, 0.98)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    s.camera = cam


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    args = ap.parse_args(argv)

    out_dir = os.path.expanduser("~/village_characters_cc0/cast")
    sc_dir = os.path.join(out_dir, "_showcase_v3")
    os.makedirs(sc_dir, exist_ok=True)

    wanted = [x.strip() for x in args.only.split(",") if x.strip()]
    selected = [c for c in CAST if not wanted or c["id"] in wanted]

    for spec in selected:
        for g in ("male", "lady"):
            is_lady = (g == "lady")
            cdir = os.path.join(out_dir, spec["id"])
            os.makedirs(cdir, exist_ok=True)

            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(filepath=SOURCE_GLB)
            mesh_obj = bpy.data.objects["cyberpal_mesh_fixed1"]
            arm = bpy.data.objects["Armature"]

            remove_goggles(mesh_obj)
            recolor_texture_atlas(spec["accent_rgb"])
            add_clean_face(spec, is_lady, arm)
            add_outfit_and_prop(spec, is_lady, arm)

            blend_path = os.path.join(cdir, f"{spec['id']}_{g}.blend")
            bpy.ops.wm.save_as_mainfile(filepath=blend_path)

            setup_studio()
            s = bpy.context.scene
            s.render.filepath = os.path.join(sc_dir, f"{spec['id']}_{g}.png")
            bpy.ops.render.render(write_still=True)
            print(f"[V3_OK] {spec['id']}_{g} hair={spec['hair_l'] if is_lady else spec['hair_m']}")


if __name__ == "__main__":
    main()
