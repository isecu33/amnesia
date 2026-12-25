import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { cleanPose, handAnchor } from './seated-arms.js';

/** Tronco → brazo → antebrazo → mano, con el codo flexionado y giros de reposo no triviales. */
function rig() {
  const root = new THREE.Group();
  root.scale.setScalar(1.7);
  root.rotation.y = 0.9;
  const [spine, upper, fore, hand] = [0, 1, 2, 3].map(() => new THREE.Object3D()) as [
    THREE.Object3D,
    THREE.Object3D,
    THREE.Object3D,
    THREE.Object3D,
  ];
  root.add(spine);
  spine.position.set(0, 0.6, 0);
  spine.add(upper);
  upper.position.set(0.16, 0.2, 0);
  upper.rotation.set(-0.3, 0.2, 0.1);
  upper.add(fore);
  fore.position.set(0, -0.21, 0);
  fore.rotation.set(-1.2, 0, 0.1);
  fore.add(hand);
  hand.position.set(0, -0.19, 0);
  hand.rotation.set(0.2, 0.4, 0);
  root.updateMatrixWorld(true);
  return { root, spine, upper, fore, hand };
}
const pos = (o: THREE.Object3D) => o.getWorldPosition(new THREE.Vector3());
const rot = (o: THREE.Object3D) => o.getWorldQuaternion(new THREE.Quaternion());

describe('handAnchor (D-074)', () => {
  it.each([0.05, 0.16, 0.25, -0.12])('la mano no se mueve al inclinar el tronco %f rad', (lean) => {
    const r = rig();
    const anchor = handAnchor(r);
    const before = pos(r.hand);
    const turn = rot(r.hand);
    anchor.save();
    r.spine.rotation.x = lean;
    r.spine.updateWorldMatrix(false, true);
    expect(pos(r.hand).distanceTo(before)).toBeGreaterThan(0.005);
    anchor.restore();
    expect(pos(r.hand).distanceTo(before)).toBeLessThan(1e-4);
    expect(rot(r.hand).angleTo(turn)).toBeLessThan(1e-4);
  });

  it('con el clip en pausa la capa no se acumula', () => {
    const r = rig();
    const anchor = handAnchor(r);
    const pose = cleanPose([r.spine, r.upper, r.fore, r.hand]);
    const before = pos(r.hand);
    for (let i = 0; i < 200; i++) {
      pose.restore();
      pose.save();
      r.root.updateMatrixWorld(true);
      anchor.save();
      r.spine.rotation.x += 0.16;
      r.spine.updateWorldMatrix(false, true);
      anchor.restore();
    }
    expect(r.spine.rotation.x).toBeCloseTo(0.16);
    expect(pos(r.hand).distanceTo(before)).toBeLessThan(1e-3);
  });

  it('fuera de alcance apunta al objetivo sin NaN', () => {
    const r = rig();
    const anchor = handAnchor(r);
    anchor.save();
    r.spine.position.y += 3;
    r.root.updateMatrixWorld(true);
    anchor.restore();
    expect(Number.isFinite(pos(r.hand).length())).toBe(true);
  });
});
