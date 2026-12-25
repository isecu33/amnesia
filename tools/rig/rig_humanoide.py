"""Rig y animación de los animales humanoides de TÓTEM: oso, zorro y ciervo (Blender headless).

Uso:
  blender -b --python tools/rig/rig_humanoide.py -- <animal> <in.fbx> <out.glb>

Las tres mallas son una sola pieza cerrada, así que nada se separa por islas. El orden es:
  1. esqueleto con articulaciones medidas en la malla (centros de los anillos geodésicos del brazo);
  2. pesos: el brazo se segmenta por distancia geodésica desde la mano y se funde con el tronco por
     difusión; a lo largo de cada miembro el peso solo depende de la posición en su eje;
  3. la pose sentada se hornea como reposo con ARAP (no estira) y las animaciones parten de ella.
El personaje mira hacia -Y; su derecha (D) es -X. Contrato con el cliente: clips `reposo`,
`coger_carta`, `mirar_izq`, `mirar_der` a 30 fps; agarre en el fotograma 22, suelta en el 92.
"""
from __future__ import annotations

import math
import os
import sys
from dataclasses import dataclass
from typing import Callable

import bpy
import numpy as np
from mathutils import Matrix, Vector

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from humanoide_malla import Graph, arap, limit_influences, smoothstep  # noqa: E402

FPS = 30
TABLE = 0.44            # altura del tablero (m), igual que rig-models.ts y rig-preview.ts
CARD_X, CARD_FWD = -0.10, 0.46
MAX_INFLUENCES = 4
XYZ = tuple[float, float, float]


@dataclass(frozen=True)
class Body:
    """Medidas en metros sobre el FBX, lado izquierdo (+X); el derecho se espeja."""

    shoulder: XYZ
    elbow: XYZ
    wrist: XYZ
    knuckles: XYZ
    tip: XYZ
    palm: XYZ                     # normal de la palma en el FBX
    hip: float                    # alturas z del eje del cuerpo
    waist: float
    chest: float
    neck: float
    head: float
    spine_y: float                # centro del tronco en y
    neck_y: float                 # centro del cuello en y
    neck_tilt: float              # inclinación del corte cuello/tronco: sube hacia la nuca
    neck_band: float              # semiancho de la transición tronco → cuello
    head_band: float
    knee: XYZ
    ankle: XYZ
    drop: float                   # cuánto baja el cuerpo al sentarse
    arm_clean: float              # distancia geodésica desde la punta hasta donde el brazo es un tubo limpio
    arm_reach: float              # radio alrededor del hombro que acompaña al brazo
    arm_radius: float             # manga: lo que queda a esta distancia del eje del brazo nunca es tronco
    nod: float                    # escala del cabeceo (el morro del zorro choca con el cuello del abrigo)
    rest_wrist: tuple[float, float, float]   # muñeca en reposo: x, delante, altura sobre la mesa
    lift_wrist: tuple[float, float, float]   # muñeca derecha al mirar la carta
    muzzle: float                 # distancia geodésica desde la nariz hasta la garganta: morro y mandíbula
    grip_up: float                # altura de la muñeca sobre la mesa al agarrar (según el grosor del brazo)
    lean: float                   # inclinación del tronco al alcanzar (grados)
    tail: bool = False


