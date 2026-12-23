/**
 * Lógica de sala independiente del transporte — docs/02 §4.2.
 * Colyseus solo la envuelve (room.ts): así toda la autoridad es testeable sin red.
 */
import { randomBytes } from 'node:crypto';
import {
  apply,
  CONFIG_RANGES,
  createGame,
  legalActions,
  makeConfig,
  setController,
  viewFor,
  type Action,
  type GameConfig,
  type GameEvent,
  type GameState,
  type PlayerView,
} from '@totem/core';
import {
  PROTOCOL_VERSION,
  resolveMapChoice,
  type ClientAction,
  type MapId,
  type RoomConfig,
  type Seat,
  emoteReady,
  firstFreeSpecies,
  speciesOfAvatar,
  type SpeciesId,
} from '@totem/protocol';
import { makeBot, type Bot } from './bots.js';
import { TelemetryCollector } from './telemetry.js';
import type { Clock } from './clock.js';

/** Pausa entre el fin de ronda y START_ROUND. Excepción a la regla 5: ver D-070. */
const ROUND_END_PAUSE_MS = 3000;

/** 16 bytes = 128 bits → 22 caracteres base64url. */
const TOKEN_SECRET_BYTES = 16;

export interface Sink {
  /** Mensaje dirigido a un jugador (eventos privados, errores, snapshots). */
  send(playerId: string, type: string, payload: unknown): void;
  /** Mensaje para toda la sala. */
  broadcast(type: string, payload: unknown): void;
}

interface SeatInternal extends Seat {
  token: string;
  bot?: Bot;
}

export interface ReplayFile {
  version: number;
  code: string;
  seed: number;
  config: GameConfig;
  playerIds: string[];
  actions: Action[];
  finalPhase: string;
  finalTotals: Record<string, number>;
}

export interface SessionOptions {
  code: string;
  clock: Clock;
  sink: Sink;
  seed?: number;
  rand?: () => number;
  /** Fuente de bytes del secreto del token; solo se inyecta en tests deterministas. */
  tokenBytes?: (size: number) => Uint8Array;
  maxPlayers?: number;
  /** Se invoca al terminar una partida (GAME_END o cierre E16); la sala vuelca el replay. */
  onGameEnd?: () => void;
}

export class GameSession {
  readonly code: string;
  private readonly clock: Clock;
  private readonly sink: Sink;
  private readonly rand: () => number;
  private readonly tokenBytes: (size: number) => Uint8Array;
  private readonly maxPlayers: number;

  private seats: SeatInternal[] = [];
  private roomConfig: RoomConfig = { mode: 'classic', timeScale: 1 };
  private seed: number;
  private state?: GameState;
  /** mapa concreto de la partida en curso (D-044); «random» ya resuelto al empezar */
  private activeMap?: MapId;
  private timerHandles: unknown[] = [];
  private botHandles = new Map<string, unknown>();
  private graceHandles = new Map<string, unknown>();
  private actionLog: Action[] = [];
  private seq = 0;
  private botSeq = 0;
  private forcedEnd = false;
  private lastEmoteAt = new Map<string, number>();
  private readonly onGameEnd: (() => void) | undefined;
  private gameNo = 0;
  private dumpedGameNo = 0;
  readonly telemetry = new TelemetryCollector();

  constructor(opts: SessionOptions) {
    this.code = opts.code;
    this.onGameEnd = opts.onGameEnd;
    this.clock = opts.clock;
    this.sink = opts.sink;
    this.rand = opts.rand ?? Math.random;
    this.tokenBytes = opts.tokenBytes ?? randomBytes;
    this.maxPlayers = opts.maxPlayers ?? 6;
    this.seed = opts.seed ?? Math.floor(this.rand() * 2 ** 31);
  }

  // --- lobby ---------------------------------------------------------------

  get started(): boolean {
    return this.state !== undefined;
  }
  get gameState(): GameState | undefined {
    return this.state;
  }
  get seatList(): Seat[] {
    return this.seats.map(({ token: _token, bot: _bot, ...s }) => s);
  }

