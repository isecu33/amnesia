"""Reduce los bustos de `portrait_render.py` a pixel art con la paleta del juego (D-076).

Uso (desde la raíz del repo; necesita Pillow y numpy):
  python tools/portraits/portrait_pixelate.py <dir_renders> [--check]

Escribe `packages/client/src/scene/portrait-data.ts` (lo que carga el juego) y
`tools/portraits/retratos.png` (hoja de revisión). Con `--check` no escribe: falla
si lo versionado no coincide. Mismo render, mismos ficheros.
"""
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageFilter

ROOT = Path(__file__).resolve().parents[2]
OUT_TS = ROOT / "packages/client/src/scene/portrait-data.ts"
OUT_SHEET = ROOT / "tools/portraits/retratos.png"

SIZES = (32, 48, 64)
ANIMALS = {
    "owl": "buho",
    "fox": "zorro",
    "bear": "oso",
    "deer": "ciervo",
    "snake": "serpiente",
    "crow": "cuervo",
}

# Colores que ya usa el juego (mapa «noche con velas», especies y marisma): el
# retrato y la escena 3D, que se cuantiza a esa misma paleta, hablan igual.
PALETTE = (
    0x0B0912, 0x1B1725, 0x2A2438, 0x3B3352, 0x4E4A78, 0x6B6AA8, 0xA9B8E8, 0xF2E8D5,
    0x2C1A12, 0x43301C, 0x6E4B2A, 0x8C6239, 0xB98A55, 0xE8D4A8, 0xFFB35C, 0xD8682A,
    0x8E3A1A, 0x1D4A48, 0x12301F, 0x225A32, 0x3F8F4F, 0x5B3B2A, 0x7D5642, 0xBDAE9D,
    0x8D8F94, 0x5F6B66, 0x3B4A2A, 0x5A6E3A, 0x8A9A4A, 0x7A8A7C, 0xA9B8A4, 0x2B4A6E,
    0x4A78A0, 0xF6E7D0,
)
KEYS = "0123456789abcdefghijklmnopqrstuvwxyz"
EMPTY = "."

# Revelado por animal: (ganancia, gamma, saturación). Las texturas tienen exposiciones
# muy distintas y sobre el fondo oscuro de los menús todos deben pesar lo mismo.
GRADE = {
    "owl": (1.35, 0.95, 1.5),
    "fox": (1.12, 1.15, 1.35),
    "bear": (1.12, 1.45, 1.35),
    "deer": (1.35, 0.80, 1.35),
    "snake": (1.25, 1.1, 1.6),
    "crow": (1.40, 0.90, 1.25),
}
ALPHA_CUT = 0.5

# Subpaleta por animal: evita que los tonos medios salten de matiz píxel a píxel.
INK, NIGHT = 0x0B0912, 0x1B1725
SUBPALETTE = {
    "owl": (INK, NIGHT, 0x2C1A12, 0x43301C, 0x5B3B2A, 0x6E4B2A, 0x7D5642, 0x5F6B66, 0x8D8F94,
            0xBDAE9D, 0xF2E8D5, 0x12301F, 0x225A32, 0x3B4A2A),
    "fox": (INK, 0x2C1A12, 0x43301C, 0x5B3B2A, 0x7D5642, 0x8E3A1A, 0xD8682A, 0xFFB35C, 0xE8D4A8,
            0xF6E7D0, 0xBDAE9D, 0x8D8F94, 0x5F6B66),
    "bear": (INK, 0x2C1A12, 0x43301C, 0x5B3B2A, 0x6E4B2A, 0x7D5642, 0x8C6239, 0xB98A55, 0xBDAE9D,
             0xE8D4A8, 0x8D8F94),
    "deer": (INK, 0x2C1A12, 0x43301C, 0x6E4B2A, 0x7D5642, 0x8C6239, 0xB98A55, 0xBDAE9D, 0xE8D4A8,
             0xF2E8D5, 0x12301F, 0x3B4A2A, 0x5A6E3A, 0x8A9A4A),
    "snake": (INK, NIGHT, 0x12301F, 0x43301C, 0x3B4A2A, 0x5F6B66, 0x5A6E3A, 0x7A8A7C, 0x8A9A4A,
              0xA9B8A4, 0xE8D4A8, 0xF2E8D5),
    "crow": (INK, NIGHT, 0x2A2438, 0x3B3352, 0x4E4A78, 0x2B4A6E, 0x4A78A0, 0x5F6B66, 0x8D8F94,
             0xBDAE9D, 0xF2E8D5, 0x43301C, 0x8C6239),
}