BODIES: dict[str, Body] = {
    "oso": Body(
        shoulder=(.165, .02, .83), elbow=(.250, .016, .63), wrist=(.315, -.025, .455),
        knuckles=(.328, -.042, .415), tip=(.312, -.062, .345), palm=(-1, 0, 0),
        hip=.50, waist=.60, chest=.72, neck=.92, head=.98, spine_y=0.0, neck_y=-.02,
        neck_tilt=.40, neck_band=.04, head_band=.03, knee=(.085, -.01, .25), ankle=(.095, .0, .06),
        drop=.28, arm_clean=.35, arm_reach=.22, arm_radius=.075, nod=1.0, rest_wrist=(.17, .29, .075), lift_wrist=(-.10, .29, .12), muzzle=.15, grip_up=.085, lean=11),
    "zorro": Body(
        shoulder=(.105, .015, .815), elbow=(.178, .012, .685), wrist=(.235, -.012, .572),
        knuckles=(.262, -.018, .525), tip=(.279, -.018, .467), palm=(-1, 0, 0),
        hip=.52, waist=.60, chest=.70, neck=.87, head=.92, spine_y=0.0, neck_y=.0,
        neck_tilt=.30, neck_band=.03, head_band=.03, knee=(.07, -.02, .27), ankle=(.075, .03, .06),
        drop=.27, arm_clean=.29, arm_reach=.18, arm_radius=.055, nod=.35, rest_wrist=(.14, .24, .05), lift_wrist=(-.07, .24, .10), muzzle=.12, grip_up=.055, lean=18,
        tail=True),
    "ciervo": Body(
        shoulder=(.125, .012, .735), elbow=(.272, .003, .726), wrist=(.400, -.012, .722),
        knuckles=(.440, -.016, .718), tip=(.511, -.020, .710), palm=(0, 0, -1),
        hip=.50, waist=.58, chest=.66, neck=.79, head=.90, spine_y=0.0, neck_y=-.02,
        neck_tilt=.30, neck_band=.04, head_band=.05, knee=(.05, -.02, .29), ankle=(.055, .05, .12),
        drop=.21, arm_clean=.35, arm_reach=.14, arm_radius=.06, nod=1.0, rest_wrist=(.15, .20, .05), lift_wrist=(-.07, .22, .10), muzzle=.13, grip_up=.055, lean=14),
}
SIDES = (("D", -1), ("I", 1))
TORSO = ("cadera", "columna", "pecho", "cuello", "cabeza")

animal, fbx, out = sys.argv[sys.argv.index("--") + 1:][:3]
B = BODIES[animal]


# --- malla -----------------------------------------------------------------
def load_mesh() -> bpy.types.Object:
    bpy.ops.wm.read_factory_settings(use_empty=True)
    bpy.ops.import_scene.fbx(filepath=fbx)
    obj = next(o for o in bpy.data.objects if o.type == "MESH")
    obj.name = animal
    bpy.ops.object.select_all(action="DESELECT")
    obj.select_set(True)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
    return obj


mesh = load_mesh()
co = np.empty(len(mesh.data.vertices) * 3)
mesh.data.vertices.foreach_get("co", co)
co = co.reshape(-1, 3)
edges = np.empty(len(mesh.data.edges) * 2, np.int64)
mesh.data.edges.foreach_get("vertices", edges)
mesh.data.calc_loop_triangles()
tris = np.empty(len(mesh.data.loop_triangles) * 3, np.int64)
mesh.data.loop_triangles.foreach_get("vertices", tris)
tris = tris.reshape(-1, 3)
graph = Graph(co, edges.reshape(-1, 2))


# --- esqueleto ---------------------------------------------------------------
def side_point(p: XYZ, s: int) -> Vector:
    return Vector((s * p[0], p[1], p[2]))


TAIL_ROOT, TAIL_TIP = Vector((0, .10, .45)), Vector((0, .43, .15))


def build_armature() -> bpy.types.Object:
    obj = bpy.data.objects.new("Armature", bpy.data.armatures.new("Armature"))
    bpy.context.scene.collection.objects.link(obj)
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.mode_set(mode="EDIT")
    bones = obj.data.edit_bones

    def bone(name: str, head: Vector, tail: Vector, parent: str | None = None) -> bpy.types.EditBone:
        b = bones.new(name)
        b.head, b.tail = head, tail
        if parent:
            b.parent = bones[parent]
        return b

    axis = lambda z, y=B.spine_y: Vector((0, y, z))  # noqa: E731
    bone("raiz", axis(0), axis(B.hip * .5)).use_deform = False
    bone("cadera", axis(B.hip), axis(B.waist), "raiz")
    bone("columna", axis(B.waist), axis(B.chest), "cadera")
    bone("pecho", axis(B.chest), axis(B.neck, B.neck_y), "columna")
    bone("cuello", axis(B.neck, B.neck_y), axis(B.head, B.neck_y), "pecho")
    bone("cabeza", axis(B.head, B.neck_y), axis(B.head + .12, B.neck_y), "cuello")
    for n, s in SIDES:
        sh, el, wr, kn, tip = (side_point(p, s) for p in (B.shoulder, B.elbow, B.wrist, B.knuckles, B.tip))
        bone(f"hombro.{n}", Vector((s * .03, B.shoulder[1], B.shoulder[2])), sh, "pecho")
        bone(f"brazo.{n}", sh, el, f"hombro.{n}")
        bone(f"antebrazo.{n}", el, wr, f"brazo.{n}")
        bone(f"mano.{n}", wr, kn, f"antebrazo.{n}")
        bone(f"dedos_1.{n}", kn, kn.lerp(tip, .5), f"mano.{n}")     # primer hijo de `mano`: el cliente lo usa como punta
        bone(f"dedos_2.{n}", kn.lerp(tip, .5), tip, f"dedos_1.{n}")
        hip = Vector((s * B.knee[0], B.spine_y, B.hip))
        bone(f"muslo.{n}", hip, side_point(B.knee, s), "raiz")   # no cuelga de la cadera: los pies no se mueven al inclinarse
        bone(f"pierna.{n}", side_point(B.knee, s), side_point(B.ankle, s), f"muslo.{n}")
    if B.tail:
        bone("cola", TAIL_ROOT, TAIL_TIP, "cadera")
    bpy.ops.object.mode_set(mode="OBJECT")
    return obj


