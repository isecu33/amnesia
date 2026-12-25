"""Comprobaciones que `rig_qa.py` no hace, para búho, cuervo y serpiente (Blender headless; D-075).

Uso:
  blender -b --python-exit-code 1 --python tools/rig/aves_serpiente_qa.py -- <animal> <rig.glb> <informe.json> <figura.fbx>

`rig_qa.py` mide respecto a la pose de reposo del propio GLB, así que no ve una base ya deformada,
un ala que se queda en T ni una mano que no llega a la carta. Aquí se mide:
  base       el reposo frente a la figura original (FBX, emparejados por UV)
  estirado   aristas que cambian > 25 % en algún fotograma (deformación local, no solo desgarros)
  muñeca     radio del anillo de la muñeca frente al FBX: que no se aplaste
  ala        brazos en T o distintos entre sí en `reposo`
  amplitud   recorrido de la mano, giro de la cabeza y respiración: que se mueva de verdad
  destino    el punto donde el cliente cuelga la carta (a medio camino entre `mano.D` y su primer
             hijo) está sobre ella al cogerla (f24) y al soltarla (f94), y delante del pecho al sostenerla
  asiento    detrás del borde y con la cabeza a la altura de los demás personajes (D-078)
  mesa       nada atraviesa el tablero; las patas o los anillos no resbalan
  empalme    cada clip empieza y acaba en la pose en la que arranca `reposo`
  contrato   clips, duración a 30 fps y huesos que usa el cliente
Sale con código 1 si algo falla.
"""
from __future__ import annotations

import json
import math
import os
import sys
from collections.abc import Iterable

import bpy
import numpy as np
from mathutils import Vector
from mathutils.kdtree import KDTree

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from aves_serpiente_esqueleto import ANATOMY  # noqa: E402

FPS = 30
CLIPS = {"reposo": 73, "coger_carta": 106, "mirar_izq": 42, "mirar_der": 42}
CLIENT_BONES = ("columna", "cabeza", "mano.D", "mano.I")
GRAB, HOLD, RELEASE = 24, 58, 94
CARD = (-.10, -.46, .44)               # dónde pinta la carta `rig-preview.ts`
TABLE_EDGE_Y, TABLE_Z, TABLE_THICK = -.24, .44, .04   # el tablero de `rig-preview.ts`

STRETCH, STRETCH_MIN = 0.25, 0.002     # cambio relativo y absoluto (m) que ya se ve
STRETCH_FAIL = 0.035                   # fracción de aristas
BASE_FAIL = 0.03
WRIST_FAIL = 0.80
LATERAL_FAIL = 0.80                    # 1 = brazo en T
ASYM_FAIL = 0.05                       # m
HAND_TRAVEL_MIN, HEAD_YAW_MIN = 0.15, 15.0
BREATH_RANGE = (0.002, 0.04)
CARD_XY_FAIL, CARD_Z_FAIL = 0.06, 0.12
SINK_FAIL, SLIDE_FAIL = 0.012, 0.01
SEAM_FAIL = 0.005                      # m: salto de la malla al encadenar un clip con `reposo`
MATCH_MIN = 0.95                       # aristas que hay que saber emparejar con el FBX
RING_WEIGHT, RING_MIN = 0.25, 6        # anillo de la muñeca: peso en mano y antebrazo, vértices
HOLD_BELOW_HEAD, HOLD_AHEAD = 0.03, 0.12
FOOT_Z, FOOT_Y = 0.04, 0.06            # apoyo: por debajo de Z y, en las aves, por delante de la cola
FLOOR_FAIL = 0.03                      # m, como `rig_qa.py`, que en las aves no lo ve: su figura va levantada
TRUNK_BONES = ("base", "cadera", "columna", "pecho")
HEAD_Z = (0.62, 0.80)                  # base de la cabeza: oso, zorro y ciervo la tienen entre .65 y .70
ARM_BONES = ("antebrazo", "mano", "dedos", "dedo", "pulgar", "ala", "pluma")


