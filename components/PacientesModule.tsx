import React, { useState, useEffect, useRef } from 'react';
import { UserPlus, Search, Edit2, Trash2, Phone, Mail, Save, X, UserCheck, MessageCircle, FolderOpen } from 'lucide-react';
import { useClinical } from './ClinicalContext';
import { CENTROS, LUGARES, Lugar, lugarPaciente, estiloLugar } from './centros';
import LugarBadge, { IconoLugar } from './LugarBadge';
import ArchivosPaciente from './ArchivosPaciente';
import QuitarPaciente from './QuitarPaciente';
import { CambiarEstado, ChipEstado, ESTADOS, Estado, Fechas, ResumenEstado, Sesiones } from './estadoPaciente';

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

interface Paciente {
  id: string;
  nombre_completo: string;
  dni: string;
  fecha_nacimiento: string;
  sexo: string;
  telefono: string;
  email: string;
  ocupacion: string;
  derivador: string;
  notas_iniciales: string;
  activo: boolean;
  centro?: string | null;
  obra_social?: string | null;
  tipo_atencion?: string | null;
  datos_canto?: { horario?: string; edad?: string; pagos?: Record<string, string> } | null;
}

function iniciales(nombre: string): string {
  const partes = (nombre || '').trim().split(/\s+/).filter(Boolean);
  if (!partes.length) return '·';
  return ((partes[0][0] || '') + (partes.length > 1 ? partes[partes.length - 1][0] : '')).toUpperCase();
}

const MESES = ['Enero', 'Febrero', 'Marzo', 'Abril', 'Mayo', 'Junio', 'Julio', 'Agosto',
  'Septiembre', 'Octubre', 'Noviembre', 'Diciembre'];

interface Props {
  onSelectPaciente: (id: string) => void;
}

const EMPTY_FORM = {
  nombre_completo: '', dni: '', fecha_nacimiento: '', sexo: 'Femenino',
  telefono: '', email: '', ocupacion: '', derivador: '', notas_iniciales: '',
  centro: '', obra_social: '',
};

function FormField({ label, value, onChange, type = 'text', required = false }: {
  label: string; value: string; onChange: (v: string) => void; type?: string; required?: boolean;
}) {
  return (
    <div>
      <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">{label}{required && ' *'}</label>
      <input
        type={type}
        value={value}
        onChange={e => onChange(e.target.value)}
        className="w-full px-3 py-2 border border-slate-300 dark:border-slate-700 bg-white dark:bg-[#0b0f19] text-slate-900 dark:text-slate-100 rounded-xl text-sm focus:ring-2 focus:ring-indigo-500 focus:outline-none"
      />
    </div>
  );
}

