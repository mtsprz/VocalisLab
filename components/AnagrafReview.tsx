import React, { useMemo, useState } from 'react';
import { AlertCircle, CheckCircle2, Loader2, Save } from 'lucide-react';

/**
 * Revisión de un informe ANAGRAF antes de guardarlo.
 *
 * El PDF se lee con reglas fijas en el servidor (sin IA). Acá se muestra el PDF
 * al lado de cada valor leído, con su estado:
 *  - leído: coincide con el formato y es un valor posible.
 *  - dudoso: hay que mirarlo en el PDF y confirmarlo, corregirlo o dejarlo afuera.
 *  - no leído: no figura; se puede cargar a mano.
 * No se puede guardar mientras quede algo dudoso sin revisar o falte la fecha.
 * El servidor vuelve a controlar lo mismo al guardar.
 */
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

const ESTADO: Record<string, { texto: string; clase: string }> = {
  leido: { texto: 'leído', clase: 'bg-emerald-500/10 text-emerald-700 dark:text-emerald-300 border-emerald-500/30' },
  dudoso: { texto: 'dudoso', clase: 'bg-amber-500/10 text-amber-700 dark:text-amber-300 border-amber-500/40' },
  no_leido: { texto: 'no leído', clase: 'bg-gray-500/10 text-gray-600 dark:text-gray-300 border-gray-500/30' },
};

interface Props {
  lectura: any;
  archivo: File;
  pdfUrl: string;
  pacienteId: string | null;
  onGuardado: (r: any) => void;
}