def evaluated(obj: bpy.types.Object) -> np.ndarray:
    ev = obj.evaluated_get(bpy.context.evaluated_depsgraph_get())
    me = ev.to_mesh()
    c = np.empty(len(me.vertices) * 3)
    me.vertices.foreach_get("co", c)
    ev.to_mesh_clear()
    m = np.array(obj.matrix_world)
    return c.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]


def biggest_mesh(objs: Iterable[bpy.types.Object]) -> bpy.types.Object:
    return max((o for o in objs if o.type == "MESH"), key=lambda o: len(o.data.vertices))


def vertex_uv(me) -> tuple[np.ndarray, np.ndarray]:
    uv = np.empty(len(me.loops) * 2)
    me.uv_layers[0].data.foreach_get("uv", uv)
    vi = np.empty(len(me.loops), np.int64)
    me.loops.foreach_get("vertex_index", vi)
    return vi, uv.reshape(-1, 2)


def match_fbx(mesh: bpy.types.Object, fbx: str) -> np.ndarray:
    """Posición en el FBX de cada vértice del GLB (mismo UV)."""
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=fbx)
    src = biggest_mesh(set(bpy.data.objects) - before)
    co = evaluated(src)
    vi, uv = vertex_uv(src.data)
    kd = KDTree(len(vi))
    for i, (u, v) in enumerate(uv):
        kd.insert((u, v, 0), i)
    kd.balance()
    gi, guv = vertex_uv(mesh.data)
    out = np.full((len(mesh.data.vertices), 3), np.nan)
    for i, (u, v) in zip(gi, guv):
        if np.isnan(out[i, 0]):
            _, j, d = kd.find((u, v, 0))
            if d < 1e-4:
                out[i] = co[vi[j]]
    src.hide_viewport = True
    return out


def changed(l: np.ndarray, l0: np.ndarray) -> np.ndarray:
    r = l / np.maximum(l0, 1e-9)
    return (np.abs(l - l0) > STRETCH_MIN) & ((r > 1 + STRETCH) | (r < 1 - STRETCH))


def ring_radius(c: np.ndarray) -> float:
    """Radio medio del anillo de la muñeca (perpendicular a su eje de menor varianza)."""
    q = c - c.mean(0)
    return float(np.sqrt((np.linalg.svd(q, compute_uv=False)[:2] ** 2).sum() / len(q)))


class Rig:
    """GLB importado: malla evaluada, pesos y posiciones de los huesos en el fotograma actual."""

    def __init__(self, glb: str) -> None:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.context.scene.render.fps = FPS   # el importador pasa segundos a fotogramas con los fps de la escena
        bpy.ops.import_scene.gltf(filepath=glb)
        self.arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
        self.mesh = biggest_mesh(bpy.data.objects)
        self.arm.animation_data.use_nla = False
        self.actions = {a.name.removesuffix("_Armature"): a for a in bpy.data.actions}
        me = self.mesh.data
        edges = np.empty(len(me.edges) * 2, np.int64)
        me.edges.foreach_get("vertices", edges)
        self.edges = edges.reshape(-1, 2)
        self.groups = [g.name for g in self.mesh.vertex_groups]
        self.w = np.zeros((len(me.vertices), len(self.groups)))
        for v in me.vertices:
            for g in v.groups:
                self.w[v.index, g.group] = g.weight
        self.dom = np.array(self.groups)[self.w.argmax(1)]
        self.arm.data.pose_position = "REST"
        bpy.context.view_layer.update()
        self.rest = evaluated(self.mesh)
        self.arm.data.pose_position = "POSE"

    def length(self, c: np.ndarray) -> np.ndarray:
        return np.linalg.norm(c[self.edges[:, 0]] - c[self.edges[:, 1]], axis=1)

    def limb(self, side: str, kinds: tuple[str, ...]) -> np.ndarray:
        """Vértices cuyo hueso dominante es de ese lado y de uno de esos tipos."""
        return np.array([d.endswith(f".{side}") and d.split(".")[0].split("_")[0] in kinds for d in self.dom])

    def seek(self, f: int) -> np.ndarray:
        bpy.context.scene.frame_set(f)
        bpy.context.view_layer.update()
        return evaluated(self.mesh)

    def start(self, clip: str) -> tuple[int, int]:
        act = self.actions[clip]
        f0, f1 = (round(x) for x in act.frame_range)
        self.arm.animation_data.action = act
        self.seek(f0)   # la primera evaluación tras cambiar de acción llega con la pose anterior
        return f0, f1

    def at(self, bone: str) -> np.ndarray:
        return np.array(self.arm.matrix_world @ self.arm.pose.bones[bone].head)

    def grip(self) -> np.ndarray:
        """Lo mismo que `handPoint` en rig-models.ts."""
        return (self.at("mano.D") + self.at(self.arm.pose.bones["mano.D"].children[0].name)) / 2

    def head_yaw(self) -> float:
        """Giro de la cabeza respecto al reposo; + = hacia su izquierda (+X)."""
        b, m = self.arm.pose.bones["cabeza"], self.arm.matrix_world
        q = (m @ b.matrix).to_quaternion() @ (m @ b.bone.matrix_local).to_quaternion().inverted()
        d = q.to_matrix() @ Vector((0, -1, 0))
        return math.degrees(math.atan2(d.x, -d.y))


