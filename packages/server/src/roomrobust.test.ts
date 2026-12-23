/** Robustez de la sala: sola con bots, entrada sin validar, mensajes malformados. */
import { boot, type ColyseusTestServer } from '@colyseus/testing';
import { afterAll, beforeAll, describe, expect, it } from 'vitest';
import { PROTOCOL_VERSION } from '@totem/protocol';
import { TotemRoom } from './room.js';
import { freePort } from './testPort.js';

let colyseus: ColyseusTestServer;

beforeAll(async () => {
  colyseus = await boot(
    { initializeGameServer: (gameServer) => void gameServer.define('totem_room', TotemRoom) },
    await freePort(),
  );
});
afterAll(async () => {
  await colyseus.shutdown();
});

interface Box {
  errors: { code: string }[];
  joined?: { playerId: string; token: string };
}
// eslint-disable-next-line @typescript-eslint/no-explicit-any
function listen(client: any): Box {
  const box: Box = { errors: [] };
  client.onMessage('err', (m: { code: string }) => box.errors.push(m));
  client.onMessage('joined', (m: { playerId: string; token: string }) => (box.joined = m));
  for (const t of ['view', 'ev', 'lobbyState', 'pong', 'emote'])
    client.onMessage(t, () => undefined);
  return box;
}
const wait = (ms: number): Promise<void> => new Promise((r) => setTimeout(r, ms));

describe('robustez de totem_room', () => {
  it('un humano solo contra bots que se cae puede volver con su token: la sala no se destruye', async () => {
    const room = await colyseus.createRoom('totem_room', { seed: 21 });
    const c1 = await colyseus.connectTo(room, { name: 'Ana' });
    const b1 = listen(c1);
    c1.send('hello', { name: 'Ana', protocolVersion: PROTOCOL_VERSION });
    await wait(60);
    c1.send('addBot', { kind: 'greedy' });
    await wait(30);
    c1.send('startGame', {});
    await wait(60);
    const session = (room as unknown as TotemRoom).sessionForTests;
    expect(session.started).toBe(true);
    const token = b1.joined?.token;
    await c1.leave();
    await wait(150);

    const back = await colyseus.connectTo(room, { name: 'Ana', token });
    const b2 = listen(back);
    back.send('hello', { name: 'Ana', protocolVersion: PROTOCOL_VERSION });
    await wait(100);
    expect(b2.joined?.playerId).toBe('p1');
    expect(session.seatList.find((s) => s.playerId === 'p1')?.controller).toBe('human');
    await room.disconnect();
  }, 20000);

  it('un nombre que no es texto se rechaza con BAD_JOIN sin tumbar la sala ni ocupar asiento', async () => {
    const room = await colyseus.createRoom('totem_room', { seed: 22 });
    const c1 = await colyseus.connectTo(room, { name: 12345 as unknown as string });
    const b1 = listen(c1);
    await wait(200);
    const session = (room as unknown as TotemRoom).sessionForTests;
    expect(b1.errors.map((e) => e.code)).toEqual(['BAD_JOIN']);
    expect(session.seatList).toHaveLength(0);
    await room.disconnect();
  });

  it('entrar con la partida empezada avisa con GAME_ALREADY_STARTED', async () => {
    const room = await colyseus.createRoom('totem_room', { seed: 24 });
    const c1 = await colyseus.connectTo(room, { name: 'Ana' });
    listen(c1);
    c1.send('addBot', { kind: 'greedy' });
    c1.send('startGame', {});
    await wait(80);
    const late = await colyseus.connectTo(room, { name: 'Bea' });
    const b2 = listen(late);
    await wait(200);
    expect(b2.errors.map((e) => e.code)).toEqual(['GAME_ALREADY_STARTED']);
    await room.disconnect();
  });

  it('mensajes malformados se rechazan con error y no cambian el estado', async () => {
    const room = await colyseus.createRoom('totem_room', { seed: 23 });
    const c1 = await colyseus.connectTo(room, { name: 'Ana' });
    const b1 = listen(c1);
    c1.send('hello', { name: 'Ana', protocolVersion: PROTOCOL_VERSION });
    await wait(50);
    c1.send('action', { a: { t: 'SWAP_DRAWN' } }); // sin slot
    await wait(120);
    c1.send('action', { a: { t: 'TIMER_FIRED', timer: 'turn' } }); // acción de servidor
    await wait(120);
    c1.send('configure', { config: { turnSeconds: 1 } });
    await wait(120);
    c1.send('emote', { id: 99 });
    await wait(120);
    expect(b1.errors.map((e) => e.code)).toEqual([
      'BAD_PAYLOAD',
      'BAD_PAYLOAD',
      'BAD_PAYLOAD',
      'BAD_PAYLOAD',
    ]);
    await room.disconnect();
  });
});