export default function AnagrafReview({ lectura, archivo, pdfUrl, pacienteId, onGuardado }: Props) {
  const metricas = Object.values(lectura.metricas || {}) as any[];
  const [valores, setValores] = useState<Record<string, string>>(() =>
    Object.fromEntries(metricas.map(m => [m.clave, m.valor_texto && m.estado !== 'no_leido' ? String(m.valor_texto).replace(',', '.') : ''])));
  const [revisado, setRevisado] = useState<Record<string, boolean>>({});
  const [fecha, setFecha] = useState<string>(lectura.fecha?.valor || '');
  const [fechaRevisada, setFechaRevisada] = useState(lectura.fecha?.estado === 'leido');
  const [pacienteOk, setPacienteOk] = useState(false);
  const [guardando, setGuardando] = useState(false);
  const [error, setError] = useState('');

  const cp = lectura.coincide_paciente;
  const falta = useMemo(() => {
    const f: string[] = [];
    if (!pacienteId) f.push('elegir el paciente');
    if (!fecha || !fechaRevisada) f.push('la fecha del estudio');
    for (const m of metricas) {
      if (m.estado === 'dudoso' && !revisado[m.clave]) f.push(`revisar ${m.etiqueta}`);
      const v = (valores[m.clave] || '').trim();
      if (v && isNaN(Number(v.replace(',', '.')))) f.push(`${m.etiqueta} no es un número`);
    }
    if ((cp === 'no_coincide' || cp === 'dudoso') && !pacienteOk) f.push('confirmar que es de este paciente');
    return f;
  }, [pacienteId, fecha, fechaRevisada, metricas, revisado, valores, cp, pacienteOk]);

  const guardar = async () => {
    if (falta.length || !pacienteId) return;
    setGuardando(true); setError('');
    try {
      // Se manda solo lo que cambió o se revisó: lo leído sin tocar lo toma el servidor del PDF.
      const confirmados: Record<string, number | null> = {};
      for (const m of metricas) {
        const v = (valores[m.clave] || '').trim();
        const num = v === '' ? null : Number(v.replace(',', '.'));
        const original = m.valor_texto && m.estado !== 'no_leido' ? Number(String(m.valor_texto).replace(',', '.')) : null;
        if (m.estado === 'dudoso' || num !== original) confirmados[m.clave] = num;
      }
      const fd = new FormData();
      fd.append('archivo', archivo, archivo.name);
      fd.append('paciente_id', pacienteId);
      fd.append('confirmados_json', JSON.stringify(confirmados));
      fd.append('fecha', fecha);
      fd.append('paciente_confirmado', pacienteOk ? 'si' : '');
      const r = await fetch(`${BACKEND_URL}/api/analisis-externo/anagraf/guardar`, { method: 'POST', body: fd });
      const j = await r.json().catch(() => ({}));
      if (!r.ok || !j.ok) throw new Error(j.detail || `Error guardando (${r.status})`);
      onGuardado(j);
    } catch (e: any) {
      setError(e.message || 'No se pudo guardar');
    }
    setGuardando(false);
  };

  return (
    <div className="space-y-3">
      <p className="text-[11px] text-gray-600 dark:text-gray-300">
        Informe ANAGRAF leído sin IA. Revisá cada valor contra el PDF antes de guardar.
      </p>
      {cp === 'no_coincide' && (
        <p className="text-[11px] font-bold text-red-600 dark:text-red-400">
          El nombre del informe no coincide con el paciente elegido.
        </p>
      )}
      {cp === 'dudoso' && (
        <p className="text-[11px] font-bold text-amber-700 dark:text-amber-300">
          El nombre del informe coincide solo en parte con el paciente elegido.
        </p>
      )}
      {(cp === 'no_coincide' || cp === 'dudoso') && (
        <label className="flex items-center gap-2 text-[11px] text-gray-700 dark:text-gray-200">
          <input type="checkbox" checked={pacienteOk} onChange={e => setPacienteOk(e.target.checked)} />
          Lo miré en el PDF: es el informe de este paciente
        </label>
      )}

      <div className="grid md:grid-cols-2 gap-3">
        <iframe title="Informe ANAGRAF" src={pdfUrl}
          className="w-full h-[520px] rounded-xl border border-gray-200 dark:border-white/10 bg-white" />

        <div className="space-y-2">
          <div className="rounded-xl border border-gray-200 dark:border-white/10 p-2">
            <label className="block text-[10px] font-bold text-gray-500 dark:text-gray-400">Fecha del estudio</label>
            <div className="flex items-center gap-2">
              <input type="date" value={fecha} onChange={e => { setFecha(e.target.value); setFechaRevisada(true); }}
                className="bg-transparent text-sm font-mono font-bold text-gray-900 dark:text-white" />
              <span className={`px-2 py-0.5 rounded-full border text-[10px] font-bold ${ESTADO[lectura.fecha?.estado || 'no_leido'].clase}`}>
                {ESTADO[lectura.fecha?.estado || 'no_leido'].texto}
              </span>
            </div>
            {lectura.fecha?.texto && <p className="text-[10px] opacity-70">En el PDF: «{lectura.fecha.texto}»</p>}
            {lectura.fecha?.motivo && <p className="text-[10px] text-amber-700 dark:text-amber-300">{lectura.fecha.motivo}</p>}
            {lectura.fecha?.estado === 'dudoso' && !fechaRevisada && (
              <label className="flex items-center gap-1 text-[10px]">
                <input type="checkbox" checked={fechaRevisada} onChange={e => setFechaRevisada(e.target.checked)} />
                La revisé en el PDF
              </label>
            )}
          </div>

          <table className="w-full text-[11px] text-gray-700 dark:text-gray-200">
            <thead>
              <tr className="text-left opacity-70">
                <th className="font-medium">Valor</th><th className="font-medium">Medido</th>
                <th className="font-medium">Referencia</th><th className="font-medium">Estado</th>
              </tr>
            </thead>
            <tbody>
              {metricas.map(m => (
                <tr key={m.clave} className="align-top border-t border-gray-100 dark:border-white/5">
                  <td className="py-1 pr-2">
                    <span className="font-bold">{m.etiqueta}</span>
                    <span className="block text-[10px] opacity-60">{m.nombre}</span>
                  </td>
                  <td className="py-1 pr-2">
                    <div className="flex items-center gap-1">
                      <input type="text" inputMode="decimal" value={valores[m.clave] || ''}
                        placeholder={m.estado === 'no_leido' ? 'a mano' : ''}
                        onChange={e => setValores(v => ({ ...v, [m.clave]: e.target.value }))}
                        className="w-20 bg-transparent border-b border-gray-300 dark:border-white/20 font-mono font-bold focus:outline-none" />
                      <span className="opacity-70">{m.unidad_esperada}</span>
                    </div>
                    {m.texto && <span className="block text-[10px] opacity-60">En el PDF: «{m.texto}»</span>}
                  </td>
                  <td className="py-1 pr-2 opacity-80">{m.referencia || '—'}</td>
                  <td className="py-1">
                    <span className={`px-2 py-0.5 rounded-full border text-[10px] font-bold ${ESTADO[m.estado].clase}`}>
                      {ESTADO[m.estado].texto}
                    </span>
                    {m.motivo && <span className="block text-[10px] text-amber-700 dark:text-amber-300 mt-0.5">{m.motivo}</span>}
                    {m.estado === 'dudoso' && (
                      <label className="flex items-center gap-1 text-[10px] mt-0.5">
                        <input type="checkbox" checked={!!revisado[m.clave]}
                          onChange={e => setRevisado(r => ({ ...r, [m.clave]: e.target.checked }))} />
                        Lo revisé en el PDF {(valores[m.clave] || '').trim() === '' ? '(queda afuera)' : ''}
                      </label>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="text-[10px] opacity-60">
            F0 y formantes se guardan junto a los análisis de Praat. Jitter (cc), Shimmer y H/N quedan con la
            referencia de ANAGRAF, porque usan otra escala.
          </p>
        </div>
      </div>

      {error && (
        <p className="text-xs text-red-600 dark:text-red-400 font-semibold flex items-center gap-1">
          <AlertCircle size={14} /> {error}
        </p>
      )}
      {falta.length > 0 && (
        <p className="text-[11px] text-amber-700 dark:text-amber-300 font-semibold">Antes de guardar falta: {falta.join('; ')}.</p>
      )}
      <button onClick={guardar} disabled={guardando || falta.length > 0}
        className="w-full py-2.5 rounded-xl bg-gradient-to-r from-amber-500 to-orange-500 text-white font-bold text-xs flex items-center justify-center gap-2 disabled:opacity-50">
        {guardando ? <Loader2 size={14} className="animate-spin" /> : <Save size={14} />}
        {guardando ? 'Guardando…' : 'Guardar el análisis revisado'}
      </button>
    </div>
  );
}

export function AnagrafGuardado({ resultado }: { resultado: any }) {
  return (
    <p className="text-xs text-emerald-600 dark:text-emerald-400 font-bold flex items-center gap-1">
      <CheckCircle2 size={14} /> Análisis ANAGRAF del {String(resultado.fecha).split('-').reverse().join('/')} guardado.
    </p>
  );
}
