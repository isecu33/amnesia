/**
 * Manos ancladas de los personajes sentados (D-074): los brazos cuelgan de la columna, así que al
 * inclinar el tronco por código las manos se hundían en la mesa. Se recuerda dónde las dejó el clip
 * y, tras girar el tronco, se recolocan con IK de dos huesos sin cambiar el plano del codo.
 */
import * as THREE from 'three';

/** Fracción máxima del brazo estirado: evita el codo bloqueado. */
const MAX_REACH = 0.995;
const EPS = 1e-6;

export interface ArmBones {
  upper: THREE.Object3D;
  fore: THREE.Object3D;
  hand: THREE.Object3D;
}

export interface HandAnchor {
  /** Guarda posición y giro de la mano (matrices de mundo al día). */
  save(): void;
  /** Devuelve la mano a lo guardado; si no alcanza, el brazo apunta hacia allí. */
  restore(): void;
}

export interface CleanPose {
  /** Guarda la pose del clip antes de sumarle la capa. */
  save(): void;
  /** Quita la capa; sin nada guardado no hace nada. */
  restore(): void;
}

/**
 * `AnimationMixer` solo escribe un hueso si su valor cambia: con el clip en pausa o «reducir
 * movimiento» la capa del fotograma anterior seguiría puesta y la nueva se acumularía encima.
 */
export function cleanPose(nodes: readonly THREE.Object3D[]): CleanPose {
  const clean = nodes.map(() => new THREE.Quaternion());
  let saved = false;
  return {
    save() {
      nodes.forEach((n, i) => clean[i]?.copy(n.quaternion));
      saved = true;
    },
    restore() {
      if (!saved) return;
      nodes.forEach((n, i) => {
        const q = clean[i];
        if (q) n.quaternion.copy(q);
      });
      saved = false;
    },
  };
}

export function handAnchor({ upper, fore, hand }: ArmBones): HandAnchor {
  const goal = new THREE.Vector3();
  const goalTurn = new THREE.Quaternion();
  const shoulder = new THREE.Vector3();
  const elbow = new THREE.Vector3();
  const wrist = new THREE.Vector3();
  const a = new THREE.Vector3();
  const b = new THREE.Vector3();
  const axis = new THREE.Vector3();
  const turn = new THREE.Quaternion();
  const parent = new THREE.Quaternion();
  const inverse = new THREE.Quaternion();

  /** Gira `node` por `turn`, expresado en mundo. */
  const rotate = (node: THREE.Object3D): void => {
    node.parent?.getWorldQuaternion(parent);
    inverse.copy(parent).invert();
    node.quaternion.premultiply(parent).premultiply(turn).premultiply(inverse);
    node.updateWorldMatrix(false, true);
  };
  const locate = (): void => {
    shoulder.setFromMatrixPosition(upper.matrixWorld);
    elbow.setFromMatrixPosition(fore.matrixWorld);
    wrist.setFromMatrixPosition(hand.matrixWorld);
  };

  return {
    save() {
      goal.setFromMatrixPosition(hand.matrixWorld);
      hand.getWorldQuaternion(goalTurn);
    },
    restore() {
      locate();
      const l1 = shoulder.distanceTo(elbow);
      const l2 = elbow.distanceTo(wrist);
      const reach = THREE.MathUtils.clamp(
        shoulder.distanceTo(goal),
        Math.abs(l1 - l2) + EPS,
        (l1 + l2) * MAX_REACH,
      );
      // 1) Codo: abre o cierra en su propio plano hasta la distancia pedida.
      a.subVectors(shoulder, elbow);
      b.subVectors(wrist, elbow);
      axis.crossVectors(a, b);
      if (axis.lengthSq() > EPS * EPS) {
        const cos = (l1 * l1 + l2 * l2 - reach * reach) / (2 * l1 * l2);
        const wanted = Math.acos(THREE.MathUtils.clamp(cos, -1, 1));
        turn.setFromAxisAngle(axis.normalize(), wanted - a.angleTo(b));
        rotate(fore);
        locate();
      }
      // 2) Hombro: apunta la muñeca al objetivo.
      a.subVectors(wrist, shoulder).normalize();
      b.subVectors(goal, shoulder).normalize();
      turn.setFromUnitVectors(a, b);
      rotate(upper);
      // 3) La mano conserva su orientación.
      hand.parent?.getWorldQuaternion(parent);
      hand.quaternion.copy(parent.invert()).multiply(goalTurn);
      hand.updateWorldMatrix(false, true);
    },
  };
}