arm = build_armature()
NAMES = [b.name for b in arm.data.bones if b.use_deform]
COL = {n: i for i, n in enumerate(NAMES)}


# --- pesos -------------------------------------------------------------------
def past(joint: XYZ | Vector, before: Vector, after: Vector, band: float) -> Array:
    """0 → 1 al cruzar el plano bisector de una articulación, con transición de semiancho `band`."""
    normal = (before.normalized() + after.normalized()).normalized()
    return smoothstep(-band, band, (co - np.array(joint)) @ np.array(normal))


Array = np.ndarray
DIFFUSE_STEPS = 600
FINAL_SMOOTH = 8
SNOUT_HALF, MUZZLE_BAND = .04, .035


def torso_weights() -> Array:
    """Tronco por altura; el corte del cuello se inclina para dejar el collar con el pecho."""
    z = co[:, 2]
    zn = z - B.neck_tilt * (co[:, 1] - B.neck_y)
    w = np.zeros((len(co), len(NAMES)))
    # El morro cuelga por debajo del corte del cuello: sin esto la mandíbula se quedaba con el cuello.
    snout = (np.abs(co[:, 0]) < SNOUT_HALF) & (z > B.neck - .03) & (z < B.head + .12)
    nose = np.nonzero(snout)[0][np.argmin(co[snout, 1])]
    muzzle = smoothstep(B.muzzle + MUZZLE_BAND, B.muzzle - MUZZLE_BAND, graph.geodesic(int(nose)))
    above = {
        "columna": smoothstep(B.waist - .06, B.waist + .06, z),
        "pecho": smoothstep(B.chest - .06, B.chest + .06, z),
        "cuello": smoothstep(B.neck - B.neck_band, B.neck + B.neck_band, zn),
        "cabeza": smoothstep(B.head - B.head_band, B.head + B.head_band, zn),
    }
    w[:, COL["cadera"]] = 1.0
    for lower, upper in zip(TORSO, TORSO[1:]):
        moved = w[:, COL[lower]] * np.maximum(above[upper], muzzle)
        w[:, COL[lower]] -= moved
        w[:, COL[upper]] = moved
    return w


HIP_BAND = (.03, .13)      # el pliegue de la cadera va de hip+.03 a hip−.13: ancho, porque gira 90°
KNEE_BAND = .06


def add_legs(w: Array) -> None:
    """Piernas y faldones: siguen al muslo por altura (un faldón se dobla como la pierna que cubre)."""
    z = co[:, 2]
    leg = smoothstep(B.hip + HIP_BAND[0], B.hip - HIP_BAND[1], z)
    left = smoothstep(-.035, .035, co[:, 0])
    shin = smoothstep(B.knee[2] + KNEE_BAND, B.knee[2] - KNEE_BAND, z)
    w *= (1 - leg)[:, None]
    for n, side in (("D", 1 - left), ("I", left)):
        w[:, COL[f"muslo.{n}"]] += leg * side * (1 - shin)
        w[:, COL[f"pierna.{n}"]] += leg * side * shin


