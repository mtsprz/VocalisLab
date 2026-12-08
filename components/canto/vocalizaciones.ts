/**
 * Vocalizaciones de canto: patrones (en semitonos desde la tónica), la
 * secuencia de una rutina (el patrón sube medio tono por repetición hasta la
 * nota tope y opcionalmente vuelve) y el reloj de cada nota.
 *
 * Convención franco-belga como el resto de la app: Do3 = Do central = MIDI 60.
 */
export interface Patron {
  id: string;
  nombre: string;
  intervalos: number[];     // semitonos desde la tónica
  figura: number;           // duración de cada nota, en pulsos
  ultimaLarga?: boolean;    // la última nota dura el doble
  silaba: string;           // sugerencia de vocal / sílaba
}

export const PATRONES: Patron[] = [
  { id: 'escala5', nombre: 'Escala de 5 (1-2-3-4-5-4-3-2-1)', intervalos: [0, 2, 4, 5, 7, 5, 4, 2, 0], figura: 1, ultimaLarga: true, silaba: 'a' },
  { id: 'arpegio', nombre: 'Arpegio (1-3-5-8-5-3-1)', intervalos: [0, 4, 7, 12, 7, 4, 0], figura: 1, ultimaLarga: true, silaba: 'mi-me-ma' },
  { id: 'terceras', nombre: 'Terceras (1-3-2-4-3-5-4-2-1)', intervalos: [0, 4, 2, 5, 4, 7, 5, 2, 0], figura: 1, ultimaLarga: true, silaba: 'u' },
  { id: 'escala9', nombre: 'Escala de 9 (1 … 9 … 1)', intervalos: [0, 2, 4, 5, 7, 9, 11, 12, 14, 12, 11, 9, 7, 5, 4, 2, 0], figura: 0.5, ultimaLarga: true, silaba: 'a' },
  { id: 'staccato', nombre: 'Staccato (1-3-5-3-1)', intervalos: [0, 4, 7, 4, 0], figura: 0.5, silaba: 'ja' },
  { id: 'quinta', nombre: 'Quinta sostenida (1-5-1)', intervalos: [0, 7, 0], figura: 2, silaba: 'o' },
  { id: 'octava', nombre: 'Salto de octava (1-8-1)', intervalos: [0, 12, 0], figura: 2, silaba: 'u-a' },
  { id: 'descenso', nombre: 'Descenso (5-4-3-2-1)', intervalos: [7, 5, 4, 2, 0], figura: 1, ultimaLarga: true, silaba: 'brr / labios' },
  { id: 'cinco_notas_rep', nombre: 'Nota repetida (1-1-1-1-1)', intervalos: [0, 0, 0, 0, 0], figura: 0.5, silaba: 'ma-me-mi-mo-mu' },
];

export interface Paso {
  midi: number;
  inicio: number;   // segundos desde el comienzo
  dur: number;      // segundos
  tonica: number;   // MIDI de la tónica de esta repetición
  rep: number;      // número de repetición
  indice: number;   // índice dentro del patrón
  canta: boolean;   // false = nota del piano antes de que cante (modo «escuchar y repetir»)
}

export interface OpcionesRutina {
  patron: Patron;
  desde: number;        // tónica inicial (MIDI)
  hasta: number;        // tónica tope (MIDI)
  bpm: number;
  volver: boolean;      // al llegar al tope, bajar de nuevo
  modo: 'acompanar' | 'repetir';
  pausaPulsos?: number; // pulsos entre repeticiones
}

/** Tónicas de cada repetición: sube de a medio tono (y baja si `volver`). */
export function tonicas(desde: number, hasta: number, volver: boolean): number[] {
  const paso = hasta >= desde ? 1 : -1;
  const ida: number[] = [];
  for (let m = desde; paso > 0 ? m <= hasta : m >= hasta; m += paso) ida.push(m);
  return volver ? [...ida, ...ida.slice(0, -1).reverse()] : ida;
}

/** Todas las notas de la rutina con su tiempo. */
export function secuencia(o: OpcionesRutina): Paso[] {
  const pulso = 60 / Math.max(30, Math.min(240, o.bpm));
  const pausa = (o.pausaPulsos ?? 2) * pulso;
  const pasos: Paso[] = [];
  let t = 0;
  tonicas(o.desde, o.hasta, o.volver).forEach((tonica, rep) => {
    const vueltas = o.modo === 'repetir' ? [false, true] : [true];
    for (const canta of vueltas) {
      o.patron.intervalos.forEach((iv, indice) => {
        const ultima = indice === o.patron.intervalos.length - 1;
        const dur = o.patron.figura * pulso * (ultima && o.patron.ultimaLarga ? 2 : 1);
        pasos.push({ midi: tonica + iv, inicio: t, dur, tonica, rep, indice, canta });
        t += dur;
      });
      t += canta ? pausa : pulso;  // respiro antes de repetir o de la próxima
    }
  });
  return pasos;
}

export function duracionTotal(pasos: Paso[]): number {
  const u = pasos[pasos.length - 1];
  return u ? u.inicio + u.dur : 0;
}

/** Paso que suena en el instante t (o null en un silencio). */
export function pasoEn(pasos: Paso[], t: number): Paso | null {
  for (const p of pasos) if (t >= p.inicio && t < p.inicio + p.dur) return p;
  return null;
}