  addHuman(name: string, avatar = 0): { playerId: string; token: string } | { error: string } {
    if (this.state) return { error: 'GAME_ALREADY_STARTED' };
    if (this.seats.length >= this.maxPlayers) return { error: 'ROOM_FULL' };
    const playerId = `p${++this.seq}`;
    const secret = Buffer.from(this.tokenBytes(TOKEN_SECRET_BYTES)).toString('base64url');
    const token = `${this.code}-${playerId}-${secret}`;
    this.seats.push({
      playerId,
      name: name.slice(0, 24),
      avatar,
      ...this.reserveSpecies(speciesOfAvatar(avatar)),
      controller: 'human',
      connected: true,
      host: this.seats.length === 0,
      token,
    });
    this.pushLobby();
    return { playerId, token };
  }

  /** Avatar anunciado en `hello`: solo en el lobby; no toca el animal reservado (D-045). */
  setAvatar(playerId: string, avatar: number): void {
    if (this.state) return;
    this.seats = this.seats.map((s) => (s.playerId === playerId ? { ...s, avatar } : s));
  }

  /** Animal libre (D-045): el preferido si no está cogido, o el siguiente del elenco. */
  private reserveSpecies(preferred?: SpeciesId): { species?: SpeciesId } {
    const taken = new Set(this.seats.flatMap((s) => (s.species ? [s.species] : [])));
    const species = firstFreeSpecies(taken, preferred);
    return species ? { species } : {};
  }

  /**
   * D-045: el jugador elige su animal en la sala. Uno por asiento y nunca se
   * reasigna a otro en silencio: si está ocupado, error y todo queda como estaba.
   */
  chooseSpecies(playerId: string, species: SpeciesId): { error: string } | undefined {
    if (this.state) return { error: 'GAME_ALREADY_STARTED' };
    const seat = this.seats.find((s) => s.playerId === playerId);
    if (!seat || seat.controller !== 'human') return { error: 'NOT_A_PLAYER' };
    if (seat.species === species) return undefined;
    if (this.seats.some((s) => s.species === species)) return { error: 'SPECIES_TAKEN' };
    seat.species = species;
    this.pushLobby();
    return undefined;
  }

  addBot(kind: 'random' | 'greedy' = 'greedy'): { playerId: string } | { error: string } {
    if (this.state) return { error: 'GAME_ALREADY_STARTED' };
    if (this.seats.length >= this.maxPlayers) return { error: 'ROOM_FULL' };
    const playerId = `p${++this.seq}`;
    this.seats.push({
      playerId,
      // Sin nombre de animal: el retrato lo decide el cliente y «Zorro»/«Ratón» son cartas del mazo.
      // Formato estable «Bot listo N» / «Bot torpe N»: el cliente lo traduce (ui/title/bot-name.ts).
      name: `${kind === 'greedy' ? 'Bot listo' : 'Bot torpe'} ${++this.botSeq}`,
      avatar: 0,
      ...this.reserveSpecies(),
      controller: 'bot',
      connected: true,
      host: false,
      token: '',
      bot: makeBot(kind, playerId, this.rand),
    });
    this.pushLobby();
    return { playerId };
  }

  removeSeat(playerId: string): void {
    if (this.state) return; // en partida el asiento se conserva (E16/E18)
    const wasHost = this.seats.find((s) => s.playerId === playerId)?.host;
    this.seats = this.seats.filter((s) => s.playerId !== playerId);
    const first = this.seats[0];
    if (wasHost && first) first.host = true;
    this.pushLobby();
  }

  configure(cfg: RoomConfig): void {
    if (this.state) return;
    this.roomConfig = { ...this.roomConfig, ...cfg };
    this.pushLobby();
  }

  isHost(playerId: string): boolean {
    return this.seats.find((s) => s.playerId === playerId)?.host === true;
  }

  get canStart(): boolean {
    return !this.state && this.seats.length >= 2 && this.seats.length <= this.maxPlayers;
  }