def branch(tip: int, clean: float, core: Array) -> Array:
    """1 en la extremidad (geodésica < clean), 0 en `core` y transición armónica entre ambos."""
    on = graph.geodesic(tip) < clean
    fixed = on | (core & ~on)
    return graph.diffuse(on.astype(float), fixed, DIFFUSE_STEPS)


def axis_distance(a: Vector, b: Vector) -> Array:
    """Distancia de cada vértice al segmento a–b."""
    pa, ab = np.array(a), np.array(b - a)
    t = np.clip((co - pa) @ ab / (ab @ ab), 0, 1)
    return np.linalg.norm(co - (pa + t[:, None] * ab), axis=1)


def nearest(p: XYZ | Vector) -> int:
    return int(np.argmin(np.linalg.norm(co - np.array(p), axis=1)))


def arm_weights(n: str, s: int) -> tuple[Array, Array]:
    pts = [side_point(p, s) for p in (B.shoulder, B.elbow, B.wrist, B.knuckles, B.tip)]
    mid = pts[3].lerp(pts[4], .5)
    seg = [b - a for a, b in zip(pts, pts[1:])]
    shoulder = np.array(pts[0])
    sleeve = axis_distance(pts[0], pts[1]) < B.arm_radius
    core = ((np.linalg.norm(co - shoulder, axis=1) > B.arm_reach) & ~sleeve) | (s * co[:, 0] < B.shoulder[0] * .45)
    amount = branch(nearest(pts[4]), B.arm_clean, core)
    w = np.zeros((len(co), len(NAMES)))
    chain = [f"{b}.{n}" for b in ("brazo", "antebrazo", "mano", "dedos_1", "dedos_2")]
    # El costado del tronco queda más abajo que el codo: sin este factor seguiría al antebrazo.
    on_arm = smoothstep(.80, 1.0, amount)
    cuts = [past(pts[1], seg[0], seg[1], .045) * on_arm, past(pts[2], seg[1], seg[2], .025),
            past(pts[3], seg[2], seg[3], .015), past(mid, seg[3], seg[3], .015)]
    left = np.ones(len(co))
    for name, cut in zip(chain, cuts + [np.zeros(len(co))]):
        w[:, COL[name]] = left * (1 - cut)
        left = left * cut
    return amount, w


def compute_weights() -> Array:
    w = torso_weights()
    add_legs(w)
    if B.tail:
        d = graph.geodesic(nearest(TAIL_TIP))
        core = (d > .56) | (co[:, 1] < .06)
        on = graph.diffuse((d < .40).astype(float), (d < .40) | core, DIFFUSE_STEPS)
        w *= (1 - on)[:, None]
        w[:, COL["cola"]] = on
    for n, s in SIDES:
        a, limb = arm_weights(n, s)
        a = a[:, None]
        clav = np.zeros_like(w)
        clav[:, COL[f"hombro.{n}"]] = 1.0
        w = (1 - a) ** 2 * w + 2 * a * (1 - a) * clav + a ** 2 * limb   # tronco → clavícula → brazo
    return limit_influences(graph.smooth(w, FINAL_SMOOTH), MAX_INFLUENCES)


weights = compute_weights()


def bind() -> None:
    mesh.parent = arm
    mesh.modifiers.new("Armature", "ARMATURE").object = arm
    for name, i in COL.items():
        group = mesh.vertex_groups.new(name=name)
        for v in np.nonzero(weights[:, i])[0]:
            group.add([int(v)], float(weights[v, i]), "REPLACE")


bind()


# --- pose ----------------------------------------------------------------------
bpy.context.view_layer.objects.active = arm
bpy.ops.object.mode_set(mode="POSE")
pb = arm.pose.bones
FRONT = Vector((0, -1, 0))
DOWN = Vector((0, 0, -1))


def update() -> None:
    bpy.context.view_layer.update()


def rotate(name: str, rotation: Matrix) -> None:
    """Gira el hueso en espacio de mundo en torno a su cabeza."""
    b = pb[name]
    pivot = Matrix.Translation(b.head)
    b.matrix = pivot @ rotation @ pivot.inverted() @ b.matrix
    update()


def turn(name: str, deg: float, axis: str) -> None:
    """X: inclina hacia delante; Z: gira hacia su izquierda; Y: ladea."""
    rotate(name, Matrix.Rotation(math.radians(deg), 4, axis))


