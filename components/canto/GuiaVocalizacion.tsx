import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Play, Pause, Square, Maximize2, Minimize2, Mic, MicOff, Save, Minus, Plus } from 'lucide-react';
import { tocarNota } from '../../utils/tocarNota';
import { SuavizadorF0, cents, hzAMidi, midiAHz, nombreNota, yin } from '../../utils/pitch';
import { OpcionesRutina, PATRONES, Paso, duracionTotal, pasoEn, secuencia } from './vocalizaciones';

/**
 * Guía de vocalización en vivo para las clases de canto.
 * - Presencial: suena en los parlantes y el alumno ve la nota y el teclado.
 * - Virtual: «Pantalla completa» y compartir esa pestaña en la videollamada
 *   (con el audio de la pestaña) para que el alumno vea y escuche la guía.
 * El micrófono es opcional: muestra la nota que canta el alumno y cuántos
 * cents se aleja de la nota de la guía.
 */
export interface RutinaGuardada {
  id?: string; nombre: string; patron: string; desde: string; hasta: string; tempo: string; vocal: string;
}

interface Props {
  grave?: number;            // tesitura del alumno (MIDI), si la tiene
  agudo?: number;
  rutinaInicial?: RutinaGuardada | null;
  onGuardar?: (r: RutinaGuardada) => void;
}

const NOTAS = Array.from({ length: 49 }, (_, i) => 36 + i); // Do1–Do5
const NEGRAS = new Set([1, 3, 6, 8, 10]);

function Teclado({ desde, hasta, activa, cantada }: { desde: number; hasta: number; activa: number | null; cantada: number | null }) {
  const blancas = [] as number[];
  for (let m = desde; m <= hasta; m++) if (!NEGRAS.has(((m % 12) + 12) % 12)) blancas.push(m);
  const ancho = 100 / Math.max(1, blancas.length);
  const xDe = (m: number) => blancas.indexOf(m) * ancho;
  const color = (m: number, negra: boolean) =>
    m === activa ? '#6366f1' : cantada !== null && m === cantada ? '#10b981' : negra ? '#1f2937' : '#ffffff';
  return (
    <svg viewBox="0 0 100 30" preserveAspectRatio="none" className="w-full h-28 md:h-36 select-none">
      {blancas.map(m => (
        <g key={m}>
          <rect x={xDe(m)} y={0} width={ancho} height={30} fill={color(m, false)} stroke="#9ca3af" strokeWidth={0.15} />
          {((m % 12) + 12) % 12 === 0 && (
            <text x={xDe(m) + ancho / 2} y={28} fontSize={2.2} textAnchor="middle" fill="#6b7280">{nombreNota(m)}</text>
          )}
        </g>
      ))}
      {Array.from({ length: hasta - desde + 1 }, (_, i) => desde + i)
        .filter(m => NEGRAS.has(((m % 12) + 12) % 12) && blancas.includes(m - 1))
        .map(m => (
          <rect key={m} x={xDe(m - 1) + ancho * 0.65} y={0} width={ancho * 0.7} height={18} rx={0.4} fill={color(m, true)} />
        ))}
    </svg>
  );
}

