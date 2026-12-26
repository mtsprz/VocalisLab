import React, { useEffect, useState } from 'react';

/**
 * Tratamiento del paciente: la evaluación va aparte y después vienen las
 * sesiones de tratamiento numeradas (en general 8: 9 encuentros en total), con
 * asistencia. Faltas y cancelaciones no consumen número.
 * Abajo, el protocolo del centro (Fonoar o tu práctica): qué falta y casillas
 * para marcar lo que pasa en papel. En Fonoar, el análisis acústico inicial y
 * el final (con «Ya lo pedí» mientras se espera el resultado) y, cuando están
 * los dos, la comparación lado a lado.
 * Si el paciente ya venía de antes de la app, se fija el número real de una
 * sesión y las demás se recalculan.
 */
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

const COLOR: Record<string, string> = {
  'asistió': 'bg-emerald-500 text-white', 'faltó': 'bg-red-500 text-white', 'canceló': 'bg-gray-400 text-white',
  'sin confirmar': 'bg-amber-400 text-white', tentativo: 'bg-white dark:bg-white/10 text-amber-800 dark:text-amber-200 border border-dashed border-amber-500', 'próxima': 'bg-white dark:bg-white/10 text-slate-700 dark:text-slate-200 border border-slate-300 dark:border-white/20',
};

