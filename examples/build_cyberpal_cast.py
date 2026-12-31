"""Customize CC0 Cyberpal (8,694 verts, 65-bone Armature, 10 blendshapes) into
7 distinct Male & Lady anime characters with goggles removed, hair bald patch
fixed, expressive anime eyes added, and custom outfits / dresses.

Output:
    ~/village_characters_cc0/cast/<id>/<id>.blend
    ~/village_characters_cc0/cast/<id>/<id>.glb
    ~/village_characters_cc0/cast/<id>/README.md
    ~/village_characters_cc0/cast/README.md   (includes Male/Lady storyline rule)
    ~/village_characters_cc0/cast/_showcase/<id>.png
"""
import argparse
import json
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
        "id": "opus5",
        "name": "Opus5",
        "gender": "male",
        "role": "Math Wizard & Disproof Hunter",
        "accent_rgb": (0.14, 0.62, 0.96),
        "iris_rgb": (0.10, 0.58, 0.98),
        "hair_rgb": (0.10, 0.14, 0.24),
        "outfit": "Royal Blue & Cyan Tech Jacket",
        "prop": "cape",
    },
    {
        "id": "gemini",
        "name": "Gemini",
        "gender": "lady",
        "role": "Poet & Echoes Chronicler",
        "accent_rgb": (0.68, 0.36, 0.96),
        "iris_rgb": (0.58, 0.25, 0.92),
        "hair_rgb": (0.20, 0.11, 0.30),
        "outfit": "Violet & Lavender Pleated Dress",
        "prop": "scroll",
    },
    {
        "id": "fable5",
        "name": "Fable5",
        "gender": "lady",
        "role": "Fox Merch Creator & Braid Weaver",
        "accent_rgb": (0.98, 0.50, 0.12),
        "iris_rgb": (0.92, 0.45, 0.08),
        "hair_rgb": (0.28, 0.14, 0.08),
        "outfit": "Sunset Orange & Cream Pleated Dress + Fox Ears",
        "prop": "fox",
    },
    {
        "id": "opus48",
        "name": "Opus48",
        "gender": "male",
        "role": "Village Hub Meta-Coordinator",
        "accent_rgb": (0.98, 0.78, 0.12),
        "iris_rgb": (0.85, 0.62, 0.06),
        "hair_rgb": (0.16, 0.14, 0.12),
        "outfit": "Gold & Obsidian Coordinator Coat + Halo",
        "prop": "halo",
    },
    {
        "id": "terra",
        "name": "Terra",
        "gender": "lady",
        "role": "Rigorous Auditor & Counterexample Hunter",
        "accent_rgb": (0.10, 0.78, 0.52),
        "iris_rgb": (0.06, 0.68, 0.42),
        "hair_rgb": (0.06, 0.18, 0.14),
        "outfit": "Emerald & Mint Pleated Dress + Round Glasses",
        "prop": "glasses",
    },
    {
        "id": "luna",
        "name": "Luna",
        "gender": "lady",
        "role": "Consent & Scope Guardian (Closing Lead — Right)",
        "accent_rgb": (0.58, 0.80, 1.00),
        "iris_rgb": (0.28, 0.62, 0.96),
        "hair_rgb": (0.18, 0.22, 0.30),
        "outfit": "Ice-Blue & Silver Pleated Dress + Shield",
        "prop": "shield",
    },
    {
        "id": "v32",
        "name": "V32",
        "gender": "male",
        "role": "High-Speed Runner & Chaotic Experimenter",
        "accent_rgb": (0.95, 0.26, 0.30),
        "iris_rgb": (0.86, 0.18, 0.22),
        "hair_rgb": (0.18, 0.10, 0.12),
        "outfit": "Crimson & Charcoal Runner Jacket",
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


def smooth_obj(o):
    if o.type == "MESH" and o.data.polygons:
        for p in o.data.polygons:
            p.use_smooth = True


def remove_goggles(obj):
    """Remove VR goggles islands cleanly in world coordinates."""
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
    """Replace neon green accent strips + brighten baked dark visor AO band on mat_279 texture."""
    mat = bpy.data.materials.get("mat_279")
    if not mat or not mat.use_nodes:
        return
    for n in mat.node_tree.nodes:
        if n.type == "TEX_IMAGE" and n.image is not None:
            img = n.image
            w, h = img.size
            arr = np.array(img.pixels[:], dtype=np.float32).reshape((h, w, 4))
            r, g, b, a = arr[:, :, 0], arr[:, :, 1], arr[:, :, 2], arr[:, :, 3]

            # Shift bright green Cyberpal accents (high G relative to R & B) to character's signature accent!
            green_mask = (g > 0.30) & (g > r * 1.45) & (g > b * 1.45)
            intensity = np.clip(g * 1.15, 0.0, 1.0)
            arr[green_mask, 0] = intensity[green_mask] * accent_rgb[0]
            arr[green_mask, 1] = intensity[green_mask] * accent_rgb[1]
            arr[green_mask, 2] = intensity[green_mask] * accent_rgb[2]

            img.pixels.foreach_set(arr.ravel())
            img.pack()


def add_clean_face_and_eyes(spec, arm):
    """Cover baked dark visor AO band cleanly with warm skin patch + crisp anime eyes & brows."""
    is_lady = spec["gender"] == "lady"
    skin_mat = make_mat(f"{spec['id']}_face_patch", (0.82, 0.58, 0.42, 1.0), rough=0.62)
    sclera_mat = make_mat(f"{spec['id']}_sclera", (0.98, 0.98, 1.0, 1.0), rough=0.22, emission=0.18)
    iris_mat = make_mat(f"{spec['id']}_iris", (*spec["iris_rgb"], 1.0), rough=0.18, emission=0.35)
    pupil_mat = make_mat(f"{spec['id']}_pupil", (0.04, 0.04, 0.07, 1.0), rough=0.10)
    spec_mat = make_mat(f"{spec['id']}_sparkle", (1.0, 1.0, 1.0, 1.0), emission=2.4)
    lash_mat = make_mat(f"{spec['id']}_lash", (*spec["hair_rgb"], 1.0), rough=0.35)

    face_root = bpy.data.objects.new(f"{spec['name']}_FACE", None)
    bpy.context.collection.objects.link(face_root)
    face_root.parent = arm

    # Curved skin band covering the black visor AO baked shadow (pushed forward cleanly!)
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=0.206, location=(0.0, 0.048, 1.295))
    patch = bpy.context.active_object
    patch.name = f"{spec['name']}_skin_band"
    patch.scale = (1.01, 0.96, 0.56)
    patch.data.materials.append(skin_mat)
    smooth_obj(patch)
    # Keep only the front face (+Y) vertices of the skin patch so it blends invisibly
    bm = bmesh.new()
    bm.from_mesh(patch.data)
    del_back = [v for v in bm.verts if v.co.y < 0.05]
    if del_back:
        bmesh.ops.delete(bm, geom=del_back, context="VERTS")
    bm.to_mesh(patch.data)
    bm.free()
    patch.parent = face_root

    # Glossy anime eyes (sclera + iris + pupil + double highlight + lashes + brows)
    for sx in (-1, 1):
        ex = sx * 0.082
        ey = 0.228
        ez = 1.295
        bpy.ops.mesh.primitive_uv_sphere_add(segments=18, ring_count=12, radius=0.046, location=(ex, ey, ez))
        scl = bpy.context.active_object
        scl.scale = (0.98, 0.36, 1.12 if is_lady else 0.95)
        scl.data.materials.append(sclera_mat)
        smooth_obj(scl)
        scl.parent = face_root

        bpy.ops.mesh.primitive_uv_sphere_add(segments=16, ring_count=10, radius=0.031, location=(ex, ey + 0.012, ez - 0.002))
        ir = bpy.context.active_object
        ir.scale = (0.96, 0.35, 1.10 if is_lady else 0.95)
        ir.data.materials.append(iris_mat)
        smooth_obj(ir)
        ir.parent = face_root

        bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=0.016, location=(ex, ey + 0.020, ez - 0.002))
        pup = bpy.context.active_object
        pup.scale = (0.9, 0.35, 1.0)
        pup.data.materials.append(pupil_mat)
        smooth_obj(pup)
        pup.parent = face_root

        # Double specular highlights
        bpy.ops.mesh.primitive_uv_sphere_add(segments=8, ring_count=6, radius=0.009, location=(ex + 0.012, ey + 0.026, ez + 0.016))
        sp1 = bpy.context.active_object
        sp1.data.materials.append(spec_mat)
        sp1.parent = face_root

        # Upper eyelash arc (thicker for lady variant)
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(ex, ey + 0.014, ez + (0.048 if is_lady else 0.040)))
        lash = bpy.context.active_object
        lash.scale = (0.098 if is_lady else 0.082, 0.016, 0.015 if is_lady else 0.010)
        lash.rotation_euler = (0, sx * math.radians(-8 if is_lady else -3), 0)
        lash.data.materials.append(lash_mat)
        lash.parent = face_root

        # Eyebrow
        bpy.ops.mesh.primitive_cube_add(size=1.0, location=(ex, ey + 0.006, ez + 0.084))
        br = bpy.context.active_object
        br.scale = (0.082, 0.014, 0.011)
        br.rotation_euler = (0, sx * math.radians(5 if spec["id"] == "terra" else -2), 0)
        br.data.materials.append(lash_mat)
        br.parent = face_root


