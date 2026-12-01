import { useState } from "react";
import { activateDiceSound, getDiceSound, setDiceSound } from "../diceSound";

export default function DiceSoundControl() {
  const [settings, setSettings] = useState(getDiceSound);
  const silent = settings.muted || !settings.volume;
  const update = (next: typeof settings) => {
    activateDiceSound();
    setDiceSound(next);
    setSettings(next);
  };
  return (
    <div className="dice-sound-control" role="group" aria-label="Sonido de dados">
      <button type="button" className="mini" aria-pressed={silent} aria-label="Silenciar dados"
        title={silent ? "Activar sonido de dados" : "Silenciar dados"}
        onClick={() => update({ muted: !silent, volume: settings.volume || 0.5 })}>
        {silent ? "🔇" : "🔊"}
      </button>
      <input type="range" min={0} max={100} step={1}
        aria-label="Volumen de dados" title={`Volumen de dados: ${Math.round(settings.volume * 100)} %`}
        value={Math.round(settings.volume * 100)}
        onChange={(event) => update({ muted: false, volume: Number(event.target.value) / 100 })} />
    </div>
  );
}
