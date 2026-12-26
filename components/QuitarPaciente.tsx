import React, { useEffect, useState } from 'react';
import { Archive, Loader2, Trash2, X } from 'lucide-react';

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

interface Revision {
  nombre: string;
  turnos: number;
  tiene: string[];
  sin_revisar: string[];
  datos: string[];
  se_puede_borrar: boolean;
}

/**
 * Sacar a alguien de la lista. Archivar conserva todo; borrar solo se ofrece cuando la
 * ficha está vacía (se cargó por error). El servidor lo vuelve a revisar antes de borrar.
 */
const QuitarPaciente: React.FC<{
  paciente: { id: string; nombre: string };
  onCerrar: () => void;
  onListo: () => void;
}> = ({ paciente, onCerrar, onListo }) => {
  const [rev, setRev] = useState<Revision | null>(null);
  const [error, setError] = useState('');
  const [ocupado, setOcupado] = useState(false);

  useEffect(() => {
    let vigente = true;
    fetch(`${BACKEND_URL}/api/pacientes/${paciente.id}/revision-borrado`)
      .then(async r => {
        const d = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(d.detail || `error ${r.status}`);
        if (vigente) setRev(d);
      })
      .catch(e => { if (vigente) setError(`No se pudo revisar la ficha: ${e?.message || 'sin conexión'}`); });
    return () => { vigente = false; };
  }, [paciente.id]);

  const hacer = async (ruta: string) => {
    setOcupado(true);
    setError('');
    try {
      const r = await fetch(`${BACKEND_URL}/api/pacientes/${paciente.id}${ruta}`, { method: 'DELETE' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || `error ${r.status}`);
      onListo();
    } catch (e: any) {
      setError(e?.message || 'Sin conexión.');
      setOcupado(false);
    }
  };

  const turnos = rev ? `${rev.turnos} ${rev.turnos === 1 ? 'turno' : 'turnos'}` : '';
  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4" onClick={() => !ocupado && onCerrar()}>
      <div role="dialog" aria-modal="true" aria-label={`Quitar a ${paciente.nombre}`} onClick={e => e.stopPropagation()}
        className="w-full max-w-md rounded-2xl bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-700 p-5 space-y-4 shadow-xl">
        <div className="flex items-start justify-between gap-3">
          <h3 className="text-base font-semibold text-slate-900 dark:text-slate-100">Quitar a {paciente.nombre}</h3>
          <button onClick={onCerrar} disabled={ocupado} aria-label="Cerrar" className="p-1 text-slate-400 hover:text-slate-600"><X size={18} /></button>
        </div>
        {!rev && !error && (
          <p className="flex items-center gap-2 text-sm text-slate-500"><Loader2 size={15} className="animate-spin" /> Revisando qué tiene cargado…</p>
        )}
        {rev && (
          <div className="space-y-2 text-sm text-slate-600 dark:text-slate-300">
            <p><b>Archivar</b> lo saca de la lista y conserva todo.</p>
            {rev.se_puede_borrar ? (
              <p><b>Borrar</b> es para una ficha cargada por error: no tiene nada clínico. Se borra con {turnos} y no se
                puede deshacer. Si Fonoar lo vuelve a mandar, no se carga.
                {rev.datos.length > 0 && <span className="block mt-1 text-amber-700 dark:text-amber-400">Ojo: tiene cargado {rev.datos.join(', ')}.</span>}
              </p>
            ) : (
              <p>No se puede borrar: {rev.tiene.length
                ? `tiene ${rev.tiene.join(', ')}.`
                : `no se pudo revisar ${rev.sin_revisar.join(', ')}. Probá de nuevo en un rato.`}</p>
            )}
          </div>
        )}
        {error && <p role="alert" className="text-sm text-red-600 dark:text-red-400">{error}</p>}
        <div className="flex flex-wrap justify-end gap-2">
          <button onClick={onCerrar} disabled={ocupado} className="px-3 py-2 text-sm rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800">Cancelar</button>
          {rev?.se_puede_borrar && (
            <button onClick={() => hacer('/definitivo')} disabled={ocupado}
              className="flex items-center gap-1.5 px-3 py-2 text-sm rounded-lg border border-red-300 text-red-700 dark:text-red-400 hover:bg-red-50 dark:hover:bg-red-950/30 disabled:opacity-50">
              <Trash2 size={15} /> Borrar, no es un paciente
            </button>
          )}
          <button onClick={() => hacer('')} disabled={ocupado}
            className="flex items-center gap-1.5 px-3 py-2 text-sm rounded-lg bg-indigo-600 text-white hover:bg-indigo-700 disabled:opacity-50">
            <Archive size={15} /> Archivar
          </button>
        </div>
      </div>
    </div>
  );
};

export default QuitarPaciente;