class Report:
    def __init__(self, glb: str, animal: str) -> None:
        self.fails: list[str] = []
        self.data: dict = dict(file=glb.replace("\\", "/").split("/")[-1], animal=animal, clips={})

    def check(self, ok: bool, what: str) -> None:
        if not ok:
            self.fails.append(what)

    def finish(self, out: str) -> int:
        self.data["fallos"], self.data["veredicto"] = self.fails, "FAIL" if self.fails else "PASS"
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(self.data, fh, ensure_ascii=False, indent=1)
        for f in self.fails:
            print("  FAIL", f)
        print("VEREDICTO", self.data["veredicto"], self.data["animal"])
        return 1 if self.fails else 0


Wrists = dict[str, tuple[np.ndarray, float]]


def base_checks(rig: Rig, animal: str, fbx: str, rep: Report) -> Wrists:
    """Reposo frente al FBX; devuelve el anillo de cada muñeca con su radio original."""
    src = ANATOMY[animal].seat(match_fbx(rig.mesh, fbx))
    ok = ~np.isnan(src[rig.edges]).any((1, 2))
    base = float(changed(rig.length(rig.rest)[ok], rig.length(src)[ok]).mean()) if ok.any() else 1.0
    rep.data["base_frac"], rep.data["base_emparejado"] = round(base, 4), round(float(ok.mean()), 3)
    rep.check(ok.mean() > MATCH_MIN, f"solo {ok.mean() * 100:.0f}% de aristas emparejadas con el FBX")
    rep.check(base <= BASE_FAIL, f"base: {base * 100:.1f}% de aristas cambian >25% frente a la figura original")
    wrists: Wrists = {}
    for s in "DI":
        hand, fore = (rig.w[:, rig.groups.index(f"{b}.{s}")] for b in ("mano", "antebrazo"))
        ring = (hand > RING_WEIGHT) & (fore > RING_WEIGHT) & ~np.isnan(src[:, 0])
        rep.check(ring.sum() >= RING_MIN, f"muñeca {s}: sin transición medible entre antebrazo y mano")
        if ring.sum() >= RING_MIN:
            wrists[s] = (ring, ring_radius(src[ring]))
    return wrists


def rest_pose_checks(rig: Rig, c: np.ndarray, rep: Report) -> None:
    lateral, centre = [], []
    for s, sign in (("D", -1), ("I", 1)):
        tip = c[rig.limb(s, ARM_BONES[1:])].mean(0)
        d = tip - rig.at(f"brazo.{s}")
        lateral.append(float(abs(d[0]) / np.linalg.norm(d)))
        centre.append(tip * [sign, 1, 1])
        rep.check(lateral[-1] <= LATERAL_FAIL, f"reposo: ala o brazo {s} abierto en T ({lateral[-1] * 100:.0f}% lateral)")
    asym = float(np.linalg.norm(centre[0] - centre[1]))
    rep.data["reposo_lateral"], rep.data["reposo_asimetria_cm"] = [round(x, 2) for x in lateral], round(asym * 100, 1)
    rep.check(asym <= ASYM_FAIL, f"reposo: alas o brazos distintos entre sí ({asym * 100:.0f} cm)")


