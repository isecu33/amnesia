"""Poses base y clips de búho, cuervo y serpiente (solo numpy; D-075).

Cada clip es un conjunto de curvas de control (inclinación, mirada, agarre, dirección de la mano…)
evaluadas en todos los fotogramas; la IK se resuelve en cada uno. Así la mano describe un arco real,
se queda quieta sobre la carta mientras el cuerpo respira y cada parte lleva su propio retraso.

Contrato con el cliente (30 fps): la carta viaja con la mano entre los fotogramas 24 y 94 de
`coger_carta` (claves 22/42/58/92 en `poses.ts` y `rig-preview.ts`).
"""
from __future__ import annotations

import math

import numpy as np

from aves_serpiente_esqueleto import ANATOMY, SIDE, Bone, Pose, v3

Ctrl = dict[str, float]
CLIP_END = {"reposo": 73, "coger_carta": 106, "mirar_izq": 42, "mirar_der": 42}
BREATH_FRAMES = 72
GRIP_KEYS = (22, 25)        # la mano ya está quieta en la carta cuando el cliente la engancha (24)
RELEASE_KEYS = (91, 95)     # y vuelve a estarlo cuando la suelta (94)


def arm(side: str, grip: tuple, hand: tuple, pole: tuple, plant: float = 0.0, fin: float = 0.0) -> Ctrl:
    """Agarre (dónde queda el punto de sujeción), dirección de la mano y del codo: (fuera, delante, arriba)."""
    keys = ("gx", "gf", "gz", "hx", "hf", "hz", "px", "pf", "pz", "plant", "fin")
    return {f"{k}.{side}": float(x) for k, x in zip(keys, (*grip, *hand, *pole, plant, fin))}


BODY = ("hip", "spine", "chest", "neckp", "headp", "headr", "hipy", "spiney", "chesty", "necky", "heady", "tail")
ZERO: Ctrl = {k: 0.0 for k in BODY}

# rest: pose del bucle · bind: pose horneada (a medio camino entre el reposo y los gestos: reparte el giro)
POSES: dict[str, dict[str, Ctrl]] = {
    "buho": dict(
        bind={**arm("D", (.095, .225, .175), (-.35, .75, -.45), (.6, -.6, -.6)),
              **arm("I", (.090, .220, .185), (-.45, .72, -.40), (.6, -.6, -.6))},
        # alas recogidas delante del vientre, una sobre otra
        rest={**arm("D", (.062, .200, .170), (-.72, .58, -.32), (.6, -.6, -.6)),
              **arm("I", (.055, .215, .198), (-.74, .56, -.30), (.6, -.6, -.6))},
        prep={"hip": -3, "chest": -2, "headp": 10, "tail": 4, **arm("D", (.090, .205, .200), (-.45, .75, -.25), (.6, -.6, -.6))},
        reach={"hip": 13, "spine": 3, "chest": 5, "neckp": 0, "headp": 4, "tail": -4,
               **arm("D", (.100, .245, .068), (.0, .80, -.60), (.7, -.4, .1), 1),
               **arm("I", (.075, .200, .185), (-.60, .60, -.45), (.7, -.6, -.5))},
        lift={"hip": -1, "chest": 0, "headp": 12, "tail": 2, **arm("D", (.085, .240, .305), (-.20, .75, .45), (.7, -.3, -.7), 1, -6)},
        hold={"hip": -2, "chest": -1, "headp": 10, "headr": 5, "heady": -4, "tail": 3,
              **arm("D", (.080, .235, .325), (-.22, .72, .50), (.7, -.3, -.7), 1, -6)}),
    "cuervo": dict(
        bind={**arm("D", (.190, .220, .180), (.05, .75, -.55), (.6, -.3, .7)),
              **arm("I", (.190, .220, .180), (.05, .75, -.55), (.6, -.3, .7))},
        rest={**arm("D", (.205, .100, .130), (.05, .30, -.95), (.6, -.3, .7)),
              **arm("I", (.205, .100, .130), (.05, .30, -.95), (.6, -.3, .7))},
        prep={"hip": -4, "chest": -2, "headp": 6, **arm("D", (.235, .100, .145), (.15, .25, -.95), (.6, -.3, .7))},
        reach={"hip": 15, "spine": 4, "chest": 6, "neckp": 0, "headp": 4, "tail": -10,
               **arm("D", (.115, .250, .096), (-.05, .85, -.48), (.8, -.2, .6), 1),
               **arm("I", (.245, .090, .185), (.20, .20, -.92), (.6, -.3, .7))},
        lift={"hip": -1, "chest": 0, "headp": 12, **arm("D", (.130, .280, .215), (-.22, .87, .0), (.8, -.2, .4), 1)},
        hold={"hip": -2, "chest": -1, "headp": 9, "headr": 9, "heady": -5,
              **arm("D", (.125, .275, .225), (-.24, .86, .02), (.8, -.2, .4), 1)}),
    "serpiente": dict(
        bind={**arm("D", (.130, .335, .505), (-.10, .90, -.33), (.75, -.2, -.6), 1),
              **arm("I", (.130, .335, .505), (-.10, .90, -.33), (.75, -.2, -.6), 1)},
        rest={**arm("D", (.130, .315, .492), (-.30, .88, -.28), (.75, -.2, -.6), 1),
              **arm("I", (.130, .315, .492), (-.30, .88, -.28), (.75, -.2, -.6), 1)},
        prep={"spine": -3, "chest": -2, "headp": 8, **arm("D", (.140, .305, .525), (-.10, .90, -.30), (.75, -.2, -.6), 1)},
        reach={"spine": 7, "chest": 9, "neckp": -2, "headp": 6,
               **arm("D", (.100, .450, .482), (.0, .92, -.32), (.75, -.1, -.5), 1)},
        lift={"spine": -1, "chest": 0, "headp": 8, **arm("D", (.095, .300, .640), (-.20, .75, .55), (.7, -.1, -.7), 1)},
        hold={"spine": -2, "chest": -1, "headp": 6, "headr": 4, "heady": -4,
              **arm("D", (.090, .295, .650), (-.22, .72, .60), (.7, -.1, -.7), 1)}),
}
# Reparto del giro al mirar (grados): las aves giran casi solo la cabeza; la serpiente ondula entera.
LOOK = {"buho": dict(hipy=1, spiney=5, chesty=9, necky=13, heady=14, headr=5),
        "cuervo": dict(hipy=2, spiney=3, chesty=5, necky=14, heady=22, headr=9),
        "serpiente": dict(hipy=4, spiney=7, chesty=9, necky=12, heady=12, headr=3)}
