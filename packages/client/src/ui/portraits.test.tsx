/** Retratos en la interfaz (D-076): texto alternativo, rejilla nativa y puesto del rival. */
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { PlayerView } from '@totem/core';
import type { LobbyStateMsg } from '@totem/protocol';
import { SeatLabels } from '../hud/SeatLabels.js';
import { useSettings } from '../settings/store.js';
import { useStore } from '../state/store.js';
import { CharacterCarousel } from './CharacterCarousel.js';
import { SpeciesPortrait } from './PixelArt.js';
import { makeT } from '../i18n/index.js';
import { SPECIES_IDS, seatSpecies } from '../scene/species.js';

/** Contexto 2D mínimo: jsdom no trae canvas. */
const ctx = { clearRect: vi.fn(), fillRect: vi.fn(), imageSmoothingEnabled: true, fillStyle: '' };

beforeEach(() => {
  useStore.getState().reset();
  useSettings.getState().set({ lang: 'es' });
  vi.clearAllMocks();
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
    ctx as unknown as GPUCanvasContext & CanvasRenderingContext2D,
  );
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('SpeciesPortrait', () => {
  it('se anuncia con el nombre del animal en el idioma activo', () => {
    const { rerender } = render(<SpeciesPortrait id="fox" />);
    expect(screen.getByRole('img', { name: 'Zorro' })).toBeTruthy();
    useSettings.getState().set({ lang: 'en' });
    rerender(<SpeciesPortrait id="fox" />);
    expect(screen.getByRole('img', { name: 'Fox' })).toBeTruthy();
  });

  it('decorativo no se anuncia', () => {
    const { container } = render(<SpeciesPortrait id="fox" decorative />);
    expect(screen.queryByRole('img')).toBeNull();
    expect(container.querySelector('canvas')?.getAttribute('aria-hidden')).toBe('true');
  });

  it.each([
    ['hero', 64],
    ['', 48],
    ['mini', 32],
  ])('la variante «%s» se dibuja en su rejilla de %i px', (className, size) => {
    const { container } = render(<SpeciesPortrait id="owl" className={className} />);
    const canvas = container.querySelector('canvas');
    expect([canvas?.width, canvas?.height]).toEqual([size, size]);
    expect(ctx.fillRect).toHaveBeenCalled(); // ya pintado al montar, sin esperar carga
  });
});

describe('selector de personaje', () => {
  it('cada opción se anuncia una sola vez', () => {
    const t = makeT('es');
    render(
      <CharacterCarousel options={SPECIES_IDS} value={0} onChange={vi.fn()} t={t} labelId="x" />,
    );
    expect(screen.getByRole('radio', { name: 'Búho' })).toBeTruthy();
    expect(screen.queryAllByRole('img')).toHaveLength(0);
  });
});

describe('puesto de un rival en la mesa', () => {
  const view = {
    you: { id: 'p1', slots: ['hidden'], sealed: false, lockedForMs: 0 },
    others: [{ id: 'p2', slots: ['hidden'], sealed: false, controller: 'human' }],
    activePlayer: 'p1',
  } as unknown as PlayerView;

  const shownSpecies = (): string | undefined => {
    const { container } = render(<SeatLabels world={undefined} view={view} names={{}} />);
    return container.querySelector<HTMLElement>('.seat-label canvas.portrait.mini')?.dataset[
      'species'
    ];
  };

  it('lleva el retrato pequeño de la especie reservada en la sala', () => {
    const seat = { name: 'x', avatar: 0, controller: 'human', connected: true, host: false };
    useStore.setState({
      lobby: {
        seats: [
          { ...seat, playerId: 'p1', species: 'owl' },
          { ...seat, playerId: 'p2', species: 'crow' },
        ],
      } as unknown as LobbyStateMsg,
    });
    expect(shownSpecies()).toBe('crow');
  });

  it('sin especie reservada usa el mismo respaldo que la mesa 3D', () => {
    expect(shownSpecies()).toBe(seatSpecies([{ avatar: 0 }, { avatar: 0 }])[1]);
  });
});
