import React, { useEffect, useRef, useState } from 'react';
import { Upload, Save } from 'lucide-react';
import { hzAMidi, nombreNota, yin } from '../../utils/pitch';

/**
 * Análisis de una grabación cantada (la que el alumno manda por WhatsApp:
 * .ogg/.opus, .m4a, .mp3, .wav). Todo se calcula en el navegador, el audio
 * no se sube: contorno de afinación sobre las notas, extensión usada,
 * nota central (tesitura), afinación de las notas sostenidas y vibrato.
 */
export interface ResultadoCanto {
  duracion: number;
  conVoz: number;            // % del tiempo con voz cantada
  grave: number; agudo: number; centro: number; // MIDI (percentiles 5, 95 y mediana)
  afinacion: number | null;  // desvío medio (cents) de las notas sostenidas respecto de la nota más cercana
  sostenidas: number;
  vibrato: { hz: number; cents: number } | null;
  contorno: { t: number; midi: number | null }[];
}

const PASO = 0.02; // 20 ms

export function analizarMuestras(datos: Float32Array, sr: number): ResultadoCanto {
  const ventana = 2048;
  const salto = Math.round(sr * PASO);
  const contorno: { t: number; midi: number | null }[] = [];
  for (let i = 0; i + ventana < datos.length; i += salto) {
    const bloque = datos.subarray(i, i + ventana);
    let e = 0;
    for (let j = 0; j < bloque.length; j++) e += bloque[j] * bloque[j];
    const hz = Math.sqrt(e / bloque.length) > 0.008 ? yin(bloque, sr, 70, 1100, 0.12) : null;
    contorno.push({ t: i / sr, midi: hz ? hzAMidi(hz) : null });
  }
  // Saltos aislados de octava: mediana de 5 cuadros.
  const lim = contorno.map((c, i) => {
    if (c.midi === null) return c;
    const vec = contorno.slice(Math.max(0, i - 2), i + 3).map(x => x.midi).filter((x): x is number => x !== null).sort((a, b) => a - b);
    return { t: c.t, midi: vec[Math.floor(vec.length / 2)] };
  });
  const voz = lim.map(c => c.midi).filter((x): x is number => x !== null);
  const ord = [...voz].sort((a, b) => a - b);
  const pct = (p: number) => ord.length ? ord[Math.min(ord.length - 1, Math.floor(p * ord.length))] : 0;
  // Notas sostenidas: tramos de 300 ms o más dentro de ±50 cents.
  const desvios: number[] = [];
  let sostenidas = 0;
  let vibratos: { hz: number; cents: number }[] = [];
  let ini = 0;
  for (let i = 1; i <= lim.length; i++) {
    const a = lim[ini]?.midi, b = lim[i]?.midi;
    const corta = i === lim.length || b == null || a == null || Math.abs(b - a) > 0.5;
    if (!corta) continue;
    const tramo = lim.slice(ini, i).map(x => x.midi).filter((x): x is number => x !== null);
    if (tramo.length * PASO >= 0.3) {
      sostenidas++;
      const medio = tramo.reduce((s, x) => s + x, 0) / tramo.length;
      desvios.push(Math.abs(medio - Math.round(medio)) * 100);
      // Vibrato: cruces por la media → frecuencia; amplitud = desvío típico.
      let cruces = 0;
      for (let k = 1; k < tramo.length; k++) if ((tramo[k] - medio) * (tramo[k - 1] - medio) < 0) cruces++;
      const f = cruces / 2 / (tramo.length * PASO);
      const amp = Math.sqrt(tramo.reduce((s, x) => s + (x - medio) ** 2, 0) / tramo.length) * 100 * Math.SQRT2;
      if (f >= 4 && f <= 8 && amp >= 15 && tramo.length * PASO >= 0.6) vibratos.push({ hz: f, cents: amp });
    }
    ini = i;
  }
  const media = (xs: number[]) => xs.reduce((s, x) => s + x, 0) / xs.length;
  return {
    duracion: datos.length / sr,
    conVoz: lim.length ? Math.round((100 * voz.length) / lim.length) : 0,
    grave: pct(0.05), agudo: pct(0.95), centro: pct(0.5),
    afinacion: desvios.length ? Math.round(media(desvios)) : null,
    sostenidas,
    vibrato: vibratos.length ? { hz: Math.round(media(vibratos.map(v => v.hz)) * 10) / 10, cents: Math.round(media(vibratos.map(v => v.cents))) } : null,
    contorno: lim,
  };
}

