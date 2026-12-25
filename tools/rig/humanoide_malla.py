"""Álgebra de malla para `rig_humanoide.py` (solo numpy: el Python de Blender no trae scipy).

- `Graph`: aristas de la malla con distancia geodésica y difusión (interpolación armónica).
- `arap`: deformación «lo más rígida posible» para hornear la pose sentada sin estirar la malla.
"""
from __future__ import annotations

import heapq

import numpy as np

Array = np.ndarray


def smoothstep(lo: float, hi: float, x: Array) -> Array:
    """0 en `lo`, 1 en `hi` (si lo > hi, al revés), con derivada nula en ambos extremos."""
    t = np.clip((x - lo) / (hi - lo), 0.0, 1.0)
    return t * t * (3 - 2 * t)


class Graph:
    """Grafo de aristas de la malla (cada arista aparece en los dos sentidos)."""

    def __init__(self, co: Array, edges: Array) -> None:
        self.n = len(co)
        self.src = np.concatenate([edges[:, 0], edges[:, 1]])
        self.dst = np.concatenate([edges[:, 1], edges[:, 0]])
        self.length = np.linalg.norm(co[self.src] - co[self.dst], axis=1)
        self.degree = np.bincount(self.src, minlength=self.n).astype(float).clip(1)

    def gather(self, values: Array, weight: Array | None = None) -> Array:
        """Suma en cada vértice los valores que llegan por sus aristas (`values` ya indexado por arista)."""
        v = values if weight is None else values * (weight if values.ndim == 1 else weight[:, None])
        if v.ndim == 1:
            return np.bincount(self.src, v, self.n)
        return np.stack([np.bincount(self.src, v[:, k], self.n) for k in range(v.shape[1])], 1)

    def geodesic(self, seed: int) -> Array:
        """Distancia por la superficie desde `seed` (Dijkstra): separa un brazo del torso aunque se toquen en el espacio."""
        order = np.argsort(self.src, kind="stable")
        dst, length = self.dst[order].tolist(), self.length[order].tolist()
        start = np.searchsorted(self.src[order], np.arange(self.n + 1)).tolist()
        dist = [float("inf")] * self.n
        dist[seed] = 0.0
        heap = [(0.0, seed)]
        while heap:
            d, i = heapq.heappop(heap)
            if d > dist[i]:
                continue
            for k in range(start[i], start[i + 1]):
                nd = d + length[k]
                if nd < dist[dst[k]]:
                    dist[dst[k]] = nd
                    heapq.heappush(heap, (nd, dst[k]))
        return np.array(dist)

    def diffuse(self, value: Array, fixed: Array, iterations: int) -> Array:
        """Interpolación armónica: los vértices `fixed` mandan; el resto promedia a sus vecinos."""
        w = 1.0 / np.maximum(self.length, 1e-3)
        total = self.gather(w)
        out = value.astype(float).copy()
        for _ in range(iterations):
            out = np.where(fixed, value, self.gather(out[self.dst], w) / total)
        return out

    def smooth(self, weights: Array, iterations: int) -> Array:
        """Suavizado laplaciano de una matriz vértice × hueso."""
        out = weights
        for _ in range(iterations):
            out = 0.5 * out + 0.5 * self.gather(out[self.dst]) / self.degree[:, None]
        return out


def limit_influences(weights: Array, count: int, floor: float = 0.01) -> Array:
    """Deja las `count` mayores influencias por vértice y normaliza (glTF y three.js admiten 4)."""
    out = weights.copy()
    np.put_along_axis(out, np.argsort(-out, axis=1)[:, count:], 0.0, axis=1)
    out[out < floor] = 0.0
    return out / out.sum(1, keepdims=True)


def cotan_weights(co: Array, tris: Array, graph: Graph) -> Array:
    """Pesos cotangente por arista dirigida, acotados para que las astillas no dominen."""
    n = graph.n
    keys, vals = [], []
    for a, b, c in ((0, 1, 2), (1, 2, 0), (2, 0, 1)):
        u, v = co[tris[:, a]] - co[tris[:, c]], co[tris[:, b]] - co[tris[:, c]]
        cot = (u * v).sum(1) / np.linalg.norm(np.cross(u, v), axis=1).clip(1e-9)
        lo, hi = np.minimum(tris[:, a], tris[:, b]), np.maximum(tris[:, a], tris[:, b])
        keys.append(lo.astype(np.int64) * n + hi)
        vals.append(cot * 0.5)
    key, inverse = np.unique(np.concatenate(keys), return_inverse=True)
    total = np.bincount(inverse, np.concatenate(vals))
    edge_key = np.minimum(graph.src, graph.dst).astype(np.int64) * n + np.maximum(graph.src, graph.dst)
    return total[np.searchsorted(key, edge_key)].clip(0.15, 4.0)


def arap(rest: Array, start: Array, target: Array, stiffness: Array, graph: Graph, tris: Array,
         iterations: int = 60, cg_steps: int = 30) -> Array:
    """Deforma `rest` hacia `target` (fuerza `stiffness` por vértice) manteniendo cada anillo rígido.

    Alterna la rotación óptima por vértice (SVD) y un sistema lineal resuelto por gradiente conjugado.
    """
    w = cotan_weights(rest, tris, graph)
    diag = graph.gather(w) + stiffness
    e0 = rest[graph.src] - rest[graph.dst]

    def apply(x: Array) -> Array:
        return diag[:, None] * x - graph.gather(x[graph.dst], w)

    p = start.copy()
    for _ in range(iterations):
        e1 = p[graph.src] - p[graph.dst]
        cov = np.stack([graph.gather(e0 * e1[:, [k]], w) for k in range(3)], 1)   # filas: destino; columnas: reposo
        u, _s, vt = np.linalg.svd(cov)
        flip = np.linalg.det(u @ vt) < 0
        u[flip, :, 2] *= -1
        rot = u @ vt
        mean_rot = 0.5 * (rot[graph.src] + rot[graph.dst])
        rhs = graph.gather(np.einsum("eij,ej->ei", mean_rot, e0), w) + stiffness[:, None] * target
        r = rhs - apply(p)
        z = r / diag[:, None]
        d = z.copy()
        rz = (r * z).sum(0)
        for _step in range(cg_steps):
            q = apply(d)
            alpha = rz / (d * q).sum(0).clip(1e-20)
            p = p + alpha * d
            r = r - alpha * q
            z = r / diag[:, None]
            rz_new = (r * z).sum(0)
            d = z + (rz_new / rz.clip(1e-20)) * d
            rz = rz_new
    return p