def seat_checks(rig: Rig, rep: Report) -> None:
    """En reposo, la cabeza queda a la altura de los demás personajes."""
    head = float(rig.at("cabeza")[2])
    rep.data["cabeza_z"] = round(head, 3)
    rep.check(HEAD_Z[0] <= head <= HEAD_Z[1], f"asiento: la cabeza queda a {head:.2f} m, fuera de {HEAD_Z}")


def trunk_front(rig: Rig, c: np.ndarray) -> float:
    """Cuánto pasa el tronco del borde de la mesa por debajo de su altura (m; negativo = queda detrás)."""
    trunk = np.isin(rig.dom, TRUNK_BONES) & (c[:, 2] < TABLE_Z)
    return float((TABLE_EDGE_Y - c[trunk, 1]).max())


def sunk(c: np.ndarray, arms: np.ndarray) -> float:
    """Cuánto entra la malla en el tablero (m). Los brazos cuentan aunque lo hayan cruzado del todo."""
    over = (c[:, 1] < TABLE_EDGE_Y - .01) & (arms | (c[:, 2] > TABLE_Z - TABLE_THICK))
    return float((TABLE_Z - c[over, 2]).max()) if over.any() else 0.0


def play(rig: Rig, animal: str, clip: str, wrists: Wrists, loop: np.ndarray) -> tuple[dict, np.ndarray, list[float]]:
    """Recorre el clip y devuelve sus medidas, el punto de agarre y el giro de cabeza por fotograma."""
    figure = ANATOMY[animal].unseat(rig.rest)
    feet = (figure[:, 2] < FOOT_Z) & ((figure[:, 1] < FOOT_Y) | (animal == "serpiente"))
    arms, l0 = rig.limb("D", ARM_BONES) | rig.limb("I", ARM_BONES), rig.length(rig.rest)
    f0, f1 = rig.start(clip)
    first = c = rig.seek(f0)
    m = dict(estirado=0.0, peor_fotograma=f0, muneca=1.0, hundido_cm=0.0, resbala_cm=0.0, mueve_p95_cm=0.0,
             tronco_cm=-100.0, suelo_cm=100.0)
    grips, yaws = [], []
    for f in range(f0, f1 + 1):
        c = rig.seek(f)
        frac = float(changed(rig.length(c), l0).mean())
        if frac > m["estirado"]:
            m["estirado"], m["peor_fotograma"] = frac, f
        for ring, r0 in wrists.values():
            m["muneca"] = min(m["muneca"], ring_radius(c[ring]) / r0)
        moved = np.linalg.norm(c - first, axis=1)
        m["hundido_cm"] = max(m["hundido_cm"], sunk(c, arms) * 100)
        m["tronco_cm"] = max(m["tronco_cm"], trunk_front(rig, c) * 100)
        m["suelo_cm"] = min(m["suelo_cm"], float(ANATOMY[animal].unseat(c)[:, 2].min()) * 100)
        m["resbala_cm"] = max(m["resbala_cm"], float(moved[feet].max()) * 100)
        m["mueve_p95_cm"] = max(m["mueve_p95_cm"], float(np.percentile(moved, 95)) * 100)
        grips.append(rig.grip())
        yaws.append(rig.head_yaw())
    m["empalme_cm"] = max(float(np.linalg.norm(x - loop, axis=1).max()) for x in (first, c)) * 100
    m["recorrido_mano_cm"] = float(np.linalg.norm(np.array(grips) - grips[0], axis=1).max()) * 100
    return m, np.array(grips), yaws


