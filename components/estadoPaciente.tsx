import React, { useState } from 'react';
import { X } from 'lucide-react';
import { fechaCorta } from '../utils/fechas';

/** Estado del paciente (lo calcula server_api/estado_paciente.py): color, sesiones y cambio. */
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

export type Estado = 'evaluacion' | 'tratamiento' | 'reevaluacion' | 'apto' | 'alta';
export interface ResumenEstado {
  paciente_id: string; estado: Estado; nombre_estado: string; automatico: boolean; motivo: string; desde: string;
  cargado: string | null; primera_visita: string | null; evaluacion: string | null; ultima_evaluacion: string | null;
  proxima: string | null; faltan: string[];
  sesiones: { hechas: number; plan: number; conocido: boolean; sin_confirmar: number; faltas: number; canceladas: number };
}

export const ESTADOS: Record<Estado, { nombre: string; punto: string; chip: string; activo: string; ayuda: string }> = {
  evaluacion: { nombre: 'Evaluación', punto: 'bg-sky-500', activo: 'bg-sky-600 text-white border-sky-600',
    chip: 'bg-sky-100 text-sky-800 border-sky-300 dark:bg-sky-500/15 dark:text-sky-200 dark:border-sky-500/40', ayuda: 'Primera sesión' },
  tratamiento: { nombre: 'Tratamiento', punto: 'bg-emerald-500', activo: 'bg-emerald-600 text-white border-emerald-600',
    chip: 'bg-emerald-100 text-emerald-800 border-emerald-300 dark:bg-emerald-500/15 dark:text-emerald-200 dark:border-emerald-500/40', ayuda: 'Viene a sus sesiones' },
  reevaluacion: { nombre: 'Reevaluación', punto: 'bg-orange-500', activo: 'bg-orange-600 text-white border-orange-600',
    chip: 'bg-orange-100 text-orange-800 border-orange-300 dark:bg-orange-500/15 dark:text-orange-200 dark:border-orange-500/40', ayuda: 'Volvió después de un alta: la cuenta de sesiones arranca de nuevo' },
  apto: { nombre: 'Apto fonoaudiológico', punto: 'bg-violet-500', activo: 'bg-violet-600 text-white border-violet-600',
    chip: 'bg-violet-100 text-violet-800 border-violet-300 dark:bg-violet-500/15 dark:text-violet-200 dark:border-violet-500/40', ayuda: 'Una sola sesión de media hora' },
  alta: { nombre: 'Alta', punto: 'bg-slate-400', activo: 'bg-slate-600 text-white border-slate-600',
    chip: 'bg-slate-100 text-slate-700 border-slate-300 dark:bg-white/10 dark:text-slate-200 dark:border-white/20', ayuda: 'Terminó; se conserva toda su historia' },
};
const MOTIVOS = ['Lo mandó el otorrino', 'Cirugía', 'Retoma / continuidad del tratamiento'];

export function ChipEstado({ r, onClick }: { r: ResumenEstado; onClick?: () => void }) {
  const e = ESTADOS[r.estado];
  const contenido = <><span className={`w-2 h-2 rounded-full ${e.punto}`} />{e.nombre}</>;
  const clase = `inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-[11px] font-bold whitespace-nowrap ${e.chip}`;
  return onClick
    ? <button type="button" onClick={onClick} className={`${clase} hover:brightness-95`} title="Cambiar estado">{contenido}</button>
    : <span className={clase}>{contenido}</span>;
}

/** «4 de 8» con un cuadradito por sesión. */
export function Sesiones({ r }: { r: ResumenEstado }) {
  const { hechas, plan, conocido, sin_confirmar } = r.sesiones;
  const punto = ESTADOS[r.estado].punto;
  return (
    <div>
      <p className="font-bold text-slate-800 dark:text-slate-100 whitespace-nowrap">
        {conocido || !hechas ? `${hechas} de ${plan}` : `${hechas} registrada${hechas === 1 ? '' : 's'}`}
        <span className="font-medium text-slate-500 dark:text-slate-400"> {plan === 1 ? 'sesión' : 'sesiones'}</span>
      </p>
      {plan <= 20 && (
        <div className="flex gap-0.5 mt-1" aria-hidden="true">
          {Array.from({ length: plan }, (_, i) => (
            <span key={i} className={`h-1.5 w-2.5 rounded-sm ${i < hechas ? punto : 'bg-slate-200 dark:bg-white/15'}`} />
          ))}
        </div>
      )}
      {!conocido && hechas > 0 && <p className="text-[10px] text-amber-700 dark:text-amber-300 mt-0.5">Falta saber cuántas tuvo antes</p>}
      {sin_confirmar > 0 && <p className="text-[10px] text-amber-700 dark:text-amber-300 mt-0.5">{sin_confirmar} sin confirmar si vino</p>}
    </div>
  );
}