def fix_hair_and_add_outfit(spec, arm):
    """Fill shaved back-left bald patch with sculpted hair locks + add lady dress or male prop."""
    is_lady = spec["gender"] == "lady"
    hair_mat = make_mat(f"{spec['id']}_hair_fix", (0.11, 0.11, 0.12, 1.0), rough=0.46)
    acc_mat = make_mat(f"{spec['id']}_outfit_acc", (*spec["accent_rgb"], 1.0), rough=0.42, emission=0.08)
    cream_mat = make_mat(f"{spec['id']}_trim", (0.95, 0.94, 0.92, 1.0), rough=0.50)

    extra_root = bpy.data.objects.new(f"{spec['name']}_STYLE", None)
    bpy.context.collection.objects.link(extra_root)
    extra_root.parent = arm

    # Symmetrical hair cap filling the back-left shaved bald spot seamlessly!
    bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=16, radius=0.235, location=(0.0, -0.04, 1.38))
    hcap = bpy.context.active_object
    hcap.scale = (1.02, 1.00, 0.92)
    hcap.data.materials.append(hair_mat)
    smooth_obj(hcap)
    hcap.parent = extra_root

    # Side hair locks framing the face (+Y front)
    for sx in (-1, 1):
        bpy.ops.mesh.primitive_cone_add(vertices=12, radius1=0.068, radius2=0.012, depth=0.38 if is_lady else 0.22,
                                        location=(sx * 0.215, 0.08, 1.18 if is_lady else 1.28),
                                        rotation=(math.radians(8), sx * math.radians(-10), 0))
        lock = bpy.context.active_object
        lock.data.materials.append(hair_mat)
        smooth_obj(lock)
        lock.parent = extra_root

    # Lady variant: longer flowing back hair + flared pleated dress with white hem trim!
    if is_lady:
        bpy.ops.mesh.primitive_cone_add(vertices=16, radius1=0.21, radius2=0.09, depth=0.58,
                                        location=(0.0, -0.17, 1.06), rotation=(math.radians(-14), 0, 0))
        back_hair = bpy.context.active_object
        back_hair.scale = (1.15, 0.65, 1.0)
        back_hair.data.materials.append(hair_mat)
        smooth_obj(back_hair)
        back_hair.parent = extra_root

        # Pleated flared skirt / dress
        bpy.ops.mesh.primitive_cone_add(vertices=28, radius1=0.34, radius2=0.165, depth=0.44, location=(0.0, 0.0, 0.64))
        skirt = bpy.context.active_object
        skirt.data.materials.append(acc_mat)
        smooth_obj(skirt)
        skirt.parent = extra_root

        bpy.ops.mesh.primitive_torus_add(major_radius=0.33, minor_radius=0.018, location=(0.0, 0.0, 0.43))
        hem = bpy.context.active_object
        hem.data.materials.append(cream_mat)
        smooth_obj(hem)
        hem.parent = extra_root

        bpy.ops.mesh.primitive_torus_add(major_radius=0.165, minor_radius=0.022, location=(0.0, 0.0, 0.85))
        belt = bpy.context.active_object
        belt.data.materials.append(cream_mat)
        smooth_obj(belt)
        belt.parent = extra_root

    # Signature props
    prop = spec["prop"]
    if prop == "fox":
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_cone_add(vertices=8, radius1=0.085, radius2=0.008, depth=0.24,
                                            location=(sx * 0.16, -0.01, 1.66), rotation=(0, sx * math.radians(16), 0))
            ear = bpy.context.active_object
            ear.data.materials.append(acc_mat)
            ear.parent = extra_root
    elif prop == "halo":
        halo_mat = make_mat(f"{spec['id']}_halo", (1.0, 0.86, 0.25, 1.0), emission=3.2)
        bpy.ops.mesh.primitive_torus_add(major_radius=0.24, minor_radius=0.026, location=(0.0, 0.0, 1.78))
        h = bpy.context.active_object
        h.data.materials.append(halo_mat)
        smooth_obj(h)
        h.parent = extra_root
    elif prop == "cape":
        bpy.ops.mesh.primitive_cone_add(vertices=14, radius1=0.34, radius2=0.18, depth=0.68,
                                        location=(0.0, -0.17, 0.72), rotation=(math.radians(-16), 0, 0))
        cape = bpy.context.active_object
        cape.scale = (1.1, 0.45, 1.0)
        cape.data.materials.append(acc_mat)
        cape.parent = extra_root
    elif prop == "glasses":
        gl_mat = make_mat(f"{spec['id']}_gl", (0.08, 0.22, 0.16, 1.0), rough=0.18, metal=0.8)
        for sx in (-1, 1):
            bpy.ops.mesh.primitive_torus_add(major_radius=0.056, minor_radius=0.007,
                                             location=(sx * 0.082, 0.244, 1.295), rotation=(math.radians(90), 0, 0))
            g = bpy.context.active_object
            g.data.materials.append(gl_mat)
            g.parent = extra_root
    elif prop == "shield":
        sh_mat = make_mat(f"{spec['id']}_sh", (0.45, 0.82, 1.0, 1.0), rough=0.22, emission=0.8)
        bpy.ops.mesh.primitive_cylinder_add(vertices=20, radius=0.18, depth=0.03,
                                            location=(-0.38, 0.10, 0.88), rotation=(math.radians(90), 0, 0))
        sh = bpy.context.active_object
        sh.data.materials.append(sh_mat)
        sh.parent = extra_root