function Contorno({ r }: { r: ResultadoCanto }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const c = ref.current;
    if (!c) return;
    const g = c.getContext('2d');
    if (!g) return;
    const W = (c.width = c.clientWidth * 2), H = (c.height = 400);
    const lo = Math.floor(r.grave) - 3, hi = Math.ceil(r.agudo) + 3;
    const y = (m: number) => H - ((m - lo) / Math.max(1, hi - lo)) * H;
    g.clearRect(0, 0, W, H);
    g.font = '20px sans-serif';
    for (let m = lo; m <= hi; m++) {
      g.strokeStyle = m % 12 === 0 ? 'rgba(236,72,153,0.5)' : 'rgba(156,163,175,0.25)';
      g.beginPath(); g.moveTo(0, y(m)); g.lineTo(W, y(m)); g.stroke();
      if (m % 12 === 0 || m % 12 === 7) { g.fillStyle = '#9ca3af'; g.fillText(nombreNota(m), 4, y(m) - 4); }
    }
    g.strokeStyle = '#6366f1'; g.lineWidth = 3;
    g.beginPath();
    let antes = false;
    r.contorno.forEach(p => {
      const x = (p.t / Math.max(0.1, r.duracion)) * W;
      if (p.midi === null) { antes = false; return; }
      if (antes) g.lineTo(x, y(p.midi)); else g.moveTo(x, y(p.midi));
      antes = true;
    });
    g.stroke();
  }, [r]);
  return <canvas ref={ref} className="w-full h-[200px] rounded-xl bg-gray-50 dark:bg-gray-900" />;
}

export function textoResultado(r: ResultadoCanto, nombre: string): string {
  return [`Grabación «${nombre}» (${Math.round(r.duracion)} s): extensión usada ${nombreNota(r.grave)}–${nombreNota(r.agudo)}`,
    `centro ${nombreNota(r.centro)}`,
    r.afinacion !== null ? `afinación de notas sostenidas ±${r.afinacion} cents (${r.sostenidas} notas)` : 'sin notas sostenidas medibles',
    r.vibrato ? `vibrato ${r.vibrato.hz} Hz, ±${r.vibrato.cents} cents` : 'sin vibrato regular'].join(', ') + '.';
}

export default function AnalizarGrabacion({ onGuardar }: { onGuardar?: (texto: string) => void }) {
  const [res, setRes] = useState<ResultadoCanto | null>(null);
  const [nombre, setNombre] = useState('');
  const [url, setUrl] = useState('');
  const [estado, setEstado] = useState('');

  const cargar = async (f: File) => {
    setRes(null); setEstado('Analizando…'); setNombre(f.name);
    if (url) URL.revokeObjectURL(url);
    setUrl(URL.createObjectURL(f));
    try {
      const AC = window.AudioContext || (window as any).webkitAudioContext;
      const ctx = new AC();
      const buf = await ctx.decodeAudioData(await f.arrayBuffer());
      ctx.close().catch(() => {});
      // Mezcla a mono y limita a 5 minutos.
      const n = Math.min(buf.length, buf.sampleRate * 300);
      const mono = new Float32Array(n);
      for (let ch = 0; ch < buf.numberOfChannels; ch++) {
        const d = buf.getChannelData(ch);
        for (let i = 0; i < n; i++) mono[i] += d[i] / buf.numberOfChannels;
      }
      await new Promise(r => setTimeout(r, 20));
      const r = analizarMuestras(mono, buf.sampleRate);
      setRes(r);
      setEstado(r.conVoz < 10 ? 'Casi no se detecta voz cantada: probá con otra grabación.' : '');
    } catch {
      setEstado('No se pudo leer el audio. Si vino de WhatsApp en .opus y el navegador no lo abre, probá desde Chrome.');
    }
  };

  return (
    <div className="space-y-3">
      <label className="flex items-center justify-center gap-2 p-5 rounded-2xl border-2 border-dashed border-pink-300 dark:border-pink-800 cursor-pointer hover:bg-pink-50 dark:hover:bg-pink-950/20 text-sm font-semibold text-pink-700 dark:text-pink-300">
        <Upload size={18} /> Elegí la grabación (audio de WhatsApp, mp3, m4a, wav)
        <input type="file" accept="audio/*,.opus,.ogg,.m4a" className="hidden" onChange={e => e.target.files?.[0] && cargar(e.target.files[0])} />
      </label>
      {estado && <p className="text-xs text-gray-500">{estado}</p>}
      {url && <audio controls src={url} className="w-full" />}
      {res && (
        <>
          <Contorno r={res} />
          <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-center">
            {[['Extensión usada', `${nombreNota(res.grave)} – ${nombreNota(res.agudo)}`],
              ['Centro (tesitura)', nombreNota(res.centro)],
              ['Afinación sostenida', res.afinacion !== null ? `±${res.afinacion} cents` : '—'],
              ['Vibrato', res.vibrato ? `${res.vibrato.hz} Hz · ±${res.vibrato.cents}¢` : '—']].map(([k, v]) => (
              <div key={k} className="p-3 rounded-xl bg-gray-50 dark:bg-white/5">
                <p className="text-[10px] uppercase tracking-wider text-gray-500">{k}</p>
                <p className="text-sm font-bold text-gray-900 dark:text-white">{v}</p>
              </div>
            ))}
          </div>
          <p className="text-[11px] text-gray-500">
            Afinación: cuánto se apartan las notas sostenidas de la nota temperada más cercana (hasta ±15 cents es muy afinado;
            más de ±35 se escucha desafinado). Es una referencia: una canción con portamentos o efectos da valores más altos.
          </p>
          {onGuardar && (
            <button onClick={() => onGuardar(textoResultado(res, nombre))}
              className="px-3 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-bold flex items-center gap-2">
              <Save size={14} /> Guardar en la bitácora del alumno
            </button>
          )}
        </>
      )}
    </div>
  );
}
