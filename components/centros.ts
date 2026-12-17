/**
 * Centros de atención (misma lista que server_api/agenda_fonoar.py).
 * cuadernilloPropio: el centro entrega su propio cuadernillo (Fonoar), así
 * que la app no genera uno; solo hace el seguimiento del paciente.
 *
 * El centro se guarda en pacientes.centro (texto libre, sin migración).
 * «virtual» es la atención virtual particular (no la de Fonoar): un paciente
 * de Fonoar que se atiende por videollamada sigue con centro Fonoar y su
 * turno con modalidad VIRTUAL. Ver lugarTurno() en agenda/filtrosAgenda.ts.
 */
export interface Centro {
  id: string;
  nombre: string;
  cuadernilloPropio: boolean;
}

export const CENTROS: Centro[] = [
  { id: 'fonoar_la_plata', nombre: 'Fonoar La Plata', cuadernilloPropio: true },
  { id: 'due_brandsen', nombre: 'DUE Brandsen', cuadernilloPropio: false },
  { id: 'virtual', nombre: 'Virtual particular', cuadernilloPropio: false },
  { id: 'otro', nombre: 'Otro lugar', cuadernilloPropio: false },
];

export function centroPorId(id?: string | null): Centro | undefined {
  return CENTROS.find(c => c.id === id);
}

export function nombreCentro(id?: string | null): string {
  return centroPorId(id)?.nombre || '';
}

/**
 * Lugar donde se ve al paciente: los centros más «Fonoar virtual» (paciente
 * de Fonoar atendido por videollamada) y «canto» (alumnos). Solo para mostrar
 * y filtrar; no se guarda.
 */
export type Lugar = 'fonoar_la_plata' | 'fonoar_virtual' | 'due_brandsen' | 'virtual' | 'otro' | 'canto' | 'sin_lugar';

export interface EstiloLugar {
  id: Lugar;
  nombre: string;
  corto: string;
  icono: 'edificio' | 'edificio-video' | 'casa' | 'video' | 'pin' | 'micro' | 'pregunta';
  /** Color base (hex) para bordes, puntos y barras. */
  color: string;
  /** Clases de la etiqueta (claro y noche). */
  chip: string;
  /** Clases del botón de filtro elegido. */
  activo: string;
  /** Avatar con las iniciales. */
  avatar: string;
  /** Texto del nombre del lugar. */
  texto: string;
}