# Ojos en la rejilla de 64: (x0, y0, x1, y1), extremos incluidos. Son lo primero que se pierde
# al reducir, así que se retocan (`EYE_FILL`) y marcan la zona del parpadeo.
EYES = {
    "owl": ((9, 20, 15, 28), (26, 20, 35, 28)),
    "fox": ((14, 30, 20, 35), (29, 30, 40, 35)),
    "bear": ((14, 25, 17, 28), (28, 25, 32, 28)),
    "deer": ((17, 41, 18, 44), (29, 41, 32, 43)),
    "snake": ((8, 23, 9, 25), (28, 24, 31, 28)),
    "crow": ((11, 13, 13, 19), (32, 15, 36, 21)),
}
# Relleno, detalle y si el detalle es pupila (centro) o brillo (arriba a la izquierda).
EYE_FILL = {
    "owl": (None, 0xF2E8D5, "brillo"),
    "bear": (INK, 0xF2E8D5, "brillo"),
    "deer": (INK, 0xF2E8D5, "brillo"),
    "snake": (0xF2E8D5, INK, "pupila"),
}
SHARPEN = ImageFilter.UnsharpMask(radius=10, percent=110, threshold=0)


def oklab(rgb: np.ndarray) -> np.ndarray:
    """sRGB 0..1 → Oklab: distancias de color cercanas a las que se perciben."""
    lin = np.where(rgb <= 0.04045, rgb / 12.92, ((rgb + 0.055) / 1.055) ** 2.4)
    lms = lin @ np.array(
        [[0.4122214708, 0.2119034982, 0.0883024619],
         [0.5363325363, 0.6806995451, 0.2817188376],
         [0.0514459929, 0.1073969566, 0.6299787005]]
    )
    return np.cbrt(lms) @ np.array(
        [[0.2104542553, 1.9779984951, 0.0259040371],
         [0.7936177850, -2.4285922050, 0.7827717662],
         [-0.0040720468, 0.4505937099, -0.8086757660]]
    )


PALETTE_RGB = np.array([[(c >> s & 255) / 255 for s in (16, 8, 0)] for c in PALETTE])
PALETTE_LAB = oklab(PALETTE_RGB)


def grade(rgb: np.ndarray, species: str) -> np.ndarray:
    gain, gamma, sat = GRADE[species]
    out = np.clip(rgb * gain, 0, 1) ** gamma
    luma = (out @ np.array([0.2126, 0.7152, 0.0722]))[..., None]
    return np.clip(luma + (out - luma) * sat, 0, 1)


def block_mean(a: np.ndarray, size: int) -> np.ndarray:
    k = a.shape[0] // size
    return a.reshape(size, k, size, k, -1).mean(axis=(1, 3))


def eye_boxes(species: str, size: int) -> list[tuple[int, int, int, int]]:
    """Cajas de los ojos en la rejilla de `size`, nunca menores de un píxel."""
    k = size / 64
    boxes = []
    for x0, y0, x1, y1 in EYES[species]:
        left, top = round(x0 * k), round(y0 * k)
        boxes.append((left, top, max(left, round((x1 + 1) * k) - 1), max(top, round((y1 + 1) * k) - 1)))
    return boxes


