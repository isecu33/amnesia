/**
 * Retratos pixel de los animales totémicos y logo del juego (pantallas de inicio y
 * sala). Los retratos son bustos de los modelos 3D reducidos a la paleta del juego
 * (D-076): los datos viven en `portrait-data.ts`, dentro del bundle, así que se pintan
 * en el mismo fotograma en que aparecen. La cuadrícula es pura (testeable sin canvas);
 * `drawPortrait` solo la pinta.
 */
import { PORTRAIT_EYES, PORTRAIT_PALETTE, PORTRAIT_ROWS } from './portrait-data.js';
import type { SpeciesId } from './species.js';
import { hex } from './pixel.js';

/** Rejillas nativas: cada tamaño de pantalla usa una que lo divide exacto. */
export const PORTRAIT_SIZES = [32, 48, 64] as const;
export type PortraitSize = (typeof PORTRAIT_SIZES)[number];
/** Texto del logo; la Ó lleva acento. */
export const LOGO_TEXT = 'TÓTEM';

type Cell = number | null;
export type PortraitGrid = Cell[][];

/** Índices de paleta en base 36 (ver `portrait-data.ts`). */
const KEY_RADIX = 36;
/** Color del párpado cerrado: el tono más oscuro de la paleta. */
const LID = PORTRAIT_PALETTE[0] ?? 0;

export function portraitGrid(id: SpeciesId, size: PortraitSize): PortraitGrid {
  return PORTRAIT_ROWS[id][size].map((row) =>
    [...row].map((key) => PORTRAIT_PALETTE[Number.parseInt(key, KEY_RADIX)] ?? null),
  );
}

/**
 * Parpadeo: cada ojo toma el color de la piel que tiene encima y se cierra en una
 * línea de párpado en su última fila. Devuelve una cuadrícula nueva.
 */
export function blinkGrid(id: SpeciesId, size: PortraitSize): PortraitGrid {
  const open = portraitGrid(id, size);
  return open.map((row, y) =>
    row.map((cell, x) => {
      const eye = PORTRAIT_EYES[id][size].find(
        ([x0, y0, x1, y1]) => x >= x0 && x <= x1 && y >= y0 && y <= y1,
      );
      if (!eye || cell === null) return cell;
      return y === eye[3] ? LID : (open[eye[1] - 1]?.[x] ?? cell);
    }),
  );
}

/** Pinta un retrato en un canvas ya dimensionado a `size`². */
export function drawPortrait(
  c: CanvasRenderingContext2D,
  id: SpeciesId,
  size: PortraitSize,
  opts: { blink?: boolean } = {},
): void {
  c.imageSmoothingEnabled = false;
  c.clearRect(0, 0, size, size);
  (opts.blink ? blinkGrid(id, size) : portraitGrid(id, size)).forEach((row, y) =>
    row.forEach((cell, x) => {
      if (cell === null) return;
      c.fillStyle = hex(cell);
      c.fillRect(x, y, 1, 1);
    }),
  );
}

// --- logo --------------------------------------------------------------------

const GLYPHS: Record<string, string[]> = {
  T: ['#####', '..#..', '..#..', '..#..', '..#..', '..#..', '..#..'],
  O: ['.###.', '#...#', '#...#', '#...#', '#...#', '#...#', '.###.'],
  E: ['#####', '#....', '#....', '####.', '#....', '#....', '#####'],
  M: ['#...#', '##.##', '#.#.#', '#.#.#', '#...#', '#...#', '#...#'],
};
const ACCENT = ['...#.', '..#..'];
const GLYPH_W = 5;

export interface LogoBitmap {
  width: number;
  height: number;
  /** filas de `#` (pintado) y `.` (vacío) */
  rows: string[];
}

export function logoBitmap(): LogoBitmap {
  const letters = [...LOGO_TEXT.normalize('NFD')].filter((ch) => ch !== '́');
  const accented = new Set<number>();
  const base = [...LOGO_TEXT.normalize('NFD')];
  let idx = -1;
  for (const ch of base) {
    if (ch === '́') accented.add(idx);
    else idx++;
  }
  const height = ACCENT.length + 7;
  const rows: string[] = Array.from({ length: height }, () => '');
  letters.forEach((ch, i) => {
    const glyph = GLYPHS[ch] ?? GLYPHS['T']!;
    for (let y = 0; y < height; y++) {
      const accentRow = y < ACCENT.length ? ACCENT[y] : undefined;
      const row =
        y < ACCENT.length
          ? accented.has(i)
            ? accentRow!
            : '.'.repeat(GLYPH_W)
          : glyph[y - ACCENT.length]!;
      rows[y] += (i > 0 ? '.' : '') + row;
    }
  });
  return { width: rows[0]!.length, height, rows };
}