BREATH = {"buho": 1.6, "cuervo": 1.8, "serpiente": 1.4}      # grados de pecho
SWAY = {"buho": .6, "cuervo": .6, "serpiente": 2.0}          # vaivén lateral de la columna
CLAVICLE = {"buho": .18, "cuervo": .22, "serpiente": .18}    # parte del giro del brazo que toma el hombro
# Retraso (fotogramas) de cada parte tras la mirada: seguimiento y solapamiento.
LAG = {"heady": 0, "headp": 0, "headr": 2, "necky": 1, "neckp": 1, "chesty": 3, "chest": 1, "spiney": 4, "spine": 1,
       "hipy": 5, "hip": 1, "tail": 4}


def curve(keys: list[tuple[float, float]], f: float) -> float:
    """Hermite cúbica monótona: ease in/out, sin rebasar las claves."""
    if f <= keys[0][0]:
        return keys[0][1]
    if f >= keys[-1][0]:
        return keys[-1][1]
    i = next(k for k in range(len(keys) - 1) if f <= keys[k + 1][0])
    slopes = [(b[1] - a[1]) / (b[0] - a[0]) for a, b in zip(keys, keys[1:])]

    def tangent(k: int) -> float:
        if k in (0, len(keys) - 1):
            return 0.0
        m0, m1 = slopes[k - 1], slopes[k]
        return 0.0 if m0 * m1 <= 0 else 2 * m0 * m1 / (m0 + m1)

    (x0, y0), (x1, y1) = keys[i], keys[i + 1]
    h = x1 - x0
    t = (f - x0) / h
    return (y0 * (1 + 2 * t) * (1 - t) ** 2 + tangent(i) * h * t * (1 - t) ** 2
            + y1 * t * t * (3 - 2 * t) + tangent(i + 1) * h * t * t * (t - 1))


