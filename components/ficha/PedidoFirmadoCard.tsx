import React, { useEffect, useState } from 'react';

/**
 * Pedido firmado para pacientes particulares (virtuales o fuera de Fonoar).
 * Las líneas vienen preseteadas con las mismas palabras del papelito y se
 * editan; el motivo lo propone la app desde la anamnesis (reglas fijas) y se
 * revisa antes. El PDF lleva la imagen de la firma y el bloque de sello. Se
 * manda solo cuando Matías toca «Compartir» (en el teléfono abre WhatsApp,
 * mail, etc.) o lo descarga: nunca se envía solo.
 * En Fonoar el pedido va en el papel con firma y sello, así que arranca cerrado.
 */
const BACKEND_URL = import.meta.env.VITE_BACKEND_URL || '';

type Linea = { id: string; texto: string; on: boolean };

export default function PedidoFirmadoCard({ pacienteId }: { pacienteId: string }) {
  const [sug, setSug] = useState<any | null>(null);
  const [abierto, setAbierto] = useState(false);
  const [lineas, setLineas] = useState<Linea[]>([]);
  const [otra, setOtra] = useState('');
  const [motivo, setMotivo] = useState('');
  const [firmaUrl, setFirmaUrl] = useState('');
  const [msg, setMsg] = useState('');
  const [ocupado, setOcupado] = useState(false);

  const cargarFirma = async () => {
    const r = await fetch(`${BACKEND_URL}/api/pedidos/firma/vista`);
    if (r.ok) setFirmaUrl(URL.createObjectURL(await r.blob()));
  };

  useEffect(() => {
    fetch(`${BACKEND_URL}/api/pedidos/${pacienteId}/sugerencia`)
      .then(async r => { const j = await r.json(); if (!r.ok) throw new Error(j.detail || `Error ${r.status}`); return j; })
      .then(j => {
        setSug(j);
        setAbierto(!j.fonoar);
        setMotivo(j.motivo || '');
        setLineas((j.presets || []).map((p: any) => ({ id: p.id, texto: p.texto, on: p.id === 'analisis' })));
        if (j.firma_cargada) cargarFirma();
      })
      .catch(e => setMsg(e.message));
  }, [pacienteId]);

  const subirFirma = async (f: File | undefined) => {
    if (!f) return;
    const fd = new FormData(); fd.append('archivo', f);
    setOcupado(true); setMsg('');
    const r = await fetch(`${BACKEND_URL}/api/pedidos/firma`, { method: 'POST', body: fd });
    const j = await r.json().catch(() => ({}));
    setOcupado(false);
    if (!r.ok) { setMsg(j.detail || 'No se pudo guardar la firma'); return; }
    setSug((s: any) => ({ ...s, firma_cargada: true }));
    cargarFirma();
  };

  const items = () => [...lineas.filter(l => l.on).map(l => l.texto), otra].map(t => t.trim()).filter(Boolean);

  const pedirPdf = async (): Promise<Blob | null> => {
    setOcupado(true); setMsg('');
    const r = await fetch(`${BACKEND_URL}/api/pedidos/${pacienteId}/pdf`, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ items: items(), motivo }),
    });
    setOcupado(false);
    if (!r.ok) { const j = await r.json().catch(() => ({})); setMsg(j.detail || `Error ${r.status}`); return null; }
    return await r.blob();
  };

  const ver = async () => { const b = await pedirPdf(); if (b) window.open(URL.createObjectURL(b), '_blank'); };
  const descargar = async () => {
    const b = await pedirPdf(); if (!b) return;
    const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = 'pedido.pdf'; a.click();
  };
  const compartir = async () => {
    const b = await pedirPdf(); if (!b) return;
    const archivo = new File([b], 'pedido.pdf', { type: 'application/pdf' });
    const nav: any = navigator;
    if (nav.canShare && nav.canShare({ files: [archivo] })) {
      try { await nav.share({ files: [archivo], title: 'Pedido' }); } catch { /* cancelado */ }
    } else {
      setMsg('Este navegador no comparte archivos: lo descargo y lo mandás vos.');
      const a = document.createElement('a'); a.href = URL.createObjectURL(b); a.download = 'pedido.pdf'; a.click();
    }
  };

  if (!sug) return msg ? <p className="text-xs text-red-500">Pedido firmado: {msg}</p> : null;

  return (
    <div className="bg-white/80 dark:bg-white/5 rounded-2xl border border-slate-200 dark:border-white/10 p-4">
      <div className="flex items-center justify-between gap-2">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white">Pedido firmado</h3>
        {sug.fonoar && (
          <button onClick={() => setAbierto(!abierto)} className="text-[11px] text-indigo-600 dark:text-indigo-300 font-semibold">
            {abierto ? 'Cerrar' : 'Armar igual'}
          </button>
        )}
      </div>
      {sug.fonoar && !abierto && (
        <p className="text-xs text-slate-500 mt-1">Paciente de Fonoar: el pedido va en el papel con firma y sello.</p>
      )}
      {abierto && (
        <div className="mt-3 space-y-3 text-xs">
          {!sug.firma_cargada ? (
            <label className="block rounded-xl border border-dashed border-amber-400 p-3 text-amber-700 dark:text-amber-300">
              Cargá la imagen de tu firma una sola vez (queda guardada privada en tu base):
              <input type="file" accept="image/png,image/jpeg" disabled={ocupado}
                onChange={e => subirFirma(e.target.files?.[0])} className="block mt-2" />
            </label>
          ) : (
            <div className="flex items-center gap-3">
              {firmaUrl && <img src={firmaUrl} alt="Tu firma" className="h-10 bg-white rounded px-2" />}
              <label className="text-[11px] text-slate-500 cursor-pointer underline">
                Cambiar firma
                <input type="file" accept="image/png,image/jpeg" className="hidden" onChange={e => subirFirma(e.target.files?.[0])} />
              </label>
            </div>
          )}
          <div className="space-y-1.5">
            {lineas.map((l, i) => (
              <div key={l.id} className="flex items-center gap-2">
                <input type="checkbox" checked={l.on}
                  onChange={e => setLineas(ls => ls.map((x, j) => j === i ? { ...x, on: e.target.checked } : x))} />
                <input value={l.texto}
                  onChange={e => setLineas(ls => ls.map((x, j) => j === i ? { ...x, texto: e.target.value } : x))}
                  className="flex-1 rounded-lg border border-slate-300 dark:border-white/20 bg-transparent px-2 py-1" />
              </div>
            ))}
            <input value={otra} onChange={e => setOtra(e.target.value)} placeholder="Otra línea (opcional): Solicitar: …"
              className="w-full rounded-lg border border-slate-300 dark:border-white/20 bg-transparent px-2 py-1" />
          </div>
          <div>
            <p className="text-[11px] text-slate-500 mb-1">Motivo (lo propone la anamnesis; revisalo):</p>
            <textarea value={motivo} onChange={e => setMotivo(e.target.value)} rows={2}
              className="w-full rounded-lg border border-slate-300 dark:border-white/20 bg-transparent px-2 py-1" />
          </div>
          <div className="flex flex-wrap gap-2">
            <button onClick={ver} disabled={ocupado || !sug.firma_cargada || !items().length}
              className="px-3 py-1.5 rounded-lg bg-slate-200 dark:bg-white/10 font-semibold disabled:opacity-40">Ver PDF</button>
            <button onClick={compartir} disabled={ocupado || !sug.firma_cargada || !items().length}
              className="px-3 py-1.5 rounded-lg bg-indigo-600 text-white font-semibold disabled:opacity-40">Compartir con el paciente</button>
            <button onClick={descargar} disabled={ocupado || !sug.firma_cargada || !items().length}
              className="px-3 py-1.5 rounded-lg bg-slate-200 dark:bg-white/10 font-semibold disabled:opacity-40">Descargar</button>
          </div>
          {msg && <p className="text-red-500">{msg}</p>}
        </div>
      )}
    </div>
  );
}