export default function TratamientoCard({ pacienteId }: { pacienteId: string }) {
  const [tr, setTr] = useState<any | null>(null);
  const [error, setError] = useState('');
  const [fijar, setFijar] = useState<{ turno_id: string; numero: string } | null>(null);
  const [prot, setProt] = useState<any | null>(null);

  const cargar = () => fetch(`${BACKEND_URL}/api/tratamiento/${pacienteId}`)
    .then(async r => { const j = await r.json(); if (!r.ok) throw new Error(j.detail || `Error ${r.status}`); setTr(j); setError(''); })
    .catch(e => setError(e.message));
  const cargarProtocolo = () => fetch(`${BACKEND_URL}/api/protocolo/${pacienteId}`)
    .then(async r => (r.ok ? setProt(await r.json()) : setProt(null)))
    .catch(() => setProt(null));
  useEffect(() => {
    cargar(); cargarProtocolo();
    const refrescar = () => { cargar(); cargarProtocolo(); };
    window.addEventListener('sesiones-cambiaron', refrescar);
    return () => window.removeEventListener('sesiones-cambiaron', refrescar);
  }, [pacienteId]); // eslint-disable-line

  const marcarPaso = async (paso: string, hecho: boolean) => {
    const r = await fetch(`${BACKEND_URL}/api/protocolo/${pacienteId}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ paso, hecho }) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) return alert(j.detail || 'No se pudo guardar');
    setProt(j);
  };

  const ajustar = async (cuerpo: any) => {
    const r = await fetch(`${BACKEND_URL}/api/tratamiento/${pacienteId}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cuerpo) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) return alert(j.detail || 'No se pudo guardar');
    setTr(j); setFijar(null);
  };
  const marcar = async (turnoId: string, estado: string) => {
    const fd = new FormData();
    fd.append('estado', estado);
    const r = await fetch(`${BACKEND_URL}/api/turnos/${turnoId}`, { method: 'PUT', body: fd });
    if (!r.ok) alert('No se pudo marcar el turno.');
    cargar(); cargarProtocolo();
  };

  if (error) return <p className="text-xs text-red-500">Tratamiento: {error}</p>;
  if (!tr) return null;
  const a = tr.actual, plan = a.plan;
  const sesiones = tr.sesiones as any[];
  const ultimoCiclo = sesiones.length ? sesiones[sesiones.length - 1].ciclo : 0;
  const delCiclo = sesiones.filter(s => s.ciclo === ultimoCiclo);
  const relativo = !a.conocido;

  return (
    <div className="bg-white/80 dark:bg-white/5 rounded-2xl border border-slate-200 dark:border-white/10 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white">
          Tratamiento {relativo ? '(sesiones registradas)' : `· sesión ${a.ultima_numero || 0} de ${plan}`}
        </h3>
        <p className="text-xs text-slate-600 dark:text-slate-300">
          {a.asistidas} asistidas · {a.faltas} faltas · {a.canceladas} canceladas
          {a.sin_confirmar ? <span className="text-amber-600"> · {a.sin_confirmar} sin confirmar</span> : null}
          {a.restantes !== null && a.restantes !== undefined ? ` · quedan ${a.restantes}` : ''}
        </p>
      </div>
      {(a.evaluacion_fecha || a.inicio_tratamiento_fecha) && (
        <p className="text-xs text-slate-600 dark:text-slate-300 -mt-2 mb-3">
          {a.evaluacion_fecha ? `Evaluación: ${new Date(a.evaluacion_fecha).toLocaleDateString('es-AR')}` : a.evaluada_por ? `Evaluación: la hizo ${a.evaluada_por}` : 'Evaluación: no registrada'}
          {' · '}
          {a.inicio_tratamiento_fecha
            ? `Inicio del tratamiento: ${new Date(a.inicio_tratamiento_fecha).toLocaleDateString('es-AR')}`
            : 'Inicio del tratamiento: todavía sin sesión 1'}
        </p>
      )}
      {sesiones.length === 0 ? <p className="text-xs text-slate-500">Sin turnos clínicos registrados.</p> : (
        <>
          <div className="flex flex-wrap gap-1.5">
            {delCiclo.map((s: any) => (
              <div key={s.turno_id} className={`rounded-lg px-2 py-1 text-[11px] font-semibold ${COLOR[s.condicion] || ''}`}
                title={`${new Date(s.fecha_hora).toLocaleString('es-AR')} · ${s.tipo} · ${s.condicion}`}>
                {s.es_evaluacion ? 'Eval.' : s.numero ? (relativo ? `${s.numero}ª reg.` : `${s.numero}/${plan}`) : (s.condicion === 'faltó' ? 'Faltó' : s.condicion === 'tentativo' ? 'Tentativo' : s.condicion === 'canceló' ? 'Canc.' : '—')}
                <span className="opacity-80 ml-1">{new Date(s.fecha_hora).toLocaleDateString('es-AR', { day: 'numeric', month: 'numeric' })}</span>
                {s.condicion === 'sin confirmar' && (
                  <span className="ml-1 inline-flex gap-0.5">
                    <button onClick={() => marcar(s.turno_id, 'completado')} title="Vino" className="px-1 rounded bg-white/30">✓</button>
                    <button onClick={() => marcar(s.turno_id, 'no_asistio')} title="Faltó" className="px-1 rounded bg-white/30">✗</button>
                  </span>
                )}
              </div>
            ))}
          </div>
          <div className="flex flex-wrap items-center gap-3 mt-3 text-[11px] text-slate-500">
            {relativo && !fijar && (
              <button onClick={() => setFijar({ turno_id: delCiclo.filter((s: any) => s.numero).slice(-1)[0]?.turno_id || '', numero: '' })}
                className="px-2 py-1 rounded-lg bg-amber-500 text-white font-bold">
                Venía de antes: indicar por qué sesión va
              </button>
            )}
            {fijar && (
              <span className="flex items-center gap-1">
                La sesión del
                <select value={fijar.turno_id} onChange={e => setFijar({ ...fijar, turno_id: e.target.value })}
                  className="px-1 py-0.5 rounded border border-slate-300 dark:border-white/20 bg-white dark:bg-slate-800">
                  {delCiclo.filter((s: any) => s.numero && !s.es_evaluacion).map((s: any) => (
                    <option key={s.turno_id} value={s.turno_id}>{new Date(s.fecha_hora).toLocaleDateString('es-AR')}</option>))}
                </select>
                fue la número
                <input type="number" min={1} value={fijar.numero} onChange={e => setFijar({ ...fijar, numero: e.target.value })}
                  className="w-14 px-1 py-0.5 rounded border border-slate-300 dark:border-white/20 bg-white dark:bg-slate-800" />
                <button disabled={!fijar.numero} onClick={() => ajustar({ turno_id: fijar.turno_id, numero: Number(fijar.numero) })}
                  className="px-2 py-0.5 rounded bg-indigo-600 text-white font-bold disabled:opacity-40">Guardar</button>
                <button onClick={() => setFijar(null)}>Cancelar</button>
              </span>
            )}
            <span className="flex items-center gap-1">
              Plan:
              <select value={plan} onChange={e => ajustar({ plan: Number(e.target.value) })}
                className="px-1 py-0.5 rounded border border-slate-300 dark:border-white/20 bg-white dark:bg-slate-800">
                {[4, 6, 8, 10, 12, 16, 20].concat([plan]).filter((v, i, xs) => xs.indexOf(v) === i).sort((x, y) => x - y)
                  .map(n => <option key={n} value={n}>{n} sesiones</option>)}
              </select>
            </span>
            <span>La evaluación va aparte; faltas y cancelaciones no cuentan.</span>
          </div>
        </>
      )}
      {prot && (
        <div className={`mt-4 rounded-xl p-3 border ${prot.protocolo === 'fonoar'
          ? 'border-sky-300 dark:border-sky-800 bg-sky-50 dark:bg-sky-950/30'
          : 'border-violet-300 dark:border-violet-800 bg-violet-50 dark:bg-violet-950/30'}`}>
          <h4 className="text-xs font-bold text-slate-900 dark:text-white">{prot.nombre}</h4>
          <p className="text-[11px] text-slate-600 dark:text-slate-300 mb-2">{prot.terapeutica}</p>
          {(prot.avisos || []).map((a: string) => (
            <p key={a} className="text-[11px] font-semibold text-amber-700 dark:text-amber-300 mb-1">{a}</p>
          ))}
          <ul className="space-y-1">
            {(prot.pasos || []).map((p: any) => (
              <li key={p.id} className="flex items-center gap-2 text-[11px] text-slate-700 dark:text-slate-200">
                {p.como === 'lo veo en la app' ? (
                  <span className="w-4 text-emerald-600" title="La app lo ve sola">✓</span>
                ) : (
                  <input type="checkbox" checked={p.hecho} disabled={!p.boton}
                    onChange={e => marcarPaso(p.id, e.target.checked)} />
                )}
                <span className={p.urgente ? 'font-bold text-red-600' : p.hecho ? 'line-through opacity-60' : ''}>{p.texto}</span>
                {p.como && p.como !== 'lo veo en la app' && <span className="opacity-60">({p.como})</span>}
                {p.pedible && (
                  <button type="button" onClick={() => marcarPaso(p.paso_pedido, true)}
                    className="ml-auto px-2 py-0.5 rounded border border-sky-400 text-sky-700 dark:text-sky-300 hover:bg-sky-100 dark:hover:bg-sky-900/40">
                    Ya lo pedí
                  </button>
                )}
                {p.pedido && (
                  <button type="button" onClick={() => marcarPaso(p.paso_pedido, false)}
                    className="ml-auto opacity-60 hover:opacity-100 underline" title="Quitar la marca de pedido">
                    quitar «pedido»
                  </button>
                )}
              </li>
            ))}
          </ul>
          {prot.comparacion && (prot.comparacion.filas || []).length > 0 && (
            <div className="mt-3">
              <h5 className="text-[11px] font-bold text-slate-900 dark:text-white">
                Análisis inicial y final{prot.comparacion.programa ? ` (${prot.comparacion.programa})` : ''}
              </h5>
              <table className="mt-1 text-[11px] text-slate-700 dark:text-slate-200">
                <thead>
                  <tr className="opacity-70">
                    <th className="text-left pr-3 font-medium">Valor</th>
                    <th className="text-right pr-3 font-medium">Inicial {prot.comparacion.inicial_fecha.split('-').reverse().join('/')}</th>
                    <th className="text-right pr-3 font-medium">Final {prot.comparacion.final_fecha.split('-').reverse().join('/')}</th>
                    <th className="text-left font-medium">Referencia</th>
                  </tr>
                </thead>
                <tbody>
                  {prot.comparacion.filas.map((f: any) => (
                    <tr key={f.clave}>
                      <td className="pr-3">{f.nombre}</td>
                      <td className="text-right pr-3">{f.inicial} {f.unidad}</td>
                      <td className="text-right pr-3">{f.final} {f.unidad}</td>
                      <td className="opacity-70">{f.referencia}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {prot.comparacion.nota && <p className="text-[11px] opacity-70 mt-1">{prot.comparacion.nota}</p>}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