  private buildConfig(): GameConfig {
    // `mapId` es cosmético (D-044): no entra en la config de `core`.
    const { mode = 'classic', timeScale = 1, ...rest } = this.roomConfig;
    delete rest.mapId;
    const base = makeConfig({ ...rest, mode });
    // Accesibilidad (docs/01 §11): «tiempo ×1,5» escala TODOS los temporizadores.
    const t = (v: number): number => Math.round(v * timeScale * 10) / 10;
    // El autocompletado del vislumbre va siempre por delante del fin de la fase:
    // si el anfitrión acorta initialPeekSeconds, se recalcula.
    const autoPeek = Math.min(base.autoPeekAtSecond, Math.max(1, base.initialPeekSeconds - 3));
    return {
      ...base,
      initialPeekSeconds: t(base.initialPeekSeconds),
      autoPeekAtSecond: t(autoPeek),
      turnSeconds: t(base.turnSeconds),
      effectTargetSeconds: t(base.effectTargetSeconds),
      privateRevealSeconds: t(base.privateRevealSeconds),
      matchFailLockoutSeconds: t(base.matchFailLockoutSeconds),
      revealPauseSeconds: t(base.revealPauseSeconds),
      // #14: la ventana de robo y los relojes de los presagios también escalan (D-057).
      stealWindowMs: Math.min(
        Math.round(base.stealWindowMs * timeScale),
        CONFIG_RANGES.stealWindowMs?.[1] ?? Number.POSITIVE_INFINITY,
      ),
      omens: base.omens.map((o) => ({
        ...o,
        ...(o.turnSeconds === undefined ? {} : { turnSeconds: t(o.turnSeconds) }),
        ...(o.matchFailPublicRevealSeconds === undefined
          ? {}
          : { matchFailPublicRevealSeconds: t(o.matchFailPublicRevealSeconds) }),
      })),
    };
  }

  start(): { error: string } | undefined {
    if (this.state) return { error: 'GAME_ALREADY_STARTED' };
    if (!this.canStart) return { error: 'NOT_ENOUGH_PLAYERS' };
    let config: GameConfig;
    try {
      config = this.buildConfig();
      this.activeMap = resolveMapChoice(this.roomConfig.mapId, this.rand);
      this.state = createGame(
        config,
        this.seats.map((s) => s.playerId),
        this.seed,
      );
    } catch (err) {
      return { error: err instanceof Error ? err.message : 'BAD_CONFIG' };
    }
    this.gameNo++;
    this.actionLog = [];
    for (const s of this.seats) {
      s.bot?.reset();
      if (s.controller === 'bot') this.applyServerAction({ t: 'FORFEIT', p: s.playerId });
    }
    this.telemetry.gameStarted(this.clock.now());
    this.pushLobby();
    this.broadcastEvent({
      e: 'ROUND_STARTED',
      order: this.state.turnOrder.slice(),
      discardTop: (this.state.discard[this.state.discard.length - 1]?.value ?? 0) as 0,
      startingPlayer: this.state.roundStarter,
    });
    this.afterChange();
    return undefined;
  }

  // --- acciones ------------------------------------------------------------

  /** Punto de entrada de una acción de cliente ya validada por zod. */
  handleAction(playerId: string, a: ClientAction): void {
    if (this.forcedEnd) {
      this.sink.send(playerId, 'err', { code: 'GAME_OVER', msg: 'la partida ya ha terminado' });
      return;
    }
    if (!this.state) {
      this.sink.send(playerId, 'err', { code: 'NOT_STARTED', msg: 'la partida no ha empezado' });
      return;
    }
    // El servidor inyecta SIEMPRE `p` y `tick`: nunca se confía en los del cliente.
    const action = { ...a, p: playerId, tick: this.clock.now() } as Action;
    const r = apply(this.state, action);
    if (!r.ok) {
      this.sink.send(playerId, 'err', { code: r.error.code, msg: r.error.msg ?? '' });
      return;
    }
    this.state = r.state;
    this.actionLog.push(action);
    for (const e of r.events) this.routeEvent(e);
    this.afterChange();
  }

  private applyServerAction(a: Action): boolean {
    if (!this.state || this.forcedEnd) return false;
    const action = { ...a, tick: this.clock.now() };
    const r = apply(this.state, action);
    if (!r.ok) return false;
    this.state = r.state;
    this.actionLog.push(action);
    for (const e of r.events) this.routeEvent(e);
    return true;
  }

