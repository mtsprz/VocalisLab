import React, { useEffect, useMemo, useState } from 'react';
import { MicVocal, Users, CalendarDays, Music2, AudioLines, Plus, Trash2, ExternalLink, RefreshCw, Phone } from 'lucide-react';
import GuiaVocalizacion, { RutinaGuardada } from './GuiaVocalizacion';
import AnalizarGrabacion from './AnalizarGrabacion';
import { PATRONES } from './vocalizaciones';
import { esCanto, rangoVista, diaLocal } from '../agenda/filtrosAgenda';
import { nombreNota } from '../../utils/pitch';

/**
 * Sección Canto: los alumnos NO son pacientes. Acá no hay anamnesis ni datos
 * clínicos: horario y pagos (de la planilla de Fonoar), nivel, tesitura,
 * objetivos, repertorio, rutina de vocalizaciones, bitácora de clases y
 * herramientas para la clase presencial o virtual.
 */
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

interface Tema { id?: string; titulo: string; artista: string; tono: string; enlace: string; estado: string; notas?: string }
interface Entrada { fecha: string; turno_id?: string; trabajado: string; tarea: string }
interface Alumno {
  id: string; nombre: string; telefono: string; email: string; activo: boolean; edad?: string; horario: string;
  pago_mes: string; pagos: Record<string, string>; nivel: string; tesitura_grave: string; tesitura_aguda: string; pausa_hasta?: string;
  objetivos: string; modalidad: string; notas: string; repertorio: Tema[]; rutina: RutinaGuardada[];
  bitacora: Entrada[]; clases: { asistidas: number; faltas: number; canceladas: number; sin_confirmar: number; proxima: string | null };
}

type Pestana = 'alumnos' | 'clases' | 'guia' | 'grabacion';
const ESTADO_TEMA: Record<string, string> = { nuevo: 'Nuevo', en_proceso: 'Trabajando', listo: 'Listo' };
const NOTAS = Array.from({ length: 49 }, (_, i) => 36 + i);
const caja = 'bg-white/80 dark:bg-white/[0.04] backdrop-blur-xl rounded-2xl border border-gray-200 dark:border-white/10 p-4';
const campo = 'w-full px-2.5 py-1.5 rounded-lg bg-white dark:bg-gray-800 border border-gray-200 dark:border-gray-700 text-sm';

const fecha = (iso: string | null) => iso ? new Date(iso).toLocaleString('es-AR', { weekday: 'short', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }) : '—';

async function api(ruta: string, opciones?: RequestInit) {
  const r = await fetch(`${BACKEND_URL}${ruta}`, opciones);
  const d = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(d.detail || `error ${r.status}`);
  return d;
}

async function marcarClase(turnoId: string, estado: string) {
  const fd = new FormData();
  fd.append('estado', estado);
  const r = await fetch(`${BACKEND_URL}/api/turnos/${turnoId}`, { method: 'PUT', body: fd });
  if (!r.ok) throw new Error(`error ${r.status}`);
}

function Asistencia({ estado, fin, onMarcar }: { estado?: string; fin: number; onMarcar: (e: string) => void }) {
  const marcado = { completado: '✅ Vino', no_asistio: '❌ Faltó', cancelado: '🚫 Canceló' }[estado || ''];
  if (marcado) return <span className="text-xs font-semibold">{marcado}</span>;
  if (fin > Date.now()) return <span className="text-xs text-gray-400">Próxima</span>;
  return (
    <span className="flex gap-1">
      <button onClick={() => onMarcar('completado')} className="px-2 py-0.5 rounded-md bg-emerald-600 text-white text-[11px] font-bold">Vino</button>
      <button onClick={() => onMarcar('no_asistio')} className="px-2 py-0.5 rounded-md bg-red-600 text-white text-[11px] font-bold">Faltó</button>
      <button onClick={() => onMarcar('cancelado')} className="px-2 py-0.5 rounded-md bg-gray-500 text-white text-[11px] font-bold">Canceló</button>
    </span>
  );
}

