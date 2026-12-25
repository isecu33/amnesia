/** D-077 · menús: barra de acción, reglas numéricas, errores traducidos, giro y Ajustes con teclado. */
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { PlayerView } from '@totem/core';
import { useStore } from '../../state/store.js';
import { useSettings } from '../../settings/store.js';
import { App } from '../App.js';
import { Score } from '../Score.js';
import { SettingsPanel } from '../../hud/SettingsPanel.js';
import { Stepper } from './Stepper.js';

const joinRoom = vi.fn();
vi.mock('../../net/client.js', () => ({
  addBot: vi.fn(),
  configure: vi.fn(),
  startGame: vi.fn(),
  chooseSpecies: vi.fn(),
  rematch: vi.fn(),
  leave: vi.fn(),
  tryReconnect: vi.fn(async () => false),
  createRoom: vi.fn(),
  joinRoom: (...a: unknown[]) => joinRoom(...a),
}));

beforeEach(() => {
  useStore.getState().reset();
  useStore.getState().setError(undefined);
  vi.spyOn(console, 'warn').mockImplementation(() => undefined);
  globalThis.localStorage?.clear();
  useSettings.getState().set({ lang: 'es' });
});
afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

describe('Stepper', () => {
  const setup = (value: number, disabled = false) => {
    const onCommit = vi.fn();
    render(
      <Stepper
        id="n"
        value={value}
        min={15}
        max={60}
        step={5}
        lessLabel="menos"
        moreLabel="más"
        disabled={disabled}
        onCommit={onCommit}
      />,
    );
    return { onCommit, input: screen.getByRole('spinbutton') as HTMLInputElement };
  };

  it('dos pulsaciones seguidas suman sin esperar al servidor', () => {
    const { onCommit } = setup(30);
    fireEvent.click(screen.getByRole('button', { name: 'más' }));
    fireEvent.click(screen.getByRole('button', { name: 'más' }));
    expect(onCommit.mock.calls).toEqual([[35], [40]]);
  });

  it('volver al valor inicial también se envía', () => {
    const { onCommit } = setup(30);
    fireEvent.click(screen.getByRole('button', { name: 'más' }));
    fireEvent.click(screen.getByRole('button', { name: 'menos' }));
    expect(onCommit.mock.calls).toEqual([[35], [30]]);
  });

  it('un eco atrasado del servidor no deshace la última pulsación', () => {
    const onCommit = vi.fn();
    const ui = (value: number): JSX.Element => (
      <Stepper
        id="n"
        value={value}
        min={15}
        max={60}
        step={5}
        lessLabel="menos"
        moreLabel="más"
        onCommit={onCommit}
      />
    );
    const { rerender } = render(ui(30));
    const more = screen.getByRole('button', { name: 'más' });
    fireEvent.click(more);
    fireEvent.click(more);
    rerender(ui(35));
    fireEvent.click(more);
    expect(onCommit.mock.calls).toEqual([[35], [40], [45]]);
    rerender(ui(45));
    rerender(ui(20)); // cambio ajeno ya sin nada pendiente: manda el servidor
    expect((screen.getByRole('spinbutton') as HTMLInputElement).value).toBe('20');
  });

  it('si el servidor no confirma, vuelve a su valor', () => {
    vi.useFakeTimers();
    const { input } = setup(30);
    fireEvent.click(screen.getByRole('button', { name: 'más' }));
    expect(input.value).toBe('35');
    act(() => vi.advanceTimersByTime(2000));
    expect(input.value).toBe('30');
    vi.useRealTimers();
  });

  it('se queda en el límite sin enviar nada', () => {
    const { onCommit } = setup(60);
    const more = screen.getByRole('button', { name: 'más' });
    expect(more.getAttribute('aria-disabled')).toBe('true');
    fireEvent.click(more);
    expect(onCommit).not.toHaveBeenCalled();
  });

  it('se puede borrar y reescribir; al salir vuelve el último válido', () => {
    const { onCommit, input } = setup(30);
    fireEvent.change(input, { target: { value: '' } });
    expect(input.value).toBe('');
    fireEvent.change(input, { target: { value: '4' } });
    expect(onCommit).not.toHaveBeenCalled();
    fireEvent.blur(input);
    expect(input.value).toBe('30');
  });

  it('salir con un borrador inválido no pierde lo pedido y aún sin confirmar', () => {
    const { onCommit, input } = setup(30);
    fireEvent.change(input, { target: { value: '45' } });
    fireEvent.change(input, { target: { value: '450' } });
    fireEvent.blur(input);
    expect(onCommit.mock.calls).toEqual([[45]]);
    expect(input.value).toBe('45');
  });
});

describe('unirse a una sala que no admite', () => {
  const tryJoin = async (error: unknown): Promise<void> => {
    joinRoom.mockRejectedValueOnce(error);
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Unirse' }));
    fireEvent.change(screen.getAllByRole('textbox')[0]!, { target: { value: 'Iker' } });
    fireEvent.change(screen.getByLabelText('Código de sala'), { target: { value: 'ABCDE' } });
    fireEvent.click(screen.getByRole('button', { name: 'Unirse' }));
    await waitFor(() => expect(screen.getByRole('alert')).toBeTruthy());
  };

  it('explica el rechazo en el idioma elegido, no el error interno', async () => {
    await tryJoin(Object.assign(new Error('no rooms found'), { code: 4212 }));
    expect(screen.getByRole('alert').textContent).toMatch(/No se puede entrar en la sala ABCDE/);
  });

  it('distingue un fallo de red', async () => {
    await tryJoin(new Error('offline'));
    expect(screen.getByRole('alert').textContent).toMatch(/No hay conexión/);
  });
});

describe('Ajustes con teclado', () => {
  it('recibe el foco, lo retiene, Escape cierra y lo devuelve', () => {
    render(<App />);
    const opener = screen.getByRole('button', { name: 'Ajustes' });
    opener.focus();
    fireEvent.click(opener);
    const first = screen.getByLabelText('Idioma');
    const last = screen.getByRole('button', { name: 'Cerrar' });
    expect(document.activeElement).toBe(first);
    fireEvent.keyDown(first, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(last);
    fireEvent.keyDown(last, { key: 'Tab' });
    expect(document.activeElement).toBe(first);
    const dialog = screen.getByRole('dialog');
    dialog.focus(); // como al pulsar el fondo del panel
    fireEvent.keyDown(dialog, { key: 'Tab', shiftKey: true });
    expect(document.activeElement).toBe(last);
    fireEvent.keyDown(first, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it('en la mesa no devuelve el foco al botón: se quedaría con Espacio y Enter', () => {
    render(<button type="button">abrir</button>);
    const opener = screen.getByRole('button', { name: 'abrir' });
    opener.focus();
    const panel = render(<SettingsPanel onClose={() => undefined} returnFocus={false} />);
    panel.unmount();
    expect(document.activeElement).not.toBe(opener);
  });
});

describe('marcador en ronda única', () => {
  it('no habla de un límite de puntos que no se aplica', () => {
    useStore.getState().setIdentity('p1', 'tok');
    useStore.getState().setLobby({
      code: 'ABCDE',
      seats: [],
      config: { mode: 'quick' },
      canStart: false,
      started: true,
    });
    const view = {
      phase: 'GAME_END',
      scores: { p1: { round: 3, total: 3 } },
      legal: [],
    } as unknown as PlayerView;
    act(() => useStore.getState().setView(view, { p1: 'Ana' }));
    render(<Score />);
    expect(screen.getByText(/Ronda única/)).toBeTruthy();
    expect(screen.queryByText(/llegar alguien a/)).toBeNull();
  });
});
