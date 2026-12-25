/**
 * Número con botones − / + a los lados. Lo tecleado es un borrador local: solo se
 * confirma si está en rango, así se puede borrar y reescribir sin mandar valores
 * inválidos; al salir vuelve el último válido.
 */
import { useEffect, useRef, useState } from 'react';

/** Si el servidor no confirma en este tiempo, se vuelve a su valor. */
const ECHO_TIMEOUT_MS = 2000;

type Props = {
  id: string;
  value: number;
  min: number;
  max: number;
  step: number;
  lessLabel: string;
  moreLabel: string;
  disabled?: boolean;
  onCommit: (n: number) => void;
};

export function Stepper(props: Props): JSX.Element {
  const { id, value, min, max, step, lessLabel, moreLabel, disabled = false, onCommit } = props;
  const [draft, setDraft] = useState(String(value));
  const [spoken, setSpoken] = useState('');
  const pending = useRef<number | null>(null);

  // Los ecos intermedios (35 cuando ya se pidió 40) no pisan lo que se está editando.
  useEffect(() => {
    if (pending.current === null) setDraft(String(value));
    else if (pending.current === value) pending.current = null;
  }, [value]);
  useEffect(() => {
    if (pending.current === null) return;
    const id = setTimeout(() => {
      pending.current = null;
      setDraft(String(value));
    }, ECHO_TIMEOUT_MS);
    return () => clearTimeout(id);
  }, [draft, value]);

  const valid = (n: number): boolean => Number.isInteger(n) && n >= min && n <= max;
  const typed = Number(draft);
  // Dos pulsaciones seguidas suman sobre el borrador, sin esperar al eco del servidor.
  // Con un borrador inválido manda lo último pedido, que el servidor quizá aún no ha devuelto.
  const base = valid(typed) ? typed : (pending.current ?? value);

  const edit = (raw: string): void => {
    setDraft(raw);
    const n = Number(raw);
    if (raw === '' || !valid(n) || n === base) return;
    pending.current = n;
    onCommit(n);
  };
  const nudge = (delta: number): void => {
    const next = String(Math.min(max, Math.max(min, base + delta)));
    edit(next);
    setSpoken(next);
  };

  return (
    <div className="stepper">
      <button
        type="button"
        className="pixel-btn stepper-btn"
        aria-label={lessLabel}
        disabled={disabled}
        aria-disabled={base <= min}
        onClick={() => nudge(-step)}
      >
        <svg viewBox="0 0 8 8" aria-hidden="true">
          <path d="M1 3h6v2H1z" />
        </svg>
      </button>
      <input
        id={id}
        className="pixel-input"
        type="number"
        inputMode="numeric"
        min={min}
        max={max}
        value={draft}
        disabled={disabled}
        onChange={(e) => edit(e.target.value)}
        onBlur={() => setDraft(String(base))}
      />
      <button
        type="button"
        className="pixel-btn stepper-btn"
        aria-label={moreLabel}
        disabled={disabled}
        aria-disabled={base >= max}
        onClick={() => nudge(step)}
      >
        <svg viewBox="0 0 8 8" aria-hidden="true">
          <path d="M3 1h2v2h2v2H5v2H3V5H1V3h2z" />
        </svg>
      </button>
      <span className="sr-only" aria-live="polite">
        {spoken}
      </span>
    </div>
  );
}
