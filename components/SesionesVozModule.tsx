import React, { useState, useEffect } from 'react';
import { Mic, Play, Activity, GitBranch, Scale, FileText, CheckCircle2, XCircle,
  Download, Smartphone, Trash2, Loader2, AlertCircle, HardDrive,
  ChevronDown, ChevronUp, RefreshCw, KeyRound, Sparkles } from 'lucide-react';
import { useClinical } from './ClinicalContext';
import { useAuth } from './AuthContext';
import { elegirRangoNormativo, notaEs } from './vozNormas';
import { diaAR, fechaCorta, fechaHora, edad } from '../utils/fechas';

/** Nota entre paréntesis para la mediana (solo presentación). */
const notaMusical = (hz?: number | null) => (notaEs(hz) ? `(${notaEs(hz)})` : '');

const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

interface Props {
  pacienteId: string | null;
}

const TASK_LABEL: Record<string, string> = {
  vocal_sostenida_a: 'Vocal sostenida /a/',
  conteo: 'Conteo',
  lectura: 'Lectura',
  conversacion_espontanea: 'Conversación espontánea',
};

const fmtDb = (v: any) => (v === null || v === undefined ? '—' : Number(v).toFixed(1));
const fmtHz = (v: any) => (v === null || v === undefined ? '—' : Number(v).toFixed(0));

const edadDe = (fechaNac: string): number | null => edad(fechaNac);

function LineChart({ puntos, refMin, refMax, unidad, color }: any) {
  const W = 560, H = 190, P = 34;
  const vals = puntos.map((p: any) => p.y).filter((v: any) => v !== null && v !== undefined);
  if (!vals.length) return <p className="text-xs text-gray-400">Sin datos.</p>;
  let lo = Math.min(...vals), hi = Math.max(...vals);
  if (refMin != null) lo = Math.min(lo, refMin);
  if (refMax != null) hi = Math.max(hi, refMax);
  if (hi - lo < 1e-6) { lo -= 1; hi += 1; }
  const X = (i: number) => P + (i * (W - 2 * P)) / Math.max(puntos.length - 1, 1);
  const Y = (v: number) => H - P - ((v - lo) / (hi - lo)) * (H - 2 * P);
  const base = vals[0];
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-44 bg-white dark:bg-white/5 rounded-xl border border-gray-200 dark:border-white/10">
      {refMin != null && refMax != null && (
        <rect x={P} y={Y(refMax)} width={W - 2 * P} height={Math.max(Y(refMin) - Y(refMax), 2)} fill="#E0F2FE" opacity={0.8} />
      )}
      <line x1={P} y1={Y(base)} x2={W - P} y2={Y(base)} stroke="#0F172A" strokeDasharray="5 3" strokeWidth={1} />
      <polyline
        points={puntos.map((p: any, i: number) => (p.y == null ? '' : `${X(i)},${Y(p.y)}`)).filter(Boolean).join(' ')}
        fill="none" stroke={color} strokeWidth={2.2}
      />
      {puntos.map((p: any, i: number) => p.y == null ? null : (
        <g key={i}>
          <circle cx={X(i)} cy={Y(p.y)} r={3.5} fill={color} />
          <text x={X(i)} y={H - 8} fontSize={13} textAnchor="middle" fill="#64748B">S{p.x}</text>
        </g>
      ))}
      <text x={6} y={Y(hi) + 3} fontSize={13} fill="#64748B">{Number(hi).toFixed(1)}</text>
      <text x={6} y={Y(lo) + 3} fontSize={13} fill="#64748B">{Number(lo).toFixed(1)}</text>
      <text x={W - P} y={16} fontSize={13} fill="#64748B">{unidad}</text>
    </svg>
  );
}

/** Una barra por sesión (tono al conversar) con la franja de lo esperado en verde. */
function BarrasSesiones({ serie, refMin, refMax }: { serie: { fecha: string; hz: number }[]; refMin?: number; refMax?: number }) {
  const W = 560, H = 230, P = 26, ABAJO = 34;
  const vals = serie.map(p => p.hz);
  let hi = Math.max(...vals, refMax ?? 0) * 1.1;
  if (!(hi > 0)) hi = 1;
  const alto = H - ABAJO - P;
  const Y = (v: number) => P + alto - (v / hi) * alto;
  const ancho = (W - 2 * P) / serie.length;
  const bw = Math.min(70, ancho * 0.6);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-56" role="img"
      aria-label={`Tono al conversar por sesión: ${serie.map(p => `${p.fecha} ${Math.round(p.hz)} Hz`).join(', ')}`}>
      {refMin != null && refMax != null && (
        <rect x={P} y={Y(refMax)} width={W - 2 * P} height={Math.max(Y(refMin) - Y(refMax), 2)} fill="#10B981" opacity={0.15} />
      )}
      {serie.map((p, i) => {
        const x = P + i * ancho + (ancho - bw) / 2;
        const dentro = refMin == null || refMax == null || (p.hz >= refMin && p.hz <= refMax);
        return (
          <g key={i}>
            <rect x={x} y={Y(p.hz)} width={bw} height={P + alto - Y(p.hz)} rx={6} fill={dentro ? '#6366F1' : '#F59E0B'} />
            <text x={x + bw / 2} y={Y(p.hz) - 8} fontSize={20} fontWeight={700} textAnchor="middle" fill="currentColor">{Math.round(p.hz)}</text>
            <text x={x + bw / 2} y={H - 10} fontSize={16} textAnchor="middle" fill="#64748B">{p.fecha}</text>
          </g>
        );
      })}
    </svg>
  );
}

function Histograma({ hist, refMin, refMax }: any) {
  const bins = hist?.bins || {};
  const ref = Number(hist?.ref_hz) || 0;
  const keys = Object.keys(bins).map(Number).sort((a, b) => a - b);
  if (!keys.length || !ref) return <p className="text-xs text-gray-400">Sin histograma.</p>;
  const max = Math.max(...keys.map(k => bins[String(k)]));
  const W = 560, H = 150, P = 30;
  const bw = (W - 2 * P) / keys.length;
  const hzOf = (st: number) => ref * Math.pow(2, st / 12);
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className="w-full h-36 bg-white dark:bg-white/5 rounded-xl border border-gray-200 dark:border-white/10">
      {keys.map(k => {
        const lo = hzOf(k - 0.5), hi = hzOf(k + 0.5);
        const dentro = refMin != null && refMax != null && hi >= refMin && lo <= refMax;
        const h = (bins[String(k)] / max) * (H - 2 * P - 14);
        return (
          <rect key={k} x={P + keys.indexOf(k) * bw + 1} y={H - P - h} width={Math.max(bw - 2, 1)}
            height={h} fill={dentro ? '#0284C7' : '#CBD5E1'} rx={1} />
        );
      })}
      <text x={P} y={H - 8} fontSize={13} fill="#64748B">{fmtHz(hzOf(keys[0] - 0.5))} Hz</text>
      <text x={W - P} y={H - 8} fontSize={13} textAnchor="end" fill="#64748B">{fmtHz(hzOf(keys[keys.length - 1] + 0.5))} Hz</text>
      <text x={W - P} y={16} fontSize={13} fill="#64748B">azul = dentro de referencia</text>
    </svg>
  );
}

