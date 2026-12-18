import React, { useEffect, useMemo, useRef, useState } from 'react';
import {
  FileSignature, Sparkles, Mic, Square, Undo2, Save, Trash2, Wand2, Check, X, Plus, ChevronDown, ChevronUp, Pencil,
} from 'lucide-react';

/**
 * Creador de informes: arma un borrador con los datos del paciente, párrafos
 * por área según el pronóstico (bueno, intermedio o malo), y deja corregir a
 * mano, al dictado o con la IA. A la IA no le llega el nombre ni los datos de
 * contacto (los tapa el servidor), y todo número que la IA escriba y no esté en
 * la ficha queda marcado para revisar: el PDF no se arma con marcas pendientes.
 */
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';
const API = `${BACKEND_URL}/api/redaccion-informes`;
const MARCA = /\[(completar|revisar|elegir)[^\]]*\]/gi;
const HAY_MARCA = /\[(completar|revisar|elegir)[^\]]*\]/i;
const PRON: { id: string; nombre: string; color: string }[] = [
  { id: 'bueno', nombre: 'Bueno', color: 'bg-emerald-600' },
  { id: 'intermedio', nombre: 'Intermedio', color: 'bg-amber-500' },
  { id: 'malo', nombre: 'Malo', color: 'bg-rose-600' },
];

type Seccion = { clave: string; titulo: string; texto: string; tabla?: string[][] };
type AreaItem = { clave: string; nombre: string; elegido: string | null; sugerido?: string | null; motivo?: string };
type Informe = {
  id?: string; tipo: string; destinatario: string; destinatario_texto: string; titulo: string; sexo: string;
  areas: AreaItem[]; secciones: Seccion[];
};
type Sugerencia = { clave: string; titulo: string; tipo: string; original: string; propuesta: string | null; motivo: string; origen: string };

/** fetch con tope de tiempo: si el servidor o la IA no contestan, se avisa y la pantalla queda libre. */
async function pedir(url: string, opciones?: RequestInit, segundos = 90) {
  const ctrl = new AbortController();
  const reloj = setTimeout(() => ctrl.abort(), segundos * 1000);
  let r: Response;
  try {
    r = await fetch(url, { ...(opciones || {}), signal: ctrl.signal });
  } catch (e: any) {
    throw new Error(e?.name === 'AbortError'
      ? 'El servidor tardó demasiado en contestar. Lo que escribiste sigue acá: probá de nuevo o completalo a mano.'
      : 'No hay conexión con el servidor. Lo que escribiste sigue acá: probá de nuevo en un momento.');
  } finally {
    clearTimeout(reloj);
  }
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof j.detail === 'string' ? j.detail : `Error ${r.status}`);
  return j;
}
const json = (metodo: string, body: any): RequestInit => ({
  method: metodo, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body),
});
const areasDict = (areas: AreaItem[]) =>
  Object.fromEntries(areas.filter(a => a.elegido).map(a => [a.clave, a.elegido]));
const marcas = (secciones: Seccion[]) =>
  secciones.flatMap((s, i) => (s.texto.match(MARCA) || []).map(m => ({ i, titulo: s.titulo || 'Inicio', marca: m })));

