const DEFAULT_VOLUME = 0.5;
const VOLUME_KEY = "ttrpg:diceVolume";
const MUTED_KEY = "ttrpg:diceMuted";

export function getDiceSound() {
  const saved = Number(localStorage.getItem(VOLUME_KEY) ?? DEFAULT_VOLUME);
  const volume = Number.isFinite(saved) ? Math.min(1, Math.max(0, saved)) : DEFAULT_VOLUME;
  return { volume, muted: localStorage.getItem(MUTED_KEY) === "true" };
}

type SoundSettings = ReturnType<typeof getDiceSound>;
let context: AudioContext | undefined;
let output: GainNode | undefined;
let clatter: AudioBuffer | undefined;

export function setDiceSound(settings: SoundSettings) {
  localStorage.setItem(MUTED_KEY, String(settings.muted));
  localStorage.setItem(VOLUME_KEY, String(settings.volume));
  if (output) output.gain.value = settings.muted ? 0 : settings.volume;
}

/** Se invoca en un gesto del usuario para habilitar el audio del navegador. */
export function activateDiceSound() {
  if (!window.AudioContext) return;
  try {
    if (!context) {
      context = new AudioContext();
      output = context.createGain();
      output.connect(context.destination);
    }
    if (context.state !== "running") void context.resume().catch(() => {});
  } catch { /* El navegador puede impedir el audio. */ }
}

function makeClatter(ctx: AudioContext): AudioBuffer {
  const rate = ctx.sampleRate;
  const buffer = ctx.createBuffer(1, Math.ceil(rate * 0.6), rate);
  const samples = buffer.getChannelData(0);
  // Golpes cortos y cada vez más suaves de dados sobre la mesa.
  [0, 0.055, 0.13, 0.23, 0.36, 0.51].forEach((start, index) => {
    const first = Math.round(start * rate);
    const frequency = 700 + (index % 3) * 290;
    for (let i = 0; i < Math.floor(0.05 * rate); i++) {
      const t = i / rate;
      const click = Math.sin(2 * Math.PI * frequency * t) + (Math.random() - 0.5) * 1.4;
      samples[first + i] += 0.35 * (1 - index * 0.13) * Math.exp(-t * 140) * click;
    }
  });
  return buffer;
}

export function playDiceSound() {
  if (context?.state !== "running" || !output) return;
  const { volume, muted } = getDiceSound();
  if (muted || !volume) return;
  output.gain.value = volume;
  clatter ??= makeClatter(context);
  const source = context.createBufferSource();
  source.buffer = clatter;
  source.connect(output);
  source.onended = () => source.disconnect();
  source.start();
}