export default function SesionesVozModule({ pacienteId }: Props) {
  const clinical = useClinical();
  const { user } = useAuth();
  const uid = user?.id || '';
  const [sesiones, setSesiones] = useState<any[]>([]);
  const [selId, setSelId] = useState<string | null>(null);
  const [detalle, setDetalle] = useState<any>(null);
  const [cargando, setCargando] = useState(false);
  const [audioUrl, setAudioUrl] = useState('');
  const [rango, setRango] = useState<any>(null);
  const [progreso, setProgreso] = useState<any[]>([]);
  const [draftEdit, setDraftEdit] = useState<any>(null);
  const [msg, setMsg] = useState('');
  const [expandTr, setExpandTr] = useState(false);
  const [editTr, setEditTr] = useState<{ id: string; text: string } | null>(null);
  const [vhiEdit, setVhiEdit] = useState<any[] | null>(null);
  const [regenerarIA, setRegenerarIA] = useState(false);
  const [cmpA, setCmpA] = useState<string>('');
  const [cmpB, setCmpB] = useState<string>('');
  const [cmpDatos, setCmpDatos] = useState<any[]>([]);
  const [devices, setDevices] = useState<any[]>([]);
  const [pairCode, setPairCode] = useState('');
  const [alm, setAlm] = useState<any>(null);
  const [respaldos, setRespaldos] = useState<any[]>([]);
  const [bajando, setBajando] = useState('');
  const [refEdit, setRefEdit] = useState({ sexo_referencia: '', f0_ref_min_hz: '', f0_ref_max_hz: '' });

  const paciente = clinical.data.paciente || {};
  const edad = edadDe(paciente.fecha_nacimiento || '');

  const cargarSesiones = async () => {
    if (!pacienteId || !uid) return;
    setCargando(true);
    try {
      const r = await fetch(`${BACKEND_URL}/api/companion/sessions?patient_id=${pacienteId}&user_id=${uid}`);
      const d = await r.json();
      if (d.ok) {
        setSesiones(d.sessions || []);
        if (!selId && d.sessions?.length) setSelId(d.sessions[0].id);
      }
    } catch {}
    setCargando(false);
  };

  const cargarAux = async () => {
    if (!pacienteId || !uid) return;
    try {
      const rr = await fetch(`${BACKEND_URL}/api/companion/referencias?user_id=${uid}`);
      const dr = await rr.json();
      if (dr.ok) {
        setRango(elegirRangoNormativo(dr.rangos || [], paciente.sexo_referencia || paciente.sexo || '', edad));
      }
    } catch {}
    try {
      const rp = await fetch(`${BACKEND_URL}/api/companion/progreso?patient_id=${pacienteId}&user_id=${uid}`);
      const dp = await rp.json();
      if (dp.ok) setProgreso(dp.serie || []);
    } catch {}
    try {
      const ra = await fetch(`${BACKEND_URL}/api/companion/almacenamiento?user_id=${uid}`);
      setAlm(await ra.json());
    } catch {}
    try {
      // Grabaciones con copia en la nube cuyo audio completo nunca llegó.
      const rs = await fetch(`${BACKEND_URL}/api/companion/respaldos?user_id=${uid}`);
      const ds = await rs.json();
      if (ds.ok) setRespaldos((ds.respaldos || []).filter((x: any) => x.patient_id === pacienteId));
    } catch {}
    try {
      const rd = await fetch(`${BACKEND_URL}/api/companion/devices?user_id=${uid}`);
      const dd = await rd.json();
      if (dd.ok) setDevices(dd.devices || []);
    } catch {}
  };

  useEffect(() => { cargarSesiones(); cargarAux(); }, [pacienteId, uid]);
  useEffect(() => {
    if (!selId || !uid) return;
    (async () => {
      const r = await fetch(`${BACKEND_URL}/api/companion/sessions/${selId}?user_id=${uid}`);
      const d = await r.json();
      if (d.ok) {
        setDetalle(d);
        setDraftEdit(d.borrador ? { ...d.borrador } : null);
        setAudioUrl('');
      }
    })();
  }, [selId]);

  useEffect(() => {
    if (!cmpA || !cmpB || !uid) return;
    (async () => {
      const out = [];
      for (const id of [cmpA, cmpB]) {
        const r = await fetch(`${BACKEND_URL}/api/companion/sessions/${id}?user_id=${uid}`);
        out.push(await r.json());
      }
      setCmpDatos(out);
    })();
  }, [cmpA, cmpB]);

  const pedirAudio = async (clipId?: string) => {
    if (!selId) return;
    const q = `?user_id=${uid}` + (clipId ? `&clip=${clipId}` : '');
    const r = await fetch(`${BACKEND_URL}/api/companion/sessions/${selId}/audio-url${q}`);
    const d = await r.json();
    if (d.ok) setAudioUrl(d.url);
    else setMsg(`Audio no disponible: ${d.detail || d.error || r.status}`);
  };

  const guardarBorrador = async (aprobar: boolean) => {
    if (!selId || !draftEdit) return;
    const base = `${BACKEND_URL}/api/companion/anamnesis-drafts/${selId}`;
    if (aprobar) {
      if (!confirm('¿Volcar el borrador a la ficha de anamnesis vigente?')) return;
      const r = await fetch(`${base}/aprobar`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ user_id: uid }) });
      const d = await r.json();
      setMsg(d.ok ? 'Borrador aprobado y volcado a la ficha ✓' : `Error: ${d.detail || d.error}`);
    } else {
      const r = await fetch(base, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ user_id: uid, ...draftEdit }) });
      const d = await r.json();
      setMsg(d.ok ? 'Borrador guardado ✓' : `Error: ${d.detail || d.error}`);
    }
    const rd = await fetch(`${BACKEND_URL}/api/companion/sessions/${selId}?user_id=${uid}`);
    const dd = await rd.json();
    if (dd.ok) { setDetalle(dd); setDraftEdit(dd.borrador ? { ...dd.borrador } : null); }
  };

  const descartarBorrador = async () => {
    if (!selId || !confirm('¿Descartar el borrador?')) return;
    await fetch(`${BACKEND_URL}/api/companion/anamnesis-drafts/${selId}/descartar`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ user_id: uid }) });
    setDraftEdit(null);
    setMsg('Borrador descartado');
  };

  const descargarPDF = async (tipo: 'sesion' | 'evolucion') => {
    const url = `${BACKEND_URL}/api/companion/informes/${tipo}`;
    const body: any = tipo === 'sesion' ? { user_id: uid, session_id: selId } : { user_id: uid, patient_id: pacienteId };
    const r = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
    if (!r.ok) { setMsg('Error generando PDF'); return; }
    const blob = await r.blob();
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = tipo === 'sesion' ? `informe_sesion_${selId?.slice(0, 8)}.pdf` : `evolucion_voz.pdf`;
    a.click();
  };

  const generarCodigo = async () => {
    const r = await fetch(`${BACKEND_URL}/api/companion/pairing-code?user_id=${uid}`, { method: 'POST' });
    const d = await r.json();
    if (d.ok) setPairCode(d.code);
    else setMsg(d.detail || 'Error');
  };

  const revocar = async (id: string) => {
    if (!confirm('¿Revocar este dispositivo?')) return;
    await fetch(`${BACKEND_URL}/api/companion/devices/${id}?user_id=${uid}`, { method: 'DELETE' });
    cargarAux();
  };

  const guardarReferencia = async () => {
    if (!pacienteId) return;
    const r = await fetch(`${BACKEND_URL}/api/pacientes/${pacienteId}`, {
      method: 'PUT', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        sexo_referencia: refEdit.sexo_referencia || undefined,
        f0_ref_min_hz: refEdit.f0_ref_min_hz ? Number(refEdit.f0_ref_min_hz) : undefined,
        f0_ref_max_hz: refEdit.f0_ref_max_hz ? Number(refEdit.f0_ref_max_hz) : undefined,
      }),
    });
    if (r.ok) { setMsg('Referencia actualizada ✓'); clinical.cargarPaciente(pacienteId); }
    else setMsg('No se pudo guardar (¿migración aplicada?)');
  };

  // Semáforo F0 conversacional
  const conv = (detalle?.acustica || []).find((a: any) => a.task_type === 'conversacion_espontanea');
  const f0c = conv?.f0_median_hz;
  const rMin = paciente.f0_ref_min_hz || rango?.f0_min_hz;
  const rMax = paciente.f0_ref_max_hz || rango?.f0_max_hz;
  const semaforo = f0c == null || rMin == null || rMax == null
    ? { c: 'gray', t: 'Sin referencia' }
    : f0c < rMin ? { c: 'red', t: `Por debajo (${fmtHz(f0c)} < ${rMin})` }
    : f0c > rMax ? { c: 'red', t: `Por encima (${fmtHz(f0c)} > ${rMax})` }
    : { c: 'green', t: `Dentro de rango (${fmtHz(f0c)} Hz)` };
  const semaColor: any = { green: 'bg-emerald-500/10 border-emerald-500/40 text-emerald-700 dark:text-emerald-300', red: 'bg-red-500/10 border-red-500/40 text-red-700 dark:text-red-300', gray: 'bg-gray-500/10 border-gray-400/40 text-gray-500' };

  const nombrePac = String(paciente.nombre_completo || paciente.nombre || '').trim().split(/\s+/)[0] || '';
  const reprocesar = async () => {
    if (!selId) return;
    setMsg('Reprocesando: transcripción, separación de voces, altura tonal y análisis (puede tardar varios minutos)…');
    try {
      const r = await fetch(`${BACKEND_URL}/api/companion/sessions/${selId}/reprocesar?user_id=${uid}`, { method: 'POST' });
      const d = await r.json().catch(() => ({}));
      setMsg(r.ok && d.ok ? 'En cola ✓ Tocá "Actualizar" en unos minutos para ver el resultado.' : `No se pudo reprocesar: ${d.detail || r.status}`);
      cargarSesiones();
    } catch (e: any) { setMsg(`No se pudo reprocesar: ${e.message || e}`); }
  };

  const recargarDetalle = async () => {
    if (!selId) return;
    const r = await fetch(`${BACKEND_URL}/api/companion/sessions/${selId}?user_id=${uid}`);
    const d = await r.json().catch(() => ({}));
    if (d.ok) setDetalle(d);
  };
  const jsonPost = (url: string, method: string, body: any) =>
    fetch(url, { method, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ user_id: uid, ...body }) })
      .then(async r => ({ ok: r.ok, d: await r.json().catch(() => ({})) }));
  const corregirFrase = async (t: any, cambios: any) => {
    const { ok, d } = await jsonPost(`${BACKEND_URL}/api/companion/transcripciones/${t.id}`, 'PATCH', cambios);
    if (!ok) { setMsg(`No se pudo corregir: ${d.detail || ''}`); return; }
    setDetalle((prev: any) => ({ ...prev, transcripciones: prev.transcripciones.map((x: any) => x.id === t.id ? { ...x, ...cambios, source: 'manual' } : x) }));
    setMsg('Frase corregida ✓ Cuando termines, tocá "Recalcular F0 con mis correcciones".');
  };
  const intercambiarTodos = async () => {
    if (!selId || !confirm('¿Invertir fonoaudiólogo/a ↔ paciente en TODAS las frases?')) return;
    const { ok, d } = await jsonPost(`${BACKEND_URL}/api/companion/sessions/${selId}/transcripciones/intercambiar`, 'POST', {});
    setMsg(ok ? `Roles invertidos en ${d.frases} frases ✓ Recalculá la F0 para actualizarla.` : `No se pudo: ${d.detail || ''}`);
    recargarDetalle();
  };
  const recalcular = async () => {
    if (!selId) return;
    const { ok, d } = await jsonPost(`${BACKEND_URL}/api/companion/sessions/${selId}/recalcular`, 'POST', { analisis: regenerarIA });
    setMsg(ok ? `Recalculando la F0 del paciente con tus correcciones${regenerarIA ? ' y regenerando el análisis' : ''}… tocá "Actualizar" en 1-3 minutos.`
      : `No se pudo recalcular: ${d.detail || ''}`);
    cargarSesiones();
  };
  const guardarVhi = async () => {
    if (!selId || !vhiEdit) return;
    const version = detalle?.sesion?.device_info?.analisis_ia?.vhi?.version || 'VHI-30';
    const { ok, d } = await jsonPost(`${BACKEND_URL}/api/companion/sessions/${selId}/vhi`, 'PUT', { items: vhiEdit, version });
    if (ok) { setVhiEdit(null); setMsg(`VHI guardado ✓ Total ${d.vhi?.resultado?.total ?? '—'}`); recargarDetalle(); }
    else setMsg(`No se pudo guardar el VHI: ${d.detail || ''}`);
  };

  const serieConv = progreso.filter((p: any) => p.task_type === 'conversacion_espontanea');

  if (!pacienteId) return <p className="text-sm text-gray-500">Seleccioná un paciente.</p>;

  return (
    <div className="max-w-6xl mx-auto w-full space-y-5">
      <div className="flex items-center justify-between flex-wrap gap-2">
        <h2 className="text-xl font-black text-gray-900 dark:text-white flex items-center gap-2">
          <Mic size={20} className="text-indigo-500" /> Voz y sesiones
        </h2>
        <div className="flex items-center gap-2 text-xs">
          {alm?.ok && (
            <span className="px-2.5 py-1.5 rounded-lg bg-gray-100 dark:bg-white/5 border border-gray-200 dark:border-white/10 flex items-center gap-1.5" title="Uso de almacenamiento Companion">
              <HardDrive size={13} /> {alm.used_bytes >= 1073741824 ? `${(alm.used_bytes / 1073741824).toFixed(1)} GB` : `${(alm.used_bytes / 1048576).toFixed(0)} MB`} de {(alm.quota_bytes / 1073741824).toFixed(1)} GB · {alm.sessions_count} sesiones
            </span>
          )}
          <button onClick={() => { cargarSesiones(); cargarAux(); }} className="px-3 py-1.5 rounded-lg border border-gray-300 dark:border-white/10 font-bold flex items-center gap-1.5 hover:bg-gray-100 dark:hover:bg-white/5">
            <RefreshCw size={13} /> Actualizar
          </button>
          <button onClick={() => descargarPDF('evolucion')} className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white font-bold flex items-center gap-1.5">
            <Download size={13} /> PDF evolución
          </button>
        </div>
      </div>
      {msg && <p className="text-xs p-2.5 rounded-xl bg-indigo-500/10 border border-indigo-500/30 font-semibold">{msg}</p>}

      <p className="text-sm p-3 rounded-xl bg-amber-50 dark:bg-amber-500/10 border border-amber-300 dark:border-amber-500/30 text-amber-900 dark:text-amber-200 flex items-start gap-2">
        <AlertCircle size={16} className="mt-0.5 shrink-0" />
        Seguimiento orientativo, grabado con el micrófono del celular o la compu. No reemplaza el análisis acústico de laboratorio.
      </p>

      {respaldos.length > 0 && (
        <div className="rounded-2xl border border-amber-300 dark:border-amber-500/30 bg-amber-50 dark:bg-amber-500/10 p-4 space-y-2">
          <h3 className="font-bold text-sm text-amber-900 dark:text-amber-200 flex items-center gap-2">
            <AlertCircle size={15} /> Grabaciones que no terminaron de subir
          </h3>
          <p className="text-xs text-amber-900 dark:text-amber-200">
            Companion guardó una copia en la nube mientras grababa, pero el audio completo no llegó.
            Si el equipo sigue andando, abrí Companion con internet y sube sola. Si se perdió o se rompió, podés bajar lo que quedó en la nube.
          </p>
          {respaldos.map((r: any) => (
            <div key={r.device_session_id} className="flex flex-wrap items-center justify-between gap-2 text-xs bg-white/70 dark:bg-white/5 rounded-xl px-3 py-2">
              <span>
                {r.grabada ? fechaHora(r.grabada) : r.device_session_id} · {r.minutos_aprox} min en la nube{r.dispositivo ? ` · ${r.dispositivo}` : ''}
              </span>
              <button
                disabled={bajando === r.device_session_id}
                onClick={async () => {
                  setBajando(r.device_session_id);
                  try {
                    const res = await fetch(`${BACKEND_URL}/api/companion/respaldos/${encodeURIComponent(r.device_session_id)}/audio?user_id=${uid}`, { method: 'POST' });
                    const d = await res.json();
                    if (d.ok && d.url) window.open(d.url, '_blank', 'noopener');
                    else setMsg(`No se pudo bajar el audio: ${d.detail || ''}`);
                  } catch {
                    setMsg('No se pudo bajar el audio: revisá la conexión.');
                  }
                  setBajando('');
                }}
                className="px-3 py-1.5 rounded-lg bg-amber-600 text-white font-bold flex items-center gap-1.5 disabled:opacity-60"
              >
                {bajando === r.device_session_id ? <Loader2 size={13} className="animate-spin" /> : <Download size={13} />} Bajar audio
              </button>
            </div>
          ))}
        </div>
      )}

      {/* Referencia aplicable */}
      <div className="bg-white/80 dark:bg-white/5 rounded-2xl border border-gray-200 dark:border-white/10 p-4">
        <h3 className="font-bold text-sm flex items-center gap-2 mb-2"><Scale size={15} className="text-indigo-500" /> Referencia de F0 ({paciente.sexo_referencia || paciente.sexo || '—'}{edad != null ? `, ${edad} años` : ''})</h3>
        <div className={`p-3 rounded-xl border text-xs font-bold ${semaColor[semaforo.c]}`}>
          Semáforo conversacional: {semaforo.t}
          <span className="block font-normal mt-1">Valores orientativos — requieren criterio clínico. {rMin && rMax ? `Rango: ${rMin}–${rMax} Hz.` : 'Sin rango aplicable (faltan sexo o fecha de nacimiento).'}
            {rango?.f0_promedio_min_hz != null && !paciente.f0_ref_min_hz && <> Promedio esperado: {rango.f0_promedio_min_hz === rango.f0_promedio_max_hz ? rango.f0_promedio_min_hz : `${rango.f0_promedio_min_hz}–${rango.f0_promedio_max_hz}`} Hz.</>}
            {rango?.fuente && !paciente.f0_ref_min_hz && <> Fuente: {rango.fuente}.</>}</span>
        </div>
        <div className="flex items-end gap-2 mt-3 flex-wrap text-xs">
          <div>
            <label className="font-semibold block mb-1">Sexo de referencia</label>
            <select value={refEdit.sexo_referencia} onChange={e => setRefEdit({ ...refEdit, sexo_referencia: e.target.value })} className="px-2 py-1.5 rounded-lg border border-gray-300 dark:border-white/10 bg-white dark:bg-white/5">
              <option value="">(igual que sexo)</option>
              <option value="masculino">Masculino</option>
              <option value="femenino">Femenino</option>
              <option value="ninex">Niñez</option>
            </select>
          </div>
          <div>
            <label className="font-semibold block mb-1">Override mín (Hz)</label>
            <input value={refEdit.f0_ref_min_hz} onChange={e => setRefEdit({ ...refEdit, f0_ref_min_hz: e.target.value })} placeholder={String(rMin || '')} className="w-24 px-2 py-1.5 rounded-lg border border-gray-300 dark:border-white/10 bg-white dark:bg-white/5" />
          </div>
          <div>
            <label className="font-semibold block mb-1">Override máx (Hz)</label>
            <input value={refEdit.f0_ref_max_hz} onChange={e => setRefEdit({ ...refEdit, f0_ref_max_hz: e.target.value })} placeholder={String(rMax || '')} className="w-24 px-2 py-1.5 rounded-lg border border-gray-300 dark:border-white/10 bg-white dark:bg-white/5" />
          </div>
          <button onClick={guardarReferencia} className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white font-bold">Guardar</button>
        </div>
      </div>

      {/* Cómo viene: lo principal, simple */}
      {(() => {
        const serie = serieConv.filter((p: any) => p.f0_median_hz != null)
          .map((p: any) => ({ fecha: p.recorded_at ? fechaCorta(p.recorded_at).slice(0, 5) : `S${p.session_number}`, hz: Number(p.f0_median_hz), cuando: p.recorded_at }));
        const ult = serie[serie.length - 1];
        const ant = serie.length > 1 ? serie[serie.length - 2] : null;
        const dentro = ult && rMin != null && rMax != null ? (ult.hz < rMin ? 'debajo' : ult.hz > rMax ? 'encima' : 'dentro') : null;
        const frase = (d: string | null) => d === 'dentro' ? 'dentro de lo esperado' : d === 'debajo' ? 'por debajo de lo esperado' : d === 'encima' ? 'por encima de lo esperado' : '';
        return (
          <div className="bg-white dark:bg-white/5 rounded-2xl border border-gray-200 dark:border-white/10 p-5 space-y-4">
            {!ult ? (
              <p className="text-base text-gray-600 dark:text-gray-300">Todavía no hay sesiones con conversación analizada. Cuando grabes una con Companion, acá vas a ver el tono al conversar.</p>
            ) : (
              <>
                <div>
                  <p className="text-sm text-gray-500">Tono al conversar · última sesión{ult.cuando ? ` (${fechaHora(ult.cuando)})` : ''}</p>
                  <p className="text-4xl font-black text-gray-900 dark:text-white">{Math.round(ult.hz)} Hz <span className="text-2xl font-bold text-indigo-600 dark:text-indigo-400">{notaEs(ult.hz) || ''}</span></p>
                  {dentro ? (
                    <p className={`text-base font-semibold mt-1 ${dentro === 'dentro' ? 'text-emerald-700 dark:text-emerald-300' : 'text-amber-700 dark:text-amber-300'}`}>
                      {dentro === 'dentro' ? <CheckCircle2 size={16} className="inline -mt-1 mr-1" /> : <AlertCircle size={16} className="inline -mt-1 mr-1" />}
                      {frase(dentro).charAt(0).toUpperCase() + frase(dentro).slice(1)} para su sexo y edad ({rMin} a {rMax} Hz)
                    </p>
                  ) : (
                    <p className="text-base text-gray-500 mt-1">Sin rango de referencia: cargá sexo y fecha de nacimiento del paciente.</p>
                  )}
                </div>
                <div className="pt-3 border-t border-gray-200 dark:border-white/10">
                  <p className="text-lg font-bold text-gray-900 dark:text-white">Cómo viene, sesión a sesión</p>
                  {serie.length < 2 ? (
                    <p className="text-base text-gray-600 dark:text-gray-300 mt-1">Hay una sola sesión. Grabá otra para ver cómo viene.</p>
                  ) : (
                    <>
                      <p className="text-sm text-gray-500 mb-2">Cada barra es una sesión{rMin != null && rMax != null ? '; la franja verde es lo esperado' : ''}.</p>
                      <BarrasSesiones serie={serie.slice(-8)} refMin={rMin} refMax={rMax} />
                      {ant && (
                        <p className="text-base mt-2 text-gray-800 dark:text-gray-200">
                          {Math.round(ult.hz) === Math.round(ant.hz) ? `Igual que la sesión anterior (${ant.fecha})`
                            : `${ult.hz > ant.hz ? 'Subió' : 'Bajó'} ${Math.abs(Math.round(ult.hz - ant.hz))} Hz desde la sesión anterior (${ant.fecha})`}
                          {dentro ? ` y quedó ${frase(dentro)}.` : '.'}
                        </p>
                      )}
                    </>
                  )}
                </div>
              </>
            )}
            <details className="pt-3 border-t border-gray-200 dark:border-white/10">
              <summary className="cursor-pointer text-sm font-semibold text-gray-600 dark:text-gray-300">Ver detalle técnico (tono y variabilidad por sesión)</summary>
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-4 mt-3">
                <div>
                  <p className="text-sm font-bold mb-1">Tono al conversar, mediana (Hz)</p>
                  <LineChart puntos={serieConv.map((p: any) => ({ x: p.session_number, y: p.f0_median_hz }))} refMin={rMin} refMax={rMax} unidad="Hz" color="#0284C7" />
                </div>
                <div>
                  <p className="text-sm font-bold mb-1">Cuánto varía el tono (desvío en semitonos)</p>
                  <LineChart puntos={serieConv.map((p: any) => ({ x: p.session_number, y: p.f0_sd_semitones }))} unidad="st" color="#7C3AED" />
                </div>
              </div>
            </details>
          </div>
        );
      })()}

      {/* Sesiones */}
      <div className="space-y-3">
        {cargando && <p className="text-xs text-gray-400 flex items-center gap-2"><Loader2 size={13} className="animate-spin" /> Cargando…</p>}
        {!cargando && sesiones.length === 0 && <p className="text-xs text-gray-400">Sin sesiones sincronizadas para este paciente.</p>}
        {sesiones.map(s => {
          const abierta = selId === s.id;
          return (
            <div key={s.id} className="bg-white/80 dark:bg-white/5 rounded-2xl border border-gray-200 dark:border-white/10 overflow-hidden">
              <button onClick={() => setSelId(abierta ? null : s.id)} className="w-full px-4 py-3 flex items-center gap-3 text-left">
                <span className="px-2 py-1 rounded-lg text-[10px] font-black bg-teal-500/10 text-teal-700 dark:text-teal-300 border border-teal-500/30">Grabada offline / sincronizada</span>
                <span className="text-xs font-bold">{fechaHora(s.recorded_at)}</span>
                <span className="text-[11px] text-gray-500">{s.audio_duration_sec ? `${Math.round(s.audio_duration_sec / 60)} min · ` : ''}{s.audio_codec || ''} {s.audio_bitrate_kbps ? `${s.audio_bitrate_kbps} kbps` : ''}</span>
                <span className={`px-2 py-0.5 rounded-lg text-[10px] font-black border ${s.status === 'processed' ? 'bg-emerald-500/10 text-emerald-700 border-emerald-500/30' : s.status === 'error' ? 'bg-red-500/10 text-red-600 border-red-500/30' : 'bg-amber-500/10 text-amber-700 border-amber-500/30'}`}>{s.status}</span>
                {!s.consent_recorded
                  ? <span className="px-2 py-0.5 rounded-lg text-[10px] font-black bg-red-500/10 text-red-600 border border-red-500/30 flex items-center gap-1"><AlertCircle size={11} /> Sin consentimiento</span>
                  : <span className="px-2 py-0.5 rounded-lg text-[10px] font-black bg-emerald-500/10 text-emerald-700 border border-emerald-500/30 flex items-center gap-1"><CheckCircle2 size={11} /> Consentido</span>}
                <span className="ml-auto text-gray-400">{abierta ? <ChevronUp size={16} /> : <ChevronDown size={16} />}</span>
              </button>
              {abierta && detalle && detalle.sesion?.id === s.id && (
                <div className="px-4 pb-4 space-y-3 text-xs border-t border-gray-100 dark:border-white/5 pt-3">
                  {s.error_detail && <p className="p-2.5 rounded-xl bg-red-500/10 border border-red-500/30 text-red-700 dark:text-red-300 font-semibold">{s.error_detail}</p>}
                  <div className="flex items-center gap-2 flex-wrap">
                    <button onClick={() => pedirAudio()} className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white font-bold flex items-center gap-1.5"><Play size={13} /> Reproducir audio</button>
                    <button onClick={() => descargarPDF('sesion')} className="px-3 py-1.5 rounded-lg border border-gray-300 dark:border-white/10 font-bold flex items-center gap-1.5"><Download size={13} /> PDF sesión</button>
                    <button onClick={reprocesar} className="px-3 py-1.5 rounded-lg border border-indigo-400/50 text-indigo-700 dark:text-indigo-300 font-bold flex items-center gap-1.5"><RefreshCw size={13} /> Reprocesar</button>
                  </div>
                  {audioUrl && <audio src={audioUrl} controls className="w-full" />}
                  {(() => {
                    const info = detalle.sesion?.device_info || {};
                    const dz = info.diarizacion;
                    const nombres: Record<string, string> = { ia_contenido: 'contenido de la charla', huella_telefono: 'huella vocal del teléfono', tono_perfil: 'tono vs. "Mi voz"' };
                    return (
                      <div className="flex flex-wrap gap-1.5">
                        {info.origen === 'importado' && <span className="px-2 py-0.5 rounded-lg text-[10px] font-black bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border border-indigo-500/30">Audio importado{info.archivo ? `: ${info.archivo}` : ''}</span>}
                        {info.origen === 'grabador-emergencia-web' && <span className="px-2 py-0.5 rounded-lg text-[10px] font-black bg-indigo-500/10 text-indigo-700 dark:text-indigo-300 border border-indigo-500/30">Grabado / subido desde la web</span>}
                        {dz && (
                          <span className={`px-2 py-0.5 rounded-lg text-[10px] font-black border ${dz.certeza === 'alta' ? 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/30' : dz.certeza === 'media' ? 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/30' : 'bg-red-500/10 text-red-600 border-red-500/30'}`}
                            title={dz.medianas_hz ? `Tono mediano por hablante: ${Object.entries(dz.medianas_hz).map(([k, v]) => `${k} ${v ?? '—'} Hz`).join(' · ')}` : ''}>
                            Voces separadas automáticamente · certeza {dz.certeza}{Object.keys(dz.votos || {}).length ? ` (${Object.keys(dz.votos).map((k: string) => nombres[k] || k).join(' + ')}${dz.acuerdo ? ', coinciden' : ', no coinciden: revisar'})` : ''}{dz.hablantes > 2 ? ` · ${dz.hablantes} voces detectadas` : ''}
                          </span>
                        )}
                      </div>
                    );
                  })()}
                  {/* Métricas por tarea */}
                  {(detalle.acustica || []).map((a: any) => (
                    <div key={a.task_type} className="p-3 rounded-xl border border-gray-200 dark:border-white/10">
                      <p className="font-bold mb-1">{TASK_LABEL[a.task_type] || a.task_type}
                        {!a.validada && <span className="ml-2 text-amber-600">no validada</span>}
                        {String(a.dsp_version || '').startsWith('servidor-praat') && <span className="ml-2 text-[10px] font-semibold text-gray-500">medido con Praat en el servidor</span>}</p>
                      <p className="text-base font-black">{fmtHz(a.f0_median_hz)} Hz <span className="text-indigo-600 dark:text-indigo-400">{notaMusical(a.f0_median_hz)}</span> <span className="text-xs font-normal text-gray-500">altura tonal del paciente (mediana)</span></p>
                      <p>Rango p5–p95 {fmtHz(a.f0_p5_hz)}–{fmtHz(a.f0_p95_hz)} Hz · media {fmtHz(a.f0_mean_hz)} Hz · SD {fmtDb(a.f0_sd_semitones)} st · voz {a.voiced_fraction != null ? `${Math.round(a.voiced_fraction * 100)}%` : '—'}</p>
                      {a.f0_mean_hz != null && (
                        <p className={`mt-1 p-2 rounded-lg border font-semibold ${rMin == null || rMax == null ? semaColor.gray : (a.f0_mean_hz < rMin || a.f0_mean_hz > rMax ? semaColor.red : semaColor.green)}`}>
                          F0 promedio en el habla: {fmtHz(a.f0_mean_hz)} Hz ({notaMusical(a.f0_mean_hz)})
                          {rMin != null && rMax != null
                            ? <> · referencia {paciente.sexo_referencia || paciente.sexo || ''}{edad != null ? `, ${edad} años` : ''}: {rMin}–{rMax} Hz
                                {rango?.f0_promedio_min_hz != null && !paciente.f0_ref_min_hz && <> (promedio esperado {rango.f0_promedio_min_hz === rango.f0_promedio_max_hz ? rango.f0_promedio_min_hz : `${rango.f0_promedio_min_hz}–${rango.f0_promedio_max_hz}`} Hz)</>}
                                {' → '}{a.f0_mean_hz < rMin ? `por debajo (${(12 * Math.log2(a.f0_mean_hz / rMin)).toFixed(1)} st)` : a.f0_mean_hz > rMax ? `por encima (+${(12 * Math.log2(a.f0_mean_hz / rMax)).toFixed(1)} st)` : 'dentro del rango'}</>
                            : <> · sin referencia: cargá sexo y fecha de nacimiento del paciente</>}
                        </p>
                      )}
                      <details className="mt-2">
                        <summary className="cursor-pointer font-semibold text-gray-600 dark:text-gray-300">Ver detalle técnico: en qué tonos habló (histograma)</summary>
                        <div className="mt-2"><Histograma hist={a.f0_histogram} refMin={rMin} refMax={rMax} /></div>
                      </details>
                    </div>
                  ))}
                  {/* Análisis clínico IA */}
                  {(() => {
                    const ia = detalle.sesion?.device_info?.analisis_ia;
                    if (!ia) return null;
                    const vhi = ia.vhi || {};
                    const res = vhi.resultado;
                    const lista = (t: string, v: any) => Array.isArray(v) && v.filter(Boolean).length > 0 && (
                      <div><p className="font-semibold">{t}</p><ul className="list-disc ml-5">{v.filter(Boolean).map((x: string, i: number) => <li key={i}>{x}</li>)}</ul></div>
                    );
                    const cmp = ia.comparacion || {};
                    return (
                      <div className="p-3 rounded-xl border border-violet-500/30 bg-violet-500/5 space-y-2">
                        <p className="font-bold flex items-center gap-1.5"><Sparkles size={13} className="text-violet-500" /> Análisis de la sesión <span className="text-[10px] px-1.5 py-0.5 rounded bg-gray-200 dark:bg-white/10">{String(ia.tipo_sesion || '').replace(/_/g, ' ')}</span></p>
                        {ia.resumen && <p>{ia.resumen}</p>}
                        {ia.motivo_o_objetivo && <p><span className="font-semibold">Motivo / objetivo:</span> {ia.motivo_o_objetivo}</p>}
                        {lista('Síntomas referidos', ia.sintomas_referidos)}
                        {lista('Hábitos y factores', ia.habitos_y_factores)}
                        {lista('Ejercicios realizados', ia.ejercicios_realizados)}
                        {lista('Indicaciones para casa', ia.indicaciones_para_casa)}
                        {ia.observaciones_voz && <p><span className="font-semibold">Observaciones de la voz:</span> {ia.observaciones_voz}</p>}
                        {Array.isArray(ia.alertas) && ia.alertas.filter(Boolean).length > 0 && (
                          <p className="p-2 rounded-lg bg-red-500/10 border border-red-500/30 text-red-700 dark:text-red-300 font-semibold">⚠ {ia.alertas.filter(Boolean).join(' · ')}</p>
                        )}
                        {vhi.aplicado && res && (
                          <div className="p-2 rounded-lg border border-gray-200 dark:border-white/10">
                            <p className="font-bold">{res.instrumento}: {res.total} puntos{res.instrumento === 'VHI-30' ? ' / 120' : ' / 40'} · {res.interpretacion}</p>
                            <p>Funcional {res.subescalas?.funcional} · Física {res.subescalas?.fisica} · Emocional {res.subescalas?.emocional} · ítems respondidos {res.respondidos}{res.completo ? ' (completo)' : ''}</p>
                            <div className="mt-1 flex gap-2">
                              {!vhiEdit
                                ? <button onClick={() => setVhiEdit((vhi.items || []).map((x: any) => ({ ...x })))} className="px-2 py-1 rounded border border-gray-300 dark:border-white/10 font-bold">✎ Corregir ítems</button>
                                : <><button onClick={guardarVhi} className="px-2 py-1 rounded bg-emerald-600 text-white font-bold">Guardar VHI</button>
                                    <button onClick={() => setVhiEdit(null)} className="px-2 py-1 rounded border border-gray-300 dark:border-white/10">Cancelar</button>
                                    <button onClick={() => setVhiEdit([...vhiEdit, { codigo: 'F1', pregunta_detectada: '', respuesta_textual: '', puntaje: 0, confianza: 'manual' }])} className="px-2 py-1 rounded border border-gray-300 dark:border-white/10">+ ítem</button></>}
                              {vhi.editado_a_mano && <span className="text-[10px] text-amber-600 self-center">corregido a mano</span>}
                            </div>
                            {vhiEdit && (
                              <table className="w-full mt-1 text-[11px]">
                                <thead><tr className="text-left text-gray-500"><th>Ítem</th><th>Pregunta</th><th>Puntaje</th><th></th></tr></thead>
                                <tbody>{vhiEdit.map((it: any, i: number) => (
                                  <tr key={i} className="border-t border-gray-100 dark:border-white/5">
                                    <td><select value={it.codigo} onChange={e => setVhiEdit(vhiEdit.map((x, k) => k === i ? { ...x, codigo: e.target.value } : x))} className="bg-transparent border rounded px-1">
                                      {['F', 'P', 'E'].flatMap(l => Array.from({ length: 10 }, (_, n) => `${l}${n + 1}`)).map(c => <option key={c} value={c}>{c}</option>)}
                                    </select></td>
                                    <td className="pr-1">{it.pregunta_detectada || it.respuesta_textual}</td>
                                    <td><select value={it.puntaje} onChange={e => setVhiEdit(vhiEdit.map((x, k) => k === i ? { ...x, puntaje: Number(e.target.value), confianza: 'manual' } : x))} className="bg-transparent border rounded px-1">
                                      {[0, 1, 2, 3, 4].map(n => <option key={n} value={n}>{n} · {['nunca', 'casi nunca', 'a veces', 'casi siempre', 'siempre'][n]}</option>)}
                                    </select></td>
                                    <td><button onClick={() => setVhiEdit(vhiEdit.filter((_, k) => k !== i))} className="text-red-500">✕</button></td>
                                  </tr>))}</tbody>
                              </table>
                            )}
                            <details className="mt-1">
                              <summary className="cursor-pointer font-semibold">Ver ítems detectados (revisá los de confianza baja)</summary>
                              <table className="w-full mt-1 text-[11px]">
                                <thead><tr className="text-left text-gray-500"><th>Ítem</th><th>Pregunta</th><th>Respuesta</th><th>Pts</th><th>Conf.</th></tr></thead>
                                <tbody>{(vhi.items || []).map((it: any, i: number) => (
                                  <tr key={i} className={`border-t border-gray-100 dark:border-white/5 ${it.confianza === 'baja' ? 'text-amber-700 dark:text-amber-300' : ''}`}>
                                    <td className="font-mono pr-1">{it.codigo}</td><td className="pr-1">{it.pregunta_detectada}</td><td className="pr-1">{it.respuesta_textual}</td><td className="font-bold">{it.puntaje}</td><td>{it.confianza}{it.minuto ? ` · ${it.minuto}` : ''}</td>
                                  </tr>))}</tbody>
                              </table>
                            </details>
                          </div>
                        )}
                        {cmp.hay_previa && (cmp.f0_mediana_hz || cmp.vhi_total) && (
                          <p><span className="font-semibold">Vs. sesión anterior ({cmp.fecha_previa}):</span>
                            {cmp.f0_mediana_hz && <> F0 mediana {fmtHz(cmp.f0_mediana_hz.previa)} → {fmtHz(cmp.f0_mediana_hz.actual)} Hz ({cmp.f0_mediana_hz.cambio_st > 0 ? '+' : ''}{cmp.f0_mediana_hz.cambio_st} st).</>}
                            {cmp.vhi_total && <> VHI {cmp.vhi_total.previa} → {cmp.vhi_total.actual}.</>}
                          </p>
                        )}
                        {lista('Próximos pasos sugeridos', ia.proximos_pasos)}
                        <p className="text-[10px] text-gray-500">Borrador automático a partir de la transcripción: borrador para revisión profesional, no reemplaza el criterio clínico.</p>
                      </div>
                    );
                  })()}
                  {/* Transcripción */}
                  <div>
                    <button onClick={() => setExpandTr(v => !v)} className="font-bold flex items-center gap-1.5">
                      <FileText size={13} /> Transcripción ({(detalle.transcripciones || []).length}) {expandTr ? <ChevronUp size={13} /> : <ChevronDown size={13} />}
                    </button>
                    {expandTr && (
                      <div className="mt-2 space-y-2">
                        <div className="flex flex-wrap items-center gap-2 p-2 rounded-lg bg-indigo-500/5 border border-indigo-500/20">
                          <span className="text-gray-500">Corrección: tocá el nombre para cambiar quién habla, o ✎ para editar el texto.</span>
                          <button onClick={intercambiarTodos} className="px-2.5 py-1 rounded-lg border border-gray-300 dark:border-white/10 font-bold">⇄ Invertir roles en toda la sesión</button>
                          <label className="flex items-center gap-1"><input type="checkbox" checked={regenerarIA} onChange={e => setRegenerarIA(e.target.checked)} /> regenerar análisis</label>
                          <button onClick={recalcular} className="px-2.5 py-1 rounded-lg bg-indigo-600 text-white font-bold">Recalcular F0 con mis correcciones</button>
                        </div>
                        <div className="space-y-1.5 max-h-[32rem] overflow-y-auto">
                        {(detalle.transcripciones || []).map((t: any, i: number) => (
                          <div key={t.id || i} className={`p-2 rounded-lg ${t.speaker === 'fonoaudiologo' ? 'bg-indigo-500/5' : 'bg-emerald-500/5'} ${t.source === 'manual' ? 'ring-1 ring-amber-400/50' : ''}`}>
                            <button title="Cambiar hablante" onClick={() => corregirFrase(t, { speaker: t.speaker === 'fonoaudiologo' ? 'paciente' : 'fonoaudiologo' })}
                              className={`font-black underline decoration-dotted ${t.speaker === 'fonoaudiologo' ? 'text-indigo-600 dark:text-indigo-400' : 'text-emerald-600 dark:text-emerald-400'}`}>
                              {t.speaker === 'fonoaudiologo' ? 'Fonoaudiólogo/a' : `Paciente${nombrePac ? ` (${nombrePac})` : ''}`}
                            </button>
                            <span className="text-gray-400"> [{Math.floor(t.start_sec / 60)}:{String(Math.round(t.start_sec % 60)).padStart(2, '0')}]</span>
                            {t.source === 'manual' && <span className="ml-1 text-[10px] text-amber-600">corregida</span>}
                            {editTr?.id === t.id ? (
                              <div className="mt-1 flex gap-1.5">
                                <textarea value={editTr.text} onChange={e => setEditTr({ id: t.id, text: e.target.value })} rows={2} className="flex-1 px-2 py-1 rounded-lg border border-gray-300 dark:border-white/10 bg-white dark:bg-white/5" />
                                <div className="flex flex-col gap-1">
                                  <button onClick={() => { corregirFrase(t, { text: editTr.text }); setEditTr(null); }} className="px-2 py-1 rounded bg-emerald-600 text-white font-bold">Guardar</button>
                                  <button onClick={() => setEditTr(null)} className="px-2 py-1 rounded border border-gray-300 dark:border-white/10">Cancelar</button>
                                </div>
                              </div>
                            ) : (
                              <> {t.text} <button title="Editar texto" onClick={() => setEditTr({ id: t.id, text: t.text })} className="ml-1 text-gray-400 hover:text-indigo-500">✎</button></>
                            )}
                          </div>
                        ))}
                        </div>
                      </div>
                    )}
                  </div>
                  {/* Borrador anamnesis */}
                  {detalle.borrador ? (
                    <div className="p-3 rounded-xl border border-amber-500/30 bg-amber-500/5">
                      <p className="font-bold mb-2">Borrador de anamnesis <span className="text-[10px] px-1.5 py-0.5 rounded bg-gray-200 dark:bg-white/10">{detalle.borrador.status}</span></p>
                      {draftEdit && (['motivo_consulta', 'sintomatologia_vocal', 'habitos_vocales', 'observaciones_clinicas', 'plan_sugerido'] as any).map((k: string) => (
                        <div key={k} className="mb-2">
                          <label className="font-semibold block mb-0.5 capitalize">{k.replace(/_/g, ' ')}</label>
                          <textarea value={draftEdit[k] || ''} onChange={e => setDraftEdit({ ...draftEdit, [k]: e.target.value })} rows={2} className="w-full px-2 py-1.5 rounded-lg border border-gray-300 dark:border-white/10 bg-white dark:bg-white/5" />
                        </div>
                      ))}
                      <div className="flex gap-2">
                        <button onClick={() => guardarBorrador(false)} className="px-3 py-1.5 rounded-lg border border-gray-300 dark:border-white/10 font-bold">Guardar edición</button>
                        <button onClick={() => guardarBorrador(true)} className="px-3 py-1.5 rounded-lg bg-emerald-600 text-white font-bold flex items-center gap-1.5"><CheckCircle2 size={13} /> Aprobar → ficha</button>
                        <button onClick={descartarBorrador} className="px-3 py-1.5 rounded-lg border border-red-300 text-red-600 font-bold flex items-center gap-1.5"><XCircle size={13} /> Descartar</button>
                      </div>
                    </div>
                  ) : (
                    <p className="text-gray-400">Sin borrador de anamnesis para esta sesión.</p>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      {/* Dispositivos */}
      <div className="bg-white/80 dark:bg-white/5 rounded-2xl border border-gray-200 dark:border-white/10 p-4 text-xs">
        <h3 className="font-bold text-sm flex items-center gap-2 mb-2"><Smartphone size={15} className="text-indigo-500" /> Dispositivos Companion</h3>
        <div className="flex items-center gap-2 mb-2 flex-wrap">
          <button onClick={generarCodigo} className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white font-bold flex items-center gap-1.5"><KeyRound size={13} /> Generar código (10 min)</button>
          {pairCode && <span className="px-3 py-1.5 rounded-lg bg-gray-900 text-white font-mono font-black tracking-widest">Ingresar en la app: {pairCode}</span>}
        </div>
        {(devices || []).map((d: any) => (
          <div key={d.id} className="flex items-center gap-2 py-1.5 border-t border-gray-100 dark:border-white/5">
            <span className="font-bold">{d.device_name || 'Companion'}</span>
            <span className="text-gray-400">{diaAR(d.created_at)}{d.last_seen_at ? ` · visto ${diaAR(d.last_seen_at)}` : ''}</span>
            {d.revoked
              ? <span className="text-red-500 font-bold">revocado</span>
              : <button onClick={() => revocar(d.id)} className="ml-auto text-red-500 font-bold flex items-center gap-1"><Trash2 size={13} /> Revocar</button>}
          </div>
        ))}
      </div>
    </div>
  );
}