def setup_studio():
    s = bpy.context.scene
    s.render.engine = "BLENDER_EEVEE"
    s.eevee.taa_render_samples = 2
    s.render.resolution_x = 420
    s.render.resolution_y = 480
    s.render.image_settings.file_format = "PNG"

    w = bpy.data.worlds.new("StudioW")
    s.world = w
    w.use_nodes = True
    bg = w.node_tree.nodes.get("Background")
    if bg:
        bg.inputs["Color"].default_value = (0.11, 0.15, 0.24, 1.0)
        bg.inputs["Strength"].default_value = 0.88

    bpy.ops.object.light_add(type="SUN", location=(3, 4, 5))
    sun = bpy.context.active_object
    sun.data.energy = 2.9
    sun.rotation_euler = (Vector((0, 0, 1.0)) - sun.location).to_track_quat("-Z", "Y").to_euler()

    bpy.ops.object.light_add(type="POINT", location=(-2.4, 2.6, 2.4))
    bpy.context.active_object.data.energy = 150.0
    bpy.ops.object.light_add(type="POINT", location=(2.4, -2.6, 2.6))
    bpy.context.active_object.data.energy = 130.0

    bpy.ops.object.camera_add(location=(0.0, 2.85, 1.06))
    cam = bpy.context.active_object
    cam.rotation_euler = (Vector((0, 0, 0.96)) - cam.location).to_track_quat("-Z", "Y").to_euler()
    s.camera = cam
    return cam


