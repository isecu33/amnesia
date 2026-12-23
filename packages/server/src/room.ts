/** Sala Colyseus `totem_room` — adaptador fino sobre GameSession (docs/02 §4.2). */
import { Room, ServerError, type Client } from '@colyseus/core';
import { z } from 'zod';
import { JOIN_LIMITS, JOIN_REJECT_DELAY_MS } from '@totem/core';
import {
  PROTOCOL_VERSION,
  RATE_LIMITS,
  RateLimiter,
  parseC2S,
  type C2SType,
  type SpeciesId,
} from '@totem/protocol';
import { GameSession, type ReplayFile, type Sink } from './session.js';
import { makeRoomCode } from './codes.js';
import { realClock, type Clock } from './clock.js';

// `avatar` se sanea aparte; `protocolVersion` se comprueba en onAuth; el resto se ignora.
const JoinOptionsSchema = z.object({
  name: z.string().trim().min(JOIN_LIMITS.nameMin).max(JOIN_LIMITS.nameMax).optional(),
  token: z.string().min(JOIN_LIMITS.tokenMin).max(JOIN_LIMITS.tokenMax).optional(),
});

interface Conn {
  client: Client;
  playerId: string;
  token: string;
  msgLimiter: RateLimiter;
  matchLimiter: RateLimiter;
}

/** Código de cierre de la aplicación (rango 4000+) para PROTOCOL_MISMATCH. */
export const PROTOCOL_MISMATCH_CODE = 4426;
const MISMATCH_MSG = `versión de protocolo ${PROTOCOL_VERSION} requerida`;

export interface TotemRoomOptions {
  code?: string;
  seed?: number;
  clock?: Clock;
  /** TTL de la sala en ms (docs/02 §4.2: 2 h). */
  ttlMs?: number;
}

export class TotemRoom extends Room {
  override maxClients = 6;
  private session!: GameSession;
  private conns = new Map<string, Conn>();
  private srvClock: Clock = realClock;
  private disposed = false;
  private ttlHandle: unknown;
  private emptyHandle: unknown;
  /** Margen para que alguien entre en una sala recién creada, o vuelva a una vacía. */
  private static readonly EMPTY_GRACE_MS = 15_000;
  private pendingWrites = new Set<Promise<void>>();

  override onCreate(options: TotemRoomOptions = {}): void {
    this.srvClock = options.clock ?? realClock;
    const code = options.code ?? makeRoomCode();
    this.setMetadata({ code });
    this.roomId = this.roomId ?? code;

    const sink: Sink = {
      send: (playerId, type, payload) => {
        const conn = this.conns.get(playerId);
        conn?.client.send(type, payload);
      },
      broadcast: (type, payload) => this.broadcast(type, payload),
    };
    const sessionOpts: ConstructorParameters<typeof GameSession>[0] = {
      code,
      clock: this.srvClock,
      sink,
      onGameEnd: () => this.dumpReplay(),
    };
    if (options.seed !== undefined) sessionOpts.seed = options.seed;
    this.session = new GameSession(sessionOpts);

    this.registerHandlers();
    this.setSimulationInterval(() => undefined, 60_000);
    this.ttlHandle = this.srvClock.setTimeout(
      () => void this.disconnect(),
      options.ttlMs ?? 2 * 60 * 60 * 1000,
    );
    // La sala no se destruye al irse el último cliente: en partida el asiento se
    // reserva (E18) y un humano solo contra bots debe poder volver con su token.
    this.autoDispose = false;
    this.scheduleEmptyCheck();
  }

  /** Cierra la sala si sigue sin conexiones al acabar la gracia (la de reconexión si hay partida). */
  private scheduleEmptyCheck(): void {
    if (this.emptyHandle !== undefined) this.srvClock.clearTimeout(this.emptyHandle);
    this.emptyHandle = undefined;
    if (this.disposed || this.conns.size > 0) return;
    const graceMs = this.session.started
      ? (this.session.gameState?.config.reconnectGraceSeconds ?? 60) * 1000
      : 0;
    this.emptyHandle = this.srvClock.setTimeout(() => {
      this.emptyHandle = undefined;
      if (this.conns.size === 0) void this.disconnect();
    }, graceMs + TotemRoom.EMPTY_GRACE_MS);
  }