def clip_keys(animal: str, clip: str) -> list[tuple[int, Ctrl]]:
    p = POSES[animal]
    rest = {**ZERO, **p["rest"]}
    end = CLIP_END[clip]
    if clip == "reposo":
        return [(1, rest), (end, rest)]
    if clip == "coger_carta":
        pose = {k: {**rest, **p[k]} for k in ("prep", "reach", "lift", "hold")}
        return [(1, rest), (8, pose["prep"]), (GRIP_KEYS[0] - 2, pose["reach"]), (GRIP_KEYS[1], pose["reach"]),
                (42, pose["lift"]), (58, pose["hold"]), (74, pose["lift"]),
                (RELEASE_KEYS[0], pose["reach"]), (RELEASE_KEYS[1], pose["reach"]), (end, rest)]
    d = 1 if clip == "mirar_izq" else -1
    look = {k: v * d for k, v in LOOK[animal].items()}
    past = {k: v * 1.08 for k, v in look.items()}
    return [(1, rest), (4, {**rest, "heady": -2.0 * d}), (14, {**rest, **look}), (29, {**rest, **past}), (end, rest)]


def life(animal: str, w: float) -> Ctrl:
    """Respiración y vaivén (grados) en la fase `w` del bucle."""
    b, s = BREATH[animal], SWAY[animal]
    return {"chest": -b * math.sin(w), "headp": .7 * b * math.sin(w - .6), "hipy": s * math.sin(w),
            "heady": 1.5 * math.sin(w), "tail": 1.2 * math.sin(w - .9), "headr": s * math.sin(2 * w)}


def controls(animal: str, clip: str, f: int) -> Ctrl:
    keys = clip_keys(animal, clip)
    end = keys[-1][0]
    out: Ctrl = {}
    for name in keys[0][1]:
        lag = LAG.get(name, 0)
        pts = [(k + (lag if 1 < k < end else 0), c[name]) for k, c in keys]
        pts = [q for i, q in enumerate(pts) if i in (0, len(pts) - 1) or q[0] < end - 1]
        out[name] = curve(pts, f)
    # Vida: respiración y vaivén con periodo exacto en `reposo`. Los demás clips arrancan y acaban en el
    # valor del primer fotograma del bucle (no en 0), para que el fundido no dé un salto.
    w = 2 * math.pi * (f - 1) / BREATH_FRAMES
    env = 1.0 if clip == "reposo" else math.sin(math.pi * (f - 1) / (end - 1)) ** .5 if f < end else 0.0
    start, now = life(animal, 0.0), life(animal, w)
    for name, v0 in start.items():
        out[name] += v0 + env * (now[name] - v0)
    return out


def apply_controls(animal: str, bones: list[Bone], c: Ctrl) -> tuple[Pose, float]:
    """Construye la pose de los controles; devuelve también cuánto se queda corta la IK (m)."""
    a, pose, short = ANATOMY[animal], Pose(bones), 0.0
    for bone, key in (("cadera", "hip"), ("columna", "spine"), ("pecho", "chest"), ("cuello", "neck"), ("cabeza", "head")):
        if c.get(f"{key}y"):
            pose.yaw(bone, c[f"{key}y"])
        p = c.get(f"{key}p", 0.0) if key in ("neck", "head") else c.get(key, 0.0)
        if p:
            pose.pitch(bone, p)
    if c.get("headr"):
        pose.roll("cabeza", c["headr"])
    if a.tail and c.get("tail"):
        pose.pitch("cola", c["tail"])
    reach_len = float(np.linalg.norm(np.subtract(a.grip, a.arm["wr"])))
    for side, s in SIDE.items():
        g, h, pole = (v3(*(c[f"{k}{ax}.{side}"] for ax in axes), s)
                      for k, axes in (("g", "xfz"), ("h", "xfz"), ("p", "xfz")))
        plant, body = c[f"plant.{side}"], pose.delta["pecho"]
        r = body[:3, :3]
        g = plant * g + (1 - plant) * (r @ g + body[:3, 3])
        h = plant * h + (1 - plant) * (r @ h)
        h = h / np.linalg.norm(h)
        wrist = g - h * reach_len
        pose.aim(f"hombro.{side}", wrist - pose.head(f"hombro.{side}"), CLAVICLE[animal])
        short = max(short, pose.reach(side, wrist, pole))
        pose.aim(f"mano.{side}", h)
        if c[f"fin.{side}"]:
            pose.pitch(f"dedos.{side}", c[f"fin.{side}"])
    return pose, short


def bind_controls(animal: str) -> Ctrl:
    return {**ZERO, **POSES[animal]["bind"]}