def common_checks(clip: str, m: dict, rep: Report) -> None:
    rep.check(m["estirado"] <= STRETCH_FAIL,
              f"{clip}: {m['estirado'] * 100:.1f}% de aristas cambian >25% (f{m['peor_fotograma']})")
    rep.check(m["muneca"] >= WRIST_FAIL, f"{clip}: la muñeca baja al {m['muneca'] * 100:.0f}% de su radio")
    rep.check(m["hundido_cm"] <= SINK_FAIL * 100, f"{clip}: atraviesa la mesa {m['hundido_cm']:.1f} cm")
    rep.check(m["tronco_cm"] <= 0, f"{clip}: el tronco pasa {m['tronco_cm']:.1f} cm del borde de la mesa")
    rep.check(m["suelo_cm"] >= -FLOOR_FAIL * 100, f"{clip}: baja {-m['suelo_cm']:.1f} cm de la planta de los pies")
    rep.check(m["resbala_cm"] <= SLIDE_FAIL * 100, f"{clip}: la base resbala {m['resbala_cm']:.1f} cm")
    rep.check(m["empalme_cm"] <= SEAM_FAIL * 100, f"{clip}: salta {m['empalme_cm']:.1f} cm al empalmar con reposo")


def card_checks(rig: Rig, m: dict, grips: np.ndarray, rep: Report) -> None:
    rep.check(m["recorrido_mano_cm"] >= HAND_TRAVEL_MIN * 100, f"coger_carta: la mano solo recorre {m['recorrido_mano_cm']:.0f} cm")
    f0 = round(rig.actions["coger_carta"].frame_range[0])
    if len(grips) <= RELEASE - f0:
        rep.check(False, f"coger_carta: acaba antes de soltar la carta (f{RELEASE})")
        return
    for f in (GRAB, RELEASE):
        d = grips[f - f0] - np.array(CARD)
        flat, up = float(np.hypot(d[0], d[1])), float(d[2])
        m[f"carta_f{f}_cm"] = [round(flat * 100, 1), round(up * 100, 1)]
        rep.check(flat <= CARD_XY_FAIL and -.01 <= up <= CARD_Z_FAIL,
                  f"coger_carta f{f}: la mano queda a {flat * 100:.0f} cm de la carta y a {up * 100:.0f} cm de altura")
    rig.seek(HOLD)
    d = rig.at("cabeza") - grips[HOLD - f0]
    m["sosten_bajo_cabeza_cm"], m["sosten_delante_cm"] = float(d[2]) * 100, float(d[1]) * 100
    rep.check(d[2] > HOLD_BELOW_HEAD and d[1] > HOLD_AHEAD, "coger_carta f58: sostiene la carta en la cara, no delante del pecho")


def main() -> int:
    animal, glb, out, fbx = sys.argv[sys.argv.index("--") + 1:][:4]
    rig, rep = Rig(glb), Report(glb, animal)
    for clip in CLIPS:
        rep.check(clip in rig.actions, f"contrato: falta el clip {clip}")
    for b in CLIENT_BONES:
        rep.check(b in rig.arm.pose.bones, f"contrato: falta el hueso {b}")
    if rep.fails:
        return rep.finish(out)

    wrists = base_checks(rig, animal, fbx, rep)
    loop = rig.seek(rig.start("reposo")[0])
    rest_pose_checks(rig, loop, rep)
    seat_checks(rig, rep)
    for clip, end in CLIPS.items():
        f0, f1 = (round(x) for x in rig.actions[clip].frame_range)
        rep.check(f1 - f0 in (end - 1, end), f"contrato: {clip} dura {f1 - f0} fotogramas, se esperaban {end - 1}")
        m, grips, yaws = play(rig, animal, clip, wrists, loop)
        common_checks(clip, m, rep)
        if clip == "reposo":
            moved = m["mueve_p95_cm"] / 100 / ANATOMY[animal].seat_scale
            rep.check(BREATH_RANGE[0] <= moved <= BREATH_RANGE[1], f"reposo: el cuerpo se mueve {moved * 100:.1f} cm")
        elif clip == "coger_carta":
            card_checks(rig, m, grips, rep)
        else:
            m["giro_cabeza"] = max(yaws, key=abs)
            side = 1 if clip == "mirar_izq" else -1
            rep.check(m["giro_cabeza"] * side >= HEAD_YAW_MIN, f"{clip}: la cabeza gira {m['giro_cabeza']:.0f}°")
        rep.data["clips"][clip] = {k: round(v, 4) if isinstance(v, float) else v for k, v in m.items()}
    return rep.finish(out)


if __name__ == "__main__":
    sys.exit(main())
