"""Rig, pose base y animación de búho, cuervo y serpiente (Blender 4.2 headless; D-075).

Regenerar los dos GLB de un animal (desde la raíz del repo; ~1 min cada uno):
  blender -b --python-exit-code 1 --python tools/rig/aves_serpiente.py -- <animal> assets/<animal>/<animal>.fbx <salida>-rig.glb
  blender -b --python-exit-code 1 --python tools/rig/rig_web.py -- <salida>-rig.glb <salida>-rig.web.glb
y validarlos:
  blender -b --python-exit-code 1 --python tools/rig/rig_qa.py -- <salida>-rig.glb <informe.json> [dir_renders]
  blender -b --python-exit-code 1 --python tools/rig/aves_serpiente_qa.py -- <animal> <salida>-rig.glb <informe.json> <fbx>
Los tres de una vez, dejando el resultado en assets/: `tools/rig/aves_serpiente_todo.ps1 -Out <carpeta>`.

Módulos: `aves_serpiente_malla.py` (pesos y ARAP), `aves_serpiente_esqueleto.py` (anatomía y poses),
`aves_serpiente_anim.py` (clips).
"""
from __future__ import annotations

import os
import sys
from dataclasses import replace

import bpy
import numpy as np
from mathutils import Matrix, Quaternion
from mathutils.kdtree import KDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aves_serpiente_malla as geo  # noqa: E402
from aves_serpiente_anim import CLIP_END, apply_controls, bind_controls, controls  # noqa: E402
from aves_serpiente_esqueleto import ANATOMY, Bone, build_bones, seeds  # noqa: E402

FPS = 30
SOLID_WEIGHT = 1.5     # rigidez del grosor de la capa frente a una arista normal (~1)
AIR_WEIGHT = 0.8       # y de la separación entre la capa y lo que tapa, al hornear
AIR_WEIGHT_SKIN = 6.0  # la misma al repartir pesos: la capa hereda los del brazo que tiene debajo
PIN_HARD, PIN_SOFT = 30.0, 0.5
ARAP_ITERS, POLISH_ITERS = 48, 14   # el pulido va sin capas ni colisión: quita el ruido que meten
BEND = 2e-3            # m²: rigidez a flexión de la malla al hornear
COLLIDE_WEIGHT = 8.0
IK_FAIL = 0.005         # m: un objetivo fuera del alcance del brazo es un error de la pose, no un aviso


def load_mesh(fbx: str, name: str) -> bpy.types.Object:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=fbx)
    mesh = max((o for o in bpy.data.objects if o.type == "MESH"), key=lambda o: len(o.data.vertices))
    bpy.ops.object.select_all(action="DESELECT")
    mesh.select_set(True)
    bpy.context.view_layer.objects.active = mesh
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    mesh.name = mesh.data.name = name
    return mesh


def read_mesh(mesh) -> tuple[np.ndarray, np.ndarray]:
    me = mesh.data
    co = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", co)
    me.calc_loop_triangles()
    tri = np.empty(len(me.loop_triangles) * 3, np.int64)
    me.loop_triangles.foreach_get("vertices", tri)
    return co.reshape(-1, 3), tri.reshape(-1, 3)


def kdtree(pts: np.ndarray) -> KDTree:
    kd = KDTree(len(pts))
    for i, p in enumerate(pts):
        kd.insert(p, i)
    kd.balance()
    return kd


def bake_bind(animal: str, co, tri, graph, surface, w, fixed, names, bones):
    """Lleva la malla de la T a la pose base: skinning como punto de partida y ARAP para recuperar la forma."""
    a = ANATOMY[animal]
    pose, short = apply_controls(animal, bones, bind_controls(animal))
    if short > IK_FAIL:
        raise ValueError(f"{animal}: la pose base se queda a {short * 100:.1f} cm del objetivo")
    mats = pose.matrices(names)
    start, rot0 = geo.skin(co, w, mats), np.einsum("vb,bij->vij", w, mats[:, :3, :3])
    limb = np.isin(np.array(names)[w.argmax(1)], [f"{b}.{s}" for b in ("hombro", "brazo") for s in "DI"])
    rigid = fixed & (w.max(1) > .97)
    pin = np.where(rigid, np.where(limb, PIN_SOFT, PIN_HARD), 1e-4)
    # Colisión: la capa (vértices difundidos) contra el tronco y el brazo ya colocados.
    trunk = (np.isin(np.array(names)[w.argmax(1)], ["cadera", "columna", "pecho"]) | limb) & fixed
    pts, pn = start[trunk], geo.vertex_normals(start, tri)[trunk]
    free = np.where(~fixed & (np.abs(co[:, 0]) > a.body_x * 1.15))[0]
    hit = geo.push_out(kdtree(pts), pts, pn, free, a.collide, COLLIDE_WEIGHT, len(co))
    baked, rot = geo.arap(graph, co, start, rot0, pin, start, ARAP_ITERS, BEND, hit)
    baked, rot = geo.arap(surface, co, baked, rot, pin, start, POLISH_ITERS, BEND)
    return baked, rot, pose


def write_mesh(mesh, baked: np.ndarray, rot: np.ndarray) -> None:
    """Escribe la pose base y gira con ella las normales propias del FBX (si no, el sombreado sale roto)."""
    me = mesh.data
    normals = np.empty(len(me.loops) * 3)
    me.corner_normals.foreach_get("vector", normals)
    vert = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", vert)
    n = np.einsum("lij,lj->li", rot[vert], normals.reshape(-1, 3))
    me.vertices.foreach_set("co", baked.ravel())
    me.update()
    me.normals_split_custom_set((n / np.linalg.norm(n, axis=1, keepdims=True)).tolist())