// Paleta nocturna: tonos claros sobre fondo azul oscuro (contraste ≥ 4.5:1
// en modo noche) y tonos oscuros sobre fondo claro en modo día. Cada lugar
// lleva además su ícono, así no depende solo del color.
export const LUGARES: Record<Lugar, EstiloLugar> = {
  fonoar_la_plata: {
    id: 'fonoar_la_plata', nombre: 'Fonoar La Plata', corto: 'Fonoar', icono: 'edificio', color: '#2dd4bf',
    chip: 'bg-teal-50 text-teal-800 border-teal-300 dark:bg-teal-400/10 dark:text-teal-300 dark:border-teal-400/40',
    activo: 'bg-teal-600 text-white border-teal-600 dark:bg-teal-400 dark:text-slate-950 dark:border-teal-400',
    avatar: 'bg-teal-100 text-teal-800 dark:bg-teal-400/15 dark:text-teal-300',
    texto: 'text-teal-700 dark:text-teal-300',
  },
  fonoar_virtual: {
    id: 'fonoar_virtual', nombre: 'Fonoar virtual', corto: 'Fonoar virtual', icono: 'edificio-video', color: '#5eead4',
    chip: 'bg-teal-50 text-teal-800 border-teal-300 border-dashed dark:bg-teal-300/10 dark:text-teal-200 dark:border-teal-300/50',
    activo: 'bg-teal-500 text-white border-teal-500 dark:bg-teal-300 dark:text-slate-950 dark:border-teal-300',
    avatar: 'bg-teal-100 text-teal-800 dark:bg-teal-300/15 dark:text-teal-200',
    texto: 'text-teal-700 dark:text-teal-200',
  },
  due_brandsen: {
    id: 'due_brandsen', nombre: 'DUE Brandsen', corto: 'DUE', icono: 'casa', color: '#fbbf24',
    chip: 'bg-amber-50 text-amber-800 border-amber-300 dark:bg-amber-400/10 dark:text-amber-300 dark:border-amber-400/40',
    activo: 'bg-amber-500 text-white border-amber-500 dark:bg-amber-400 dark:text-slate-950 dark:border-amber-400',
    avatar: 'bg-amber-100 text-amber-800 dark:bg-amber-400/15 dark:text-amber-300',
    texto: 'text-amber-700 dark:text-amber-300',
  },
  virtual: {
    id: 'virtual', nombre: 'Virtual particular', corto: 'Virtual', icono: 'video', color: '#38bdf8',
    chip: 'bg-sky-50 text-sky-800 border-sky-300 dark:bg-sky-400/10 dark:text-sky-300 dark:border-sky-400/40',
    activo: 'bg-sky-600 text-white border-sky-600 dark:bg-sky-400 dark:text-slate-950 dark:border-sky-400',
    avatar: 'bg-sky-100 text-sky-800 dark:bg-sky-400/15 dark:text-sky-300',
    texto: 'text-sky-700 dark:text-sky-300',
  },
  otro: {
    id: 'otro', nombre: 'Otro lugar', corto: 'Otro lugar', icono: 'pin', color: '#a78bfa',
    chip: 'bg-violet-50 text-violet-800 border-violet-300 dark:bg-violet-400/10 dark:text-violet-300 dark:border-violet-400/40',
    activo: 'bg-violet-600 text-white border-violet-600 dark:bg-violet-400 dark:text-slate-950 dark:border-violet-400',
    avatar: 'bg-violet-100 text-violet-800 dark:bg-violet-400/15 dark:text-violet-300',
    texto: 'text-violet-700 dark:text-violet-300',
  },
  canto: {
    id: 'canto', nombre: 'Clase de canto', corto: 'Canto', icono: 'micro', color: '#f472b6',
    chip: 'bg-pink-50 text-pink-800 border-pink-300 dark:bg-pink-400/10 dark:text-pink-300 dark:border-pink-400/40',
    activo: 'bg-pink-600 text-white border-pink-600 dark:bg-pink-400 dark:text-slate-950 dark:border-pink-400',
    avatar: 'bg-pink-100 text-pink-800 dark:bg-pink-400/15 dark:text-pink-300',
    texto: 'text-pink-700 dark:text-pink-300',
  },
  sin_lugar: {
    id: 'sin_lugar', nombre: 'Sin lugar asignado', corto: 'Sin lugar', icono: 'pregunta', color: '#94a3b8',
    chip: 'bg-slate-100 text-slate-700 border-slate-300 dark:bg-slate-400/10 dark:text-slate-300 dark:border-slate-400/30',
    activo: 'bg-slate-600 text-white border-slate-600 dark:bg-slate-300 dark:text-slate-950 dark:border-slate-300',
    avatar: 'bg-slate-100 text-slate-700 dark:bg-slate-400/15 dark:text-slate-300',
    texto: 'text-slate-600 dark:text-slate-300',
  },
};

/** Lugar de un paciente (sin mirar el turno). */
export function lugarPaciente(p?: { centro?: string | null; tipo_atencion?: string | null } | null): Lugar {
  if (p?.tipo_atencion === 'canto') return 'canto';
  const c = p?.centro || '';
  if (c === 'fonoar_la_plata' || c === 'due_brandsen' || c === 'virtual' || c === 'otro') return c;
  return 'sin_lugar';
}

export function estiloLugar(l: Lugar): EstiloLugar {
  return LUGARES[l] || LUGARES.sin_lugar;
}
