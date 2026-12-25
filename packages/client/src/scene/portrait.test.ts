/** Retratos pixel de los animales totémicos (D-076) y logo (pantallas de inicio y sala). */
import { describe, expect, it } from 'vitest';
import {
  LOGO_POP_MS,
  LOGO_STAGGER_MS,
  LOGO_TEXT,
  PORTRAIT_SIZES,
  blinkGrid,
  letterOffset,
  logoBitmap,
  portraitGrid,
} from './portrait.js';
import { PORTRAIT_EYES, PORTRAIT_PALETTE, PORTRAIT_ROWS } from './portrait-data.js';
import { SPECIES_IDS } from './species.js';

const cases = SPECIES_IDS.flatMap((id) => PORTRAIT_SIZES.map((size) => ({ id, size })));

/** Fracción de píxeles en los que dos retratos difieren. */
function difference(a: (number | null)[], b: (number | null)[]): number {
  return a.filter((c, i) => c !== b[i]).length / a.length;
}

describe('retratos de los animales', () => {
  it.each(cases)('$id a $size px es una cuadrícula completa', ({ id, size }) => {
    const g = portraitGrid(id, size);
    expect(g).toHaveLength(size);
    expect(g.every((row) => row.length === size)).toBe(true);
  });

  it.each(cases)('$id a $size px solo usa claves de la paleta', ({ id, size }) => {
    const keys = new Set(PORTRAIT_ROWS[id][size].join('').replaceAll('.', ''));
    for (const key of keys) expect(PORTRAIT_PALETTE[Number.parseInt(key, 36)]).toBeDefined();
  });

  it.each(cases)('$id a $size px deja fondo libre y llena el encuadre', ({ id, size }) => {
    const painted = portraitGrid(id, size)
      .flat()
      .filter((c) => c !== null).length;
    expect(painted / size ** 2).toBeGreaterThan(0.35);
    expect(painted / size ** 2).toBeLessThan(0.9);
  });

  it.each(PORTRAIT_SIZES)('los seis se distinguen entre sí a %i px', (size) => {
    const flat = SPECIES_IDS.map((id) => portraitGrid(id, size).flat());
    flat.forEach((a, i) =>
      flat.slice(i + 1).forEach((b) => expect(difference(a, b)).toBeGreaterThan(0.4)),
    );
  });
});

describe('parpadeo de los retratos', () => {
  it.each(cases)('$id a $size px cambia los dos ojos y nada más', ({ id, size }) => {
    const open = portraitGrid(id, size);
    const shut = blinkGrid(id, size);
    const eyes = PORTRAIT_EYES[id][size];
    expect(eyes).toHaveLength(2);
    const eyeAt = (x: number, y: number): number =>
      eyes.findIndex(([x0, y0, x1, y1]) => x >= x0 && x <= x1 && y >= y0 && y <= y1);
    const changed = new Set<number>();
    open.forEach((row, y) =>
      row.forEach((cell, x) => {
        if (shut[y]?.[x] !== cell) changed.add(eyeAt(x, y));
      }),
    );
    expect(changed.has(-1)).toBe(false);
    expect(changed.size).toBe(2);
    for (const [x0, , x1, y1] of eyes)
      expect(shut[y1]?.slice(x0, x1 + 1).every((c) => c === PORTRAIT_PALETTE[0])).toBe(true);
  });
});

describe('logo en bitmap', () => {
  it('dibuja el nombre del juego con acento', () => {
    expect(LOGO_TEXT).toBe('TÓTEM');
    const b = logoBitmap();
    expect(b.height).toBeGreaterThan(7);
    expect(b.width).toBeGreaterThan(5 * 5);
    expect(b.rows.every((r) => r.length === b.width)).toBe(true);
    expect(b.rows.join('').includes('#')).toBe(true);
  });
});

describe('animación del logo (P3)', () => {
  it('las letras entran en orden, rebotan y quedan en reposo', () => {
    expect(Number.isNaN(letterOffset(2, 0))).toBe(true);
    expect(letterOffset(0, 0)).toBeLessThan(0);
    const settled = 4 * LOGO_STAGGER_MS + LOGO_POP_MS;
    for (let i = 0; i < 5; i++) {
      const dy = letterOffset(i, settled);
      expect(Number.isInteger(dy)).toBe(true);
      expect(Math.abs(dy)).toBeLessThanOrEqual(1);
    }
  });
});