def build_armature(bones: list[Bone]) -> bpy.types.Object:
    arm = bpy.data.objects.new("Armature", bpy.data.armatures.new("Armature"))
    bpy.context.scene.collection.objects.link(arm)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for b in bones:
        e = arm.data.edit_bones.new(b.name)
        e.head, e.tail, e.use_deform = b.head, b.tail, b.deform
        if b.parent:
            e.parent = arm.data.edit_bones[b.parent]
    bpy.ops.object.mode_set(mode="OBJECT")
    return arm


def bind_weights(mesh, arm, w: np.ndarray, names: list[str]) -> None:
    for i, n in enumerate(names):
        g = mesh.vertex_groups.new(name=n)
        for v in np.nonzero(w[:, i])[0]:
            g.add([int(v)], float(w[v, i]), "REPLACE")
    mesh.parent = arm
    mesh.modifiers.new("Armature", "ARMATURE").object = arm


def animate(animal: str, arm, bones: list[Bone]) -> None:
    rest = {b.name: arm.data.bones[b.name].matrix_local.to_quaternion() for b in bones}
    arm.animation_data_create()
    for pb in arm.pose.bones:
        pb.rotation_mode = "QUATERNION"
    for clip, end in CLIP_END.items():
        act = bpy.data.actions.new(clip)
        quats: dict[str, list[Quaternion]] = {b.name: [] for b in bones if b.name != "raiz"}
        worst = 0.0
        for f in range(1, end + 1):
            pose, short = apply_controls(animal, bones, controls(animal, clip, f))
            worst = max(worst, short)
            world = {n: Matrix(m[:3, :3].tolist()).to_quaternion() for n, m in pose.delta.items()}
            for b in bones:
                if b.name == "raiz":
                    continue
                q = rest[b.name].inverted() @ world[b.parent].inverted() @ world[b.name] @ rest[b.name]
                prev = quats[b.name]
                if prev and prev[-1].dot(q) < 0:   # mismo giro, signo contrario: evita la vuelta larga
                    q.negate()
                prev.append(q)
        if worst * ANATOMY[animal].seat_scale > IK_FAIL:
            raise ValueError(f"{animal} {clip}: el brazo se queda a {worst * 100:.1f} cm del objetivo")
        for name, qs in quats.items():
            for k in range(4):
                fc = act.fcurves.new(f'pose.bones["{name}"].rotation_quaternion', index=k, action_group=name)
                fc.keyframe_points.add(len(qs))
                fc.keyframe_points.foreach_set("co", [x for i, q in enumerate(qs) for x in (i + 1, q[k])])
                for kp in fc.keyframe_points:
                    kp.interpolation = "LINEAR"
                fc.update()
        track = arm.animation_data.nla_tracks.new()
        track.name = clip
        track.strips.new(clip, 1, act)
        print(f"CLIP {animal} {clip}: 1-{end}, IK corta {worst * 100:.1f} cm")


def prepare(animal: str, fbx: str):
    """Malla en pose base, pesos y esqueleto ya recolocado en ella."""
    a = ANATOMY[animal]
    mesh = load_mesh(fbx, animal)
    co, tri = read_mesh(mesh)
    nrm = geo.vertex_normals(co, tri)
    bones = build_bones(a)
    names = [b.name for b in bones if b.deform]
    pairs, cot = geo.cot_edges(co, tri)
    solid, air = geo.layer_links(co, nrm, kdtree(co), a.fold, a.gap)
    surface, graph, skin_graph = (
        geo.Graph(len(co), np.concatenate([pairs, solid, air]),
                  np.concatenate([cot, np.full(len(solid), SOLID_WEIGHT), np.full(len(air), k)]))
        for k in (0.0, AIR_WEIGHT, AIR_WEIGHT_SKIN))
    seed_w, fixed = seeds(animal, a, co, names)
    w = geo.harmonic_weights(skin_graph, graph, seed_w, fixed, a.smooth)
    print(f"PESOS {animal}: {fixed.mean() * 100:.0f}% fijados, {len(solid)} enlaces de grosor, {len(air)} entre capas")
    baked, rot, pose = bake_bind(animal, co, tri, graph, surface, w, fixed, names, bones)
    l0, l1 = (np.linalg.norm(c[pairs[:, 0]] - c[pairs[:, 1]], axis=1) for c in (co, baked))
    bad = ((l1 / l0 > 1.6) | (l1 / l0 < .45)) & (np.abs(l1 - l0) > .004)
    print(f"BASE {animal}: {bad.mean() * 100:.2f}% de aristas malas frente al FBX, crecen hasta {(l1 - l0).max() * 100:.1f} cm")
    write_mesh(mesh, baked, rot)
    return mesh, baked, tri, w, names, pose.rebind()


def main() -> None:
    animal, fbx, out = sys.argv[sys.argv.index("--") + 1:][:3]
    mesh, _, _, w, names, bones = prepare(animal, fbx)
    bpy.context.scene.render.fps = FPS
    a = ANATOMY[animal]
    mesh.data.transform(Matrix.Translation((0, 0, a.seat_rise)) @ Matrix.Scale(a.seat_scale, 4))
    # Subir y escalar no cambia ningún giro: los clips se calculan en el marco de la figura.
    arm = build_armature([replace(b, head=a.seat(b.head), tail=a.seat(b.tail)) for b in bones])
    bind_weights(mesh, arm, w, names)
    animate(animal, arm, bones)
    bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_animations=True,
                              export_nla_strips=True, export_skins=True)
    print("OK", animal)


if __name__ == "__main__":
    main()