  private registerHandlers(): void {
    const guard =
      <K extends C2SType>(type: K, fn: (conn: Conn, data: never) => void) =>
      (client: Client, payload: unknown): void => {
        const conn = this.connOf(client);
        if (!conn) return;
        if (!conn.msgLimiter.allow(this.srvClock.now())) {
          client.send('err', {
            code: 'RATE_LIMITED',
            msg: `máx. ${RATE_LIMITS.messagesPerSecond}/s`,
          });
          return;
        }
        const parsed = parseC2S(type, payload);
        if (!parsed.ok) {
          client.send('err', { code: parsed.code, msg: parsed.msg });
          return;
        }
        fn(conn, parsed.data as never);
      };

    // `hello` es el primer mensaje del cliente (docs/02 §4.1): responde con su
    // identidad y token y es el único emisor de `joined`. Así el cliente controla
    // cuándo lo recibe y no hay carrera con el registro de sus manejadores.
    this.onMessage(
      'hello',
      guard('hello', (conn, d: { name: string; avatar?: number; protocolVersion: number }) => {
        if (d.protocolVersion !== PROTOCOL_VERSION) {
          conn.client.send('err', { code: 'PROTOCOL_MISMATCH', msg: MISMATCH_MSG });
          // En el lobby libera el asiento; en partida lo reserva con la gracia normal (E18).
          this.dropConn(conn);
          conn.client.leave();
          return;
        }
        if (d.avatar !== undefined) this.session.setAvatar(conn.playerId, d.avatar);
        conn.client.send('joined', {
          playerId: conn.playerId,
          token: conn.token,
          protocolVersion: PROTOCOL_VERSION,
        });
        this.session.pushLobby();
      }),
    );
    this.onMessage(
      'configure',
      guard('configure', (conn, d: { config: object }) => {
        if (!this.session.isHost(conn.playerId)) {
          conn.client.send('err', { code: 'NOT_HOST', msg: 'solo el anfitrión configura' });
          return;
        }
        this.session.configure(d.config);
      }),
    );
    this.onMessage(
      'addBot',
      guard('addBot', (conn, d: { kind?: 'random' | 'greedy' }) => {
        if (!this.session.isHost(conn.playerId)) {
          conn.client.send('err', { code: 'NOT_HOST', msg: 'solo el anfitrión añade bots' });
          return;
        }
        const r = this.session.addBot(d.kind ?? 'greedy');
        if ('error' in r)
          conn.client.send('err', { code: r.error, msg: 'no se pudo añadir el bot' });
      }),
    );
    this.onMessage(
      'startGame',
      guard('startGame', (conn) => {
        if (!this.session.isHost(conn.playerId)) {
          conn.client.send('err', { code: 'NOT_HOST', msg: 'solo el anfitrión empieza' });
          return;
        }
        const err = this.session.start();
        if (err) conn.client.send('err', { code: 'CANNOT_START', msg: err.error });
      }),
    );
    this.onMessage(
      'rematch',
      guard('rematch', (conn) => {
        if (!this.session.isHost(conn.playerId)) {
          conn.client.send('err', { code: 'NOT_HOST', msg: 'solo el anfitrión pide revancha' });
          return;
        }
        const err = this.session.rematch();
        if (err) conn.client.send('err', { code: err.error, msg: err.error });
      }),
    );
    this.onMessage(
      'resolveLastHuman',
      guard('resolveLastHuman', (conn, d: { choice: 'win' | 'continue' }) => {
        const err = this.session.resolveLastHuman(conn.playerId, d.choice);
        if (err) conn.client.send('err', { code: err.error, msg: err.error });
      }),
    );
    this.onMessage(
      'action',
      guard('action', (conn, d: { a: { t: string } }) => {
        if (d.a.t === 'MATCH_ATTEMPT' && !conn.matchLimiter.allow(this.srvClock.now())) {
          conn.client.send('err', { code: 'RATE_LIMITED', msg: 'máx. 1 intento/s' });
          return;
        }
        this.session.handleAction(conn.playerId, d.a as never);
      }),
    );
    this.onMessage(
      'chooseSpecies',
      guard('chooseSpecies', (conn, d: { species: SpeciesId }) => {
        const err = this.session.chooseSpecies(conn.playerId, d.species);
        if (err) conn.client.send('err', { code: err.error, msg: 'no se pudo elegir el animal' });
      }),
    );
    this.onMessage(
      'emote',
      guard('emote', (conn, d: { id: number }) => this.session.emote(conn.playerId, d.id)),
    );
    this.onMessage(
      'ping',
      guard('ping', (conn) => conn.client.send('pong', { t: this.srvClock.now() })),
    );
  }