def aim(name: str, direction: Vector, amount: float = 1.0) -> None:
    b = pb[name]
    current = (b.tail - b.head).normalized()
    target = direction.normalized()
    angle = current.angle(target)
    if angle > 1e-4:
        rotate(name, Matrix.Rotation(angle * amount, 4, current.cross(target).normalized()))


def at(x: float, forward: float, z: float) -> Vector:
    return Vector((x, B.spine_y - forward, z))


def reach(n: str, s: int, wrist: Vector, pole: Vector) -> None:
    """IK de dos huesos: muñeca en `wrist`, codo hacia `pole`."""
    upper, fore = pb[f"brazo.{n}"], pb[f"antebrazo.{n}"]
    origin = upper.head.copy()
    l1, l2 = upper.length, fore.length
    delta = wrist - origin
    dist = min(max(delta.length, abs(l1 - l2) + 1e-3), (l1 + l2) * .985)   # nunca del todo estirado
    u = delta.normalized()
    side = (pole - u * pole.dot(u)).normalized()
    along = (l1 * l1 - l2 * l2 + dist * dist) / (2 * dist)
    elbow = origin + u * along + side * math.sqrt(max(l1 * l1 - along * along, 0.0))
    aim(f"brazo.{n}", elbow - origin)
    aim(f"antebrazo.{n}", origin + u * dist - pb[f"antebrazo.{n}"].head)


def palm_of(n: str, s: int) -> Vector:
    bone = arm.data.bones[f"mano.{n}"]
    rest = bone.matrix_local.to_3x3().inverted() @ PALM[n]
    return (pb[f"mano.{n}"].matrix.to_3x3() @ rest).normalized()


PALM = {n: side_point(B.palm, s) for n, s in SIDES}


def pronate(n: str, s: int, palm: Vector) -> None:
    """Gira la palma hacia `palm` repartiendo la torsión entre antebrazo y mano."""
    for name, share in ((f"brazo.{n}", .15), (f"antebrazo.{n}", .5), (f"mano.{n}", 1.0)):
        b = pb[name]
        axis = (b.tail - b.head).normalized()
        flat = lambda v: (v - axis * v.dot(axis)).normalized()  # noqa: E731
        a, c = flat(palm_of(n, s)), flat(palm)
        angle = math.atan2(axis.dot(a.cross(c)), a.dot(c))
        rotate(name, Matrix.Rotation(angle * share, 4, axis))


def reset() -> None:
    for b in pb:
        b.rotation_mode = "QUATERNION"
        b.matrix_basis = Matrix.Identity(4)
    update()


def elbow_pole(s: int) -> Vector:
    return Vector((s * .75, .15, -.65))      # codo abajo y hacia fuera, igual en todas las poses


def seat_pose() -> None:
    """Del FBX de pie a sentado con los antebrazos en la mesa. Solo se usa para hornear el reposo."""
    b = pb["raiz"]
    b.matrix = Matrix.Translation((0, 0, -B.drop)) @ b.matrix
    update()
    if B.tail:
        aim("cola", Vector((0, 1, -.12)))
    for n, s in SIDES:
        shin = pb[f"pierna.{n}"].tail - pb[f"pierna.{n}"].head
        # La rodilla queda a su altura original: así la suela apoya en el suelo sin hundirse.
        thigh = pb[f"muslo.{n}"]
        rise = (B.knee[2] - thigh.head.z) / thigh.length
        aim(f"muslo.{n}", FRONT + Vector((s * .12, 0, rise)))
        aim(f"pierna.{n}", shin)
        x, fwd, up = B.rest_wrist
        reach(n, s, at(s * x, fwd, TABLE + up), elbow_pole(s))
        pronate(n, s, Vector((-s * .45, 0, -1)))
        aim(f"mano.{n}", FRONT + Vector((-s * .25, 0, -.12)), .8)


# --- horneado --------------------------------------------------------------------
RIGID_FROM, RIGID_FULL = .90, .99     # peso dominante a partir del cual un vértice sigue a su hueso
RIGID_STRENGTH = 20.0


