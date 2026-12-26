import React, { useEffect, useRef, useState } from 'react';
import { Bot, CalendarDays, Loader2, Mic, Pencil, PenLine, Plus, Sparkles } from 'lucide-react';
import { fechaCorta, fechaHora } from '../../utils/fechas';
import DatosFaltantes from '../DatosFaltantes';

/**
 * Todas las sesiones del paciente con sus notas, de la más nueva a la más vieja.
 * Se escribe acá mismo; cada nota dice de dónde salió. De una grabación se arma un
 * borrador que se revisa y recién ahí se guarda.
 */
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

interface Nota { indice: number; sello: string; rotulo: string; origen: 'mano' | 'bot' | 'grabacion' | 'agenda'; texto: string }
interface Grabacion { id: string; fecha: string; duracion_s: number | null; transcripta: boolean }
interface Sesion { turno_id: string; fecha_hora: string; condicion: string; etiqueta: string; evaluacion: boolean; notas: Nota[]; grabaciones: Grabacion[] }
interface Borrador { datos: Record<string, string>; nombres: Record<string, string>; recortada: boolean }
interface Edicion { turno: string; indice: number | null; antes: string; texto: string; origen: 'mano' | 'grabacion'; borrador?: Borrador }

const ORIGEN = {
  mano: { txt: 'A mano', Icono: PenLine, c: 'bg-indigo-100 text-indigo-800 dark:bg-indigo-500/20 dark:text-indigo-200' },
  bot: { txt: 'Telegram', Icono: Bot, c: 'bg-sky-100 text-sky-800 dark:bg-sky-500/20 dark:text-sky-200' },
  grabacion: { txt: 'Grabación', Icono: Mic, c: 'bg-rose-100 text-rose-800 dark:bg-rose-500/20 dark:text-rose-200' },
  agenda: { txt: 'Agenda', Icono: CalendarDays, c: 'bg-slate-100 text-slate-700 dark:bg-white/10 dark:text-slate-300' },
};
const PUNTO: Record<string, string> = { 'asistió': 'bg-emerald-500', 'faltó': 'bg-red-500', 'canceló': 'bg-slate-400', 'sin confirmar': 'bg-amber-400', tentativo: 'bg-white border-2 border-dashed border-amber-500', 'próxima': 'bg-white border-2 border-slate-400' };
const POR_VEZ = 12;

