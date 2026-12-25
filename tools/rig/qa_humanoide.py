"""Comprobaciones de `rig_qa.py` propias de los personajes sentados a la mesa (oso, zorro, ciervo).

El QA genérico mide la malla contra su propio reposo y promedia sobre todas las aristas: no ve un
antebrazo hecho tiras si es una parte pequeña, ni un reposo que ya nació roto, ni una pose absurda.
Aquí se mide lo que un jugador ve: tiras, manos dentro del cuerpo, manos lejos de la mesa y cara oculta.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, replace

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree

Array = np.ndarray

# Umbrales: si suspende un rig, se arregla el rig.
SHRED_RATIO, SHRED_GROWTH = 2.5, 0.010     # una arista ×2,5 que además crece 1 cm es una tira visible
SHRED_FRACTION_FAIL = 0.0002               # 0,02 % de aristas (≈ 15 de 75 000): una sola tira
BASE_SHRED_FRACTION_FAIL = 0.004           # el horneado sí puede abrir algo los pliegues de cadera y axila…
BASE_ARM_SHRED_FRACTION_FAIL = 0.004       # …y los brazos, que están siempre a la vista, se miden aparte
HAND_INSIDE_FAIL = 0.15                    # fracción de la mano dentro del tronco o los muslos
FACE_PITCH_FAIL = 30.0                     # grados que la cara baja respecto a la figura original
FACE_VISIBLE_FAIL = 0.60                   # fracción de la cara que ve la cámara, respecto al reposo
MUZZLE_SHEAR_FAIL = 0.02                   # m: el morro se separa del giro rígido de la cabeza
TABLE_DIP_FAIL = 0.025                     # m: brazo o mano bajo el tablero, por dentro del borde
TABLE_Z, TABLE_EDGE = 0.44, 0.24           # tablero y borde (m), como en rig-models.ts
HAND_FWD, HAND_Z = (0.20, 0.55), (0.42, 0.62)   # dónde deben reposar las manos (m)
GAME_CAMERA = Vector((0.0, -1.47, 0.70))   # ojo del jugador de enfrente en metros del rig (partida de 2)
HAND_SAMPLES, FACE_SAMPLES = 40, 120
# Manos y cara (rayos, lo caro) se miden cada POSE_STEP fotogramas y siempre en las claves del contrato.
POSE_STEP = 6
POSE_KEYS = frozenset((1, 7, 16, 22, 30, 32, 42, 58, 74, 92))
CLIPS = ("reposo", "coger_carta", "mirar_izq", "mirar_der")

ARM_BONES = ("hombro", "brazo", "antebrazo", "mano", "dedos", "pulgar")
HAND_BONES = ("mano", "dedos", "pulgar")


def base_name(bone: str) -> str:
    return bone.split(".")[0].split("_")[0]


def checks_pose(frame: int, first: int) -> bool:
    return (frame - first) % POSE_STEP == 0 or frame in POSE_KEYS


def missing_clips(names: list[str]) -> list[str]:
    return [clip for clip in CLIPS if not any(n.startswith(clip) for n in names)]


def is_humanoid(arm: bpy.types.Object) -> bool:
    return "muslo.D" in arm.data.bones and "mano.D" in arm.data.bones


@dataclass(frozen=True)
class PoseStats:
    """Peor valor visto en una animación, con su fotograma."""

    shred_frac: float = 0.0
    shred_frame: int = 0
    shred_max: float = 1.0
    hand_inside: float = 0.0
    hand_inside_frame: int = 0
    face_pitch: float = 0.0
    face_pitch_frame: int = 0
    face_visible: float = 1.0
    face_visible_frame: int = 0
    muzzle_shear: float = 0.0
    muzzle_shear_frame: int = 0
    table_dip: float = 0.0
    table_dip_frame: int = 0
    hands_off_table: str = ""
    pose_checks: int = 0

    def as_dict(self) -> dict[str, object]:
        return {k: round(v, 5) if isinstance(v, float) else v for k, v in vars(self).items()}

    def failures(self) -> list[str]:
        out = []
        if not self.pose_checks:
            out.append("QA sin medir manos ni cara en esta animación")
        if self.shred_frac > SHRED_FRACTION_FAIL:
            out.append(f"tiras: {self.shred_frac * 100:.3f}% de aristas ×{SHRED_RATIO}+ "
                       f"(máx. ×{self.shred_max:.1f}, f{self.shred_frame})")
        if self.hand_inside > HAND_INSIDE_FAIL:
            out.append(f"mano dentro del cuerpo: {self.hand_inside * 100:.0f}% (f{self.hand_inside_frame})")
        if self.face_pitch > FACE_PITCH_FAIL:
            out.append(f"cara agachada {self.face_pitch:.0f}° (f{self.face_pitch_frame})")
        if self.face_visible < FACE_VISIBLE_FAIL:
            out.append(f"cara oculta: se ve el {self.face_visible * 100:.0f}% (f{self.face_visible_frame})")
        if self.muzzle_shear > MUZZLE_SHEAR_FAIL:
            out.append(f"morro cizallado {self.muzzle_shear * 100:.1f} cm (f{self.muzzle_shear_frame})")
        if self.table_dip > TABLE_DIP_FAIL:
            out.append(f"brazo {self.table_dip * 100:.1f} cm dentro del tablero (f{self.table_dip_frame})")
        if self.hands_off_table:
            out.append(f"en reposo las manos no están en la mesa: {self.hands_off_table}")
        return out


def sample(idx: Array, count: int) -> Array:
    return idx[:: max(1, len(idx) // count)]


def pitch_of(front: Vector) -> float:
    return math.degrees(math.asin(max(-1.0, min(1.0, -front.normalized().z))))


def best_rotation(a: Array, b: Array) -> Array:
    """Giro rígido que mejor lleva los puntos `a` a `b` (Kabsch)."""
    u, _, vt = np.linalg.svd((a - a.mean(0)).T @ (b - b.mean(0)))
    flip = np.diag([1.0, 1.0, np.sign(np.linalg.det(vt.T @ u.T))])
    return vt.T @ flip @ u.T


def winding(points: Array, a: Array, b: Array, c: Array) -> Array:
    """Número de vueltas generalizado (≈1 dentro, ≈0 fuera), válido aunque la superficie tenga agujeros."""
    out = np.empty(len(points))
    for i, p in enumerate(points):
        u, v, w = a - p, b - p, c - p
        lu, lv, lw = (np.linalg.norm(x, axis=1) for x in (u, v, w))
        det = (u * np.cross(v, w)).sum(1)
        den = lu * lv * lw + (u * v).sum(1) * lw + (v * w).sum(1) * lu + (w * u).sum(1) * lv
        out[i] = np.arctan2(det, den).sum() / (2 * math.pi)
    return out


class Humanoid:
    def __init__(self, arm: bpy.types.Object, me: bpy.types.Mesh, rest: Array, tris: Array, edges: Array,
                 dominant: Array) -> None:
        self.arm, self.edges, self.tris = arm, edges, tris
        part = np.array([base_name(str(d)) for d in dominant])
        in_arm = np.isin(part, ARM_BONES)
        self.trunk = tris[~in_arm[tris].any(1)]
        side = np.array([str(d).rsplit(".", 1)[-1] for d in dominant])
        hand = np.isin(part, HAND_BONES)
        self.hands = {s: np.where(hand & (side == s))[0] for s in "DI"}
        # Cara: vértices de la cabeza que miran al frente en la mitad delantera (sin orejas ni cuernos).
        head = np.where(part == "cabeza")[0]
        front = np.percentile(rest[head, 1], 45)
        low = rest[head, 2] < np.percentile(rest[head, 2], 70)
        self.face = sample(head[(rest[head, 1] < front) & low], FACE_SAMPLES)
        self.face_rest = arm.data.bones["cabeza"].matrix_local.to_3x3()
        # Morro: lo que sobresale por delante, sea de la cabeza o (mal) del cuello.
        snout = np.isin(part, ("cabeza", "cuello")) & (rest[:, 1] < np.percentile(rest[head, 1], 20))
        self.muzzle = np.where(snout & (np.abs(rest[:, 0]) < .08))[0]
        self.muzzle_rest = rest[self.muzzle]
        self.arms = np.where(np.isin(part, ("antebrazo",) + HAND_BONES))[0]
        self.is_head = part == "cabeza"
        self.front = Vector((0, -1, 0))     # con --fbx se corrige con el giro que dejó el horneado
        self.visible_rest = max(self.face_visible(rest), 1e-3)

    def face_visible(self, c: Array) -> float:
        """Fracción de la cara a la que llega un rayo desde la cámara del juego."""
        tree = BVHTree.FromPolygons(c.tolist(), self.tris.tolist())
        seen = 0
        for v in self.face:
            target = Vector(c[v])
            ray = target - GAME_CAMERA
            hit = tree.ray_cast(GAME_CAMERA, ray.normalized(), ray.length + .01)[0]
            seen += hit is None or (hit - target).length < .006
        return seen / len(self.face)

    def face_pitch(self) -> float:
        """Cuánto baja la mirada respecto a la figura original (grados); ver `front`."""
        now = self.arm.pose.bones["cabeza"].matrix.to_3x3() @ self.face_rest.inverted()
        return pitch_of(now @ self.front)

    def muzzle_shear(self, c: Array) -> float:
        """p95 de lo que el morro se aparta de girar rígido con la cabeza (m)."""
        if not len(self.muzzle):
            return math.inf
        m = np.array(self.arm.pose.bones["cabeza"].matrix @ self.arm.data.bones["cabeza"].matrix_local.inverted())
        rigid = self.muzzle_rest @ m[:3, :3].T + m[:3, 3]
        return float(np.percentile(np.linalg.norm(c[self.muzzle] - rigid, axis=1), 95))

    def table_dip(self, c: Array) -> float:
        """Cuánto se hunde el brazo en el tablero (p95 de los vértices que lo atraviesan, m)."""
        p = c[self.arms]
        below = TABLE_Z - p[(-p[:, 1] > TABLE_EDGE) & (p[:, 2] < TABLE_Z), 2]
        return float(np.percentile(below, 95)) if len(below) else 0.0

    def inside(self, c: Array, points: Array, trunk: BVHTree) -> float:
        """Fracción de `points` dentro del cuerpo. La normal más cercana descarta barato casi todos."""
        doubt = []
        for p in points:
            hit, normal, _face, _dist = trunk.find_nearest(Vector(p))
            if hit is not None and (Vector(p) - hit).dot(normal) < 0:
                doubt.append(p)
        if not doubt:
            return 0.0
        a, b, d = (c[self.trunk[:, k]] for k in range(3))
        return float((winding(np.array(doubt), a, b, d) > .5).sum()) / len(points)

    def hands_problem(self, c: Array) -> str:
        spine_y = self.arm.pose.bones["cadera"].head.y
        for s, idx in self.hands.items():
            if not len(idx):
                return f"mano {s} sin vértices"
            centre = c[idx].mean(0)
            fwd = spine_y - centre[1]
            if not (HAND_FWD[0] <= fwd <= HAND_FWD[1] and HAND_Z[0] <= centre[2] <= HAND_Z[1]):
                return f"mano {s} a {fwd * 100:.0f} cm del eje y {centre[2] * 100:.0f} cm de alto"
        return ""

    def measure(self, stats: PoseStats, frame: int, c: Array, length: Array, rest_length: Array,
                resting: bool, check_pose: bool) -> PoseStats:
        ratio = length / np.maximum(rest_length, 1e-6)
        shred = (ratio > SHRED_RATIO) & (length - rest_length > SHRED_GROWTH)
        if shred.mean() > stats.shred_frac:
            stats = replace(stats, shred_frac=float(shred.mean()), shred_frame=frame,
                            shred_max=float(ratio[shred].max()))
        shear, dip = self.muzzle_shear(c), self.table_dip(c)
        if shear > stats.muzzle_shear:
            stats = replace(stats, muzzle_shear=shear, muzzle_shear_frame=frame)
        if dip > stats.table_dip:
            stats = replace(stats, table_dip=dip, table_dip_frame=frame)
        if not check_pose:
            return stats
        stats = replace(stats, pose_checks=stats.pose_checks + 1)
        trunk = BVHTree.FromPolygons(c.tolist(), self.trunk.tolist())
        for idx in self.hands.values():
            if len(idx):
                inside = self.inside(c, c[sample(idx, HAND_SAMPLES)], trunk)
                if inside > stats.hand_inside:
                    stats = replace(stats, hand_inside=inside, hand_inside_frame=frame)
        pitch = self.face_pitch()
        if pitch > stats.face_pitch:
            stats = replace(stats, face_pitch=pitch, face_pitch_frame=frame)
        visible = self.face_visible(c) / self.visible_rest
        if visible < stats.face_visible:
            stats = replace(stats, face_visible=visible, face_visible_frame=frame)
        if resting and not stats.hands_off_table:
            stats = replace(stats, hands_off_table=self.hands_problem(c))
        return stats


def uv_edges(me: bpy.types.Mesh, co: Array) -> tuple[Array, Array, Array, Array]:
    """Aristas (código, longitud, punto medio, vértice) identificadas por sus UV: sobreviven a la exportación, que cambia el orden de los vértices."""
    n = len(me.loops)
    uv = np.empty(n * 2)
    me.uv_layers[0].data.foreach_get("uv", uv)
    q = np.round(uv.reshape(-1, 2) * 1e5).astype(np.int64)
    key = q[:, 0] * 10_000_019 + q[:, 1]
    vert = np.empty(n, np.int64)
    me.loops.foreach_get("vertex_index", vert)
    tri = np.arange(n).reshape(-1, 3)
    i, j = np.concatenate([tri[:, [0, 1]], tri[:, [1, 2]], tri[:, [2, 0]]]).T
    lo, hi = np.minimum(key[i], key[j]), np.maximum(key[i], key[j])
    code = lo * 1_000_003 + hi                 # el desbordamiento de int64 es un hash válido
    length = np.linalg.norm(co[vert[i]] - co[vert[j]], axis=1)
    code, first = np.unique(code, return_index=True)
    return code, length[first], (co[vert[i[first]]] + co[vert[j[first]]]) / 2, vert[i[first]]


def compare_with_source(body: Humanoid, me: bpy.types.Mesh, rest: Array,
                        fbx: str) -> tuple[dict[str, float], list[str]]:
    """Compara el reposo del rig con la figura original: un horneado roto no se ve midiendo contra sí mismo.

    Deja en `body.front` hacia dónde mira la cara en el reposo, para que `face_pitch` sea absoluto.
    """
    glb_code, glb_len, glb_mid, glb_vert = uv_edges(me, rest)
    before = set(bpy.data.objects)
    bpy.ops.import_scene.fbx(filepath=fbx)
    added = [o for o in bpy.data.objects if o not in before]
    src = next(o for o in added if o.type == "MESH")
    co = np.empty(len(src.data.vertices) * 3)
    src.data.vertices.foreach_get("co", co)
    m = np.array(src.matrix_world)
    co = co.reshape(-1, 3) @ m[:3, :3].T + m[:3, 3]
    src_code, src_len, where, _ = uv_edges(src.data, co)
    for o in added:
        bpy.data.objects.remove(o)
    common, gi, si = np.intersect1d(glb_code, src_code, return_indices=True)
    matched = len(common) / len(src_code)
    ratio = glb_len[gi] / np.maximum(src_len[si], 1e-6)
    shred = (ratio > SHRED_RATIO) & (glb_len[gi] - src_len[si] > SHRED_GROWTH)
    # Brazos en la figura de pie: lejos del eje y por encima de medio muslo.
    in_arm = (np.abs(where[si][:, 0]) > .20) & (where[si][:, 2] > .33) & (where[si][:, 2] < .80)
    head = body.is_head[glb_vert[gi]]
    body.front = Vector(best_rotation(where[si][head], glb_mid[gi][head]) @ np.array((0.0, -1.0, 0.0)))
    stats = dict(face_pitch=round(pitch_of(body.front), 1), matched=round(matched, 3), shred_frac=round(float(shred.mean()), 5),
                 arm_shred_frac=round(float(shred[in_arm].mean()), 5), shred_max=round(float(ratio.max()), 1),
                 p99=round(float(np.percentile(ratio, 99)), 2))
    fails = []
    if matched < .9:
        fails.append(f"solo casa el {matched * 100:.0f}% de las aristas con el FBX")
    if stats["face_pitch"] > FACE_PITCH_FAIL:
        fails.append(f"cara agachada {stats['face_pitch']:.0f}° ya en el reposo")
    if stats["shred_frac"] > BASE_SHRED_FRACTION_FAIL:
        fails.append(f"reposo dañado: {stats['shred_frac'] * 100:.2f}% de aristas en tiras respecto al FBX")
    if stats["arm_shred_frac"] > BASE_ARM_SHRED_FRACTION_FAIL:
        fails.append(f"brazos en tiras ya en reposo: {stats['arm_shred_frac'] * 100:.2f}% respecto al FBX")
    return stats, fails