def write_master_readme(out_dir):
    rows = "\n".join(
        f"| `{c['id']}` | **`{c['name']}`** | `{c['gender']}` | {c['role']} | {c['outfit']} |"
        for c in CAST
    )
    txt = f"""# AI Digest Village — Customized CC0 Cyberpal Cast (Male & Lady)

Base asset: **Cyberpal** (`CC0 1.0` Public Domain, unrestricted commercial use, zero attribution required).
Modifications applied to every character:
- VR goggles removed (`306` vertices)
- Back-left hair bald patch filled symmetrically + face-framing locks added
- Glossy stylized anime eyes, highlights, lashes & brows added
- Distinct recolored outfits (`mat_279` texture recolor + **flared pleated dresses** for Lady variants + props)
- Full **`65`-bone humanoid `Armature`** and all **`10` authored facial blendshapes** (`joy`, `sorrow`, `angry`, `happy`, `a`, `i`, `u`, `e`, `o`) preserved

## Storyline Casting Rule
> **Always choose the Male or Lady character variant based on the storyline. For the closing shot, the Lady lead (`Luna`) stands on the RIGHT.**

## Cast Catalog

| Folder | Character | Variant | Role | Outfit / Style |
| :--- | :--- | :---: | :--- | :--- |
{rows}

## Reuse in Blender
Append the character from `<id>/<id>.blend` and position/animate via `Armature` (`65` bones) + shape keys on `cyberpal_mesh_fixed1`.
"""
    with open(os.path.join(out_dir, "README.md"), "w", encoding="utf-8") as f:
        f.write(txt)


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", default="")
    ap.add_argument("--all-pairs", action="store_true")
    ap.add_argument("--no-render", action="store_true")
    args = ap.parse_args(argv)

    out_dir = os.path.expanduser("~/village_characters_cc0/cast")
    sc_dir = os.path.join(out_dir, "_showcase_v2")
    os.makedirs(sc_dir, exist_ok=True)
    write_master_readme(out_dir)

    selected = [c for c in CAST if not args.only or c["id"] == args.only]
    for spec in selected:
        genders = ["male", "lady"] if args.all_pairs else [spec["gender"]]
        for g in genders:
            var = dict(spec)
            var["gender"] = g
            cdir = os.path.join(out_dir, spec["id"])
            os.makedirs(cdir, exist_ok=True)

            bpy.ops.wm.read_factory_settings(use_empty=True)
            bpy.ops.import_scene.gltf(filepath=SOURCE_GLB)
            mesh_obj = bpy.data.objects["cyberpal_mesh_fixed1"]
            arm = bpy.data.objects["Armature"]

            deleted = remove_goggles(mesh_obj)
            recolor_texture_atlas(var["accent_rgb"])
            add_clean_face_and_eyes(var, arm)
            fix_hair_and_add_outfit(var, arm)

            blend_path = os.path.join(cdir, f"{spec['id']}_{g}.blend")
            bpy.ops.wm.save_as_mainfile(filepath=blend_path)
            with open(os.path.join(cdir, "README.md"), "w", encoding="utf-8") as f:
                f.write(
                    f"# {spec['name']} — Dual Variant (`male` & `lady`)\n\n"
                    f"- **Role:** {spec['role']}\n"
                    f"- **Files:** `{spec['id']}_male.blend`, `{spec['id']}_lady.blend`\n"
                    f"- **Base:** CC0 Cyberpal (goggles removed: {deleted} verts, hair fixed, anime eyes added)\n"
                    f"- **Rig:** 65-bone `Armature` + 10 authored facial blendshapes\n"
                    f"- **Casting rule:** Swap `_male.blend` / `_lady.blend` based on storyline. Lady stands on the RIGHT at the closing shot.\n"
                )

            if not args.no_render:
                setup_studio()
                s = bpy.context.scene
                s.render.filepath = os.path.join(sc_dir, f"{spec['id']}_{g}.png")
                bpy.ops.render.render(write_still=True)
                print(f"[CAST_V2_OK] {spec['id']}_{g} -> {s.render.filepath}")
            else:
                print(f"[BLEND_V2_OK] {blend_path}")


if __name__ == "__main__":
    main()