def bake_seat() -> None:
    """La pose sentada pasa a ser el reposo. ARAP reparte el pliegue de hombros, codos y caderas."""
    reset()
    seat_pose()
    posed = np.zeros_like(co)
    homo = np.c_[co, np.ones(len(co))]
    for name, i in COL.items():
        m = np.array(pb[name].matrix @ arm.data.bones[name].matrix_local.inverted())
        posed += weights[:, [i]] * (homo @ m.T)[:, :3]
    rigid = smoothstep(RIGID_FROM, RIGID_FULL, weights.max(1)) * RIGID_STRENGTH + 1e-4
    baked = arap(co, posed, posed, rigid, graph, tris)
    baked[:, 2] = np.maximum(baked[:, 2], 0.0)       # suelas apoyadas en el suelo
    bpy.ops.object.mode_set(mode="OBJECT")
    mesh.data.vertices.foreach_set("co", baked.ravel())
    mesh.data.update()
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="POSE")
    bpy.ops.pose.armature_apply(selected=False)
    reset()
    ratio = np.linalg.norm(baked[graph.src] - baked[graph.dst], axis=1) / graph.length.clip(1e-6)
    print(f"HORNEADO {animal}: aristas p1 {np.percentile(ratio, 1):.2f} p99 {np.percentile(ratio, 99):.2f} "
          f"p99.9 {np.percentile(ratio, 99.9):.2f} máx {ratio.max():.2f}")


bake_seat()


# --- animación -------------------------------------------------------------------
def lean(deg: float) -> None:
    """Se inclina desde la cadera; cuello y cabeza compensan para no esconder la cara."""
    turn("cadera", deg * .35, "X")
    turn("columna", deg * .35, "X")
    turn("pecho", deg * .30, "X")
    turn("cuello", -deg * .30, "X")
    turn("cabeza", -deg * .35, "X")


def breathe(phase: float) -> None:
    w = 2 * math.pi * phase
    turn("columna", -.5 * math.sin(w), "X")
    turn("pecho", -.9 * math.sin(w), "X")
    turn("cuello", .5 * math.sin(w - .4), "X")
    turn("cabeza", .9 * math.sin(w - .8), "X")
    turn("cabeza", 1.4 * math.sin(w + 1.3), "Z")


def hold_hand(n: str, s: int) -> None:
    """La mano sigue donde estaba en la mesa aunque el tronco se mueva."""
    x, fwd, up = B.rest_wrist
    direction = arm.data.bones[f"mano.{n}"]
    reach(n, s, at(s * x, fwd, TABLE + up), REST_POLE[n])
    aim(f"mano.{n}", direction.tail_local - direction.head_local)


def rest_pole(n: str) -> Vector:
    """Dirección del codo en el reposo horneado, para que el IK no lo mueva sin motivo."""
    u, f = arm.data.bones[f"brazo.{n}"], arm.data.bones[f"antebrazo.{n}"]
    axis = (f.tail_local - u.head_local).normalized()
    d = u.tail_local - u.head_local
    return (d - axis * d.dot(axis)).normalized()


REST_POLE = {n: rest_pole(n) for n, _ in SIDES}
HAND_LEN = (Vector(B.tip) - Vector(B.wrist)).length


def curl(n: str, deg: float) -> None:
    """Cierra los dedos hacia la palma."""
    for name, share in ((f"dedos_1.{n}", .6), (f"dedos_2.{n}", .4)):
        b = pb[name]
        axis = (b.tail - b.head).cross(palm_of(n, 0))
        if axis.length > 1e-6:
            rotate(name, Matrix.Rotation(math.radians(deg * share), 4, axis.normalized()))


def settle(amount: float = 0.0) -> None:
    """Postura base con ambas manos en la mesa."""
    if amount:
        lean(amount)
    for n, s in SIDES:
        hold_hand(n, s)


