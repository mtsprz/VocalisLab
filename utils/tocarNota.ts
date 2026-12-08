// Sonido de piano sintetizado para los teclados de la app (Pitch Meter,
// sala virtual). Un solo AudioContext compartido; cada nota es un puñado de
// armónicos con ataque corto y caída exponencial, como una cuerda percutida.

let ctx: AudioContext | null = null;

function contexto(): AudioContext | null {
  if (typeof window === 'undefined') return null;
  const AC = window.AudioContext || (window as any).webkitAudioContext;
  if (!AC) return null;
  if (!ctx || ctx.state === 'closed') ctx = new AC();
  if (ctx.state === 'suspended') ctx.resume().catch(() => {});
  return ctx;
}

export function midiAFrecuencia(midi: number): number {
  return 440 * Math.pow(2, (midi - 69) / 12);
}

/** Toca la nota MIDI indicada. `duracion` en segundos. */
export function tocarNota(midi: number, duracion = 1.4): void {
  const ac = contexto();
  if (!ac) return;
  const f = midiAFrecuencia(midi);
  const t0 = ac.currentTime + 0.005;
  // Las notas graves suenan más largas, las agudas se apagan antes.
  const dur = duracion * Math.min(1.6, Math.max(0.6, 220 / f + 0.5));

  const salida = ac.createGain();
  salida.gain.setValueAtTime(0.0001, t0);
  salida.gain.exponentialRampToValueAtTime(0.32, t0 + 0.008);
  salida.gain.exponentialRampToValueAtTime(0.12, t0 + 0.25);
  salida.gain.exponentialRampToValueAtTime(0.0001, t0 + dur);

  // Filtro que se cierra con el tiempo: el brillo del golpe se apaga primero.
  const filtro = ac.createBiquadFilter();
  filtro.type = 'lowpass';
  filtro.frequency.setValueAtTime(Math.min(12000, f * 10), t0);
  filtro.frequency.exponentialRampToValueAtTime(Math.min(8000, f * 3), t0 + dur * 0.6);
  filtro.connect(salida);
  salida.connect(ac.destination);

  const armonicos: Array<[number, number]> = [[1, 1], [2, 0.45], [3, 0.22], [4, 0.12], [5, 0.06]];
  for (const [n, amp] of armonicos) {
    const fn = f * n * (1 + 0.0004 * n * n); // leve inarmonicidad de cuerda
    if (fn > ac.sampleRate / 2) continue;
    const osc = ac.createOscillator();
    osc.type = n === 1 ? 'triangle' : 'sine';
    osc.frequency.setValueAtTime(fn, t0);
    const g = ac.createGain();
    g.gain.value = amp;
    osc.connect(g).connect(filtro);
    osc.start(t0);
    osc.stop(t0 + dur + 0.05);
  }
}