def retouch_eyes(index: np.ndarray, species: str, size: int) -> np.ndarray:
    if species not in EYE_FILL:
        return index
    fill, detail, kind = EYE_FILL[species]
    out = index.copy()
    for x0, y0, x1, y1 in eye_boxes(species, size):
        if fill is not None:
            out[y0 : y1 + 1, x0 : x1 + 1] = PALETTE.index(fill)
        if x1 - x0 < 1:
            continue  # sin sitio para el detalle
        if kind == "pupila":
            out[y0 : y1 + 1, (x0 + x1) // 2] = PALETTE.index(detail)
        else:
            inset = 1 if x1 - x0 >= 4 else 0
            out[y0 + inset, x0 + inset] = PALETTE.index(detail)
    return out


def pixelate(img: Image.Image, species: str, size: int) -> list[str]:
    """Filas de claves de paleta; `.` = transparente."""
    alpha = np.asarray(img, dtype=float)[..., 3:] / 255
    rgb = np.asarray(img.convert("RGB").filter(SHARPEN), dtype=float) / 255
    cover = block_mean(alpha, size)
    mean = block_mean(rgb * alpha, size) / np.maximum(cover, 1e-6)
    lab = oklab(grade(mean, species))
    allowed = np.array([PALETTE.index(c) for c in SUBPALETTE[species]])
    nearest = ((lab[:, :, None, :] - PALETTE_LAB[allowed]) ** 2).sum(-1).argmin(-1)
    index = retouch_eyes(allowed[nearest], species, size)
    return [
        "".join(KEYS[index[y, x]] if cover[y, x, 0] >= ALPHA_CUT else EMPTY for x in range(size))
        for y in range(size)
    ]


def render_ts(grids: dict[str, dict[int, list[str]]]) -> str:
    lines = [
        "/**",
        " * GENERADO por `tools/portraits/portrait_pixelate.py` (D-076): no editar a mano.",
        " * Una cadena por fila y un carácter por píxel: índice en base 36 de",
        " * `PORTRAIT_PALETTE`; `.` es transparente.",
        " */",
        "import type { SpeciesId } from './species.js';",
        "",
        "// prettier-ignore",
        "export const PORTRAIT_PALETTE: readonly number[] = [",
    ]
    for i in range(0, len(PALETTE), 8):
        lines.append("  " + " ".join(f"0x{c:06x}," for c in PALETTE[i : i + 8]))
    lines += [
        "];",
        "",
        "// prettier-ignore",
        "export const PORTRAIT_ROWS: Record<SpeciesId, Record<32 | 48 | 64, readonly string[]>> = {",
    ]
    for species, by_size in grids.items():
        lines.append(f"  {species}: {{")
        for size, rows in by_size.items():
            lines.append(f"    {size}: [")
            lines += [f"      '{r}'," for r in rows]
            lines.append("    ],")
        lines.append("  },")
    lines += [
        "};",
        "",
        "/** Caja de un ojo: x0, y0, x1, y1, extremos incluidos. */",
        "export type EyeBox = readonly [number, number, number, number];",
        "",
        "// prettier-ignore",
        "export const PORTRAIT_EYES: Record<SpeciesId, Record<32 | 48 | 64, readonly EyeBox[]>> = {",
    ]
    for species in grids:
        boxes = ", ".join(
            f"{n}: [" + ", ".join(str(list(b)) for b in eye_boxes(species, n)) + "]" for n in SIZES
        )
        lines.append(f"  {species}: {{ {boxes} }},")
    return "\n".join([*lines, "};", ""])


def render_sheet(grids: dict[str, dict[int, list[str]]]) -> Image.Image:
    sheet = Image.new("RGBA", (sum(SIZES), max(SIZES) * len(grids)))
    for j, by_size in enumerate(grids.values()):
        x0 = 0
        for size, rows in by_size.items():
            for y, row in enumerate(rows):
                for x, key in enumerate(row):
                    if key != EMPTY:
                        c = PALETTE[KEYS.index(key)]
                        sheet.putpixel((x0 + x, j * max(SIZES) + y), (c >> 16, c >> 8 & 255, c & 255, 255))
            x0 += size
    return sheet


def main() -> None:
    args = [a for a in sys.argv[1:] if a != "--check"]
    if len(args) != 1:
        raise SystemExit(__doc__)
    renders = {s: Image.open(Path(args[0]) / f"{a}.png").convert("RGBA") for s, a in ANIMALS.items()}
    grids = {s: {n: pixelate(img, s, n) for n in SIZES} for s, img in renders.items()}
    ts = render_ts(grids)
    sheet = render_sheet(grids)
    if "--check" in sys.argv:
        if OUT_TS.read_text(encoding="utf-8") != ts:
            raise SystemExit(f"{OUT_TS.name} no coincide con los renders")
        if Image.open(OUT_SHEET).convert("RGBA").tobytes() != sheet.tobytes():
            raise SystemExit(f"{OUT_SHEET.name} no coincide con los renders")
        print("OK")
        return
    OUT_TS.write_text(ts, encoding="utf-8", newline="\n")
    sheet.save(OUT_SHEET, optimize=True)
    print(f"{OUT_TS.name}: {len(ts)} bytes")


main()