/** «[completar: ¿qué ejercicios…?]» → { tipo: 'completar', que: '¿qué ejercicios…?' } */
const leerMarca = (m: string) => {
  const r = /^\[(completar|revisar|elegir)\s*:?\s*([^\]]*)\]$/i.exec(m.trim());
  return { tipo: (r?.[1] || 'completar').toLowerCase(), que: (r?.[2] || '').trim() };
};
/** Reemplaza la primera aparición exacta de la marca y acomoda los espacios que quedan. */
const ponerEnMarca = (texto: string, marca: string, valor: string) => {
  const k = texto.indexOf(marca);
  if (k < 0) return texto;
  const despues = texto.slice(k + marca.length);
  let v = valor.trim();
  // Si la marca cerraba una oración (después viene mayúscula, salto o fin), el texto puesto lleva su punto.
  if (v && !/[.!?:;,]$/.test(v) && /^(\s*$|\s*\n|\s+[A-ZÁÉÍÓÚÑ¿«(])/.test(despues)) v += '.';
  const nuevo = texto.slice(0, k) + v + despues;
  return nuevo.replace(/[ \t]{2,}/g, ' ').replace(/ +([.,;:])/g, '$1').replace(/[ \t]+\n/g, '\n').trim();
};

function useDictado() {
  const [escuchando, setEscuchando] = useState(false);
  const [texto, setTexto] = useState('');
  const rec = useRef<any>(null);
  const SR: any = typeof window !== 'undefined' && ((window as any).SpeechRecognition || (window as any).webkitSpeechRecognition);
  const empezar = () => {
    if (!SR) return false;
    const r = new SR();
    r.lang = 'es-AR'; r.continuous = true; r.interimResults = true;
    let final = '';
    r.onresult = (e: any) => {
      let parcial = '';
      for (let i = e.resultIndex; i < e.results.length; i++) {
        if (e.results[i].isFinal) final += e.results[i][0].transcript + ' ';
        else parcial += e.results[i][0].transcript;
      }
      setTexto((final + parcial).trim());
    };
    r.onend = () => setEscuchando(false);
    r.onerror = () => setEscuchando(false);
    rec.current = r; setTexto(''); setEscuchando(true); r.start();
    return true;
  };
  const parar = () => { try { rec.current?.stop(); } catch { /* ya paró */ } setEscuchando(false); };
  return { disponible: !!SR, escuchando, texto, setTexto, empezar, parar };
}

function TablaComparacion({ tabla }: { tabla: string[][] }) {
  return (
    <div className="overflow-x-auto">
      <table className="text-xs w-full border-collapse">
        <tbody>
          {tabla.map((fila, i) => (
            <tr key={i} className={i === 0 ? 'bg-indigo-50 dark:bg-white/10 font-semibold' : ''}>
              {fila.map((c, j) => (
                <td key={j} className={`border border-slate-200 dark:border-white/10 px-2 py-1 ${
                  c === 'mejoró' ? 'text-emerald-600' : c === 'empeoró' ? 'text-rose-600' : ''}`}>{c}</td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export default function InformesRedaccionModule({ pacienteId }: { pacienteId: string | null }) {
  const [tipos, setTipos] = useState<any>(null);
  const [lista, setLista] = useState<any[]>([]);
  const [tipo, setTipo] = useState('fin_tratamiento');
  const [dest, setDest] = useState('orl');
  const [inf, setInf] = useState<Informe | null>(null);
  const [historial, setHistorial] = useState<Informe[]>([]);
  const [guardado, setGuardado] = useState(true);
  const [msg, setMsg] = useState('');
  const [avisos, setAvisos] = useState<string[]>([]);
  const [ocupado, setOcupado] = useState('');
  const [instruccion, setInstruccion] = useState('');
  const [sugs, setSugs] = useState<Sugerencia[] | null>(null);
  const [pedidoSec, setPedidoSec] = useState<{ i: number; texto: string } | null>(null);
  const [dictandoEn, setDictandoEn] = useState<number | null>(null);
  const [parrafos, setParrafos] = useState<any>(null);
  const [editando, setEditando] = useState<{ area: string; pron: string; texto: string } | null>(null);
  const [firmar, setFirmar] = useState(true);
  const [areasAbiertas, setAreasAbiertas] = useState(true);
  const [relleno, setRelleno] = useState<Record<string, string>>({});
  const [dictMarca, setDictMarca] = useState<string | null>(null);
  const [pdfListo, setPdfListo] = useState<{ url: string; blob: Blob; de: Informe; firmado: boolean; word: string } | null>(null);
  const [msgSec, setMsgSec] = useState<{ i: number; texto: string; ok?: boolean } | null>(null);
  const ultimoAreas = useRef<string>('');
  const infRef = useRef<Informe | null>(null);
  infRef.current = inf;
  const dict = useDictado();

  const registro = useMemo(() => tipos?.destinatarios.find((d: any) => d.id === inf?.destinatario)?.registro || 'tecnico',
    [tipos, inf?.destinatario]);

  useEffect(() => {
    pedir(`${API}/tipos`).then(setTipos).catch(e => setMsg(e.message));
  }, []);
  const cargarLista = () => pacienteId && pedir(`${API}/${pacienteId}`).then(j => setLista(j.informes || [])).catch(e => setMsg(e.message));
  useEffect(() => { setInf(null); setHistorial([]); setSugs(null); setAvisos([]); setMsg(''); setPdfListo(null); cargarLista(); }, [pacienteId]);

  if (!pacienteId) {
    return (
      <p className="text-sm text-slate-500 max-w-5xl mx-auto flex items-center gap-2">
        <FileSignature size={16} /> Elegí un paciente en «Pacientes» para redactar sus informes.
      </p>
    );
  }

  const cambiar = (nuevo: Informe, conHistorial = true) => {
    if (inf && conHistorial) setHistorial(h => [...h.slice(-29), inf]);
    setInf(nuevo); setGuardado(false);
  };
  const deshacer = () => {
    const prev = historial[historial.length - 1];
    if (!prev) return;
    setHistorial(h => h.slice(0, -1)); setInf(prev); setGuardado(false);
  };
  const setSeccion = (i: number, cambios: Partial<Seccion>, conHistorial = false) => {
    if (!inf) return;
    cambiar({ ...inf, secciones: inf.secciones.map((s, j) => j === i ? { ...s, ...cambios } : s) }, conHistorial);
  };
  const salirSinGuardar = () => guardado || window.confirm('Hay cambios sin guardar en el informe abierto. ¿Seguir igual?');

  const nuevoBorrador = async () => {
    if (!salirSinGuardar()) return;
    setOcupado('borrador'); setMsg(''); setAvisos([]); setSugs(null);
    try {
      const b = await pedir(`${API}/${pacienteId}/borrador`, json('POST', { tipo, destinatario: dest }));
      const a = b.secciones.find((s: Seccion) => s.clave === 'areas');
      ultimoAreas.current = a?.texto || '';
      setHistorial([]); setInf({ ...b, secciones: b.secciones }); setGuardado(false);
    } catch (e: any) { setMsg(e.message); }
    setOcupado('');
  };

  const abrir = (x: any) => {
    if (!salirSinGuardar()) return;
    const t = tipos?.tipos.find((y: any) => y.id === x.tipo);
    const nombres = Object.fromEntries((tipos?.areas || []).map((a: any) => [a.id, a.nombre]));
    const areas: AreaItem[] = (t?.areas || []).map((c: string) => ({ clave: c, nombre: nombres[c] || c, elegido: x.areas?.[c] || null }));
    ultimoAreas.current = (x.secciones || []).find((s: Seccion) => s.clave === 'areas')?.texto || '';
    setHistorial([]); setSugs(null); setAvisos([]); setMsg('');
    setInf({ id: x.id, tipo: x.tipo, destinatario: x.destinatario, destinatario_texto: x.destinatario_texto || '',
      titulo: x.titulo, sexo: x.sexo || '', areas, secciones: x.secciones || [] });
    setGuardado(true);
  };

  const elegirPronostico = async (clave: string, pron: string) => {
    if (!inf) return;
    const areas = inf.areas.map(a => a.clave === clave ? { ...a, elegido: pron } : a);
    try {
      const r = await pedir(`${API}/areas-texto`, json('POST', {
        destinatario: inf.destinatario, areas: areasDict(areas), sexo: inf.sexo, orden: areas.map(a => a.clave),
      }));
      let secciones = inf.secciones;
      const iA = secciones.findIndex(s => s.clave === 'areas');
      if (iA >= 0) {
        const aMano = secciones[iA].texto.trim() !== ultimoAreas.current.trim();
        if (!aMano || window.confirm('Cambiaste a mano el texto de «Desempeño por área». ¿Lo reemplazo con los párrafos del pronóstico elegido?')) {
          secciones = secciones.map((s, j) => j === iA ? { ...s, texto: r.texto } : s);
          ultimoAreas.current = r.texto;
        }
      }
      const iP = secciones.findIndex(s => s.clave === 'pronostico');
      if (iP >= 0 && r.pronostico_texto) secciones = secciones.map((s, j) => j === iP ? { ...s, texto: r.pronostico_texto } : s);
      cambiar({ ...inf, areas, secciones });
    } catch (e: any) { setMsg(e.message); }
  };

  const verParrafo = async (area: string, pron: string) => {
    try {
      const p = parrafos || await pedir(`${API}/parrafos`);
      setParrafos(p);
      setEditando({ area, pron, texto: p.banco?.[area]?.[pron]?.[registro] || '' });
    } catch (e: any) { setMsg(e.message); }
  };
  const guardarParrafo = async (texto: string) => {
    if (!editando) return;
    try {
      const p = await pedir(`${API}/parrafos`, json('PUT', { area: editando.area, pronostico: editando.pron, registro, texto }));
      setParrafos((v: any) => ({ ...v, ...p }));
      setEditando(null);
      const a = inf?.areas.find(x => x.clave === editando.area);
      if (a?.elegido === editando.pron) await elegirPronostico(editando.area, editando.pron);
    } catch (e: any) { setMsg(e.message); }
  };

  const cuerpo = () => inf && ({ ...inf, areas: areasDict(inf.areas) });

  const redactarTodo = async () => {
    if (!inf) return;
    setOcupado('ia'); setMsg(''); setAvisos([]);
    try {
      const r = await pedir(`${API}/${pacienteId}/ia/redactar`, json('POST', { informe: cuerpo(), instruccion }));
      cambiar({ ...inf, secciones: r.secciones });
      const a = r.secciones.find((s: Seccion) => s.clave === 'areas');
      if (a) ultimoAreas.current = a.texto;
      setAvisos(r.avisos || []);
    } catch (e: any) { setMsg(e.message); }
    setOcupado('');
  };

  const iaSeccion = async (i: number, instr: string, dictado = '') => {
    if (!inf) return;
    setOcupado(`sec${i}`); setMsg(''); setMsgSec({ i, texto: 'La IA está escribiendo… puede tardar hasta un minuto.', ok: true });
    try {
      const r = await pedir(`${API}/${pacienteId}/ia/seccion`, json('POST', {
        tipo: inf.tipo, destinatario: inf.destinatario, seccion: inf.secciones[i], instruccion: instr, dictado,
      }));
      const ult = infRef.current;
      if (ult && ult.secciones[i]) {
        setHistorial(h => [...h.slice(-29), ult]);
        setInf({ ...ult, secciones: ult.secciones.map((s, j) => j === i ? { ...s, texto: r.texto } : s) });
        setGuardado(false);
      }
      if (r.avisos?.length) setAvisos(r.avisos);
      setPedidoSec(null); setDictandoEn(null); dict.setTexto(''); setMsgSec({ i, texto: 'Listo: revisá el texto de la sección.', ok: true });
    } catch (e: any) { setMsgSec({ i, texto: e.message }); }
    setOcupado('');
  };

  const empezarDictado = (i: number) => {
    if (!dict.empezar()) { setMsg('Este navegador no permite dictar. Probá con Chrome en el teléfono o la compu.'); return; }
    setDictandoEn(i);
  };
  const insertarDictado = (i: number) => {
    if (!inf) return;
    const actual = inf.secciones[i].texto;
    const t = dict.texto.trim();
    if (!t) return;
    setSeccion(i, { texto: /^\s*\[(completar|elegir)[^\]]*\]\s*$/i.test(actual) || !actual.trim() ? t : `${actual}\n${t}` }, true);
    setDictandoEn(null); dict.setTexto('');
  };

  const ponerValor = (i: number, marca: string, valor: string, clave: string) => {
    if (!inf) return;
    const v = valor.trim().replace(/\.$/, '');
    if (!v) return;
    setSeccion(i, { texto: ponerEnMarca(inf.secciones[i].texto, marca, v) }, true);
    setRelleno(r => { const c = { ...r }; delete c[clave]; return c; });
  };
  const marcaRevisada = (i: number, marca: string) => {
    if (!inf) return;
    setSeccion(i, { texto: ponerEnMarca(inf.secciones[i].texto, marca, '') }, true);
  };
  const dictarMarca = (clave: string) => {
    if (dictMarca === clave) {
      dict.parar();
      const t = dict.texto.trim();
      if (t) setRelleno(r => ({ ...r, [clave]: r[clave] ? `${r[clave]} ${t}` : t }));
      dict.setTexto(''); setDictMarca(null);
      return;
    }
    if (!dict.empezar()) { setMsg('Este navegador no permite dictar. Probá con Chrome en el teléfono o la compu.'); return; }
    setDictMarca(clave);
  };
  /** La IA completa SOLO esa marca con lo que haya en la ficha; si no hay datos, la deja como pregunta. */
  const iaMarca = async (i: number, marca: string) => {
    if (!inf) return;
    setOcupado(`marca${i}`); setMsg(''); setMsgSec({ i, texto: 'Buscando en la ficha… puede tardar hasta un minuto. Mientras, podés seguir escribiendo o guardar.', ok: true });
    try {
      const r = await pedir(`${API}/${pacienteId}/ia/marca`, json('POST', {
        tipo: inf.tipo, destinatario: inf.destinatario, seccion: inf.secciones[i], marca,
      }));
      const ult = infRef.current;
      if (r.completo && ult && ult.secciones[i]) {
        const actual = ult.secciones[i].texto;
        if (!actual.includes(marca)) { setMsgSec({ i, texto: 'Ese dato ya lo completaste vos: dejé tu texto.', ok: true }); setOcupado(''); return; }
        const texto = typeof r.relleno === 'string' ? ponerEnMarca(actual, marca, r.relleno) : r.texto;
        setHistorial(h => [...h.slice(-29), ult]);
        setInf({ ...ult, secciones: ult.secciones.map((s, j) => j === i ? { ...s, texto } : s) });
        setGuardado(false);
        setMsgSec({ i, texto: 'Listo: la IA lo completó con datos de la ficha. Revisalo arriba.', ok: true });
      } else if (r.completo) {
        setMsgSec({ i, texto: 'La sección cambió mientras la IA escribía: tocá de nuevo.' });
      } else {
        setMsgSec({ i, texto: r.motivo || 'En la ficha no hay datos para completar esto: escribilo o dictalo vos.' });
      }
      if (r.avisos?.length) setAvisos(r.avisos);
    } catch (e: any) { setMsgSec({ i, texto: e.message }); }
    setOcupado('');
  };
  const irASeccion = (i: number) => {
    const el = document.getElementById(`seccion-${i}`);
    if (el) { el.scrollIntoView({ behavior: 'smooth', block: 'center' }); }
  };

  const revisar = async () => {
    if (!inf) return;
    setOcupado('revisar'); setMsg('');
    try {
      const r = await pedir(`${API}/${pacienteId}/revisar`, json('POST', { informe: cuerpo(), con_ia: true }));
      setSugs(r.sugerencias || []);
      if (r.aviso) setAvisos([r.aviso]);
    } catch (e: any) { setMsg(e.message); }
    setOcupado('');
  };
  const aplicar = (s: Sugerencia, k: number) => {
    if (!inf) return;
    const i = inf.secciones.findIndex(x => x.clave === s.clave);
    if (i < 0) { setMsg('Esa sección ya no está.'); return; }
    const texto = inf.secciones[i].texto;
    let nuevo: string;
    if (s.original) {
      if (!texto.includes(s.original)) { setMsg('Ese texto ya cambió: corregilo a mano.'); return; }
      nuevo = texto.replace(s.original, s.propuesta || '');
    } else {
      nuevo = texto.trim() ? `${texto}\n${s.propuesta || ''}` : (s.propuesta || '');
    }
    setSeccion(i, { texto: nuevo.replace(/[ \t]{2,}/g, ' ') }, true);
    setSugs(v => (v || []).filter((_, j) => j !== k));
  };

  const guardar = async () => {
    if (!inf) return;
    setOcupado('guardar'); setMsg('');
    try {
      const g = await pedir(`${API}/${pacienteId}/${inf.id || 'nuevo'}`, json('PUT', cuerpo()));
      const enviado = inf;
      setInf(v => v ? { ...v, id: g.id } : v);
      setGuardado(infRef.current === enviado);
      cargarLista();
    } catch (e: any) { setMsg(e.message); }
    setOcupado('');
  };
  const borrar = async (id: string) => {
    if (!window.confirm('¿Borrar este informe guardado? No se puede recuperar.')) return;
    try {
      await pedir(`${API}/${pacienteId}/${id}`, { method: 'DELETE' });
      if (inf?.id === id) { setInf(null); setGuardado(true); }
      cargarLista();
    } catch (e: any) { setMsg(e.message); }
  };

  const pdf = async (): Promise<Blob | null> => {
    if (!inf) return null;
    setOcupado('pdf'); setMsg('');
    let r: Response;
    try {
      r = await fetch(`${API}/${pacienteId}/pdf`, json('POST', { ...cuerpo(), firmar }));
    } catch {
      setOcupado(''); setMsg('No hay conexión con el servidor: probá de nuevo en un momento.'); return null;
    }
    setOcupado('');
    if (!r.ok) { const j = await r.json().catch(() => ({})); setMsg(j.detail || `Error ${r.status}`); return null; }
    return await r.blob();
  };
  const archivo = () => `${(inf?.titulo || 'informe').replace(/[^\wáéíóúñü ]+/gi, '').trim().replace(/\s+/g, '_')}.pdf`;
  /** Arma el PDF y lo deja listo para abrir, descargar o compartir con un toque.
   *  Abrir una pestaña recién cuando el servidor contesta lo bloquean los navegadores
   *  (sobre todo en el teléfono), así que cada acción es un toque propio sobre el PDF ya armado. */
  const armarPdf = async () => {
    const b = await pdf();
    if (!b || !inf) return;
    // La misma versión en Word, para editarla en Word, Google Docs o el teléfono.
    let word = '';
    try {
      const r = await fetch(`${API}/${pacienteId}/docx`, json('POST', { ...cuerpo(), firmar }));
      if (r.ok) word = URL.createObjectURL(await r.blob());
    } catch { /* sin Word: el PDF igual queda listo */ }
    if (pdfListo) { URL.revokeObjectURL(pdfListo.url); if (pdfListo.word) URL.revokeObjectURL(pdfListo.word); }
    setPdfListo({ url: URL.createObjectURL(b), blob: b, de: inf, firmado: firmar, word });
  };
  const compartir = async () => {
    if (!pdfListo) return;
    const f = new File([pdfListo.blob], archivo(), { type: 'application/pdf' });
    const nav: any = navigator;
    if (nav.canShare && nav.canShare({ files: [f] })) {
      try { await nav.share({ files: [f], title: inf?.titulo || 'Informe' }); }
      catch (e: any) { if (e?.name !== 'AbortError') setMsg('No se pudo compartir desde acá: tocá «Descargar» y mandalo vos.'); }
    } else {
      setMsg('Este navegador no comparte archivos: tocá «Descargar» y mandalo vos.');
    }
  };
  const pdfVigente = !!pdfListo && pdfListo.de === inf && pdfListo.firmado === firmar;
  const pantallaGrande = typeof window !== 'undefined' && window.matchMedia?.('(min-width: 768px)').matches;

  const pendientes = inf ? marcas(inf.secciones) : [];
  const btn = 'inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-semibold disabled:opacity-40';
  const caja = 'bg-white/80 dark:bg-white/5 rounded-2xl border border-slate-200 dark:border-white/10 p-4';
  const campo = 'w-full rounded-lg border border-slate-300 dark:border-white/20 bg-transparent px-2 py-1.5 text-sm';

  return (
    <div className="max-w-5xl mx-auto space-y-4">
      <div className={caja}>
        <h2 className="text-base font-bold text-slate-900 dark:text-white flex items-center gap-2">
          <FileSignature size={18} /> Redactar informes
        </h2>
        <p className="text-xs text-slate-500 mt-1">
          Elegí el tipo y para quién es: la app arma el borrador con la ficha, las evaluaciones, los análisis acústicos
          leídos y las sesiones. Después lo corregís a mano, al dictado o con la IA.
        </p>
        {tipos && (
          <div className="mt-3 grid sm:grid-cols-[1fr_1fr_auto] gap-2 items-end">
            <label className="text-xs text-slate-500">Tipo de informe
              <select value={tipo} className={campo} onChange={e => {
                setTipo(e.target.value);
                const t = tipos.tipos.find((x: any) => x.id === e.target.value);
                if (t?.destinatario) setDest(t.destinatario);
              }}>
                {tipos.tipos.map((t: any) => <option key={t.id} value={t.id}>{t.nombre}</option>)}
              </select>
            </label>
            <label className="text-xs text-slate-500">Para quién
              <select value={dest} onChange={e => setDest(e.target.value)} className={campo}>
                {tipos.destinatarios.map((d: any) => <option key={d.id} value={d.id}>{d.nombre}</option>)}
              </select>
            </label>
            <button onClick={nuevoBorrador} disabled={!!ocupado} className={`${btn} bg-indigo-600 text-white h-9`}>
              <Plus size={14} /> {ocupado === 'borrador' ? 'Armando…' : 'Armar borrador'}
            </button>
          </div>
        )}
        {tipos && <p className="text-[11px] text-slate-500 mt-1">{tipos.tipos.find((x: any) => x.id === tipo)?.para}</p>}
        {lista.length > 0 && (
          <div className="mt-3 border-t border-slate-200 dark:border-white/10 pt-2">
            <p className="text-[11px] font-semibold text-slate-500 mb-1">Guardados</p>
            <ul className="space-y-1">
              {lista.map(x => (
                <li key={x.id} className="flex items-center gap-2 text-xs">
                  <button onClick={() => abrir(x)} className={`flex-1 text-left truncate hover:underline ${inf?.id === x.id ? 'font-bold' : ''}`}>
                    {x.titulo} · {x.destinatario_texto || x.destinatario} · {String(x.actualizado || '').slice(0, 10).split('-').reverse().join('/')}
                  </button>
                  <button onClick={() => borrar(x.id)} title="Borrar" className="text-slate-400 hover:text-rose-600"><Trash2 size={14} /></button>
                </li>
              ))}
            </ul>
          </div>
        )}
        {msg && <p className="text-xs text-rose-600 mt-2">{msg}</p>}
      </div>

      {inf && (
        <>
          <div className={caja}>
            <div className="grid sm:grid-cols-2 gap-2">
              <label className="text-xs text-slate-500">Título
                <input value={inf.titulo} onChange={e => cambiar({ ...inf, titulo: e.target.value }, false)} className={campo} />
              </label>
              <label className="text-xs text-slate-500">Destinatario (como aparece en el PDF)
                <input value={inf.destinatario_texto} onChange={e => cambiar({ ...inf, destinatario_texto: e.target.value }, false)} className={campo} />
              </label>
            </div>
          </div>

          {inf.areas.length > 0 && (
            <div className={caja}>
              <button onClick={() => setAreasAbiertas(!areasAbiertas)} className="w-full flex items-center justify-between">
                <h3 className="text-sm font-bold text-slate-900 dark:text-white">Pronóstico por área</h3>
                {areasAbiertas ? <ChevronUp size={16} /> : <ChevronDown size={16} />}
              </button>
              {areasAbiertas && (
                <div className="mt-2 space-y-2">
                  <p className="text-[11px] text-slate-500">
                    La marca ● es lo que sugieren los datos. Elegí vos: el párrafo de cada área cambia solo. El lápiz deja reescribir el párrafo y queda guardado como tuyo.
                  </p>
                  {inf.areas.map(a => (
                    <div key={a.clave} className="flex flex-wrap items-center gap-2 text-xs">
                      <span className="w-48 font-semibold text-slate-700 dark:text-slate-200">{a.nombre}</span>
                      {PRON.map(p => (
                        <span key={p.id} className="inline-flex items-center">
                          <button onClick={() => elegirPronostico(a.clave, p.id)}
                            className={`px-2.5 py-1 rounded-full border ${a.elegido === p.id ? `${p.color} text-white border-transparent` : 'border-slate-300 dark:border-white/20'}`}>
                            {a.sugerido === p.id ? '● ' : ''}{p.nombre}
                          </button>
                          <button onClick={() => verParrafo(a.clave, p.id)} title="Ver o reescribir este párrafo" className="ml-0.5 text-slate-400 hover:text-indigo-600">
                            <Pencil size={11} />
                          </button>
                        </span>
                      ))}
                      {a.motivo && <span className="text-[11px] text-slate-500">{a.motivo}</span>}
                    </div>
                  ))}
                  {editando && (
                    <div className="rounded-xl border border-indigo-300 p-2 space-y-1.5">
                      <p className="text-[11px] text-slate-500">
                        Párrafo de «{inf.areas.find(a => a.clave === editando.area)?.nombre}» con pronóstico {editando.pron},
                        para {registro === 'tecnico' ? 'profesionales' : registro === 'llano' ? 'escuelas e instituciones' : 'la persona atendida'}.
                        Escribí {'{quien}'} donde va «el paciente» o «la paciente».
                      </p>
                      <textarea value={editando.texto} rows={3} onChange={e => setEditando({ ...editando, texto: e.target.value })} className={campo} />
                      <div className="flex gap-2">
                        <button onClick={() => guardarParrafo(editando.texto)} className={`${btn} bg-indigo-600 text-white`}><Save size={12} /> Guardar como mío</button>
                        <button onClick={() => guardarParrafo('')} className={`${btn} bg-slate-200 dark:bg-white/10`}>Volver al original</button>
                        <button onClick={() => setEditando(null)} className={`${btn} bg-slate-200 dark:bg-white/10`}>Cerrar</button>
                      </div>
                    </div>
                  )}
                </div>
              )}
            </div>
          )}

          <div className={caja}>
            <h3 className="text-sm font-bold text-slate-900 dark:text-white flex items-center gap-2"><Sparkles size={16} /> Redactar con IA</h3>
            <p className="text-[11px] text-slate-500 mt-1">
              La IA escribe con los datos de la ficha y respeta tus pronósticos. No recibe el nombre ni datos de contacto.
              Si escribe un número que no está en la ficha, queda marcado para revisar.
            </p>
            <textarea value={instruccion} onChange={e => setInstruccion(e.target.value)} rows={2}
              placeholder="Indicación opcional: «más breve», «remarcá la mejora en la respiración», «tono formal»…" className={`${campo} mt-2`} />
            <div className="flex flex-wrap gap-2 mt-2">
              <button onClick={redactarTodo} disabled={!!ocupado} className={`${btn} bg-indigo-600 text-white`}>
                <Sparkles size={14} /> {ocupado === 'ia' ? 'Redactando…' : 'Redactar todo'}
              </button>
              <button onClick={revisar} disabled={!!ocupado} className={`${btn} bg-slate-200 dark:bg-white/10`}>
                <Wand2 size={14} /> {ocupado === 'revisar' ? 'Revisando…' : 'Revisar y sugerir'}
              </button>
              <button onClick={deshacer} disabled={!historial.length} className={`${btn} bg-slate-200 dark:bg-white/10`}>
                <Undo2 size={14} /> Deshacer
              </button>
            </div>
            {avisos.length > 0 && (
              <ul className="mt-2 text-[11px] text-amber-700 dark:text-amber-300 list-disc pl-4 space-y-0.5">
                {avisos.map((a, i) => <li key={i}>{a}</li>)}
              </ul>
            )}
            {sugs && (
              <div className="mt-3 space-y-2">
                {sugs.length === 0 && <p className="text-xs text-emerald-600">No encontré nada para corregir.</p>}
                {sugs.map((s, k) => (
                  <div key={k} className="rounded-xl border border-slate-200 dark:border-white/10 p-2 text-xs">
                    <p className="text-[11px] text-slate-500">{s.titulo} · {s.origen === 'ia' ? 'sugerencia de la IA' : 'revisión automática'}</p>
                    <p className="mt-0.5">{s.motivo}</p>
                    {s.original && <p className="mt-1 line-through text-rose-600/80">{s.original}</p>}
                    {s.propuesta && <p className="mt-0.5 text-emerald-700 dark:text-emerald-300">{s.propuesta}</p>}
                    <div className="flex gap-2 mt-1.5">
                      {typeof s.propuesta === 'string' && !HAY_MARCA.test(s.propuesta) && (
                        <button onClick={() => aplicar(s, k)} className={`${btn} bg-emerald-600 text-white`}><Check size={12} /> Aceptar</button>
                      )}
                      <button onClick={() => setSugs(v => (v || []).filter((_, j) => j !== k))} className={`${btn} bg-slate-200 dark:bg-white/10`}>
                        <X size={12} /> Descartar
                      </button>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>

          {inf.secciones.map((s, i) => (
            <div key={`${s.clave}-${i}`} id={`seccion-${i}`} className={caja}>
              <div className="flex items-center gap-2">
                <input value={s.titulo} onChange={e => setSeccion(i, { titulo: e.target.value })}
                  placeholder="(sin título: va como texto de apertura)"
                  className="flex-1 bg-transparent text-sm font-bold text-slate-900 dark:text-white border-b border-transparent focus:border-slate-300 outline-none" />
                {!s.tabla && (
                  <>
                    <button onClick={() => dictandoEn === i ? dict.parar() : empezarDictado(i)} disabled={!!ocupado || (dictandoEn !== null && dictandoEn !== i)}
                      title="Dictar" className={`${btn} ${dict.escuchando && dictandoEn === i ? 'bg-rose-600 text-white' : 'bg-slate-200 dark:bg-white/10'}`}>
                      {dict.escuchando && dictandoEn === i ? <><Square size={12} /> Parar</> : <><Mic size={12} /> Dictar</>}
                    </button>
                    <button onClick={() => setPedidoSec(pedidoSec?.i === i ? null : { i, texto: '' })} disabled={!!ocupado}
                      title="Pedirle a la IA" className={`${btn} bg-slate-200 dark:bg-white/10`}><Sparkles size={12} /> IA</button>
                  </>
                )}
                <button onClick={() => window.confirm(`¿Quitar la sección «${s.titulo || 'apertura'}»?`) &&
                  cambiar({ ...inf, secciones: inf.secciones.filter((_, j) => j !== i) })}
                  title="Quitar sección" className="text-slate-400 hover:text-rose-600"><Trash2 size={14} /></button>
              </div>
              {s.tabla ? (
                <div className="mt-2"><TablaComparacion tabla={s.tabla} /></div>
              ) : (
                <textarea value={s.texto} onChange={e => setSeccion(i, { texto: e.target.value })}
                  onFocus={() => setHistorial(h => (h.length && h[h.length - 1] === inf) ? h : [...h.slice(-29), inf])}
                  rows={Math.min(14, Math.max(2, Math.ceil(s.texto.length / 90) + (s.texto.match(/\n/g) || []).length))}
                  className={`${campo} mt-2 leading-relaxed ${HAY_MARCA.test(s.texto) ? 'border-amber-400' : ''}`} />
              )}
              {msgSec?.i === i && (
                <p className={`mt-2 text-xs ${msgSec.ok ? 'text-indigo-600 dark:text-indigo-300' : 'text-rose-600'}`}>
                  {msgSec.texto} <button onClick={() => setMsgSec(null)} className="underline ml-1">Ocultar</button>
                </p>
              )}
              {!s.tabla && (s.texto.match(MARCA) || []).length > 0 && (
                <div className="mt-2 rounded-xl border border-amber-300 bg-amber-50 dark:bg-amber-500/10 p-2 space-y-2 text-xs">
                  <p className="font-semibold text-amber-800 dark:text-amber-200">Para completar en esta sección</p>
                  {(s.texto.match(MARCA) || []).map((m, k) => {
                    const { tipo: t, que } = leerMarca(m);
                    const clave = `${i}|${k}|${m}`;
                    if (t === 'revisar') {
                      return (
                        <div key={clave} className="space-y-1">
                          <p className="text-slate-700 dark:text-slate-200">Revisá: {que || 'el texto de arriba'}</p>
                          <div className="flex flex-wrap gap-2">
                            <button onClick={() => marcaRevisada(i, m)} className={`${btn} bg-emerald-600 text-white`}><Check size={12} /> Lo revisé, está bien</button>
                            <button onClick={() => (document.querySelector(`#seccion-${i} textarea`) as HTMLTextAreaElement | null)?.focus()}
                              className={`${btn} bg-slate-200 dark:bg-white/10`}><Pencil size={12} /> Corregir arriba</button>
                          </div>
                        </div>
                      );
                    }
                    const valor = dictMarca === clave ? [relleno[clave], dict.texto].filter(Boolean).join(' ') : (relleno[clave] || '');
                    return (
                      <div key={clave} className="space-y-1">
                        <p className="text-slate-700 dark:text-slate-200">Falta: {que || 'este dato'}</p>
                        <textarea value={valor} rows={2} onChange={e => setRelleno(r => ({ ...r, [clave]: e.target.value }))}
                          placeholder="Escribilo o dictalo acá, y tocá «Poner»" className={campo} />
                        <div className="flex flex-wrap gap-2">
                          <button onClick={() => ponerValor(i, m, valor, clave)} disabled={!valor.trim() || dictMarca === clave}
                            className={`${btn} bg-emerald-600 text-white`}><Check size={12} /> Poner</button>
                          <button onClick={() => dictarMarca(clave)} disabled={dictMarca !== null && dictMarca !== clave}
                            className={`${btn} ${dictMarca === clave ? 'bg-rose-600 text-white' : 'bg-slate-200 dark:bg-white/10'}`}>
                            {dictMarca === clave ? <><Square size={12} /> Parar</> : <><Mic size={12} /> Dictar</>}
                          </button>
                          <button onClick={() => iaMarca(i, m)} disabled={!!ocupado} className={`${btn} bg-indigo-600 text-white`}>
                            <Sparkles size={12} /> {ocupado === `marca${i}` ? 'Buscando en la ficha…' : 'Que lo escriba la IA con la ficha'}
                          </button>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
              {dictandoEn === i && (
                <div className="mt-2 rounded-xl border border-rose-300 p-2 space-y-1.5 text-xs">
                  <p className="text-[11px] text-slate-500">
                    {dict.escuchando ? 'Escuchando… ' : ''}Decí «el paciente» o «la paciente» en vez del nombre. Podés corregir lo transcripto antes de usarlo.
                  </p>
                  <textarea value={dict.texto} onChange={e => dict.setTexto(e.target.value)} rows={3} className={campo} />
                  <div className="flex flex-wrap gap-2">
                    <button onClick={() => { dict.parar(); insertarDictado(i); }} disabled={!dict.texto.trim()} className={`${btn} bg-slate-200 dark:bg-white/10`}>Insertar tal cual</button>
                    <button onClick={() => { dict.parar(); iaSeccion(i, '', dict.texto); }} disabled={!dict.texto.trim() || !!ocupado} className={`${btn} bg-indigo-600 text-white`}>
                      <Sparkles size={12} /> {ocupado === `sec${i}` ? 'Redactando…' : 'Redactar con IA'}
                    </button>
                    <button onClick={() => { dict.parar(); setDictandoEn(null); dict.setTexto(''); }} className={`${btn} bg-slate-200 dark:bg-white/10`}>Cancelar</button>
                  </div>
                </div>
              )}
              {pedidoSec?.i === i && (
                <div className="mt-2 flex gap-2">
                  <input value={pedidoSec.texto} onChange={e => setPedidoSec({ i, texto: e.target.value })}
                    onKeyDown={e => { if (e.key === 'Enter' && pedidoSec.texto.trim()) iaSeccion(i, pedidoSec.texto); }}
                    placeholder="¿Qué cambio? «más breve», «para la maestra», «sumá lo de la respiración»…" className={campo} />
                  <button onClick={() => iaSeccion(i, pedidoSec.texto)} disabled={!pedidoSec.texto.trim() || !!ocupado} className={`${btn} bg-indigo-600 text-white`}>
                    {ocupado === `sec${i}` ? '…' : 'Aplicar'}
                  </button>
                </div>
              )}
            </div>
          ))}

          <button onClick={() => cambiar({ ...inf, secciones: [...inf.secciones, { clave: `extra${Date.now()}`, titulo: 'Nueva sección', texto: '' }] })}
            className={`${btn} bg-slate-200 dark:bg-white/10`}><Plus size={14} /> Agregar sección</button>

          <div className={`${caja} space-y-2`}>
            {pendientes.length > 0 ? (
              <div className="text-xs text-amber-700 dark:text-amber-300">
                <p className="font-semibold">Faltan {pendientes.length} {pendientes.length === 1 ? 'dato' : 'datos'} por completar o revisar antes del PDF. Tocá cada uno para ir a su recuadro amarillo:</p>
                <ul className="list-disc pl-4 mt-1 space-y-0.5">
                  {pendientes.slice(0, 8).map((p, k) => (
                    <li key={k}>
                      <button onClick={() => irASeccion(p.i)} className="underline text-left">
                        {p.titulo}: {leerMarca(p.marca).tipo === 'revisar' ? 'revisar' : 'falta'} {leerMarca(p.marca).que}
                      </button>
                    </li>
                  ))}
                </ul>
              </div>
            ) : (
              <p className="text-xs text-emerald-600">Sin marcas pendientes: listo para el PDF.</p>
            )}
            <label className="flex items-center gap-2 text-xs">
              <input type="checkbox" checked={firmar} onChange={e => setFirmar(e.target.checked)} /> Con mi firma
            </label>
            <div className="flex flex-wrap gap-2">
              <button onClick={guardar} disabled={ocupado === 'guardar' || ocupado === 'pdf'} className={`${btn} bg-indigo-600 text-white`}>
                <Save size={14} /> {ocupado === 'guardar' ? 'Guardando…' : guardado ? 'Guardado' : 'Guardar'}
              </button>
              <button onClick={armarPdf} disabled={!!ocupado || pendientes.length > 0} className={`${btn} bg-slate-800 text-white dark:bg-white dark:text-slate-900`}>
                {ocupado === 'pdf' ? 'Armando el PDF…' : pdfVigente ? 'Armar el PDF de nuevo' : 'Armar PDF'}
              </button>
            </div>
            {pendientes.length > 0 && (
              <p className="text-[11px] text-slate-500">El PDF se arma cuando no queda ningún recuadro amarillo.</p>
            )}
            {pdfListo && !pdfVigente && (
              <p className="text-[11px] text-amber-700 dark:text-amber-300">Cambiaste el informe después de armar el PDF: tocá «Armar PDF» de nuevo.</p>
            )}
            {pdfVigente && pdfListo && (
              <div className="rounded-xl border border-emerald-300 bg-emerald-50 dark:bg-emerald-500/10 p-2 space-y-2">
                <p className="text-xs font-semibold text-emerald-800 dark:text-emerald-200">PDF listo{pdfListo.firmado ? ', con tu firma' : ''}.</p>
                <div className="flex flex-wrap gap-2">
                  <a href={pdfListo.url} target="_blank" rel="noopener" className={`${btn} bg-emerald-600 text-white`}>Abrir PDF</a>
                  <a href={pdfListo.url} download={archivo()} className={`${btn} bg-slate-200 dark:bg-white/10`}>Descargar</a>
                  <button onClick={compartir} className={`${btn} bg-slate-200 dark:bg-white/10`}>Compartir</button>
                  {pdfListo.word && (
                    <a href={pdfListo.word} download={archivo().replace(/\.pdf$/, '.docx')} className={`${btn} bg-sky-600 text-white`}>Word para editar</a>
                  )}
                </div>
                {pdfListo.word && (
                  <p className="text-[11px] text-slate-600 dark:text-slate-300">El Word tiene el mismo informe para retocarlo en Word, Google Docs o el teléfono{pdfListo.firmado ? ', con tu firma digital' : ', con la línea para firmarlo a mano'}.</p>
                )}
                {pantallaGrande && (
                  <iframe src={pdfListo.url} title="Vista del informe" className="w-full h-[70vh] rounded-lg border border-slate-200 dark:border-white/10 bg-white" />
                )}
              </div>
            )}
            {msg && <p className="text-xs text-rose-600">{msg}</p>}
          </div>
        </>
      )}
    </div>
  );
}