export default function NotasSesiones({ pacienteId }: { pacienteId: string }) {
  const [d, setD] = useState<{ sesiones: Sesion[]; grabaciones_sin_turno: Grabacion[]; hora_habitual?: string } | null>(null);
  const [error, setError] = useState('');
  const [ed, setEd] = useState<Edicion | null>(null);
  const [falta, setFalta] = useState<{ fecha: string; hora: string; tipo: string; nota: string } | null>(null);
  const [ocupado, setOcupado] = useState('');
  const [cuantas, setCuantas] = useState(POR_VEZ);
  const vigente = useRef(pacienteId);
  vigente.current = pacienteId;
  const url = `${BACKEND_URL}/api/pacientes/${pacienteId}`;

  const pedir = async (ruta: string, opciones?: RequestInit) => {
    const r = await fetch(url + ruta, opciones);
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.detail || `Error ${r.status}`);
    return j;
  };
  useEffect(() => {
    setD(null); setEd(null); setFalta(null); setError(''); setCuantas(POR_VEZ);
    let vivo = true;
    pedir('/notas-sesiones').then(j => { if (vivo) setD(j); }).catch(e => { if (vivo) setError(e.message); });
    return () => { vivo = false; };
  }, [pacienteId]); // eslint-disable-line react-hooks/exhaustive-deps

  const abrir = (nueva: Edicion) => {
    if (ed && ed.texto.trim() && ed.texto !== ed.antes && !window.confirm('Tenés una nota sin guardar. ¿Descartarla?')) return;
    setError(''); setEd(nueva);
  };
  const guardar = async () => {
    if (!ed) return;
    setOcupado('guardar'); setError('');
    try {
      const corrige = ed.indice !== null;
      const j = await pedir('/notas-sesiones', {
        method: corrige ? 'PUT' : 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ turno_id: ed.turno, indice: ed.indice, texto: ed.texto, antes: ed.antes, origen: ed.origen }) });
      if (vigente.current === pacienteId) { setD(j); setEd(null); }
    } catch (e: any) { setError(e.message); }
    setOcupado('');
  };
  const desdeGrabacion = async (turno: string, g: Grabacion) => {
    if (ed && ed.texto.trim() && ed.texto !== ed.antes && !window.confirm('Tenés una nota sin guardar. ¿Descartarla?')) return;
    setOcupado(g.id); setError(''); setEd(null);
    try {
      const j = await pedir(`/borrador-nota/${g.id}`, { method: 'POST' });
      if (vigente.current === pacienteId) setEd({ turno, indice: null, antes: '', texto: j.nota, origen: 'grabacion', borrador: j });
    } catch (e: any) { setError(e.message); }
    setOcupado('');
  };

  const registrar = async () => {
    if (!falta) return;
    setOcupado('sesion'); setError('');
    try {
      const j = await pedir('/sesiones', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(falta) });
      if (vigente.current === pacienteId) { setD(j); setFalta(null); }
      window.dispatchEvent(new Event('sesiones-cambiaron'));
    } catch (e: any) { setError(e.message); }
    setOcupado('');
  };
  const abrirFalta = (fecha = '') => { setError(''); setFalta({ fecha, hora: d?.hora_habitual || '', tipo: 'tratamiento', nota: '' }); };
  const CAMPO = 'mt-1 w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-[#0b0f19] text-sm font-normal text-slate-900 dark:text-slate-100';
  const ROTULO = 'block text-xs font-semibold text-slate-600 dark:text-slate-300';

  const editor = ed && (
    <div className="mt-2 rounded-xl border-2 border-indigo-400 dark:border-indigo-500/60 bg-indigo-50/60 dark:bg-indigo-500/10 p-3 space-y-2">
      {ed.origen === 'grabacion' && (
        <p className="text-[11px] font-semibold text-rose-800 dark:text-rose-200">
          Borrador automático de la grabación{ed.borrador?.recortada ? ' (solo la primera parte: es muy larga)' : ''}: revisalo y corregilo. No está guardado todavía.</p>
      )}
      <textarea autoFocus aria-label="Nota de la sesión" value={ed.texto} onChange={e => setEd({ ...ed, texto: e.target.value })}
        rows={Math.min(14, Math.max(4, ed.texto.split('\n').length + 1))} placeholder="Qué trabajaron, cómo respondió, indicaciones para casa…"
        className="w-full px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-600 bg-white dark:bg-[#0b0f19] text-sm text-slate-900 dark:text-slate-100" />
      <div className="flex justify-end gap-2">
        <button type="button" onClick={() => { setEd(null); setError(''); }} className="px-3 py-1.5 text-xs font-bold text-slate-600 dark:text-slate-300">Cancelar</button>
        <button type="button" onClick={guardar} disabled={!ed.texto.trim() || ed.texto === ed.antes || !!ocupado}
          className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold disabled:opacity-50">{ocupado === 'guardar' ? 'Guardando…' : 'Guardar nota'}</button>
      </div>
      {ed.borrador && Object.keys(ed.borrador.datos).length > 0 && (
        <div className="rounded-lg border border-amber-300 dark:border-amber-500/40 bg-amber-50 dark:bg-amber-500/10 p-3">
          <p className="text-xs font-bold text-amber-900 dark:text-amber-200 mb-2">Datos que se dijeron en la grabación. Revisá que estén bien antes de guardarlos en la ficha:</p>
          <DatosFaltantes pacienteId={pacienteId} inicial={ed.borrador.datos}
            faltan={Object.keys(ed.borrador.datos).map(c => ({ campo: c, nombre: ed.borrador!.nombres[c] || c }))}
            onGuardado={() => setEd(e => e && ({ ...e, borrador: { ...e.borrador!, datos: {} } }))} />
        </div>
      )}
    </div>
  );

  return (
    <section className="bg-white/80 dark:bg-white/5 rounded-2xl border border-slate-200 dark:border-white/10 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2 mb-3">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white">Sesión por sesión</h3>
        {d && !falta && (
          <button type="button" onClick={() => abrirFalta()} className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-indigo-300 dark:border-indigo-500/50 text-xs font-bold text-indigo-700 dark:text-indigo-300 hover:bg-indigo-50 dark:hover:bg-indigo-500/10"><Plus size={14} /> Agregar una sesión que faltó</button>
        )}
      </div>
      {d && !falta && d.grabaciones_sin_turno.slice(0, 3).map(g => (
        <div key={g.id} className="mb-2 flex flex-wrap items-center gap-2 rounded-lg border border-amber-300 dark:border-amber-500/40 bg-amber-50 dark:bg-amber-500/10 px-3 py-2 text-xs text-amber-900 dark:text-amber-200">
          <Mic size={14} /> <span>Grabaste el {fechaCorta(g.fecha)} y ese día no tiene sesión registrada.</span>
          <button type="button" onClick={() => abrirFalta(new Date(g.fecha).toLocaleDateString('en-CA', { timeZone: 'America/Argentina/Buenos_Aires' }))}
            className="ml-auto font-bold underline">Registrar la sesión</button>
        </div>
      ))}
      {falta && (
        <div className="mb-4 rounded-xl border-2 border-indigo-400 dark:border-indigo-500/60 bg-indigo-50/60 dark:bg-indigo-500/10 p-3 space-y-2">
          <p className="text-xs font-bold text-slate-900 dark:text-white">Sesión que se hizo y no vino en la agenda</p>
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
            <label className={ROTULO}>Fecha<input type="date" value={falta.fecha} onChange={e => setFalta({ ...falta, fecha: e.target.value })} className={CAMPO} /></label>
            <label className={ROTULO}>Hora<input type="time" value={falta.hora} onChange={e => setFalta({ ...falta, hora: e.target.value })} className={CAMPO} /></label>
            <label className={ROTULO}>Qué fue<select value={falta.tipo} onChange={e => setFalta({ ...falta, tipo: e.target.value })} className={CAMPO}>
              <option value="tratamiento">Tratamiento</option><option value="evaluacion">Evaluación</option><option value="control">Control</option><option value="apto">Apto fonoaudiológico</option>
            </select></label>
          </div>
          <label className={ROTULO}>Nota (opcional)<textarea rows={3} value={falta.nota} onChange={e => setFalta({ ...falta, nota: e.target.value })} className={CAMPO} /></label>
          <div className="flex justify-end gap-2">
            <button type="button" onClick={() => { setFalta(null); setError(''); }} className="px-3 py-1.5 text-xs font-bold text-slate-600 dark:text-slate-300">Cancelar</button>
            <button type="button" onClick={registrar} disabled={!falta.fecha || !falta.hora || !!ocupado}
              className="px-4 py-1.5 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold disabled:opacity-50">{ocupado === 'sesion' ? 'Guardando…' : 'Registrar sesión'}</button>
          </div>
        </div>
      )}
      {error && <p role="alert" className="mb-2 text-xs font-semibold text-red-600 dark:text-red-400">{error}</p>}
      {!d ? (!error && <Loader2 size={16} className="animate-spin text-slate-400" />) : d.sesiones.length === 0 ? (
        <p className="text-xs text-slate-500">Todavía no tiene turnos. Si ya la viste, agregá la sesión con el botón de arriba.</p>
      ) : (
        <ol className="relative border-l-2 border-slate-200 dark:border-white/10 ml-2 space-y-4">
          {d.sesiones.slice(0, cuantas).map(s => {
            const vacia = s.condicion === 'faltó' || s.condicion === 'canceló' || s.condicion === 'próxima' || s.condicion === 'tentativo';
            return (
              <li key={s.turno_id} className="pl-5 relative">
                <span className={`absolute -left-[7px] top-1.5 w-3 h-3 rounded-full ${PUNTO[s.condicion] || 'bg-slate-400'}`} />
                <div className="flex flex-wrap items-center gap-x-2 gap-y-1">
                  <span className={`text-sm font-bold ${vacia ? 'text-slate-500' : 'text-slate-900 dark:text-white'}`}>{fechaHora(s.fecha_hora)}</span>
                  {s.etiqueta !== s.condicion && <span className="text-[11px] font-bold text-slate-600 dark:text-slate-300 first-letter:uppercase">{s.etiqueta}</span>}
                  <span className="text-[11px] text-slate-500">{s.condicion}</span>
                  <button type="button" onClick={() => abrir({ turno: s.turno_id, indice: null, antes: '', texto: '', origen: 'mano' })}
                    className="ml-auto inline-flex items-center gap-1 text-[11px] font-bold text-indigo-700 dark:text-indigo-300 hover:underline"><Plus size={13} /> Agregar nota</button>
                </div>
                {s.notas.map(n => {
                  const o = ORIGEN[n.origen];
                  if (ed?.turno === s.turno_id && ed.indice === n.indice) return <React.Fragment key={n.indice}>{editor}</React.Fragment>;
                  return (
                    <div key={n.indice} className="mt-1.5 group">
                      <p className={`whitespace-pre-line text-[13px] leading-relaxed ${n.origen === 'agenda' ? 'text-slate-500 text-xs' : 'text-slate-800 dark:text-slate-100'}`}>{n.texto}</p>
                      <div className="flex items-center gap-2 mt-0.5">
                        <span className={`inline-flex items-center gap-1 px-1.5 py-0.5 rounded text-[10px] font-bold ${o.c}`}><o.Icono size={11} /> {o.txt}</span>
                        {n.sello && <span className="text-[10px] text-slate-500">{n.sello}{n.rotulo.includes('corregida') ? ` · ${n.rotulo.split(' · ').pop()}` : ''}</span>}
                        {n.origen !== 'agenda' && (
                          <button type="button" onClick={() => abrir({ turno: s.turno_id, indice: n.indice, antes: n.texto, texto: n.texto, origen: 'mano' })}
                            className="inline-flex items-center gap-1 text-[10px] font-bold text-slate-500 hover:text-indigo-700 dark:hover:text-indigo-300"><Pencil size={11} /> Corregir</button>
                        )}
                      </div>
                    </div>
                  );
                })}
                {s.grabaciones.map(g => (
                  <button key={g.id} type="button" disabled={!g.transcripta || !!ocupado} onClick={() => desdeGrabacion(s.turno_id, g)}
                    className="mt-2 mr-2 inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border border-rose-300 dark:border-rose-500/40 text-rose-800 dark:text-rose-200 text-[11px] font-bold disabled:opacity-60">
                    {ocupado === g.id ? <Loader2 size={13} className="animate-spin" /> : <Sparkles size={13} />}
                    {g.transcripta ? `Armar nota con la grabación${g.duracion_s ? ` (${Math.max(1, Math.round(g.duracion_s / 60))} min)` : ''}` : 'Grabación sin transcripción todavía'}
                  </button>
                ))}
                {ed?.turno === s.turno_id && ed.indice === null && editor}
              </li>
            );
          })}
        </ol>
      )}
      {d && d.sesiones.length > cuantas && (
        <button type="button" onClick={() => setCuantas(c => c + POR_VEZ)} className="mt-3 text-xs font-bold text-indigo-700 dark:text-indigo-300 hover:underline">
          Ver más antiguas ({d.sesiones.length - cuantas})</button>
      )}
      {d && d.grabaciones_sin_turno.length > 3 && (
        <p className="mt-3 text-[11px] text-slate-500">Grabaciones de días sin turno: {d.grabaciones_sin_turno.map(g => fechaCorta(g.fecha)).join(', ')}. Se ven en «Voz y sesiones».</p>
      )}
    </section>
  );
}