def card(stage: str) -> None:
    n, s = "D", -1
    if stage == "prep":            # anticipación: cede hacia atrás y mira la carta
        lean(-2.5)
        turn("cabeza", 5 * B.nod, "X")
        turn("cabeza", -5, "Z")
        for m, t in SIDES:
            hold_hand(m, t)
        return
    down = stage in ("reach", "grip")
    lean(B.lean * (1.0 if stage == "reach" else .9) if down else -1.0)
    if down:
        turn("hombro.D", 9, "Z")   # la clavícula acompaña al brazo
        turn("cabeza", 7 * B.nod, "X")
        turn("cabeza", -5, "Z")
        target = at(CARD_X, CARD_FWD - HAND_LEN * .75, TABLE + B.grip_up + (.02 if stage == "reach" else 0))
        reach(n, s, target, REST_POLE[n])
        aim("mano.D", FRONT + DOWN * (.10 if stage == "reach" else .25))
        curl(n, -6 if stage == "reach" else 16)
    else:
        x, fwd, up = B.lift_wrist
        extra = Vector((.006, -.004, .008)) if stage == "hold" else Vector()
        turn("cabeza", (9 if stage == "lift" else 7) * B.nod, "X")
        turn("cabeza", -3 if stage == "lift" else 1, "Z")
        reach(n, s, at(x, fwd, TABLE + up) + extra, REST_POLE[n])
        aim("mano.D", FRONT + Vector((.25, 0, .55)))
        curl(n, 16)
    hold_hand("I", 1)


def look(d: int, amount: float) -> None:
    """Giro repartido por toda la columna; los ojos (cabeza) hacen la mayor parte."""
    turn("columna", 3 * d * amount, "Z")
    turn("pecho", 6 * d * amount, "Z")
    turn("cuello", 11 * d * amount, "Z")
    turn("cabeza", 20 * d * amount, "Z")
    turn("cabeza", 2.5 * d * amount, "Y")
    settle()


def key(frame: int) -> None:
    for b in pb:
        b.keyframe_insert("rotation_quaternion", frame=frame)
        b.keyframe_insert("location", frame=frame)


def make(name: str, poses: list[tuple[int, Callable[[], None]]]) -> bpy.types.Action:
    action = bpy.data.actions.new(name)
    arm.animation_data_create()
    arm.animation_data.action = action
    last: dict[str, object] = {}
    for frame, pose in poses:
        reset()
        pose()
        for b in pb:                       # q y −q son el mismo giro: se elige el más cercano al anterior
            q = b.rotation_quaternion.copy()
            if b.name in last and q.dot(last[b.name]) < 0:
                q.negate()
                b.rotation_quaternion = q
            last[b.name] = q
        key(frame)
    for fc in action.fcurves:
        for k in fc.keyframe_points:
            k.interpolation = "BEZIER"
            k.handle_left_type = k.handle_right_type = "AUTO_CLAMPED"
        fc.update()
    arm.animation_data.action = None
    return action


def lag(action: bpy.types.Action, prefixes: tuple[str, ...], frames: int) -> None:
    """Solapamiento: retrasa las claves intermedias de esos huesos (los extremos no, por el bucle)."""
    for fc in action.fcurves:
        if fc.data_path.split('"')[1].split(".")[0] in prefixes:
            for k in list(fc.keyframe_points)[1:-1]:
                k.co.x += frames
            fc.update()


def breath_pose(phase: float) -> Callable[[], None]:
    return lambda: (breathe(phase), settle())


bpy.context.scene.render.fps = FPS
BREATH_FRAMES = (1, 10, 19, 28, 37, 46, 55, 64, 73)
clips = [make("reposo", [(f, breath_pose(i / 8)) for i, f in enumerate(BREATH_FRAMES)])]
start = breath_pose(0.0)                      # todos los clips empiezan y acaban como `reposo`
grab = make("coger_carta", [
    (1, start), (7, lambda: card("prep")), (16, lambda: card("reach")), (22, lambda: card("grip")),
    (42, lambda: card("lift")), (58, lambda: card("hold")), (74, lambda: card("lift")),
    (92, lambda: card("grip")), (106, start)])
clips.append(grab)
for clip_name, direction in (("mirar_izq", 1), ("mirar_der", -1)):
    act = make(clip_name, [(1, start), (13, lambda d=direction: look(d, 1.0)),
                           (30, lambda d=direction: look(d, 1.06)), (44, start)])
    lag(act, ("columna", "pecho"), 2)
    clips.append(act)
for act in clips:
    track = arm.animation_data.nla_tracks.new()
    track.name = act.name
    track.strips.new(act.name, 1, act)
reset()
bpy.ops.object.mode_set(mode="OBJECT")

bpy.ops.export_scene.gltf(filepath=out, export_format="GLB", export_animations=True,
                          export_nla_strips=True, export_skins=True)
print("OK", animal)