export function Fechas({ r }: { r: ResumenEstado }) {
  const primera = r.evaluacion || r.primera_visita;
  return (
    <dl className="text-[11px] text-slate-600 dark:text-slate-300 space-y-0.5 whitespace-nowrap">
      <div><dt className="inline text-slate-500 dark:text-slate-400">Cargado: </dt><dd className="inline font-semibold">{r.cargado ? fechaCorta(r.cargado) : '—'}</dd></div>
      <div><dt className="inline text-slate-500 dark:text-slate-400">{r.evaluacion ? 'Evaluación: ' : 'Primera visita: '}</dt><dd className="inline font-semibold">{primera ? fechaCorta(primera) : 'todavía no vino'}</dd></div>
      {r.ultima_evaluacion && r.ultima_evaluacion !== r.evaluacion &&
        <div><dt className="inline text-slate-500 dark:text-slate-400">Reevaluación: </dt><dd className="inline font-semibold">{fechaCorta(r.ultima_evaluacion)}</dd></div>}
      {r.proxima && <div><dt className="inline text-slate-500 dark:text-slate-400">Próxima: </dt><dd className="inline font-semibold">{fechaCorta(r.proxima)}</dd></div>}
    </dl>
  );
}

export function CambiarEstado({ r, nombre, onListo, onCerrar }: {
  r: ResumenEstado; nombre: string; onListo: (nuevo: ResumenEstado) => void; onCerrar: () => void;
}) {
  const [estado, setEstado] = useState<Estado>(r.estado);
  const [motivo, setMotivo] = useState(r.motivo);
  const [error, setError] = useState('');
  const [guardando, setGuardando] = useState(false);
  const guardar = async (valor: Estado | '') => {
    setGuardando(true); setError('');
    try {
      const res = await fetch(`${BACKEND_URL}/api/pacientes/${r.paciente_id}/estado`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ estado: valor, motivo: valor ? motivo : '' }) });
      const j = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(j.detail || `Error ${res.status}`);
      onListo(j);
    } catch (e: any) { setError(e?.message || 'No se pudo guardar.'); setGuardando(false); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-4" onClick={onCerrar}>
      <div role="dialog" aria-modal="true" aria-label={`Estado de ${nombre}`} onClick={e => e.stopPropagation()}
        className="w-full max-w-md max-h-[90vh] overflow-y-auto bg-white dark:bg-[#111827] rounded-2xl border border-slate-200 dark:border-slate-700 shadow-2xl p-5">
        <div className="flex items-start justify-between gap-3 mb-3">
          <h3 className="font-bold text-slate-900 dark:text-white">Estado de {nombre}</h3>
          <button onClick={onCerrar} aria-label="Cerrar" className="p-1 text-slate-500 hover:text-slate-800 dark:hover:text-white"><X size={18} /></button>
        </div>
        <div className="space-y-2">
          {(Object.keys(ESTADOS) as Estado[]).map(k => (
            <button key={k} type="button" onClick={() => setEstado(k)} aria-pressed={estado === k}
              className={`w-full flex items-center gap-3 text-left px-3 py-2.5 rounded-xl border ${estado === k ? ESTADOS[k].activo : 'border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-100 hover:bg-slate-50 dark:hover:bg-white/5'}`}>
              <span className={`w-3 h-3 rounded-full shrink-0 ${ESTADOS[k].punto} ring-2 ring-white/70`} />
              <span><span className="block text-sm font-bold">{ESTADOS[k].nombre}</span><span className="block text-[11px] opacity-80">{ESTADOS[k].ayuda}</span></span>
            </button>
          ))}
        </div>
        {estado === 'reevaluacion' && (
          <div className="flex flex-wrap gap-1.5 mt-3">
            {MOTIVOS.map(m => (
              <button key={m} type="button" onClick={() => setMotivo(m)}
                className={`px-2.5 py-1 rounded-full border text-[11px] font-semibold ${motivo === m ? ESTADOS.reevaluacion.activo : ESTADOS.reevaluacion.chip}`}>{m}</button>
            ))}
          </div>
        )}
        <label className="block mt-3 text-xs font-semibold text-slate-600 dark:text-slate-300">Motivo o aclaración (opcional)
          <input value={motivo} onChange={e => setMotivo(e.target.value)} maxLength={200}
            className="mt-1 w-full px-3 py-2 border border-slate-300 dark:border-slate-700 bg-white dark:bg-[#0b0f19] text-slate-900 dark:text-slate-100 rounded-xl text-sm font-normal" />
        </label>
        {error && <p role="alert" className="mt-2 text-xs font-semibold text-red-600 dark:text-red-400">{error}</p>}
        <div className="mt-4 flex flex-wrap justify-end gap-2">
          {!r.automatico && (
            <button type="button" disabled={guardando} onClick={() => guardar('')} title="Lo calcula solo según los turnos"
              className="mr-auto px-3 py-2 text-xs font-bold text-slate-600 dark:text-slate-300 hover:underline">Volver a automático</button>
          )}
          <button type="button" disabled={guardando} onClick={() => guardar(estado)}
            className="px-5 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded-xl text-xs font-bold disabled:opacity-60">{guardando ? 'Guardando…' : 'Guardar'}</button>
        </div>
      </div>
    </div>
  );
}
