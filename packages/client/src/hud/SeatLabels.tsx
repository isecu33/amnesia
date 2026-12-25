import { useEffect, useRef } from 'react';
import type { PlayerView } from '@totem/core';
import type { World } from '../scene/world.js';
import { useStore } from '../state/store.js';
import { useSettings } from '../settings/store.js';
import { resolveName } from '../state/subtitles.js';
import { seatSpecies } from '../scene/species.js';
import { SpeciesPortrait } from '../ui/PixelArt.js';
import { EmoteIcon } from './EmoteIcon.js';
import { avoidBottomAll, faceBoxes, type Box } from './seat-avoid.js';

/** Margen superior: una etiqueta que no cabe sobre la cabeza baja bajo la cara. */
const SEAT_LABEL_TOP_PX = 4;
/** Cada cuánto se retiran los emotes caducados (D-045: visibles ~1,2 s). */
const EMOTE_EXPIRE_TICK_MS = 200;
/** Fracción del hueco que recorre la etiqueta por frame al esquivar la placa. */
const SEAT_AVOID_EASE = 0.25;

/** Zona de la placa de turno (con instrucción y última jugada) relativa a la mesa. */
function plateBox(root: HTMLElement | null): Box | undefined {
  const plate = root?.parentElement?.querySelector('.turn-plate-wrap');
  if (!root || !plate) return undefined;
  const o = root.getBoundingClientRect();
  const r = plate.getBoundingClientRect();
  if (r.width === 0) return undefined;
  return {
    left: r.left - o.left,
    top: r.top - o.top,
    right: r.right - o.left,
    bottom: r.bottom - o.top,
  };
}

/**
 * Nombre + nº de tótems sobre cada rival (docs/01 §11). DOM nítido sobre el
 * render pixel: legible a cualquier resolución interna. La posición se actualiza
 * cada frame sin pasar por React.
 */
export function SeatLabels({
  world,
  view,
  names,
  targetRival,
}: {
  world: World | undefined;
  view: PlayerView;
  names: Record<string, string>;
  targetRival?: string | undefined;
}): JSX.Element {
  const refs = useRef(new Map<string, HTMLDivElement>());
  const rootRef = useRef<HTMLDivElement>(null);
  const emotes = useStore((s) => s.emotes);
  const expireEmotes = useStore((s) => s.expireEmotes);
  const seats = useStore((s) => s.lobby?.seats);
  const lang = useSettings((s) => s.lang);
  const players = view.others.length + 1;
  // Mismo orden que `World`: el respaldo sin especie reservada debe dar el mismo animal.
  const species = seatSpecies(
    [view.you.id, ...view.others.map((o) => o.id)].map(
      (id) => seats?.find((s) => s.playerId === id) ?? { avatar: 0 },
    ),
  );

  useEffect(() => {
    if (emotes.length === 0) return undefined;
    const id = setInterval(() => expireEmotes(Date.now()), EMOTE_EXPIRE_TICK_MS);
    return () => clearInterval(id);
  }, [emotes.length, expireEmotes]);

  useEffect(() => {
    if (!world) return undefined;
    let raf = 0;
    const shown = new Map<string, number>();
    const tick = (): void => {
      raf = requestAnimationFrame(tick);
      const avoid = plateBox(rootRef.current);
      const root = rootRef.current;
      const faces = root ? faceBoxes(players, root.clientWidth, root.clientHeight) : [];
      const zones = avoid ? [avoid, ...faces] : faces;
      for (const l of world.seatLabels()) {
        const el = refs.current.get(l.id);
        if (!el) continue;
        const base = Math.max(l.y, el.offsetHeight + SEAT_LABEL_TOP_PX);
        // Ni la placa de turno ni la cara de ningún rival: la etiqueta baja bajo ellas.
        const target = avoidBottomAll(l.x, base, el.offsetWidth, el.offsetHeight, zones);
        // Suavizado: la placa crece/encoge con la instrucción; la etiqueta no debe saltar.
        const prev = shown.get(l.id) ?? target;
        const y = Math.abs(target - prev) < 0.5 ? target : prev + (target - prev) * SEAT_AVOID_EASE;
        shown.set(l.id, y);
        el.style.transform = `translate(${Math.round(l.x)}px, ${Math.round(y)}px) translate(-50%, -100%)`;
        el.style.opacity = l.onScreen ? '1' : '0';
      }
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [world, players]);

  return (
    <div className="seat-labels" aria-hidden="true" ref={rootRef}>
      {view.others.map((o, i) => {
        const active = view.activePlayer === o.id;
        const animal = species[i + 1];
        const emote = emotes.filter((e) => e.player === o.id).slice(-1)[0];
        return (
          <div
            key={o.id}
            ref={(el) => {
              if (el) refs.current.set(o.id, el);
              else refs.current.delete(o.id);
            }}
            className={`seat-label${active ? ' active' : ''}${o.sealed ? ' sealed' : ''}${targetRival === o.id ? ' targeted' : ''}`}
          >
            {emote ? (
              <span key={emote.id} className="seat-emote">
                <EmoteIcon id={emote.emote} />
              </span>
            ) : null}
            {animal ? <SpeciesPortrait id={animal} className="mini" decorative /> : null}
            <span className="seat-name">{resolveName(o.id, names, seats, lang)}</span>
            <span className="seat-count">{o.slots.filter((s) => s === 'hidden').length}</span>
          </div>
        );
      })}
    </div>
  );
}
