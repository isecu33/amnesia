import { useEffect, useRef, type KeyboardEvent } from 'react';
import { useSettings } from '../settings/store.js';
import { makeT } from '../i18n/index.js';
import { audio } from '../audio/audio.js';

/** Alturas internas del render pixel (docs/05 §4.6); 0 = sin pixelar. */
const PIXEL_HEIGHTS = [270, 360, 540, 720, 0];

const FOCUSABLE = 'button, select, input';

/** Ajustes accesibles siempre (docs/02 §5.4). */
export function SettingsPanel({
  onClose,
  returnFocus = true,
}: {
  onClose: () => void;
  /** En la mesa no: un botón enfocado se queda con Espacio/Enter, que ahí son atajos. */
  returnFocus?: boolean;
}): JSX.Element {
  const s = useSettings();
  const t = makeT(s.lang);
  const rootRef = useRef<HTMLDivElement>(null);
  const returnFocusRef = useRef(returnFocus);
  returnFocusRef.current = returnFocus;

  // El foco entra al abrir y, fuera de la mesa, vuelve a donde estaba al cerrar.
  useEffect(() => {
    const opener = globalThis.document.activeElement;
    rootRef.current?.querySelector<HTMLElement>(FOCUSABLE)?.focus();
    return () => {
      if (returnFocusRef.current && opener instanceof HTMLElement) opener.focus();
    };
  }, []);

  const onKeyDown = (e: KeyboardEvent): void => {
    // Los atajos de la mesa (window) no deben oír lo que se teclea en Ajustes.
    e.nativeEvent.stopPropagation();
    if (e.key === 'Escape') return onClose();
    if (e.key !== 'Tab') return;
    const items = [...(rootRef.current?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? [])];
    const edge = e.shiftKey ? items[0] : items[items.length - 1];
    const active = globalThis.document.activeElement;
    // Tras pulsar el fondo el foco está en la raíz: desde ahí tampoco se sale.
    if (active !== edge && active !== rootRef.current) return;
    e.preventDefault();
    (e.shiftKey ? items[items.length - 1] : items[0])?.focus();
  };

  return (
    <div
      className="modal"
      role="dialog"
      aria-modal="true"
      aria-label={t('settings')}
      ref={rootRef}
      tabIndex={-1}
      onKeyDown={onKeyDown}
    >
      <div className="modal-body pixel-panel">
        <h3 className="panel-title">{t('settings')}</h3>
        <label>
          {t('language')}
          <select
            className="pixel-input"
            value={s.lang}
            onChange={(e) => s.set({ lang: e.target.value as 'es' | 'en' })}
          >
            <option value="es">ES</option>
            <option value="en">EN</option>
          </select>
        </label>
        <label>
          {t('volume')}
          <input
            type="range"
            min={0}
            max={100}
            value={Math.round(s.volume * 100)}
            onChange={(e) => {
              const v = Number(e.target.value) / 100;
              s.set({ volume: v });
              audio.setVolume(v);
            }}
          />
        </label>
        <label>
          <input
            type="checkbox"
            checked={s.muted}
            onChange={(e) => {
              s.set({ muted: e.target.checked });
              audio.setMuted(e.target.checked);
            }}
          />
          {t('mute')}
        </label>
        <label>
          <input
            type="checkbox"
            checked={s.colorBlind}
            onChange={(e) => s.set({ colorBlind: e.target.checked })}
          />
          {t('colorBlind')}
        </label>
        <label>
          <input
            type="checkbox"
            checked={s.bigNumbers}
            onChange={(e) => s.set({ bigNumbers: e.target.checked })}
          />
          {t('bigNumbers')}
        </label>
        <label>
          <input
            type="checkbox"
            checked={s.subtitles}
            onChange={(e) => s.set({ subtitles: e.target.checked })}
          />
          {t('subtitles')}
        </label>
        <label>
          <input
            type="checkbox"
            checked={s.reducedMotion}
            onChange={(e) => s.set({ reducedMotion: e.target.checked })}
          />
          {t('reducedMotion')}
        </label>
        <label>
          {t('pixelHeight')}
          <select
            className="pixel-input"
            value={s.pixelHeight}
            onChange={(e) => s.set({ pixelHeight: Number(e.target.value) })}
          >
            {PIXEL_HEIGHTS.map((h) => (
              <option key={h} value={h}>
                {h === 0 ? t('pixelNative') : `${h} px`}
              </option>
            ))}
          </select>
        </label>
        <button type="button" className="pixel-btn primary" onClick={onClose}>
          {t('close')}
        </button>
      </div>
    </div>
  );
}
