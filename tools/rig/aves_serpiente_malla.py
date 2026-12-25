"""Geometría de los rigs de búho, cuervo y serpiente (solo numpy): pesos y pose base (D-075).

Las tres mallas son UNA superficie cerrada en la que la capa está fundida con el brazo o el ala.
Por eso no sirve repartir pesos por distancia en línea recta (la capa sigue a lo que tiene cerca
en el espacio, no a lo que está cosida):
  - `harmonic_weights`: pesos fijados donde la anatomía es clara (tubo del brazo, torso) y
    difundidos por la superficie en el resto (ecuación de Laplace): la capa interpola sola.
  - `layer_links`: une las dos caras de una lámina fina, y la capa con lo que tapa.
  - `arap`: lleva la malla de la T a la pose base conservando la forma local (as-rigid-as-possible),
    con colisión de la capa contra el cuerpo. El skinning lineal solo hace giros pequeños desde ahí.
"""
from __future__ import annotations

import numpy as np

COT_MIN, COT_MAX = 0.05, 4.0   # cotangentes acotadas: las astillas desestabilizan el sistema
MAX_INFLUENCES = 4             # límite de glTF y three.js
MIN_WEIGHT = 0.01


class Graph:
    """Laplaciano disperso simétrico (i, j, peso) con producto matriz-vector vectorizado."""

    def __init__(self, n: int, pairs: np.ndarray, w: np.ndarray) -> None:
        i = np.concatenate([pairs[:, 0], pairs[:, 1]])
        order = np.argsort(i, kind="stable")
        self.n = n
        self.row = i[order]
        self.col = np.concatenate([pairs[:, 1], pairs[:, 0]])[order]
        self.w = np.concatenate([w, w])[order]
        if len(np.unique(self.row)) != n:   # reduceat daría sumas ajenas sin avisar
            raise ValueError("hay vértices sin aristas: la malla no es una única superficie")
        self.start = np.searchsorted(self.row, np.arange(n))
        self.deg = np.add.reduceat(self.w, self.start)

    def gather(self, values: np.ndarray) -> np.ndarray:
        """Suma por fila de valores definidos en cada semiarista."""
        return np.add.reduceat(values, self.start, axis=0)

    def neighbours(self, x: np.ndarray) -> np.ndarray:
        return self.gather(np.take(x, self.col, axis=0) * self.w[:, None])


def solve(g: Graph, diag: np.ndarray, rhs: np.ndarray, x: np.ndarray, iters: int, tol: float = 1e-6) -> np.ndarray:
    """(L + diag) x = rhs por gradiente conjugado con precondicionador de Jacobi (columnas a la vez)."""
    d = (g.deg + diag)[:, None]
    r = rhs - (d * x - g.neighbours(x))
    z = r / d
    p, rz = z.copy(), (r * z).sum(0)
    stop = tol**2 * np.maximum((rhs * rhs / d).sum(0), 1e-12)
    for _ in range(iters):
        ap = d * p - g.neighbours(p)
        a = rz / np.maximum((p * ap).sum(0), 1e-30)
        x = x + a * p
        r = r - a * ap
        z = r / d
        new = (r * z).sum(0)
        if (new < stop).all():
            break
        p = z + p * (new / np.maximum(rz, 1e-30))
        rz = new
    return x


def vertex_normals(co: np.ndarray, tri: np.ndarray) -> np.ndarray:
    fn = np.cross(co[tri[:, 1]] - co[tri[:, 0]], co[tri[:, 2]] - co[tri[:, 0]])
    n = np.zeros_like(co)
    for k in range(3):
        np.add.at(n, tri[:, k], fn)
    return n / (np.linalg.norm(n, axis=1, keepdims=True) + 1e-12)


