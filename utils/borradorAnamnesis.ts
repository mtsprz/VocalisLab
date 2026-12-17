// Borrador local de la anamnesis: lo que se escribe queda guardado en este
// navegador al instante, por paciente, hasta que el servidor confirma que lo
// guardó. Si se cierra la pestaña, se corta internet o falla el guardado, al
// volver a abrir la anamnesis de ese paciente se recupera.
//
// Privacidad: queda solo en este navegador, se borra al guardar con éxito,
// al cerrar sesión y a los 7 días.

const PREFIJO = 'vocalislab_borrador_anamnesis_';
export const VIGENCIA_MS = 7 * 24 * 60 * 60 * 1000;

export interface BorradorAnamnesis {
  guardadoEn: number;
  datos: Record<string, unknown>;
}

function almacen(): Storage | null {
  try {
    return typeof localStorage !== 'undefined' ? localStorage : null;
  } catch {
    return null;
  }
}

/** JSON con las claves ordenadas, para comparar contenidos sin importar el orden. */
export function jsonEstable(v: unknown): string {
  if (v === null || typeof v !== 'object') return JSON.stringify(v ?? null);
  if (Array.isArray(v)) return '[' + v.map(jsonEstable).join(',') + ']';
  const o = v as Record<string, unknown>;
  return '{' + Object.keys(o).sort()
    .filter(k => o[k] !== undefined)
    .map(k => JSON.stringify(k) + ':' + jsonEstable(o[k]))
    .join(',') + '}';
}

export function guardarBorrador(pacienteId: string, datos: Record<string, unknown>, ahora = Date.now()): void {
  const s = almacen();
  if (!s || !pacienteId) return;
  try {
    s.setItem(PREFIJO + pacienteId, JSON.stringify({ guardadoEn: ahora, datos }));
  } catch {
    // Sin espacio o almacenamiento bloqueado: el guardado en el servidor sigue igual.
  }
}

export function leerBorrador(pacienteId: string, ahora = Date.now()): BorradorAnamnesis | null {
  const s = almacen();
  if (!s || !pacienteId) return null;
  try {
    const crudo = s.getItem(PREFIJO + pacienteId);
    if (!crudo) return null;
    const b = JSON.parse(crudo) as BorradorAnamnesis;
    if (!b || typeof b.guardadoEn !== 'number' || !b.datos || typeof b.datos !== 'object'
        || ahora - b.guardadoEn > VIGENCIA_MS) {
      s.removeItem(PREFIJO + pacienteId);
      return null;
    }
    return b;
  } catch {
    try { s.removeItem(PREFIJO + pacienteId); } catch {}
    return null;
  }
}

export function borrarBorrador(pacienteId: string): void {
  const s = almacen();
  if (!s || !pacienteId) return;
  try { s.removeItem(PREFIJO + pacienteId); } catch {}
}

function clavesDeBorradores(s: Storage): string[] {
  const claves: string[] = [];
  for (let i = 0; i < s.length; i++) {
    const k = s.key(i);
    if (k && k.startsWith(PREFIJO)) claves.push(k);
  }
  return claves;
}

/** Cuántos borradores sin guardar hay en este navegador. */
export function cantidadDeBorradores(): number {
  const s = almacen();
  if (!s) return 0;
  try { return clavesDeBorradores(s).length; } catch { return 0; }
}

/** Al cerrar sesión: no deja borradores de ningún paciente en este navegador. */
export function borrarTodosLosBorradores(): void {
  const s = almacen();
  if (!s) return;
  try {
    clavesDeBorradores(s).forEach(k => s.removeItem(k));
  } catch {}
}

/** Hace cuánto, en palabras simples. */
export function haceCuanto(desde: number, ahora = Date.now()): string {
  const min = Math.max(0, Math.round((ahora - desde) / 60000));
  if (min < 1) return 'recién';
  if (min < 60) return `hace ${min} min`;
  const h = Math.round(min / 60);
  if (h < 24) return h === 1 ? 'hace 1 hora' : `hace ${h} horas`;
  const d = Math.round(h / 24);
  return d === 1 ? 'hace 1 día' : `hace ${d} días`;
}
