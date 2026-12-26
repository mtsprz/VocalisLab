import React, { useCallback, useEffect, useState } from 'react';
import { AlertTriangle, ChevronDown, ClipboardList, Mic, UserCheck } from 'lucide-react';
import { ChipEstado, ResumenEstado } from './estadoPaciente';
import DatosFaltantes from './DatosFaltantes';

/**
 * Cartel flotante del paciente que se está atendiendo (o por entrar), en cualquier
 * pantalla: qué datos pedirle, con casilleros para cargarlos ahí mismo, y qué falta
 * del protocolo. Se achica con un toque y se vuelve a abrir solo con el turno siguiente.
 */
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';
const CADA_MS = 60_000;

interface Ahora {
  turno: { id: string; hora: string } | null;
  paciente?: { id: string; nombre: string };
  resumen?: ResumenEstado;
  faltan?: { campo: string; nombre: string }[];
  avisos?: string[];
}

export default function AvisoPacienteAhora({ onFicha, onGrabar }: { onFicha: (pid: string) => void; onGrabar: (pid: string) => void }) {
  const [d, setD] = useState<Ahora | null>(null);
  const [cerrado, setCerrado] = useState<string>(() => { try { return sessionStorage.getItem('aviso_paciente_cerrado') || ''; } catch { return ''; } });
  const [abierto, setAbierto] = useState(false);

  const cargar = useCallback(async () => {
    if (document.visibilityState === 'hidden') return;
    try {
      const r = await fetch(`${BACKEND_URL}/api/paciente-ahora`);
      if (r.ok) setD(await r.json());
    } catch { /* sin conexión: queda lo último que se vio */ }
  }, []);
  useEffect(() => {
    cargar();
    const t = setInterval(cargar, CADA_MS);
    document.addEventListener('visibilitychange', cargar);
    window.addEventListener('vocalislab:datos-paciente', cargar);
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', cargar); window.removeEventListener('vocalislab:datos-paciente', cargar); };
  }, [cargar]);

  if (!d?.turno || !d.paciente || !d.resumen) return null;
  const { turno, paciente, resumen } = d;
  const faltan = d.faltan || [], avisos = d.avisos || [];
  const pendientes = faltan.length + avisos.length;
  const grande = abierto || (pendientes > 0 && cerrado !== turno.id);
  const achicar = () => {
    setAbierto(false); setCerrado(turno.id);
    try { sessionStorage.setItem('aviso_paciente_cerrado', turno.id); } catch { /* sin almacenamiento */ }
  };

  if (!grande) {
    return (
      <button type="button" onClick={() => setAbierto(true)}
        className={`fixed bottom-4 right-4 z-40 max-w-[calc(100vw-2rem)] flex items-center gap-2 px-4 py-2.5 rounded-full shadow-xl text-white text-xs font-bold ${pendientes ? 'bg-amber-600 hover:bg-amber-700' : 'bg-emerald-600 hover:bg-emerald-700'}`}>
        {pendientes ? <AlertTriangle size={16} className="shrink-0" /> : <UserCheck size={16} className="shrink-0" />}
        <span className="truncate">{turno.hora} · {paciente.nombre}</span>
        {pendientes > 0 && <span className="shrink-0 bg-white/25 rounded-full px-2">{pendientes === 1 ? 'falta 1' : `faltan ${pendientes}`}</span>}
      </button>
    );
  }
  const s = resumen.sesiones;
  return (
    <section aria-label="Paciente de este turno"
      className="fixed bottom-4 right-4 z-40 w-[min(24rem,calc(100vw-2rem))] max-h-[calc(100dvh-6rem)] overflow-y-auto rounded-2xl bg-white dark:bg-[#111827] border-2 border-amber-500 shadow-2xl">
      <header className="flex items-start gap-2 p-4 pb-2">
        <div className="flex-1 min-w-0">
          <p className="text-[11px] font-bold uppercase tracking-wide text-amber-700 dark:text-amber-300">Turno de las {turno.hora}</p>
          <h2 className="text-lg font-black leading-tight text-slate-900 dark:text-white">{paciente.nombre}</h2>
          <div className="flex flex-wrap items-center gap-2 mt-1.5">
            <ChipEstado r={resumen} />
            <span className="text-[11px] font-semibold text-slate-600 dark:text-slate-300">
              {s.conocido ? `${s.hechas} de ${s.plan} sesiones` : `${s.hechas} registradas`}
            </span>
          </div>
        </div>
        <button type="button" onClick={achicar} aria-label="Achicar el aviso" title="Achicar"
          className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100 dark:hover:bg-white/10"><ChevronDown size={20} /></button>
      </header>
      <div className="px-4 pb-4 space-y-3">
        {faltan.length > 0 && (
          <div className="rounded-xl bg-amber-50 dark:bg-amber-500/10 border border-amber-200 dark:border-amber-500/30 p-3">
            <p className="flex items-center gap-1.5 text-sm font-bold text-amber-900 dark:text-amber-200 mb-2"><AlertTriangle size={16} /> Pedile estos datos</p>
            <DatosFaltantes key={paciente.id} pacienteId={paciente.id} faltan={faltan} onGuardado={() => {}} />
            <p className="mt-2 text-[11px] text-slate-600 dark:text-slate-300">También podés dictárselos al bot, o preguntarlos mientras grabás y sacarlos después de la grabación.</p>
          </div>
        )}
        {avisos.length > 0 && (
          <ul className="text-xs text-slate-700 dark:text-slate-200 space-y-1 list-disc pl-4">{avisos.map((a, i) => <li key={i}>{a}</li>)}</ul>
        )}
        {pendientes === 0 && <p className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">Ficha completa: no falta pedirle nada.</p>}
        <div className="flex gap-2">
          <button type="button" onClick={() => { achicar(); onFicha(paciente.id); }}
            className="flex-1 inline-flex items-center justify-center gap-1.5 py-2 rounded-lg border border-slate-300 dark:border-slate-600 text-slate-800 dark:text-slate-100 text-xs font-bold"><ClipboardList size={15} /> Ficha y notas</button>
          <button type="button" onClick={() => { achicar(); onGrabar(paciente.id); }}
            className="flex-1 inline-flex items-center justify-center gap-1.5 py-2 rounded-lg bg-indigo-600 hover:bg-indigo-500 text-white text-xs font-bold"><Mic size={15} /> Grabar</button>
        </div>
      </div>
    </section>
  );
}
