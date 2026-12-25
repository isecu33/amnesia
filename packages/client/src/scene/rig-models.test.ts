import { describe, expect, it } from 'vitest';
import { POSES } from './poses.js';
import { SEATED_BOW_MAX, seatedPitch } from './rig-models.js';

describe('seatedPitch (D-074)', () => {
  it('ninguna pose agacha tronco y cabeza por encima del tope', () => {
    const gaze = 0.6;
    for (const p of Object.values(POSES)) {
      const r = seatedPitch(p.lean, p.headPitch + gaze, 1);
      expect(r.lean + r.headPitch).toBeLessThanOrEqual(SEATED_BOW_MAX + 1e-9);
    }
  });

  it('durante un clip solo suma la fracción indicada', () => {
    expect(seatedPitch(0.32, 0.2, 0.25)).toEqual({ lean: 0.08, headPitch: 0.05 });
  });

  it('no toca los gestos hacia atrás', () => {
    expect(seatedPitch(-0.18, -0.15, 1)).toEqual({ lean: -0.18, headPitch: -0.15 });
  });
});