function FichaAlumno({ alumno, onCambio, onUsarRutina }: { alumno: Alumno; onCambio: () => void; onUsarRutina: (r: RutinaGuardada) => void }) {
  const [form, setForm] = useState(alumno);
  const [guardando, setGuardando] = useState(false);
  const [msg, setMsg] = useState('');
  const [historial, setHistorial] = useState<any[]>([]);
  const [nueva, setNueva] = useState<Entrada>({ fecha: diaLocal(new Date()), trabajado: '', tarea: '' });
  useEffect(() => { setForm(alumno); setMsg(''); }, [alumno]);
  const cargarHistorial = () => api(`/api/canto/alumnos/${alumno.id}`).then(d => setHistorial(d.historial || [])).catch(() => {});
  useEffect(() => { cargarHistorial(); }, [alumno.id]); // eslint-disable-line

  const guardar = async (cambios: Partial<Alumno>) => {
    setGuardando(true); setMsg('');
    try {
      await api(`/api/canto/alumnos/${alumno.id}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(cambios) });
      setMsg('✓ Guardado'); onCambio();
    } catch (e: any) { setMsg(`No se pudo guardar: ${e.message}`); }
    setGuardando(false);
  };
  const anotar = async () => {
    try {
      const clase = historial.find(h => diaLocal(h.fecha_hora) === nueva.fecha);
      await api(`/api/canto/alumnos/${alumno.id}/clase`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ ...nueva, turno_id: clase?.turno_id || '', asistio: Boolean(clase) }) });
      setNueva({ fecha: diaLocal(new Date()), trabajado: '', tarea: '' });
      onCambio(); cargarHistorial();
    } catch (e: any) { setMsg(`No se pudo anotar: ${e.message}`); }
  };
  const temas = form.repertorio || [];
  const setTema = (i: number, c: Partial<Tema>) => setForm({ ...form, repertorio: temas.map((t, j) => j === i ? { ...t, ...c } : t) });

  return (
    <div className="space-y-4">
      <div className={caja}>
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <h3 className="text-lg font-black text-gray-900 dark:text-white">{alumno.nombre}</h3>
            <p className="text-xs text-gray-500">{alumno.horario || 'Sin horario fijo'}{alumno.edad ? ` · ${alumno.edad} años` : ''}
              {alumno.telefono && <> · <Phone size={11} className="inline" /> {alumno.telefono}</>}</p>
          </div>
          <div className="text-right text-xs">
            <p>Pago del mes: <b>{alumno.pago_mes || 'sin dato en la planilla'}</b></p>
            <p className="text-gray-500">Clases: {alumno.clases.asistidas} asistidas · {alumno.clases.faltas} faltas · {alumno.clases.canceladas} canceladas
              {alumno.clases.sin_confirmar ? ` · ${alumno.clases.sin_confirmar} sin marcar` : ''}</p>
            <p className="text-gray-500">Próxima: {fecha(alumno.clases.proxima)}</p>
          </div>
        </div>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-2 mt-3 text-xs">
          <label>Nivel<input className={campo} value={form.nivel || ''} onChange={e => setForm({ ...form, nivel: e.target.value })} placeholder="inicial / intermedio…" /></label>
          <label>Modalidad<select className={campo} value={form.modalidad || ''} onChange={e => setForm({ ...form, modalidad: e.target.value })}>
            <option value="">—</option><option value="presencial">Presencial</option><option value="virtual">Virtual</option><option value="mixta">Mixta</option></select></label>
          <label>Nota más grave<select className={campo} value={form.tesitura_grave || ''} onChange={e => setForm({ ...form, tesitura_grave: e.target.value })}>
            <option value="">—</option>{NOTAS.map(m => <option key={m} value={m}>{nombreNota(m)}</option>)}</select></label>
          <label>Nota más aguda<select className={campo} value={form.tesitura_aguda || ''} onChange={e => setForm({ ...form, tesitura_aguda: e.target.value })}>
            <option value="">—</option>{NOTAS.map(m => <option key={m} value={m}>{nombreNota(m)}</option>)}</select></label>
          <label className="col-span-2">De vacaciones por ahora, hasta<input type="date" className={campo} value={form.pausa_hasta || ''}
            onChange={e => setForm({ ...form, pausa_hasta: e.target.value })} />
            <span className="text-[11px] text-gray-500">Provisorio: si en la planilla de Fonoar le cambian el horario o lo sacan, se levanta solo.</span></label>
          <label className="col-span-2">Objetivos<textarea className={campo} rows={2} value={form.objetivos || ''} onChange={e => setForm({ ...form, objetivos: e.target.value })} /></label>
          <label className="col-span-2">Notas<textarea className={campo} rows={2} value={form.notas || ''} onChange={e => setForm({ ...form, notas: e.target.value })} /></label>
        </div>
        <button disabled={guardando} onClick={() => guardar({ nivel: form.nivel, modalidad: form.modalidad, tesitura_grave: form.tesitura_grave,
          tesitura_aguda: form.tesitura_aguda, objetivos: form.objetivos, notas: form.notas, pausa_hasta: form.pausa_hasta || '' })}
          className="mt-3 px-3 py-1.5 rounded-lg bg-pink-600 hover:bg-pink-500 text-white text-xs font-bold">Guardar datos</button>
        {msg && <span className="ml-3 text-xs">{msg}</span>}
      </div>

      <div className={caja}>
        <h4 className="font-bold text-sm mb-2 flex items-center gap-2"><Music2 size={15} /> Repertorio</h4>
        {temas.length === 0 && <p className="text-xs text-gray-500 mb-2">Sin temas cargados.</p>}
        <div className="space-y-2">
          {temas.map((t, i) => (
            <div key={t.id || i} className="grid grid-cols-12 gap-1.5 items-center text-xs">
              <input className={`${campo} col-span-4`} placeholder="Tema" value={t.titulo} onChange={e => setTema(i, { titulo: e.target.value })} />
              <input className={`${campo} col-span-3`} placeholder="Artista" value={t.artista} onChange={e => setTema(i, { artista: e.target.value })} />
              <input className={`${campo} col-span-1`} placeholder="Tono" value={t.tono} onChange={e => setTema(i, { tono: e.target.value })} />
              <select className={`${campo} col-span-2`} value={t.estado} onChange={e => setTema(i, { estado: e.target.value })}>
                {Object.entries(ESTADO_TEMA).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
              <span className="col-span-2 flex gap-1 justify-end">
                <input className={`${campo}`} placeholder="Enlace (YouTube, pista)" value={t.enlace} onChange={e => setTema(i, { enlace: e.target.value })} />
                {t.enlace && /^https?:\/\//.test(t.enlace) && <a href={t.enlace} target="_blank" rel="noopener noreferrer" className="p-1.5 text-indigo-500"><ExternalLink size={14} /></a>}
                <button onClick={() => setForm({ ...form, repertorio: temas.filter((_, j) => j !== i) })} className="p-1.5 text-red-500"><Trash2 size={14} /></button>
              </span>
            </div>
          ))}
        </div>
        <div className="flex gap-2 mt-2">
          <button onClick={() => setForm({ ...form, repertorio: [...temas, { titulo: '', artista: '', tono: '', enlace: '', estado: 'nuevo' }] })}
            className="px-2.5 py-1 rounded-lg bg-gray-200 dark:bg-gray-700 text-xs font-bold flex items-center gap-1"><Plus size={13} /> Tema</button>
          <button onClick={() => guardar({ repertorio: temas.filter(t => t.titulo.trim()) })}
            className="px-2.5 py-1 rounded-lg bg-pink-600 text-white text-xs font-bold">Guardar repertorio</button>
        </div>
      </div>

      <div className={caja}>
        <h4 className="font-bold text-sm mb-2 flex items-center gap-2"><MicVocal size={15} /> Rutina de vocalizaciones</h4>
        {(alumno.rutina || []).length === 0 ? (
          <p className="text-xs text-gray-500">Armala en «Guía de vocalización» y tocá «Guardar en su rutina».</p>
        ) : (
          <ul className="space-y-1">
            {alumno.rutina.map((r, i) => (
              <li key={r.id || i} className="flex items-center justify-between gap-2 text-xs">
                <span>{r.nombre || PATRONES.find(p => p.id === r.patron)?.nombre} · {r.tempo} ppm · «{r.vocal}»</span>
                <span className="flex gap-1">
                  <button onClick={() => onUsarRutina(r)} className="px-2 py-0.5 rounded-md bg-pink-600 text-white font-bold">Abrir en la guía</button>
                  <button onClick={() => guardar({ rutina: alumno.rutina.filter((_, j) => j !== i) })} className="p-1 text-red-500"><Trash2 size={13} /></button>
                </span>
              </li>
            ))}
          </ul>
        )}
      </div>

      <div className={caja}>
        <h4 className="font-bold text-sm mb-2">Bitácora de clases</h4>
        <div className="grid grid-cols-1 md:grid-cols-12 gap-2 text-xs">
          <input type="date" className={`${campo} md:col-span-2`} value={nueva.fecha} onChange={e => setNueva({ ...nueva, fecha: e.target.value })} />
          <textarea className={`${campo} md:col-span-5`} rows={2} placeholder="Qué se trabajó" value={nueva.trabajado} onChange={e => setNueva({ ...nueva, trabajado: e.target.value })} />
          <textarea className={`${campo} md:col-span-4`} rows={2} placeholder="Tarea para la semana" value={nueva.tarea} onChange={e => setNueva({ ...nueva, tarea: e.target.value })} />
          <button onClick={anotar} disabled={!nueva.trabajado.trim() && !nueva.tarea.trim()}
            className="md:col-span-1 rounded-lg bg-pink-600 disabled:opacity-40 text-white font-bold">Anotar</button>
        </div>
        <p className="text-[11px] text-gray-500 mt-1">Si ese día tenía clase, queda marcada como asistida.</p>
        <ul className="mt-3 space-y-2">
          {[...(alumno.bitacora || [])].reverse().map((b, i) => (
            <li key={i} className="text-xs border-l-2 border-pink-400 pl-2">
              <b>{new Date(`${b.fecha}T12:00:00-03:00`).toLocaleDateString('es-AR', { day: 'numeric', month: 'short' })}</b>
              {b.trabajado && <> · {b.trabajado}</>}
              {b.tarea && <p className="text-gray-500">Tarea: {b.tarea}</p>}
            </li>
          ))}
        </ul>
      </div>

      <div className={caja}>
        <h4 className="font-bold text-sm mb-2">Clases</h4>
        <ul className="space-y-1">
          {[...historial].reverse().slice(0, 20).map(h => (
            <li key={h.turno_id} className="flex items-center justify-between text-xs">
              <span className="capitalize">{fecha(h.fecha_hora)}{h.modalidad === 'VIRTUAL' ? ' · virtual' : ''}</span>
              <Asistencia estado={h.estado} fin={new Date(h.fecha_hora).getTime() + 3600000}
                onMarcar={e => marcarClase(h.turno_id, e).then(() => { onCambio(); cargarHistorial(); }).catch(() => alert('No se pudo marcar la clase.'))} />
            </li>
          ))}
        </ul>
      </div>
    </div>
  );
}

function ClasesSemana({ onAbrir }: { onAbrir: (id: string) => void }) {
  const [clases, setClases] = useState<any[]>([]);
  const [semana, setSemana] = useState(0);
  const [cargando, setCargando] = useState(false);
  const rango = useMemo(() => rangoVista(new Date(Date.now() + semana * 7 * 86400000), 'semana'), [semana]);
  const cargar = () => {
    setCargando(true);
    const q = new URLSearchParams({ fecha_desde: rango.desde, fecha_hasta: rango.hasta, limit: '500' });
    fetch(`${BACKEND_URL}/api/turnos?${q}`).then(r => r.json()).then(d => setClases((Array.isArray(d) ? d : []).filter(esCanto)))
      .catch(() => setClases([])).finally(() => setCargando(false));
  };
  useEffect(cargar, [rango.desde]); // eslint-disable-line
  const porDia = new Map<string, any[]>();
  clases.forEach(c => {
    const d = diaLocal(c.fecha_hora);
    porDia.set(d, [...(porDia.get(d) || []), c]);
  });
  return (
    <div className={caja}>
      <div className="flex items-center justify-between mb-3">
        <button onClick={() => setSemana(s => s - 1)} className="px-2 py-1 rounded-lg bg-gray-200 dark:bg-gray-700 text-xs">← Anterior</button>
        <p className="text-sm font-bold">Semana del {new Date(`${rango.desde}T12:00:00-03:00`).toLocaleDateString('es-AR', { day: 'numeric', month: 'long' })}
          {cargando && <RefreshCw size={12} className="inline ml-2 animate-spin" />}</p>
        <button onClick={() => setSemana(s => s + 1)} className="px-2 py-1 rounded-lg bg-gray-200 dark:bg-gray-700 text-xs">Siguiente →</button>
      </div>
      {clases.length === 0 && <p className="text-xs text-gray-500">No hay clases esta semana.</p>}
      {Array.from(porDia.entries()).sort().map(([dia, lista]) => (
        <div key={dia} className="mb-3">
          <p className="text-xs font-bold uppercase text-gray-500 capitalize">{new Date(`${dia}T12:00:00-03:00`).toLocaleDateString('es-AR', { weekday: 'long', day: 'numeric', month: 'short' })}</p>
          {lista.sort((a, b) => a.fecha_hora.localeCompare(b.fecha_hora)).map(c => (
            <div key={c.id} className={`flex items-center justify-between py-1.5 border-b border-gray-100 dark:border-white/5 text-sm ${c.estado === 'cancelado' ? 'opacity-50 line-through' : ''}`}>
              <button onClick={() => onAbrir(c.paciente_id)} className="text-left hover:text-pink-600">
                {new Date(c.fecha_hora).toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' })} · <b>{c.pacientes?.nombre_completo}</b>
              </button>
              <Asistencia estado={c.estado} fin={new Date(c.fecha_hora).getTime() + (c.duracion_min || 60) * 60000}
                onMarcar={e => marcarClase(c.id, e).then(cargar).catch(() => alert('No se pudo marcar la clase.'))} />
            </div>
          ))}
        </div>
      ))}
    </div>
  );
}

export default function CantoModule({ alumnoInicial }: { alumnoInicial?: string | null }) {
  const [pestana, setPestana] = useState<Pestana>('alumnos');
  const [alumnos, setAlumnos] = useState<Alumno[]>([]);
  const [mes, setMes] = useState('');
  const [error, setError] = useState('');
  const [elegido, setElegido] = useState<string | null>(alumnoInicial || null);
  const [rutina, setRutina] = useState<RutinaGuardada | null>(null);
  const cargar = () => api('/api/canto/alumnos').then(d => { setAlumnos(d.alumnos || []); setMes(d.mes || ''); setError(''); })
    .catch(e => setError(`No se pudieron cargar los alumnos: ${e.message}`));
  useEffect(() => { cargar(); }, []);
  const alumno = alumnos.find(a => a.id === elegido) || null;
  useEffect(() => { if (elegido && alumnos.length && !alumno) setElegido(null); }, [alumnos]); // eslint-disable-line

  const guardarRutina = async (r: RutinaGuardada) => {
    if (!alumno) return alert('Elegí primero un alumno en la pestaña «Alumnos».');
    try {
      await api(`/api/canto/alumnos/${alumno.id}`, { method: 'PUT', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ rutina: [...(alumno.rutina || []), r] }) });
      cargar(); alert(`Guardada en la rutina de ${alumno.nombre}.`);
    } catch (e: any) { alert(`No se pudo guardar: ${e.message}`); }
  };
  const guardarAnalisis = async (texto: string) => {
    if (!alumno) return alert('Elegí primero un alumno en la pestaña «Alumnos».');
    try {
      await api(`/api/canto/alumnos/${alumno.id}/clase`, { method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ fecha: diaLocal(new Date()), trabajado: texto }) });
      cargar(); alert(`Guardado en la bitácora de ${alumno.nombre}.`);
    } catch (e: any) { alert(`No se pudo guardar: ${e.message}`); }
  };

  const tabs: [Pestana, string, React.ReactNode][] = [
    ['alumnos', 'Alumnos', <Users size={15} />], ['clases', 'Clases de la semana', <CalendarDays size={15} />],
    ['guia', 'Guía de vocalización', <MicVocal size={15} />], ['grabacion', 'Analizar grabación', <AudioLines size={15} />],
  ];
  return (
    <div className="space-y-4">
      <div className="bg-gradient-to-r from-pink-600/10 to-purple-600/10 rounded-2xl border border-pink-200 dark:border-pink-900/40 p-4">
        <p className="text-[11px] font-bold uppercase tracking-widest text-pink-600">Clases de canto · separado de la atención clínica</p>
        <h2 className="text-xl font-black text-gray-900 dark:text-white">Alumnos de canto</h2>
        <p className="text-xs text-gray-600 dark:text-gray-400">
          Los alumnos no son pacientes: no tienen historia clínica. Horarios y pagos llegan solos de la planilla de Fonoar (cada hora).
          {alumno && <> Alumno elegido: <b>{alumno.nombre}</b>.</>}
        </p>
      </div>
      <div className="flex flex-wrap gap-2">
        {tabs.map(([id, txt, ic]) => (
          <button key={id} onClick={() => setPestana(id)}
            className={`px-3 py-1.5 rounded-xl text-xs font-bold border flex items-center gap-1.5 ${pestana === id ? 'bg-pink-600 text-white border-pink-600' : 'bg-white/80 dark:bg-white/5 border-gray-200 dark:border-white/10'}`}>
            {ic} {txt}
          </button>
        ))}
      </div>
      {error && <p className="text-sm text-red-500">{error}</p>}

      {pestana === 'alumnos' && (
        <div className="grid grid-cols-1 lg:grid-cols-3 gap-4">
          <div className={`${caja} lg:col-span-1 space-y-1`}>
            <p className="text-xs text-gray-500 mb-1">{alumnos.length} alumnos · pagos de {mes.toLowerCase()}</p>
            {alumnos.map(a => (
              <button key={a.id} onClick={() => setElegido(a.id)}
                className={`w-full text-left p-2 rounded-xl text-sm ${elegido === a.id ? 'bg-pink-100 dark:bg-pink-950/40' : 'hover:bg-gray-50 dark:hover:bg-white/5'}`}>
                <p className="font-bold">{a.nombre}</p>
                <p className="text-[11px] text-gray-500">{a.horario || 'sin horario'} · {a.pago_mes ? `pagó: ${a.pago_mes.slice(0, 40)}` : 'sin pago cargado'}</p>
              </button>
            ))}
          </div>
          <div className="lg:col-span-2">
            {alumno ? <FichaAlumno alumno={alumno} onCambio={cargar} onUsarRutina={r => { setRutina(r); setPestana('guia'); }} />
              : <div className={`${caja} text-sm text-gray-500`}>Elegí un alumno de la lista.</div>}
          </div>
        </div>
      )}
      {pestana === 'clases' && <ClasesSemana onAbrir={id => { setElegido(id); setPestana('alumnos'); }} />}
      {pestana === 'guia' && (
        <GuiaVocalizacion key={rutina ? JSON.stringify(rutina) : alumno?.id || 'libre'}
          grave={Number(alumno?.tesitura_grave) || undefined} agudo={Number(alumno?.tesitura_aguda) || undefined}
          rutinaInicial={rutina} onGuardar={alumno ? guardarRutina : undefined} />
      )}
      {pestana === 'grabacion' && (
        <div className={caja}>
          <p className="text-xs text-gray-500 mb-3">
            Para analizar lo que te manda un alumno por WhatsApp: guardá el audio (Compartir → Guardar en archivos, o desde WhatsApp Web
            «Descargar») y elegilo acá. {alumno ? <>Se guarda en la bitácora de <b>{alumno.nombre}</b>.</> : 'Elegí un alumno para poder guardarlo en su bitácora.'}
          </p>
          <AnalizarGrabacion onGuardar={alumno ? guardarAnalisis : undefined} />
        </div>
      )}
    </div>
  );
}
