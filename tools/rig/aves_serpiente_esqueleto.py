"""Anatomía y poses de búho, cuervo y serpiente (solo numpy; D-075).

Medidas en metros leídas de cada FBX. Marco del personaje: mira a -Y, su derecha (D) es -X.
Los puntos de un brazo se dan como (hacia fuera, hacia delante, arriba) y se reflejan por lado.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

SIDE = {"D": -1.0, "I": 1.0}
Vec = tuple[float, float, float]


def v3(out: float, fwd: float, up: float, s: float = 1.0) -> np.ndarray:
    return np.array([s * out, -fwd, up])


@dataclass(frozen=True)
class Anatomy:
    # (hueso, z de inicio, avance de inicio) de abajo arriba; el último valor es la coronilla
    spine: tuple[tuple[str, float, float], ...]
    top: Vec
    arm: dict[str, Vec]                  # sh, el, wr, kn (nudillos), tip
    grip: Vec                            # donde se sujeta la carta
    thumb: tuple[Vec, Vec] | None
    arm_r: tuple[float, float, float]    # radio del tubo en hombro, brazo y antebrazo
    joint_w: tuple[float, float, float, float]  # semiancho de la transición en hombro, codo, muñeca, nudillos
    hand_x: float                        # a partir de esta |x| todo es mano
    tail: tuple[Vec, Vec] | None = None
    body_x: float = 0.09                 # |x| por debajo de la cual la malla es tronco
    fold: float = 0.016                  # grosor máximo de la lámina de capa o plumas
    gap: float = 0.03                    # separación máxima entre la capa y lo que tapa
    collide: float = 0.008               # holgura capa-tronco
    smooth: int = 16                     # pasadas de suavizado de pesos (plumas sueltas piden más)
    # Asiento (D-078): la figura se construye y se posa en su propio marco (pies en z=0) y al final se
    # agranda y se sube para que los ojos queden a la altura de los demás personajes sentados.
    seat_scale: float = 1.0
    seat_rise: float = 0.0               # m, ya en el marco de la mesa

    def seat(self, points: np.ndarray) -> np.ndarray:
        """Del marco de la figura al de la mesa (el de `rig-preview.ts` y el juego)."""
        return np.asarray(points) * self.seat_scale + np.array([0, 0, self.seat_rise])

    def unseat(self, points: np.ndarray) -> np.ndarray:
        return (np.asarray(points) - np.array([0, 0, self.seat_rise])) / self.seat_scale


ANATOMY: dict[str, Anatomy] = {
    "buho": Anatomy(
        spine=(("cadera", .11, .0), ("columna", .17, .01), ("pecho", .26, .015), ("cuello", .40, .03), ("cabeza", .435, .035)),
        top=(0, .045, .59),
        arm=dict(sh=(.10, .020, .370), el=(.285, .037, .370), wr=(.400, .045, .362), kn=(.465, .050, .355), tip=(.585, .055, .355)),
        grip=(.480, .055, .345), thumb=((.418, .065, .350), (.486, .102, .325)),
        arm_r=(.040, .045, .060), joint_w=(.060, .030, .022, .015), hand_x=.33, smooth=50,
        tail=((0, -.07, .10), (0, -.28, .01)), seat_scale=1.10, seat_rise=.21),
    "cuervo": Anatomy(
        spine=(("cadera", .13, -.04), ("columna", .18, -.02), ("pecho", .26, .01), ("cuello", .37, .02), ("cabeza", .42, .025)),
        top=(0, .03, .51),
        arm=dict(sh=(.075, .020, .352), el=(.180, .030, .360), wr=(.285, .060, .345), kn=(.365, .095, .335), tip=(.530, .200, .350)),
        grip=(.420, .125, .325), thumb=None,
        arm_r=(.022, .024, .030), joint_w=(.035, .040, .035, .040), hand_x=.325, smooth=300,
        tail=((0, -.12, .16), (0, -.28, .03)), body_x=.07, seat_scale=1.15, seat_rise=.21),
    "serpiente": Anatomy(
        spine=(("cadera", .14, .01), ("columna", .28, .01), ("pecho", .46, .0), ("cuello", .66, -.02), ("cabeza", .76, -.01)),
        top=(0, .02, .905),
        arm=dict(sh=(.110, .010, .610), el=(.255, .030, .540), wr=(.402, .103, .447), kn=(.440, .130, .405), tip=(.485, .165, .345)),
        grip=(.450, .150, .385), thumb=((.418, .135, .415), (.440, .180, .375)),
        arm_r=(.045, .055, .080), joint_w=(.035, .035, .010, .012), hand_x=.408,
        body_x=.07),
}


@dataclass(frozen=True)
class Bone:
    name: str
    head: np.ndarray
    tail: np.ndarray
    parent: str | None
    deform: bool = True


def build_bones(a: Anatomy) -> list[Bone]:
    """Huesos en orden padre → hijo. `base` (patas o anillos) no se mueve: el cuerpo pivota sobre ella."""
    z0 = a.spine[0]
    bones = [Bone("raiz", v3(0, z0[2], 0), v3(0, z0[2], z0[1] * .5), None, False),
             Bone("base", v3(0, z0[2], z0[1] * .5), v3(0, z0[2], z0[1] * .95), "raiz")]
    pts = [v3(0, f, z) for _, z, f in a.spine] + [v3(*a.top)]
    parent = "raiz"
    for (name, _, _), h, t in zip(a.spine, pts, pts[1:]):
        bones.append(Bone(name, h, t, parent))
        parent = name
    if a.tail:
        bones.append(Bone("cola", v3(*a.tail[0]), v3(*a.tail[1]), "cadera"))
    for side, s in SIDE.items():
        p = {k: v3(*q, s) for k, q in a.arm.items()}
        grip = v3(*a.grip, s)
        bones += [Bone(f"hombro.{side}", v3(.02, a.arm["sh"][1], a.arm["sh"][2], s), p["sh"], "pecho"),
                  Bone(f"brazo.{side}", p["sh"], p["el"], f"hombro.{side}"),
                  Bone(f"antebrazo.{side}", p["el"], p["wr"], f"brazo.{side}"),
                  Bone(f"mano.{side}", p["wr"], p["kn"], f"antebrazo.{side}"),
                  # El cliente cuelga la carta a medio camino entre la muñeca y el primer hijo de `mano`
                  # (`handPoint`): este hueso auxiliar hace que ese punto sea el agarre real.
                  Bone(f"agarre.{side}", 2 * grip - p["wr"], 2 * grip - p["wr"] + v3(0, .02, 0), f"mano.{side}", False),
                  Bone(f"dedos.{side}", p["kn"], p["tip"], f"mano.{side}")]
        if a.thumb:
            bones.append(Bone(f"pulgar.{side}", v3(*a.thumb[0], s), v3(*a.thumb[1], s), f"mano.{side}"))
    return bones


def rot_between(a: np.ndarray, b: np.ndarray, frac: float = 1.0) -> np.ndarray:
    a, b = a / np.linalg.norm(a), b / np.linalg.norm(b)
    axis = np.cross(a, b)
    n = np.linalg.norm(axis)
    if n < 1e-9:
        return np.eye(3)
    return axis_rot(axis / n, np.arctan2(n, a @ b) * frac)


def axis_rot(axis: np.ndarray, ang: float) -> np.ndarray:
    x, y, z = np.asarray(axis, float) / np.linalg.norm(axis)
    k = np.array([[0, -z, y], [z, 0, -x], [-y, x, 0]])
    return np.eye(3) + np.sin(ang) * k + (1 - np.cos(ang)) * (k @ k)


class Pose:
    """Deltas rígidos (4x4, mundo) de cada hueso respecto al reposo; mover un hueso arrastra a sus hijos."""

    def __init__(self, bones: list[Bone]) -> None:
        self.bones = {b.name: b for b in bones}
        self.order = [b.name for b in bones]
        self.delta = {n: np.eye(4) for n in self.order}
        self.kids: dict[str, list[str]] = {n: [n] for n in self.order}
        for n in self.order:
            p = self.bones[n].parent
            while p:
                self.kids[p].append(n)
                p = self.bones[p].parent

    def point(self, bone: str, p: np.ndarray) -> np.ndarray:
        d = self.delta[bone]
        return d[:3, :3] @ p + d[:3, 3]

    def head(self, n: str) -> np.ndarray:
        return self.point(n, self.bones[n].head)

    def tail(self, n: str) -> np.ndarray:
        return self.point(n, self.bones[n].tail)

    def rotate(self, n: str, r: np.ndarray) -> None:
        h = self.head(n)
        m = np.eye(4)
        m[:3, :3], m[:3, 3] = r, h - r @ h
        for k in self.kids[n]:
            self.delta[k] = m @ self.delta[k]

    def pitch(self, n: str, deg: float) -> None:   # + = hacia delante/abajo
        self.rotate(n, axis_rot(np.array([1., 0, 0]), np.radians(deg)))

    def yaw(self, n: str, deg: float) -> None:     # + = hacia su izquierda
        self.rotate(n, axis_rot(np.array([0, 0, 1.]), np.radians(deg)))

    def roll(self, n: str, deg: float) -> None:
        self.rotate(n, axis_rot(np.array([0, 1., 0]), np.radians(deg)))

    def twist(self, n: str, deg: float) -> None:
        """Giro sobre el propio eje del hueso."""
        self.rotate(n, axis_rot(self.tail(n) - self.head(n), np.radians(deg)))

    def aim(self, n: str, direction: np.ndarray, frac: float = 1.0) -> None:
        self.rotate(n, rot_between(self.tail(n) - self.head(n), direction, frac))

    def reach(self, side: str, wrist: np.ndarray, pole: np.ndarray) -> float:
        """IK de dos huesos hasta `wrist`; devuelve a cuánto (m) se queda de él."""
        up, fo = f"brazo.{side}", f"antebrazo.{side}"
        s = self.head(up)
        l1 = np.linalg.norm(self.tail(up) - s)
        l2 = np.linalg.norm(self.tail(fo) - self.head(fo))
        d = wrist - s
        dist = float(np.linalg.norm(d))
        lim = float(np.clip(dist, abs(l1 - l2) + 1e-3, (l1 + l2) * .995))
        u = d / dist
        perp = pole - u * (pole @ u)
        perp /= np.linalg.norm(perp)
        a = (l1**2 - l2**2 + lim**2) / (2 * lim)
        elbow = s + u * a + perp * np.sqrt(max(l1**2 - a**2, 0))
        self.aim(up, elbow - s)
        self.aim(fo, s + u * lim - elbow)
        return abs(dist - lim)

    def matrices(self, names: list[str]) -> np.ndarray:
        return np.stack([self.delta[n] for n in names])

    def rebind(self) -> list[Bone]:
        """La pose actual pasa a ser el reposo de un esqueleto nuevo."""
        return [Bone(b.name, self.head(b.name), self.tail(b.name), b.parent, b.deform) for b in self.bones.values()]


# --- pesos fijados por anatomía ----------------------------------------------

def smoothstep(t: np.ndarray) -> np.ndarray:
    t = np.clip(t, 0, 1)
    return t * t * (3 - 2 * t)


def chain_weights(s: np.ndarray, joints: list[float], widths: list[float]) -> np.ndarray:
    """Reparto a lo largo de una cadena: len(joints)+1 huesos, transición suave en cada articulación."""
    steps = [smoothstep((s - j + w) / (2 * w)) for j, w in zip(joints, widths)]
    out, left = [], np.ones_like(s)
    for st in steps:
        out.append(left * (1 - st))
        left = left * st
    return np.stack(out + [left], 1)


def project(co: np.ndarray, pts: list[np.ndarray]) -> tuple[np.ndarray, np.ndarray]:
    """Parámetro (longitud de arco) y distancia de cada vértice a una polilínea."""
    best_s, best_d, acc = np.zeros(len(co)), np.full(len(co), 9.0), 0.0
    for i, (a, b) in enumerate(zip(pts, pts[1:])):
        ab, ln = b - a, np.linalg.norm(b - a)
        t = (co - a) @ ab / ln**2
        t = np.clip(t, -np.inf if i == 0 else 0, np.inf if i == len(pts) - 2 else 1)
        d = np.linalg.norm(co - (a + t[:, None] * ab), axis=1)
        best_s, best_d = np.where(d < best_d, acc + t * ln, best_s), np.minimum(d, best_d)
        acc += ln
    return best_s, best_d


def spine_param(co: np.ndarray, a: Anatomy) -> np.ndarray:
    names = [n for n, _, _ in a.spine]
    zs = [z for _, z, _ in a.spine][1:]
    w = [min(.035, (z1 - z0) * .45) for z0, z1 in zip(zs, zs[1:] + [a.top[2]])]
    return chain_weights(co[:, 2], zs, w) if names else np.zeros((len(co), 0))


def seeds(animal: str, a: Anatomy, co: np.ndarray, names: list[str]) -> tuple[np.ndarray, np.ndarray]:
    """Pesos donde la anatomía es inequívoca (y máscara). El resto, capa incluida, se difunde."""
    x, y, z = np.abs(co[:, 0]), co[:, 1], co[:, 2]
    w, fixed = np.zeros((len(co), len(names))), np.zeros(len(co), bool)
    ix = {n: i for i, n in enumerate(names)}

    def put(mask: np.ndarray, cols: list[str], val: np.ndarray) -> None:
        w[mask] = 0
        w[np.ix_(mask, [ix[c] for c in cols])] = val[mask] if val.ndim == 2 else val
        fixed[mask] = True

    one = np.array([1.0])
    spine = [n for n, _, _ in a.spine]
    body = x < a.body_x
    if animal == "buho":   # collar de plumas: es del pecho aunque rodee la cabeza
        r = np.hypot(co[:, 0], y + .04)
        body &= z < .37
        put(body, spine, spine_param(co, a))
        inner = 1 - smoothstep((r - .125) / .065)   # por dentro acompaña al cuello cuando gira la cabeza
        put((z > .385) & (r > .115) & (x < .20), ["pecho", "cuello"], np.stack([1 - inner, inner], 1))
        head = smoothstep((z - .435) / .065)
        put((z > .435) & (r < .10), ["cuello", "cabeza"], np.stack([1 - head, head], 1))
    elif animal == "cuervo":
        put(body, spine, spine_param(co, a))
        put((z > .36) & (y < -.10) & (x < .05), ["cabeza"], one)   # pico
    else:                  # serpiente: faldón y capucha siguen enteros a la columna
        put(body | (z < .46) & (x < .20) | (z > .715) & (x < .15), spine, spine_param(co, a))
    for side, s in SIDE.items():
        pts = [v3(.02, a.arm["sh"][1], a.arm["sh"][2], s)] + [v3(*a.arm[k], s) for k in ("sh", "el", "wr", "kn", "tip")]
        sp, d = project(co, pts)
        joints = list(np.cumsum([np.linalg.norm(q - p) for p, q in zip(pts, pts[1:])])[:4])
        cw = chain_weights(sp, joints, list(a.joint_w))
        cols = [f"{n}.{side}" for n in ("hombro", "brazo", "antebrazo", "mano", "dedos")]
        rad = np.interp(sp, [joints[0], joints[1], joints[2]], a.arm_r)
        here = co[:, 0] * s > a.body_x
        put(here & (z > .12) & ((d < rad) | (x > a.hand_x)) & (sp > joints[0] * .6), cols, cw)
        if a.thumb:
            tp = [v3(*q, s) for q in a.thumb]
            ts, td = project(co, tp)
            put(here & (x > a.hand_x) & (td < .022) & (ts > .012) & (td < d), [f"mano.{side}", f"pulgar.{side}"],
                chain_weights(ts, [.02], [.012]))
    if animal == "serpiente":
        put((z < .10) | (z < .125) & (y > .10), ["base"], one)
    else:
        put((z < (.075 if animal == "buho" else .10)) & (x < .13) & (y < .09), ["base"], one)
        put((y > (.13 if animal == "buho" else .15)) & (z < (.11 if animal == "buho" else .17)), ["cola"], one)
    return w, fixed