def cot_edges(co: np.ndarray, tri: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Aristas únicas y peso cotangente (acotado)."""
    pairs, vals = [], []
    for k in range(3):
        a, b, c = tri[:, k], tri[:, (k + 1) % 3], tri[:, (k + 2) % 3]
        u, v = co[a] - co[c], co[b] - co[c]
        cot = (u * v).sum(1) / (np.linalg.norm(np.cross(u, v), axis=1) + 1e-12)
        pairs.append(np.sort(np.stack([a, b], 1), axis=1))
        vals.append(cot * 0.5)
    uniq, inv = np.unique(np.concatenate(pairs), axis=0, return_inverse=True)
    w = np.bincount(inv.ravel(), np.concatenate(vals), minlength=len(uniq))
    return uniq, np.clip(w, COT_MIN, COT_MAX)


def layer_links(co: np.ndarray, nrm: np.ndarray, kd, thick: float, gap: float) -> tuple[np.ndarray, np.ndarray]:
    """Pares de vértices enfrentados: a través del material (las dos caras de una lámina) y a través
    del aire (la capa y las plumas o el brazo que tapa). Sin ellos las capas se cruzan al plegar."""
    solid, air = [], []
    for i, p in enumerate(co):
        j = np.array([q[1] for q in kd.find_range(p, max(thick, gap))])
        rel = co[j] - p
        d = np.linalg.norm(rel, axis=1)
        facing = nrm[j] @ nrm[i] < -0.5
        side = rel @ nrm[i]
        for mask, out in ((facing & (d < thick) & (side < -0.5 * d), solid), (facing & (d < gap) & (side > 0.7 * d), air)):
            if mask.any():
                k = j[mask][d[mask].argmin()]
                out.append((min(i, k), max(i, k)))
    return tuple(np.unique(np.array(x, np.int64).reshape(-1, 2), axis=0) for x in (solid, air))


def harmonic_weights(g: Graph, surface: Graph, seeds: np.ndarray, fixed: np.ndarray, smooth: int) -> np.ndarray:
    """Difunde por la superficie los pesos `seeds` de los vértices `fixed`; ≤ 4 influencias, suma 1."""
    n, k = seeds.shape
    pin = np.where(fixed, 1e4, 1e-7)
    x0 = np.where(fixed[:, None], seeds, 1.0 / k)
    w = solve(g, pin, pin[:, None] * x0, x0, 500, 1e-4)
    for _ in range(smooth):   # quita el quiebro en el borde de la zona fijada
        w = 0.5 * w + 0.5 * surface.neighbours(w) / surface.deg[:, None]
    return limit_influences(w)


def limit_influences(w: np.ndarray) -> np.ndarray:
    """≤ 4 influencias sin saltos: se resta la 5.ª mayor en vez de cortarla (cortar hace que dos
    vértices vecinos se queden con huesos distintos y la malla se rasgue entre ellos)."""
    w = np.clip(w, 0, None)
    fifth = np.sort(w, axis=1)[:, -MAX_INFLUENCES - 1][:, None]
    w = np.clip(w - np.maximum(fifth, MIN_WEIGHT), 0, None)
    return w / w.sum(1, keepdims=True)


def skin(co: np.ndarray, w: np.ndarray, mats: np.ndarray) -> np.ndarray:
    """Skinning lineal: `mats` (huesos, 4, 4) son deltas respecto al reposo."""
    h = np.concatenate([co, np.ones((len(co), 1))], 1)
    return np.einsum("vb,bij,vj->vi", w, mats[:, :3], h, optimize=True)


def fit_rotations(g: Graph, rest_e: np.ndarray, x: np.ndarray, prev: np.ndarray, bend: float) -> np.ndarray:
    """Mejor rotación por vértice; `bend` (m²) la acerca a la de sus vecinos (SR-ARAP: resiste el doblez)."""
    cur = x[g.row] - x[g.col]
    s = g.gather((g.w[:, None] * rest_e)[:, :, None] * cur[:, None, :])
    s += bend * g.gather(g.w[:, None, None] * np.take(prev, g.col, axis=0).transpose(0, 2, 1))
    u, _, vt = np.linalg.svd(s)
    det = np.linalg.det(np.einsum("nji,nkj->nik", vt, u))
    vt[:, 2] *= np.sign(det)[:, None]
    return np.einsum("nji,nkj->nik", vt, u)


def arap(g: Graph, rest: np.ndarray, x: np.ndarray, rot: np.ndarray, pin: np.ndarray, target: np.ndarray,
         iters: int, bend: float, collide=None) -> tuple[np.ndarray, np.ndarray]:
    """As-rigid-as-possible con anclajes blandos (`pin` por vértice), rigidez a flexión y colisión opcional.

    Sin flexión la tela se arruga como papel: `bend` hace que el pliegue sea amplio.
    `collide(x)` devuelve (peso, destino) por vértice; se consulta cada 4 iteraciones.
    Devuelve posiciones y rotación local por vértice (para girar las normales).
    """
    e = rest[g.row] - rest[g.col]
    cw, ct = np.zeros(len(x)), np.zeros_like(x)
    for it in range(iters):
        if collide is not None and it % 4 == 0:
            cw, ct = collide(x)
        rot = fit_rotations(g, e, x, rot, bend)
        r2 = 0.5 * (np.take(rot, g.row, axis=0) + np.take(rot, g.col, axis=0))
        b = g.gather(g.w[:, None] * np.einsum("eij,ej->ei", r2, e))
        x = solve(g, pin + cw, b + pin[:, None] * target + cw[:, None] * ct, x, 12, 1e-5)   # inexacto: arranca de la solución anterior
    return x, fit_rotations(g, e, x, rot, bend)


def push_out(kd, body: np.ndarray, body_n: np.ndarray, free: np.ndarray, margin: float, weight: float, n: int):
    """Colisión: un vértice libre no puede quedar a menos de `margin` por fuera del cuerpo."""
    def fn(x: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        w, t = np.zeros(n), np.zeros((n, 3))
        for i in free:
            _, j, d = kd.find(x[i])
            depth = (x[i] - body[j]) @ body_n[j]
            if depth < margin and d < 0.08:
                w[i] = weight
                t[i] = x[i] + body_n[j] * (margin - depth)
        return w, t
    return fn