/** Pinta el logo; `colors` da el relleno y la sombra (un píxel abajo-derecha). */
export function drawLogo(
  c: CanvasRenderingContext2D,
  colors: { fill: string; shadow: string },
): void {
  const b = logoBitmap();
  c.imageSmoothingEnabled = false;
  c.clearRect(0, 0, b.width + 1, b.height + 1);
  const each = (fn: (x: number, y: number) => void): void =>
    b.rows.forEach((row, y) => [...row].forEach((ch, x) => ch === '#' && fn(x, y)));
  c.fillStyle = colors.shadow;
  each((x, y) => c.fillRect(x + 1, y + 1, 1, 1));
  c.fillStyle = colors.fill;
  each((x, y) => c.fillRect(x, y, 1, 1));
}

// --- logo animado -------------------------------------------------------------

/** Margen del lienzo del logo animado: contorno + rebote + llama sobre la Ó. */
export const LOGO_PAD = { x: 2, top: 5, bottom: 3 } as const;
/** Duración de la entrada de cada letra y desfase entre letras (ms). */
export const LOGO_POP_MS = 420;
export const LOGO_STAGGER_MS = 110;
const LOGO_STEP_MS = 80;
const SHINE_PERIOD_MS = 4200;
const BOB_PERIOD_MS = 1600;

export interface LogoColors {
  fill: number;
  /** tono cálido de la mitad inferior de cada letra */
  warm: number;
  outline: number;
  shadow: number;
  shine: number;
  flame: number;
  flameCore: number;
}

export function logoFrameSize(): { width: number; height: number } {
  const b = logoBitmap();
  return { width: b.width + LOGO_PAD.x * 2, height: b.height + LOGO_PAD.top + LOGO_PAD.bottom };
}

/** Desplazamiento vertical (px enteros) de la letra `i` en el instante `t`. */
export function letterOffset(i: number, t: number): number {
  const local = t - i * LOGO_STAGGER_MS;
  if (local < 0) return Number.NaN; // aún no ha aparecido
  if (local < LOGO_POP_MS) {
    // cae desde arriba y rebota: -4, -2, +1, 0 a saltos
    const k = Math.floor((local / LOGO_POP_MS) * 4);
    return [-4, -2, 1, 0][k] ?? 0;
  }
  const phase = Math.floor(((t + i * 200) % BOB_PERIOD_MS) / (BOB_PERIOD_MS / 4));
  return phase === 1 ? -1 : 0;
}

/**
 * Un fotograma del logo «TÓTEM»: letras que entran rebotando, ola suave, barrido de
 * brillo diagonal y la tilde de la Ó convertida en llama de vela. Puro: depende solo de `t`.
 */
export function drawLogoFrame(c: CanvasRenderingContext2D, t: number, colors: LogoColors): void {
  const b = logoBitmap();
  const { width, height } = logoFrameSize();
  const step = Math.floor(t / LOGO_STEP_MS) * LOGO_STEP_MS;
  c.imageSmoothingEnabled = false;
  c.clearRect(0, 0, width, height);
  const letterW = 6; // 5 de glifo + 1 de separación
  const glyphTop = 2; // filas de tilde
  const shineX = ((step % SHINE_PERIOD_MS) / SHINE_PERIOD_MS) * (width + height) * 2 - height;
  const cells: { x: number; y: number; col: number }[] = [];
  b.rows.forEach((row, y) =>
    [...row].forEach((ch, x) => {
      if (ch !== '#') return;
      const i = Math.floor(x / letterW);
      const dy = letterOffset(i, step);
      if (Number.isNaN(dy)) return;
      const accent = y < glyphTop;
      let col = accent ? colors.flame : y >= glyphTop + 4 ? colors.warm : colors.fill;
      if (accent && (Math.floor(step / LOGO_STEP_MS) + x) % 3 === 0) col = colors.flameCore;
      const sx = x + y;
      if (!accent && sx >= shineX && sx < shineX + 2) col = colors.shine;
      cells.push({ x: x + LOGO_PAD.x, y: y + LOGO_PAD.top + dy, col });
    }),
  );
  // contorno de 1 px y sombra dura abajo
  c.fillStyle = hex(colors.shadow);
  for (const p of cells) c.fillRect(p.x, p.y + 2, 1, 1);
  c.fillStyle = hex(colors.outline);
  for (const p of cells) c.fillRect(p.x - 1, p.y - 1, 3, 3);
  for (const p of cells) {
    c.fillStyle = hex(p.col);
    c.fillRect(p.x, p.y, 1, 1);
  }
  // chispa que sube de la llama de la tilde
  const sparkK = Math.floor(step / LOGO_STEP_MS) % 10;
  if (sparkK < 4 && !Number.isNaN(letterOffset(1, step))) {
    c.fillStyle = hex(colors.flame);
    c.globalAlpha = 1 - sparkK * 0.25;
    c.fillRect(LOGO_PAD.x + letterW + 3, LOGO_PAD.top - 1 - sparkK, 1, 1);
    c.globalAlpha = 1;
  }
}