  private routeEvent(e: GameEvent): void {
    this.telemetry.observe(e, this.state);
    for (const s of this.seats) s.bot?.observe(e);
    if ('to' in e && typeof e.to === 'string') {
      this.sink.send(e.to, 'ev', { e, tick: this.state?.tick ?? 0 });
    } else {
      this.broadcastEvent(e);
    }
  }

  private broadcastEvent(e: GameEvent): void {
    this.sink.broadcast('ev', { e, tick: this.state?.tick ?? 0 });
  }

  /** Reprograma timers, avisa a los bots y manda snapshots. */
  private afterChange(): void {
    this.pushViews();
    this.rescheduleTimers();
    this.scheduleBots();
    if (this.state?.phase === 'GAME_END') this.onGameEnd?.();
  }

  // --- temporizadores ------------------------------------------------------

  private clearTimers(): void {
    for (const h of this.timerHandles) this.clock.clearTimeout(h);
    this.timerHandles = [];
  }

  private rescheduleTimers(): void {
    this.clearTimers();
    const s = this.state;
    if (!s || s.phase === 'GAME_END') return;
    for (const t of s.timers) {
      const delay = Math.max(0, t.deadlineTick - this.clock.now());
      const kind = t.kind;
      this.timerHandles.push(
        this.clock.setTimeout(() => {
          if (!this.state || this.state.phase === 'GAME_END') return;
          if (this.applyServerAction({ t: 'TIMER_FIRED', timer: kind })) this.afterChange();
        }, delay),
      );
    }
    // Entre rondas el servidor reparte solo tras la pausa de puntuación.
    if (s.phase === 'ROUND_END') {
      this.timerHandles.push(
        this.clock.setTimeout(() => {
          if (this.applyServerAction({ t: 'START_ROUND' })) {
            const st = this.state;
            if (st) {
              this.broadcastEvent({
                e: 'ROUND_STARTED',
                order: st.turnOrder.slice(),
                discardTop: (st.discard[st.discard.length - 1]?.value ?? 0) as 0,
                startingPlayer: st.roundStarter,
              });
            }
            this.afterChange();
          }
        }, ROUND_END_PAUSE_MS),
      );
    }
  }

  // --- bots ----------------------------------------------------------------

  private scheduleBots(): void {
    const s = this.state;
    for (const [, h] of this.botHandles) this.clock.clearTimeout(h);
    this.botHandles.clear();
    if (!s || s.phase === 'GAME_END' || s.phase === 'ROUND_END' || s.phase === 'ROUND_REVEAL')
      return;

    for (const seat of this.seats) {
      const bot = seat.bot;
      if (!bot) continue;
      const p = s.players.find((x) => x.id === seat.playerId);
      if (!p || p.controller !== 'bot') continue;
      const { botTurnDelayMsMin: lo, botTurnDelayMsMax: hi } = s.config;
      const delay = lo + Math.floor(this.rand() * Math.max(1, hi - lo));
      this.botHandles.set(
        seat.playerId,
        this.clock.setTimeout(() => this.runBot(seat.playerId), delay),
      );
    }
  }

  private runBot(playerId: string): void {
    const s = this.state;
    if (!s || s.phase === 'GAME_END') return;
    const seat = this.seats.find((x) => x.playerId === playerId);
    const bot = seat?.bot;
    if (!bot) return;
    const p = s.players.find((x) => x.id === playerId);
    if (!p || p.controller !== 'bot') return;

    const view = this.viewOf(playerId);
    const legal = legalActions(s, playerId);
    const action = bot.decide(view, legal);
    if (!action) return;
    const stamped = { ...action, p: playerId, tick: this.clock.now() } as Action;
    const r = apply(s, stamped);
    if (!r.ok) return;
    this.state = r.state;
    this.actionLog.push(stamped);
    for (const e of r.events) this.routeEvent(e);
    this.afterChange();
  }

  // --- conexión ------------------------------------------------------------