export default function GuiaVocalizacion({ grave, agudo, rutinaInicial, onGuardar }: Props) {
  const [patronId, setPatronId] = useState(rutinaInicial?.patron || 'escala5');
  const [desde, setDesde] = useState(Number(rutinaInicial?.desde) || grave || 55);   // Sol2
  const [hasta, setHasta] = useState(Number(rutinaInicial?.hasta) || (agudo ? agudo - 7 : 67)); // Sol3
  const [bpm, setBpm] = useState(Number(rutinaInicial?.tempo) || 90);
  const [volver, setVolver] = useState(true);
  const [modo, setModo] = useState<'acompanar' | 'repetir'>('acompanar');
  const patron = PATRONES.find(p => p.id === patronId) || PATRONES[0];
  const [vocal, setVocal] = useState(rutinaInicial?.vocal || patron.silaba);
  const [tocando, setTocando] = useState(false);
  const [t, setT] = useState(0);
  const [pantalla, setPantalla] = useState(false);
  const [mic, setMic] = useState(false);
  const [cantadaHz, setCantadaHz] = useState<number | null>(null);
  const [errorMic, setErrorMic] = useState('');

  const caja = useRef<HTMLDivElement>(null);
  const reloj = useRef<{ inicio: number; offset: number; ultimo: number }>({ inicio: 0, offset: 0, ultimo: -1 });
  const raf = useRef<number>(0);
  const micRef = useRef<{ stream?: MediaStream; ctx?: AudioContext; an?: AnalyserNode; raf?: number }>({});

  const opciones: OpcionesRutina = { patron, desde, hasta, bpm, volver, modo };
  const pasos: Paso[] = useMemo(() => secuencia(opciones), [patronId, desde, hasta, bpm, volver, modo]); // eslint-disable-line
  const total = duracionTotal(pasos);
  const actual = pasoEn(pasos, t);
  const proxima = pasos.find(p => p.inicio > t) || null;

  // Reloj de la rutina: dispara cada nota cuando el tiempo la alcanza.
  useEffect(() => {
    if (!tocando) return;
    const tick = () => {
      const ahora = reloj.current.offset + (performance.now() - reloj.current.inicio) / 1000;
      for (let i = reloj.current.ultimo + 1; i < pasos.length && pasos[i].inicio <= ahora; i++) {
        const p = pasos[i];
        // En «escuchar y repetir» el piano no toca mientras canta el alumno.
        if ((modo === 'acompanar' || !p.canta) && ahora - p.inicio < 0.25) tocarNota(p.midi, Math.max(0.5, p.dur * 1.1));
        reloj.current.ultimo = i;
      }
      setT(ahora);
      if (ahora >= total + 0.3) { setTocando(false); setT(0); reloj.current = { inicio: 0, offset: 0, ultimo: -1 }; return; }
      raf.current = requestAnimationFrame(tick);
    };
    raf.current = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf.current);
  }, [tocando, pasos, total, modo]);

  const play = () => {
    reloj.current.inicio = performance.now();
    reloj.current.offset = t;
    reloj.current.ultimo = pasos.findIndex(p => p.inicio >= t) - 1;
    if (reloj.current.ultimo < -1) reloj.current.ultimo = pasos.length;
    setTocando(true);
  };
  const pausa = () => setTocando(false);
  const parar = () => { setTocando(false); setT(0); reloj.current = { inicio: 0, offset: 0, ultimo: -1 }; };
  // Cambiar algo de la rutina la reinicia (la secuencia ya es otra).
  useEffect(() => { parar(); }, [patronId, desde, hasta, bpm, volver, modo]); // eslint-disable-line

  // Pantalla completa (para compartir en la videollamada).
  useEffect(() => {
    const f = () => setPantalla(Boolean(document.fullscreenElement));
    document.addEventListener('fullscreenchange', f);
    return () => document.removeEventListener('fullscreenchange', f);
  }, []);
  const alternarPantalla = () => {
    if (document.fullscreenElement) document.exitFullscreen().catch(() => {});
    else caja.current?.requestFullscreen?.().catch(() => {});
  };

  // Micrófono: nota que canta el alumno.
  useEffect(() => {
    if (!mic) return;
    let vivo = true;
    const suave = new SuavizadorF0(2, 5);
    (async () => {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: false, autoGainControl: false } });
        if (!vivo) { stream.getTracks().forEach(tr => tr.stop()); return; }
        const AC = window.AudioContext || (window as any).webkitAudioContext;
        const ctx = new AC();
        const an = ctx.createAnalyser();
        an.fftSize = 2048;
        ctx.createMediaStreamSource(stream).connect(an);
        micRef.current = { stream, ctx, an };
        const buf = new Float32Array(an.fftSize);
        const leer = () => {
          an.getFloatTimeDomainData(buf);
          let e = 0;
          for (let i = 0; i < buf.length; i++) e += buf[i] * buf[i];
          const hz = Math.sqrt(e / buf.length) > 0.01 ? yin(buf, ctx.sampleRate, 70, 1100) : null;
          setCantadaHz(suave.agregar(hz));
          micRef.current.raf = requestAnimationFrame(leer);
        };
        leer();
      } catch {
        setErrorMic('No se pudo usar el micrófono (revisá el permiso del navegador).');
        setMic(false);
      }
    })();
    return () => {
      vivo = false;
      const m = micRef.current;
      if (m.raf) cancelAnimationFrame(m.raf);
      m.stream?.getTracks().forEach(tr => tr.stop());
      m.ctx?.close().catch(() => {});
      micRef.current = {};
      setCantadaHz(null);
    };
  }, [mic]);

  const objetivo = actual ? actual.midi : null;
  const midiCantado = cantadaHz ? Math.round(hzAMidi(cantadaHz)) : null;
  const desvio = cantadaHz && objetivo !== null ? Math.round(cents(cantadaHz, midiAHz(objetivo))) : null;
  const tecladoDesde = Math.min(desde, hasta) - 2;
  const tecladoHasta = Math.max(desde, hasta) + Math.max(...patron.intervalos) + 2;
  const silabas = vocal.split(/[-\s/]+/).filter(Boolean);
  const silaba = actual && silabas.length ? silabas[actual.indice % silabas.length] : '';

  const sel = 'px-2 py-1.5 rounded-lg bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 text-xs';
  return (
    <div ref={caja} className={`rounded-2xl border border-pink-200 dark:border-pink-900/40 ${pantalla ? 'bg-gray-950 p-8 flex flex-col justify-center gap-6 text-white' : 'bg-white/80 dark:bg-white/[0.04] p-4 space-y-4'}`}>
      {!pantalla && (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2 text-xs">
          <label className="col-span-2 flex flex-col gap-1">Patrón
            <select className={sel} value={patronId} onChange={e => { setPatronId(e.target.value); setVocal(PATRONES.find(p => p.id === e.target.value)?.silaba || ''); }}>
              {PATRONES.map(p => <option key={p.id} value={p.id}>{p.nombre}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1">Vocal / sílabas
            <input className={sel} value={vocal} onChange={e => setVocal(e.target.value)} placeholder="mi-me-ma" />
          </label>
          <label className="flex flex-col gap-1">Tempo ({bpm} ppm)
            <input type="range" min={50} max={160} value={bpm} onChange={e => setBpm(Number(e.target.value))} />
          </label>
          <label className="flex flex-col gap-1">Empieza en
            <select className={sel} value={desde} onChange={e => setDesde(Number(e.target.value))}>
              {NOTAS.map(m => <option key={m} value={m}>{nombreNota(m)}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1">Sube hasta
            <select className={sel} value={hasta} onChange={e => setHasta(Number(e.target.value))}>
              {NOTAS.map(m => <option key={m} value={m}>{nombreNota(m)}</option>)}
            </select>
          </label>
          <label className="flex flex-col gap-1">Modo
            <select className={sel} value={modo} onChange={e => setModo(e.target.value as any)}>
              <option value="acompanar">El piano acompaña</option>
              <option value="repetir">Escuchar y repetir</option>
            </select>
          </label>
          <label className="flex items-center gap-2 mt-5">
            <input type="checkbox" checked={volver} onChange={e => setVolver(e.target.checked)} /> Subir y volver a bajar
          </label>
          {(grave || agudo) && (
            <p className="col-span-2 md:col-span-4 text-[11px] text-gray-500">
              Tesitura del alumno: {grave ? nombreNota(grave) : '?'} – {agudo ? nombreNota(agudo) : '?'}.
              {agudo && hasta + Math.max(...patron.intervalos) > agudo && (
                <span className="text-amber-600"> Ojo: con este patrón la nota más aguda ({nombreNota(hasta + Math.max(...patron.intervalos))}) pasa su tope.</span>
              )}
            </p>
          )}
        </div>
      )}

      {/* Lo que ve el alumno */}
      <div className="text-center">
        <p className={`${pantalla ? 'text-lg' : 'text-xs'} uppercase tracking-widest text-pink-500 font-bold`}>
          {actual ? (modo === 'repetir' ? (actual.canta ? 'Ahora vos' : 'Escuchá') : 'Cantá') : tocando ? 'Respirá' : patron.nombre}
        </p>
        <p className={`${pantalla ? 'text-8xl' : 'text-5xl'} font-black ${pantalla ? 'text-white' : 'text-gray-900 dark:text-white'} tabular-nums`}>
          {actual ? nombreNota(actual.midi) : proxima && tocando ? nombreNota(proxima.midi) : '—'}
        </p>
        {silaba && <p className={`${pantalla ? 'text-4xl' : 'text-xl'} font-bold text-pink-400 mt-1`}>{silaba}</p>}
        {actual && (
          <div className="flex justify-center gap-1.5 mt-3">
            {patron.intervalos.map((_, i) => (
              <span key={i} className={`h-2.5 w-2.5 rounded-full ${i === actual.indice ? 'bg-indigo-500 scale-125' : i < actual.indice ? 'bg-indigo-300' : 'bg-gray-300 dark:bg-gray-600'}`} />
            ))}
          </div>
        )}
        {mic && (
          <p className={`mt-3 ${pantalla ? 'text-2xl' : 'text-sm'} font-semibold`}>
            {midiCantado === null ? <span className="text-gray-400">Esperando la voz…</span> : (
              <>
                Cantás <span className="text-emerald-500">{nombreNota(midiCantado)}</span>
                {desvio !== null && (
                  <span className={Math.abs(desvio) <= 25 ? 'text-emerald-500' : Math.abs(desvio) <= 50 ? 'text-amber-500' : 'text-red-500'}>
                    {' '}{Math.abs(desvio) <= 25 ? '✓ afinado' : `${desvio > 0 ? '+' : ''}${desvio} cents ${desvio > 0 ? '(alto)' : '(bajo)'}`}
                  </span>
                )}
              </>
            )}
          </p>
        )}
      </div>

      <Teclado desde={tecladoDesde} hasta={tecladoHasta} activa={actual?.midi ?? null} cantada={midiCantado} />

      <div className="h-1.5 rounded-full bg-gray-200 dark:bg-gray-700 overflow-hidden">
        <div className="h-full bg-pink-500 transition-[width] duration-100" style={{ width: `${total ? (100 * t) / total : 0}%` }} />
      </div>

      <div className="flex flex-wrap items-center justify-center gap-2">
        {!tocando ? (
          <button onClick={play} className="px-4 py-2 rounded-xl bg-pink-600 hover:bg-pink-500 text-white text-sm font-bold flex items-center gap-2"><Play size={16} /> {t > 0 ? 'Seguir' : 'Empezar'}</button>
        ) : (
          <button onClick={pausa} className="px-4 py-2 rounded-xl bg-amber-500 hover:bg-amber-400 text-white text-sm font-bold flex items-center gap-2"><Pause size={16} /> Pausa</button>
        )}
        <button onClick={parar} className="px-3 py-2 rounded-xl bg-gray-200 dark:bg-gray-700 text-sm font-bold flex items-center gap-2"><Square size={14} /> Parar</button>
        <button onClick={() => { setDesde(d => d - 1); setHasta(h => h - 1); }} title="Bajar medio tono" className="px-2 py-2 rounded-xl bg-gray-200 dark:bg-gray-700"><Minus size={14} /></button>
        <button onClick={() => { setDesde(d => d + 1); setHasta(h => h + 1); }} title="Subir medio tono" className="px-2 py-2 rounded-xl bg-gray-200 dark:bg-gray-700"><Plus size={14} /></button>
        <button onClick={() => { setErrorMic(''); setMic(m => !m); }} className={`px-3 py-2 rounded-xl text-sm font-bold flex items-center gap-2 ${mic ? 'bg-emerald-600 text-white' : 'bg-gray-200 dark:bg-gray-700'}`}>
          {mic ? <Mic size={14} /> : <MicOff size={14} />} {mic ? 'Afinación en vivo' : 'Ver afinación'}
        </button>
        <button onClick={alternarPantalla} className="px-3 py-2 rounded-xl bg-gray-200 dark:bg-gray-700 text-sm font-bold flex items-center gap-2">
          {pantalla ? <Minimize2 size={14} /> : <Maximize2 size={14} />} {pantalla ? 'Salir' : 'Pantalla completa'}
        </button>
        {onGuardar && !pantalla && (
          <button onClick={() => onGuardar({ nombre: `${patron.nombre} · ${nombreNota(desde)}–${nombreNota(hasta)}`, patron: patron.id,
            desde: String(desde), hasta: String(hasta), tempo: String(bpm), vocal })}
            className="px-3 py-2 rounded-xl bg-indigo-600 hover:bg-indigo-500 text-white text-sm font-bold flex items-center gap-2">
            <Save size={14} /> Guardar en su rutina
          </button>
        )}
      </div>
      {errorMic && <p className="text-xs text-red-500 text-center">{errorMic}</p>}
      {!pantalla && (
        <p className="text-[11px] text-gray-500 text-center">
          Clase virtual: tocá «Pantalla completa» y compartí esta pestaña en la videollamada con «compartir audio de la pestaña»,
          así el alumno ve la nota y escucha el piano.
        </p>
      )}
    </div>
  );
}
