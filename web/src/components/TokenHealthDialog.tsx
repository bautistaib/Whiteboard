import { useEffect, useId, useRef, useState } from "react";
import type { TokenHealth } from "../store";

const INITIAL_HEALTH: TokenHealth = { current: 10, max: 10, visible: false };

export default function TokenHealthDialog({
  name, health, configure, onSave, onAdjust, onRemove, onClose,
}: {
  name?: string;
  health?: TokenHealth;
  configure: boolean;
  onSave: (health: TokenHealth) => void;
  onAdjust: (delta: number) => void;
  onRemove: () => void;
  onClose: () => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const saveFormId = useId();
  const initial = health ?? INITIAL_HEALTH;
  const [current, setCurrent] = useState<string>();
  const [maximum, setMaximum] = useState<string>();
  const [visibility, setVisibility] = useState<boolean>();
  const [amount, setAmount] = useState("");
  const currentValue = current ?? String(initial.current);
  const maximumValue = maximum ?? String(initial.max);
  const visible = visibility ?? initial.visible;
  const adjustment = Number(amount);
  const canAdjust = Number.isSafeInteger(adjustment) && adjustment > 0;

  useEffect(() => {
    const node = dialog.current;
    node?.showModal();
    return () => node?.close();
  }, []);

  return (
    <dialog
      ref={dialog}
      className="token-health-dialog"
      aria-labelledby={titleId}
      onKeyDown={(e) => e.stopPropagation()}
      onCancel={(e) => { e.preventDefault(); onClose(); }}
    >
      <div className="token-health-content">
        <h2 id={titleId}>{name ? `Vida de ${name}` : "Vida del token"}</h2>
        <form id={saveFormId} onSubmit={(e) => {
          e.preventDefault();
          onSave({ current: Number(currentValue), max: Number(maximumValue), visible });
        }}>
          <div className="token-health-values">
            <label>
              Vida actual
              <input
                autoFocus type="number" required min={0} max={Number(maximumValue)} step={1}
                value={currentValue} onChange={(e) => setCurrent(e.target.value)}
              />
            </label>
            {configure ? (
              <label>
                Vida máxima
                <input
                  type="number" required min={1} max={Number.MAX_SAFE_INTEGER} step={1}
                  value={maximumValue} onChange={(e) => setMaximum(e.target.value)}
                />
              </label>
            ) : (
              <span className="muted">Máxima {initial.max}</span>
            )}
          </div>
          {configure && (
            <label className="token-health-visibility">
              <input type="checkbox" checked={visible} onChange={(e) => setVisibility(e.target.checked)} />
              Visible para todos
            </label>
          )}
        </form>
        {health && (
          <fieldset className="token-health-adjust">
            <legend>Ajustar vida</legend>
            <div className="token-health-values">
              <label>
                Cantidad
                <input
                  type="number" min={1} max={Number.MAX_SAFE_INTEGER} step={1}
                  value={amount} onChange={(e) => setAmount(e.target.value)}
                />
              </label>
              <button type="button" disabled={!canAdjust} onClick={() => onAdjust(-adjustment)}>Restar</button>
              <button type="button" disabled={!canAdjust} onClick={() => onAdjust(adjustment)}>Sumar</button>
            </div>
          </fieldset>
        )}
        <div className="token-health-actions">
          {configure && health && (
            <button type="button" className="error" onClick={onRemove}>Quitar barra</button>
          )}
          <button type="button" onClick={onClose}>Cancelar</button>
          <button type="submit" form={saveFormId}>Guardar</button>
        </div>
      </div>
    </dialog>
  );
}