export default function PacientesModule({ onSelectPaciente }: Props) {
  const clinical = useClinical();
  const [pacientes, setPacientes] = useState<Paciente[]>([]);
  const [buscar, setBuscar] = useState('');
  const [showForm, setShowForm] = useState(false);
  const [editId, setEditId] = useState<string | null>(null);
  const [form, setForm] = useState(EMPTY_FORM);
  const [loading, setLoading] = useState(true);
  // Ficha de archivos (informes ORL, fotos y videos en Google Drive).
  const [archivosDe, setArchivosDe] = useState<Paciente | null>(null);
  // Pacientes de voz / alumnos de canto (tipo_atencion; la planilla de Fonoar marca 'canto').
  const [filtroTipo, setFiltroTipo] = useState<'todos' | 'voz' | 'canto'>('voz');
  // Filtro por lugar de atención (solo pacientes de voz).
  const [filtroLugar, setFiltroLugar] = useState<Lugar | 'todos'>('todos');
  // Estado, fechas y sesiones de cada paciente de voz (server_api/estado_paciente.py).
  const [estados, setEstados] = useState<Record<string, ResumenEstado>>({});
  const [errorEstados, setErrorEstados] = useState(false);
  const [filtroEstado, setFiltroEstado] = useState<Estado | 'todos'>('todos');
  const [cambiando, setCambiando] = useState<Paciente | null>(null);
  const [errorForm, setErrorForm] = useState('');
  const [guardando, setGuardando] = useState(false);
  const formRef = useRef<HTMLDivElement>(null);

  useEffect(() => { loadPacientes(); }, [buscar]);

  const cargarEstados = async () => {
    try {
      const r = await fetch(`${BACKEND_URL}/api/pacientes-estado`);
      if (!r.ok) throw new Error();
      setEstados((await r.json()).pacientes || {});
      setErrorEstados(false);
    } catch { setErrorEstados(true); }
  };
  useEffect(() => { cargarEstados(); }, []);

  const loadPacientes = async () => {
    setLoading(true);
    try {
      const q = buscar ? `?buscar=${encodeURIComponent(buscar)}` : '';
      const r = await fetch(`${BACKEND_URL}/api/pacientes${q}`);
      if (r.ok) {
        const data = await r.json();
        setPacientes(data);
        if (!buscar) {
          try {
            const { guardarPacientesMinimos } = await import('../utils/pwa');
            guardarPacientesMinimos(data);
          } catch {}
        }
      }
    } catch {}
    setLoading(false);
  };

  const handleSave = async () => {
    // DNI opcional: los pacientes que llegan por la agenda de Fonoar no lo traen.
    if (!form.nombre_completo) return alert('El nombre es obligatorio');
    const fd = new FormData();
    Object.entries(form).forEach(([k, v]) => fd.append(k, v));
    try {
      const url = editId ? `${BACKEND_URL}/api/pacientes/${editId}` : `${BACKEND_URL}/api/pacientes`;
      const method = editId ? 'PUT' : 'POST';
      setGuardando(true);
      setErrorForm('');
      // Antes no se miraba la respuesta: si el servidor rechazaba el cambio,
      // el formulario se cerraba igual y parecía que no se podía editar.
      const r = await fetch(url, { method, body: fd });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || `Error ${r.status}`);
      if (d.avisos?.length) alert(d.avisos.join('\n'));
      setShowForm(false);
      setEditId(null);
      setForm(EMPTY_FORM);
      loadPacientes();
      cargarEstados();
    } catch (e: any) {
      setErrorForm(e?.message || 'No se pudo guardar el paciente.');
    }
    setGuardando(false);
  };

  const handleEdit = (p: Paciente) => {
    setForm({
      nombre_completo: p.nombre_completo,
      dni: p.dni || '',
      fecha_nacimiento: p.fecha_nacimiento || '',
      sexo: p.sexo || 'Femenino',
      telefono: p.telefono || '',
      email: p.email || '',
      ocupacion: p.ocupacion || '',
      derivador: p.derivador || '',
      notas_iniciales: p.notas_iniciales || '',
      centro: p.centro || '',
      obra_social: p.obra_social || '',
    });
    setEditId(p.id);
    setErrorForm('');
    setShowForm(true);
    // El formulario está arriba de la lista: llevarlo a la vista.
    setTimeout(() => formRef.current?.scrollIntoView({ behavior: 'smooth', block: 'start' }), 50);
  };


  const visibles = pacientes
    .filter(p => filtroTipo === 'todos' || (filtroTipo === 'canto' ? p.tipo_atencion === 'canto' : p.tipo_atencion !== 'canto'))
    .filter(p => filtroTipo !== 'voz' || filtroLugar === 'todos' || lugarPaciente(p) === filtroLugar)
    .filter(p => filtroTipo !== 'voz' || filtroEstado === 'todos' || estados[p.id]?.estado === filtroEstado);
  const [aQuitar, setAQuitar] = useState<{ id: string; nombre: string } | null>(null);
  const columnas = filtroTipo === 'canto' ? 6 : 7;

  const set = (field: string) => (v: string) => setForm(prev => ({ ...prev, [field]: v }));

  return (
    <div className="max-w-6xl mx-auto w-full space-y-4">
      {aQuitar && (
        <QuitarPaciente paciente={aQuitar} onCerrar={() => setAQuitar(null)}
          onListo={() => { setAQuitar(null); loadPacientes(); }} />
      )}
      {/* Pacientes de voz / alumnos de canto */}
      {/* Solo pacientes clínicos: los alumnos de canto tienen su sección aparte. */}
      <div className="flex flex-wrap items-center gap-2">
        {([['voz', 'Pacientes de voz'], ['canto', 'Alumnos de canto']] as const).map(([id, label]) => (
          <button key={id} onClick={() => setFiltroTipo(id)}
            className={`px-3 py-1.5 rounded-xl text-xs font-bold border ${filtroTipo === id
              ? (id === 'canto' ? 'bg-pink-600 text-white border-pink-600' : 'bg-indigo-600 text-white border-indigo-600')
              : 'bg-white dark:bg-white/5 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-white/10'}`}>
            {label} <span className="opacity-70">({pacientes.filter(p => id === 'canto' ? p.tipo_atencion === 'canto' : p.tipo_atencion !== 'canto').length})</span>
          </button>
        ))}
        {filtroTipo === 'canto' && (
          <span className="text-[11px] text-slate-500">Los alumnos no son pacientes: su repertorio, rutina y clases están en la sección «Canto (alumnos)».</span>
        )}
      </div>

      {/* Filtro por lugar de atención: cada lugar con su color e ícono */}
      {filtroTipo === 'voz' && (() => {
        const deVoz = pacientes.filter(p => p.tipo_atencion !== 'canto');
        const lugares: Lugar[] = ['fonoar_la_plata', 'due_brandsen', 'virtual', 'otro', 'sin_lugar'];
        return (
          <div className="flex flex-wrap items-center gap-2">
            <button onClick={() => setFiltroLugar('todos')}
              className={`px-3 py-1.5 rounded-xl text-xs font-bold border transition-all ${filtroLugar === 'todos'
                ? 'bg-slate-800 text-white border-slate-800 dark:bg-slate-100 dark:text-slate-900 dark:border-slate-100'
                : 'bg-white dark:bg-white/5 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-white/10'}`}>
              Todos los lugares <span className="opacity-70">({deVoz.length})</span>
            </button>
            {lugares.map(l => {
              const e = LUGARES[l];
              const n = deVoz.filter(p => lugarPaciente(p) === l).length;
              if (l === 'sin_lugar' && n === 0) return null;
              return (
                <button key={l} onClick={() => setFiltroLugar(l)}
                  className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-xl text-xs font-bold border transition-all ${filtroLugar === l ? e.activo : e.chip}`}>
                  <IconoLugar estilo={e} size={13} /> {e.nombre} <span className="opacity-70">({n})</span>
                </button>
              );
            })}
          </div>
        );
      })()}

      {/* Filtro por estado */}
      {filtroTipo === 'voz' && (
        <div className="flex flex-wrap items-center gap-2">
          {(['todos', ...Object.keys(ESTADOS)] as (Estado | 'todos')[]).map(k => {
            const n = pacientes.filter(p => p.tipo_atencion !== 'canto' && (k === 'todos' || estados[p.id]?.estado === k)).length;
            const activo = filtroEstado === k;
            return (
              <button key={k} onClick={() => setFiltroEstado(k)} aria-pressed={activo}
                className={`inline-flex items-center gap-1.5 px-3 py-1.5 rounded-full text-xs font-bold border ${k === 'todos'
                  ? (activo ? 'bg-slate-800 text-white border-slate-800 dark:bg-slate-100 dark:text-slate-900' : 'bg-white dark:bg-white/5 text-slate-700 dark:text-slate-300 border-slate-200 dark:border-white/10')
                  : activo ? ESTADOS[k].activo : ESTADOS[k].chip}`}>
                {k !== 'todos' && <span className={`w-2 h-2 rounded-full ${ESTADOS[k].punto} ring-1 ring-white/60`} />}
                {k === 'todos' ? 'Todos los estados' : ESTADOS[k].nombre} <span className="opacity-70">({n})</span>
              </button>
            );
          })}
          {errorEstados && <button onClick={cargarEstados} className="text-xs font-semibold text-red-600 dark:text-red-400 underline">No se pudieron cargar los estados. Reintentar</button>}
        </div>
      )}

      {/* Header Search & Actions */}
      <div className="flex flex-col sm:flex-row sm:items-center gap-3">
        <div className="flex-1 relative min-w-0">
          <Search size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-slate-400 dark:text-slate-500" />
          <input
            value={buscar}
            onChange={e => setBuscar(e.target.value)}
            placeholder="Buscar paciente por nombre o DNI..."
            className="w-full pl-9 pr-4 py-2.5 border border-slate-300 dark:border-slate-700 bg-white dark:bg-[#111827] text-slate-900 dark:text-slate-100 rounded-xl text-sm focus:ring-2 focus:ring-indigo-500 focus:outline-none shadow-sm"
          />
        </div>
        <button
          onClick={() => { setForm(EMPTY_FORM); setEditId(null); setShowForm(true); }}
          className="flex items-center justify-center gap-2 px-5 py-2.5 bg-indigo-600 hover:bg-indigo-500 text-white rounded-xl text-sm font-bold shadow-md shadow-indigo-600/20 active:scale-95 transition-all whitespace-nowrap"
        >
          <UserPlus size={16} /> Nuevo Paciente
        </button>
      </div>

      {/* Form Drawer */}
      {showForm && (
        <div ref={formRef} className="scroll-mt-4 bg-white dark:bg-[#111827] rounded-2xl border border-slate-200 dark:border-slate-800 p-5 shadow-lg transition-all">
          <div className="flex items-center justify-between border-b border-slate-100 dark:border-slate-800 pb-3 mb-4">
            <h3 className="font-bold text-sm text-slate-900 dark:text-white flex items-center gap-2">
              <UserCheck size={18} className="text-indigo-500" />
              {editId ? 'Editar Paciente' : 'Registrar Nuevo Paciente'}
            </h3>
            <button
              onClick={() => { setShowForm(false); setEditId(null); }}
              className="text-slate-400 hover:text-slate-600 dark:hover:text-white p-1 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"
            >
              <X size={18} />
            </button>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <FormField label="Nombre completo" value={form.nombre_completo} onChange={set('nombre_completo')} required />
            <FormField label="DNI / Cédula" value={form.dni} onChange={set('dni')} />
            <div>
              <label className="flex items-center justify-between gap-2 text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                Lugar de atención
                <LugarBadge lugar={lugarPaciente({ centro: form.centro })} corto />
              </label>
              <select
                value={form.centro}
                onChange={e => setForm({ ...form, centro: e.target.value })}
                className="w-full px-3 py-2 border border-slate-300 dark:border-slate-700 bg-white dark:bg-[#0b0f19] text-slate-900 dark:text-slate-100 rounded-xl text-sm focus:ring-2 focus:ring-indigo-500 focus:outline-none"
              >
                <option value="">Sin lugar asignado</option>
                {CENTROS.map(c => (
                  <option key={c.id} value={c.id}>{c.nombre}{c.cuadernilloPropio ? ' (usa su cuadernillo)' : ''}</option>
                ))}
              </select>
              {form.centro === 'fonoar_la_plata' && (
                <p className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  Si lo atendés por videollamada a través de Fonoar, dejalo en Fonoar y marcá el turno como virtual: se ve como «Fonoar virtual».
                </p>
              )}
            </div>
            <FormField label="Obra social" value={form.obra_social} onChange={set('obra_social')} />
            <FormField label="Fecha de nacimiento" value={form.fecha_nacimiento} onChange={set('fecha_nacimiento')} type="date" />
            <div>
              <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
                Sexo Biológico
              </label>
              <select
                value={form.sexo}
                onChange={e => setForm({ ...form, sexo: e.target.value })}
                className="w-full px-3 py-2 border border-slate-300 dark:border-slate-700 bg-white dark:bg-[#0b0f19] text-slate-900 dark:text-slate-100 rounded-xl text-sm focus:ring-2 focus:ring-indigo-500 focus:outline-none"
              >
                <option className="bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100" value="Femenino">Femenino</option>
                <option className="bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100" value="Masculino">Masculino</option>
                <option className="bg-white dark:bg-slate-900 text-slate-900 dark:text-slate-100" value="Otro">Otro</option>
              </select>
            </div>
            <FormField label="Teléfono / WhatsApp" value={form.telefono} onChange={set('telefono')} />
            <FormField label="Correo electrónico" value={form.email} onChange={set('email')} type="email" />
            <FormField label="Ocupación / Uso vocal" value={form.ocupacion} onChange={set('ocupacion')} />
            <FormField label="Profesional derivador" value={form.derivador} onChange={set('derivador')} />
          </div>

          <div className="mt-4">
            <label className="block text-xs font-semibold text-slate-600 dark:text-slate-300 mb-1">
              Notas clínicas iniciales
            </label>
            <textarea
              value={form.notas_iniciales}
              onChange={e => setForm({ ...form, notas_iniciales: e.target.value })}
              rows={2}
              placeholder="Antecedentes relevantes, diagnóstico previo..."
              className="w-full px-3 py-2 border border-slate-300 dark:border-slate-700 bg-white dark:bg-[#0b0f19] text-slate-900 dark:text-slate-100 rounded-xl text-sm focus:ring-2 focus:ring-indigo-500 focus:outline-none"
            />
          </div>

          <div className="mt-5 flex justify-end gap-2 pt-3 border-t border-slate-100 dark:border-slate-800">
            <button
              type="button"
              onClick={() => { setShowForm(false); setEditId(null); }}
              className="px-4 py-2 border border-slate-300 dark:border-slate-700 text-slate-600 dark:text-slate-300 rounded-xl text-xs font-bold hover:bg-slate-50 dark:hover:bg-slate-800"
            >
              Cancelar
            </button>
            <button
              type="button"
              onClick={handleSave}
              disabled={guardando}
              className="flex items-center gap-2 px-5 py-2 bg-indigo-600 hover:bg-indigo-500 text-white rounded-xl text-xs font-bold shadow-md shadow-indigo-600/20 active:scale-95 transition-all disabled:opacity-60"
            >
              <Save size={15} /> {guardando ? 'Guardando…' : editId ? 'Actualizar Paciente' : 'Guardar Paciente'}
            </button>
          </div>
          {errorForm && (
            <p className="mt-3 text-xs font-semibold text-red-600 dark:text-red-400 text-right">{errorForm}</p>
          )}
        </div>
      )}

      {/* Table List */}
      <div className="bg-white dark:bg-[#111827] rounded-2xl border border-slate-200 dark:border-slate-800 overflow-hidden shadow-sm">
        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse">
            <thead className="bg-slate-50 dark:bg-slate-800/60 border-b border-slate-200 dark:border-slate-800">
              <tr>
                <th className="px-4 py-3.5 text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">Nombre Completo</th>
                {filtroTipo !== 'canto' && <>
                  <th className="px-4 py-3.5 text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">Estado</th>
                  <th className="px-4 py-3.5 text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">Sesiones</th>
                  <th className="px-4 py-3.5 text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">Fechas</th>
                </>}
                {filtroTipo === 'canto' && <>
                  <th className="px-4 py-3.5 text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">DNI</th>
                  <th className="px-4 py-3.5 text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">Sexo</th>
                </>}
                <th className="px-4 py-3.5 text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">Contacto</th>
                <th className="px-4 py-3.5 text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">Lugar / O. social</th>
                <th className="px-4 py-3.5 text-right text-xs font-bold text-slate-500 dark:text-slate-400 uppercase tracking-wider">Acciones</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100 dark:divide-slate-800 text-xs">
              {loading ? (
                <tr><td colSpan={columnas} className="text-center py-10 text-slate-400 font-medium">Cargando nómina de pacientes...</td></tr>
              ) : visibles.length === 0 ? (
                <tr><td colSpan={columnas} className="text-center py-10 text-slate-400 font-medium">No se encontraron pacientes registrados</td></tr>
              ) : visibles.map(p => (
                <tr key={p.id} className="hover:bg-slate-50/70 dark:hover:bg-white/[0.03] transition-colors">
                  <td className="px-4 py-3.5" style={{ boxShadow: `inset 4px 0 0 ${estiloLugar(lugarPaciente(p)).color}` }}>
                    <div className="flex items-center gap-3">
                    <span className={`w-10 h-10 shrink-0 rounded-xl flex items-center justify-center text-sm font-black ${estiloLugar(lugarPaciente(p)).avatar}`}>
                      {iniciales(p.nombre_completo)}
                    </span>
                    <div className="min-w-0">
                    <button
                      onClick={() => {
                        clinical.seleccionarPaciente({
                          id: p.id,
                          nombre_completo: p.nombre_completo,
                          dni: p.dni,
                          fecha_nacimiento: p.fecha_nacimiento,
                          sexo: p.sexo,
                          ocupacion: p.ocupacion,
                          demanda_vocal_horas: 4,
                          centro: p.centro || '',
                          obra_social: p.obra_social || '',
                        });
                        // Hidratar anamnesis + escalas + acústica desde el backend
                        clinical.cargarPaciente(p.id).catch(() => {});
                        onSelectPaciente(p.id);
                      }}
                      className="font-semibold text-slate-900 dark:text-white hover:text-indigo-600 dark:hover:text-indigo-300 hover:underline text-left text-base sm:text-[17px] leading-snug block"
                    >
                      {p.nombre_completo}
                    </button>
                    {(estados[p.id] ? estados[p.id].faltan.length > 0 : (!p.dni || String(p.dni).startsWith('SD-') || !p.fecha_nacimiento || !p.telefono)) && (
                      <button onClick={() => handleEdit(p)} title="Completar los datos de la ficha"
                        className="text-left text-[10px] font-semibold text-amber-700 dark:text-amber-300 hover:underline">
                        Faltan datos: completar
                      </button>
                    )}
                    {p.tipo_atencion === 'canto' && (
                      <span className="text-[10px] text-pink-700 dark:text-pink-300 font-semibold">
                        Canto{p.datos_canto?.horario ? ` · ${p.datos_canto.horario}` : ''}
                        {p.datos_canto?.pagos?.[MESES[new Date().getMonth()]] ? ` · ${MESES[new Date().getMonth()]}: ${p.datos_canto.pagos[MESES[new Date().getMonth()]]}` : ''}
                      </span>
                    )}
                    </div>
                    </div>
                  </td>
                  {filtroTipo !== 'canto' && (() => {
                    const r = estados[p.id];
                    return <>
                      <td className="px-4 py-3.5">{r ? <>
                        <ChipEstado r={r} onClick={() => setCambiando(p)} />
                        {r.motivo && <span className="block mt-1 text-[11px] text-slate-500 dark:text-slate-400 max-w-[12rem]">{r.motivo}</span>}
                      </> : '—'}</td>
                      <td className="px-4 py-3.5">{r ? <Sesiones r={r} /> : '—'}</td>
                      <td className="px-4 py-3.5">{r ? <>
                        <Fechas r={r} />
                        <button type="button" onClick={() => setCambiando(p)}
                          className="mt-1 inline-flex items-center gap-1 text-[11px] font-bold text-indigo-600 dark:text-indigo-400 hover:underline"><Edit2 size={11} /> Corregir</button>
                      </> : '—'}</td>
                    </>;
                  })()}
                  {filtroTipo === 'canto' && <>
                    <td className="px-4 py-3.5 font-medium text-slate-700 dark:text-slate-300">{p.dni && !p.dni.startsWith('SD-') ? p.dni : '—'}</td>
                    <td className="px-4 py-3.5 font-medium text-slate-700 dark:text-slate-300">{p.sexo}</td>
                  </>}
                  <td className="px-4 py-3.5 font-medium text-slate-700 dark:text-slate-300 whitespace-nowrap">
                    {p.telefono || '—'}
                    {filtroTipo !== 'canto' && p.dni && !p.dni.startsWith('SD-') && <span className="block mt-1 text-[11px] text-slate-500 dark:text-slate-400">DNI {p.dni}</span>}
                  </td>
                  <td className="px-4 py-3.5 font-medium text-slate-700 dark:text-slate-300">
                    <LugarBadge lugar={lugarPaciente(p)} corto />
                    {p.obra_social && <span className="block mt-1 text-[11px] text-slate-500 dark:text-slate-400">{p.obra_social}</span>}
                  </td>
                  <td className="px-4 py-3.5 text-right space-x-1 whitespace-nowrap">
                    {p.telefono && (
                      <>
                        <a
                          href={`https://wa.me/${p.telefono.replace(/\D/g, '')}?text=${encodeURIComponent(`Hola ${p.nombre_completo}, te escribo del Consultorio de Voz.`)}`}
                          target="_blank" rel="noopener noreferrer"
                          className="inline-block p-1.5 text-slate-400 hover:text-green-600 dark:hover:text-green-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"
                          title="WhatsApp al paciente"
                        >
                          <MessageCircle size={15} />
                        </a>
                        <a
                          href={`tel:${p.telefono.replace(/\D/g, '')}`}
                          className="inline-block p-1.5 text-slate-400 hover:text-blue-600 dark:hover:text-blue-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"
                          title={`Llamar a ${p.telefono}`}
                        >
                          <Phone size={15} />
                        </a>
                      </>
                    )}
                    {p.email && (
                      <a
                        href={`mailto:${p.email}?subject=${encodeURIComponent(`Seguimiento fonoaudiológico — ${p.nombre_completo}`)}`}
                        className="inline-block p-1.5 text-slate-400 hover:text-amber-600 dark:hover:text-amber-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"
                        title={`Email a ${p.email}`}
                      >
                        <Mail size={15} />
                      </a>
                    )}
                    <button
                      onClick={() => setArchivosDe(p)}
                      className="p-1.5 text-slate-400 hover:text-indigo-600 dark:hover:text-indigo-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"
                      title="Archivos: informes ORL, fotos y videos"
                    >
                      <FolderOpen size={15} />
                    </button>
                    <button
                      onClick={() => handleEdit(p)}
                      className="p-1.5 text-slate-400 hover:text-indigo-600 dark:hover:text-indigo-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"
                      title="Editar datos"
                    >
                      <Edit2 size={15} />
                    </button>
                    <button
                      onClick={() => setAQuitar({ id: p.id, nombre: p.nombre_completo })}
                      className="p-1.5 text-slate-400 hover:text-red-600 dark:hover:text-red-400 rounded-lg hover:bg-slate-100 dark:hover:bg-slate-800"
                      title="Archivar, o borrar si se cargó por error"
                    >
                      <Trash2 size={15} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      {cambiando && estados[cambiando.id] && (
        <CambiarEstado key={cambiando.id} r={estados[cambiando.id]} nombre={cambiando.nombre_completo} onCerrar={() => setCambiando(null)}
          onListo={nuevo => { setEstados(e => ({ ...e, [nuevo.paciente_id]: nuevo })); setCambiando(null); }} />
      )}
      {archivosDe && <ArchivosPaciente paciente={archivosDe} onClose={() => setArchivosDe(null)} />}
    </div>
  );
}