  private connOf(client: Client): Conn | undefined {
    for (const conn of this.conns.values())
      if (conn.client.sessionId === client.sessionId) return conn;
    return undefined;
  }

  /** Rechazo previo al join: el cliente recibe el código en la excepción de `join`/`create`. */
  override onAuth(_client: Client, options: { protocolVersion?: unknown } = {}): boolean {
    if (options.protocolVersion !== undefined && options.protocolVersion !== PROTOCOL_VERSION)
      throw new ServerError(PROTOCOL_MISMATCH_CODE, 'PROTOCOL_MISMATCH');
    return true;
  }

  override onJoin(client: Client, options: { avatar?: unknown } = {}): void {
    const parsed = JoinOptionsSchema.safeParse(options ?? {});
    if (!parsed.success) {
      this.rejectJoin(client, 'BAD_JOIN', parsed.error.issues[0]?.message ?? 'opciones inválidas');
      return;
    }
    const { name, token } = parsed.data;
    if (token) {
      // El asiento se busca ANTES de reconectar: la conexión tiene que estar
      // registrada cuando la sesión mande el snapshot, o el `view` se pierde.
      const playerId = this.session.seatByToken(token);
      if (playerId) {
        this.attach(client, playerId, token);
        this.session.reconnect(token);
        return;
      }
    }
    const r = this.session.addHuman(name ?? 'Invitado', safeAvatar(options.avatar));
    if ('error' in r) {
      this.rejectJoin(client, r.error, 'no se pudo entrar');
      return;
    }
    this.attach(client, r.playerId, r.token);
  }

  /**
   * Diferido: dentro de onJoin el cliente aún no tiene manejadores, y un leave()
   * inmediato destruye su sala antes de leer `err`.
   */
  private rejectJoin(client: Client, code: string, msg: string): void {
    this.srvClock.setTimeout(() => {
      client.send('err', { code, msg });
      client.leave();
    }, JOIN_REJECT_DELAY_MS);
  }

  private attach(client: Client, playerId: string, token: string): void {
    if (this.emptyHandle !== undefined) this.srvClock.clearTimeout(this.emptyHandle);
    this.emptyHandle = undefined;
    this.conns.set(playerId, {
      client,
      playerId,
      token,
      msgLimiter: new RateLimiter(RATE_LIMITS.messagesPerSecond),
      matchLimiter: new RateLimiter(RATE_LIMITS.matchAttemptsPerSecond),
    });
  }

  override onLeave(client: Client): void {
    const conn = this.connOf(client);
    if (conn) this.dropConn(conn);
  }

  private dropConn(conn: Conn): void {
    this.conns.delete(conn.playerId);
    this.session.setDisconnected(conn.playerId);
    this.scheduleEmptyCheck();
  }

  override async onDispose(): Promise<void> {
    // Hay que esperar al volcado: si no, el proceso puede morir a medio escribir
    // y el replay queda truncado (fichero de 0 bytes).
    this.disposed = true;
    if (this.ttlHandle !== undefined) this.srvClock.clearTimeout(this.ttlHandle);
    if (this.emptyHandle !== undefined) this.srvClock.clearTimeout(this.emptyHandle);
    this.dumpReplay();
    await Promise.all([...this.pendingWrites]);
    this.session.dispose();
  }

  /** Vuelca la partida actual si no se había volcado (#28). Síncrono salvo la escritura. */
  private dumpReplay(): void {
    const taken = this.session.takeReplay();
    if (!taken) return;
    const p: Promise<void> = writeReplay(this.session.code, taken.gameNo, taken.replay).finally(
      () => {
        this.pendingWrites.delete(p);
      },
    );
    this.pendingWrites.add(p);
  }

  /** Acceso para tests de integración. */
  get sessionForTests(): GameSession {
    return this.session;
  }
}

/** El avatar del cliente solo es una preferencia: cualquier valor raro cae en 0. */
function safeAvatar(v: unknown): number {
  return typeof v === 'number' && Number.isInteger(v) && v >= 0 && v <= 11 ? v : 0;
}

async function writeReplay(code: string, gameNo: number, replay: ReplayFile): Promise<void> {
  try {
    const { mkdir, writeFile } = await import('node:fs/promises');
    const dir = process.env['REPLAY_DIR'] ?? 'replays';
    await mkdir(dir, { recursive: true });
    const name = `${dir}/${code}-g${gameNo}-${Date.now()}.json`;
    await writeFile(name, JSON.stringify(replay, null, 2), 'utf8');
  } catch {
    // el volcado de replays nunca debe tumbar la sala
  }
}