  /** Desconexión: se reserva el asiento y, pasada la gracia, entra un bot (E16/E18). */
  setDisconnected(playerId: string): void {
    const seat = this.seats.find((s) => s.playerId === playerId);
    if (!seat) return;
    seat.connected = false;
    this.pushLobby();
    if (!this.state) {
      this.removeSeat(playerId);
      return;
    }
    this.armGrace(playerId);
  }

  /** Cuenta atrás de reconexión: al vencer sin vuelta, el asiento pasa a bot. */
  private armGrace(playerId: string): void {
    if (!this.state) return;
    const graceMs = this.state.config.reconnectGraceSeconds * 1000;
    this.graceHandles.set(
      playerId,
      this.clock.setTimeout(() => {
        const s = this.seats.find((x) => x.playerId === playerId);
        if (!s || s.connected) return;
        s.bot = s.bot ?? makeBot('greedy', playerId, this.rand);
        s.controller = 'bot';
        this.ensureHost();
        if (this.applyServerAction({ t: 'FORFEIT', p: playerId })) {
          this.pushLobby();
          this.afterChange();
        }
        this.offerToLastHuman();
      }, graceMs),
    );
  }

  /** Si el anfitrión ya no es un humano, el cargo pasa al primer humano conectado (revancha). */
  private ensureHost(): void {
    const host = this.seats.find((s) => s.host);
    if (host && host.controller === 'human') return;
    const next = this.seats.find((s) => s.controller === 'human' && s.connected);
    if (!next) return;
    if (host) host.host = false;
    next.host = true;
  }

  /** Asiento asociado a un token, sin efectos secundarios. */
  seatByToken(token: string): string | undefined {
    return this.seats.find((s) => s.token !== '' && s.token === token)?.playerId;
  }

  /** Reconexión con token: devuelve el asiento al humano y manda snapshot (E18). */
  reconnect(token: string): { playerId: string } | { error: string } {
    const seat = this.seats.find((s) => s.token !== '' && s.token === token);
    if (!seat) return { error: 'BAD_TOKEN' };
    const h = this.graceHandles.get(seat.playerId);
    if (h) this.clock.clearTimeout(h);
    this.graceHandles.delete(seat.playerId);
    seat.connected = true;
    seat.controller = 'human';
    // Si al expirar la gracia no había humanos, el cargo se quedó en un bot: recupéralo.
    this.ensureHost();
    this.telemetry.reconnected();
    if (this.state) {
      const r = setController(this.state, seat.playerId, 'human');
      if (r.ok) {
        this.state = r.state;
        for (const e of r.events) this.routeEvent(e);
      }
      this.sink.send(seat.playerId, 'view', {
        v: this.viewOf(seat.playerId),
        names: this.names(),
      });
      this.scheduleBots();
    }
    this.pushLobby();
    return { playerId: seat.playerId };
  }

  /** Revancha: mismos asientos, semilla nueva, marcador a cero (docs/03 WP-13). */
  rematch(): { error: string } | undefined {
    if (!this.state) return { error: 'NOT_STARTED' };
    if (this.state.phase !== 'GAME_END' && !this.forcedEnd) return { error: 'GAME_NOT_FINISHED' };
    this.telemetry.gameEnded(this.clock.now());
    this.dispose();
    this.seed = Math.floor(this.rand() * 2 ** 31);
    this.state = undefined;
    this.forcedEnd = false;
    for (const s of this.seats) s.bot?.reset();
    const err = this.start();
    if (err) return err;
    // `dispose` canceló las gracias en curso: sin rearmarlas, quien se cayó antes de la
    // revancha seguiría como humano ausente toda la partida (E16/E18).
    for (const s of this.seats)
      if (s.controller === 'human' && !s.connected) this.armGrace(s.playerId);
    return undefined;
  }

  /** E16: si solo queda un humano jugando, se le ofrece salida. */
  private offerToLastHuman(): void {
    if (!this.state || this.forcedEnd || this.state.phase === 'GAME_END') return;
    const humans = this.seats.filter((s) => s.controller === 'human' && s.connected);
    const bots = this.seats.length - humans.length;
    const last = humans[0];
    if (humans.length !== 1 || bots === 0 || !last) return;
    this.sink.send(last.playerId, 'lastHuman', { bots });
  }

