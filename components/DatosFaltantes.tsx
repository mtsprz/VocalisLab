import React, { useState } from 'react';

/** Formulario corto con los datos que faltan. «No tiene» deja de pedir ese dato. */
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';
const TIPO: Record<string, string> = { fecha_nacimiento: 'date', telefono: 'tel', email: 'email' };

export default function DatosFaltantes({ pacienteId, faltan, inicial = {}, onGuardado }: {
  pacienteId: string; faltan: { campo: string; nombre: string }[]; inicial?: Record<string, string>; onGuardado: () => void;
}) {
  const [datos, setDatos] = useState<Record<string, string>>(inicial);
  const [omitir, setOmitir] = useState<string[]>([]);
  const [error, setError] = useState('');
  const [guardando, setGuardando] = useState(false);
  const hay = omitir.length > 0 || Object.values(datos).some(v => v.trim());
  const guardar = async (e: React.FormEvent) => {
    e.preventDefault();
    setGuardando(true); setError('');
    try {
      const utiles = Object.fromEntries(Object.entries(datos).filter(([c, v]) => v.trim() && !omitir.includes(c)));
      const r = await fetch(`${BACKEND_URL}/api/pacientes/${pacienteId}/datos`, {
        method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ datos: utiles, omitir }) });
      const j = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(j.detail || `Error ${r.status}`);
      setDatos({}); setOmitir([]);
      window.dispatchEvent(new Event('vocalislab:datos-paciente'));
      onGuardado();
    } catch (err: any) { setError(err?.message || 'No se pudo guardar.'); }
    setGuardando(false);
  };
  return (
    <form onSubmit={guardar} noValidate className="space-y-2">
      {faltan.map(({ campo, nombre }) => (
        <div key={campo} className="flex items-end gap-2">
          <label className="flex-1 min-w-0 text-xs font-semibold text-slate-700 dark:text-slate-200 first-letter:uppercase">{nombre}
            <input type={TIPO[campo] || 'text'} inputMode={campo === 'dni' ? 'numeric' : undefined} disabled={omitir.includes(campo)}
              value={datos[campo] || ''} onChange={e => setDatos({ ...datos, [campo]: e.target.value })}
              className="mt-0.5 w-full px-2.5 py-1.5 border border-slate-300 dark:border-slate-600 bg-white dark:bg-[#0b0f19] text-slate-900 dark:text-slate-100 rounded-lg text-sm font-normal disabled:opacity-40" />
          </label>
          <button type="button" aria-pressed={omitir.includes(campo)} title="No tiene o no corresponde: no lo pide más"
            onClick={() => setOmitir(o => o.includes(campo) ? o.filter(x => x !== campo) : [...o, campo])}
            className={`px-2 py-2 rounded-lg border text-[10px] font-bold whitespace-nowrap ${omitir.includes(campo) ? 'bg-slate-700 text-white border-slate-700' : 'border-slate-300 dark:border-slate-600 text-slate-600 dark:text-slate-300'}`}>No tiene</button>
        </div>
      ))}
      {error && <p role="alert" className="text-xs font-semibold text-red-600 dark:text-red-400">{error}</p>}
      <button type="submit" disabled={!hay || guardando}
        className="w-full py-2 rounded-lg bg-amber-600 hover:bg-amber-700 text-white text-xs font-bold disabled:opacity-50">{guardando ? 'Guardando…' : 'Guardar datos'}</button>
    </form>
  );
}