  /**
   * E16: el último humano elige. `win` cierra la partida en su favor sin tocar
   * las reglas de core (D-019): es una decisión de sala, no del motor.
   */
  resolveLastHuman(playerId: string, choice: 'win' | 'continue'): { error: string } | undefined {
    const s = this.state;
    if (!s) return { error: 'NOT_STARTED' };
    const seat = this.seats.find((x) => x.playerId === playerId);
    if (!seat || seat.controller !== 'human') return { error: 'NOT_A_PLAYER' };
    const humans = this.seats.filter((x) => x.controller === 'human' && x.connected);
    if (humans.length !== 1 || humans[0]?.playerId !== playerId) return { error: 'NOT_LAST_HUMAN' };
    if (choice === 'continue') return undefined;

    this.forcedEnd = true;
    this.dispose();
    const totals: Record<string, number> = {};
    for (const p of s.players) totals[p.id] = p.totalScore;
    this.telemetry.gameEnded(this.clock.now());
    this.broadcastEvent({ e: 'GAME_ENDED', winner: playerId, totals });
    this.pushLobby();
    this.onGameEnd?.();
    return undefined;
  }

  get finishedByForfeit(): boolean {
    return this.forcedEnd;
  }

  /** D-045: 2 s de enfriamiento por jugador; lo que llegue antes se descarta. */
  emote(playerId: string, id: number): void {
    const now = this.clock.now();
    if (!emoteReady(this.lastEmoteAt.get(playerId), now)) return;
    this.lastEmoteAt.set(playerId, now);
    this.sink.broadcast('emote', { player: playerId, id });
  }

  dispose(): void {
    this.clearTimers();
    for (const [, h] of this.botHandles) this.clock.clearTimeout(h);
    for (const [, h] of this.graceHandles) this.clock.clearTimeout(h);
    this.botHandles.clear();
    this.graceHandles.clear();
  }

  // --- salida --------------------------------------------------------------

  viewOf(playerId: string): PlayerView {
    if (!this.state) throw new Error('la partida no ha empezado');
    return viewFor(this.state, playerId);
  }

  private names(): Record<string, string> {
    const out: Record<string, string> = {};
    for (const s of this.seats) out[s.playerId] = s.name;
    return out;
  }

  private pushViews(): void {
    if (!this.state) return;
    // D-010 (MVP): snapshot tras cada cambio. Los eventos siguen mandando la
    // animación; el snapshot garantiza cero desincronización en el gray-box.
    for (const seat of this.seats) {
      if (seat.controller === 'bot' && !seat.token) continue;
      this.sink.send(seat.playerId, 'view', {
        v: viewFor(this.state, seat.playerId),
        names: this.names(),
      });
    }
  }

  pushLobby(): void {
    this.sink.broadcast('lobbyState', {
      code: this.code,
      seats: this.seatList,
      config: { mode: 'classic', ...this.roomConfig },
      canStart: this.canStart,
      started: this.started,
      ...(this.started && this.activeMap ? { map: this.activeMap } : {}),
    });
  }

  /** Instantánea síncrona de la partida si aún no se volcó (una vez por partida, #28). */
  takeReplay(): { replay: ReplayFile; gameNo: number } | undefined {
    if (!this.state || this.dumpedGameNo === this.gameNo) return undefined;
    this.dumpedGameNo = this.gameNo;
    return { replay: this.toReplay(), gameNo: this.gameNo };
  }

  /** Volcado de la partida para `pnpm replay` (docs/02 §7). */
  toReplay(): ReplayFile {
    const s = this.state;
    const totals: Record<string, number> = {};
    for (const p of s?.players ?? []) totals[p.id] = p.totalScore;
    return {
      version: PROTOCOL_VERSION,
      code: this.code,
      seed: this.seed,
      config: s?.config ?? this.buildConfig(),
      playerIds: this.seats.map((x) => x.playerId),
      actions: this.actionLog.slice(),
      finalPhase: s?.phase ?? 'NOT_STARTED',
      finalTotals: totals,
    };
  }
}
