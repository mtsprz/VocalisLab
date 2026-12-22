// Cron de Vercel: despierta el servidor de Render y le pide los avisos del asistente.
// GitHub Actions atrasa o saltea los programados (el repaso de las 7:30 llegaba a la
// tarde y el servidor lo descartaba por «fuera de horario»); este cron es el principal
// y GitHub queda de respaldo. El servidor no duplica: cada aviso sale una sola vez.
export const config = { maxDuration: 60 };

const BACKEND = 'https://vocalislab.onrender.com';
const RUTAS = { repaso: '/api/asistente/repaso-dia', previa: '/api/asistente/previa' };

const esperar = (ms) => new Promise((r) => setTimeout(r, ms));

async function pedir(url, opciones = {}, ms = 25000) {
  const control = new AbortController();
  const corte = setTimeout(() => control.abort(), ms);
  try {
    return await fetch(url, { ...opciones, signal: control.signal });
  } finally {
    clearTimeout(corte);
  }
}

export default async function handler(req, res) {
  const que = (req.query && req.query.que) === 'previa' ? 'previa' : 'repaso';
  const inicio = Date.now();
  // Render (plan gratis) tarda hasta ~50 s en despertar.
  while (Date.now() - inicio < 45000) {
    try {
      const h = await pedir(`${BACKEND}/api/health`, {}, 20000);
      if (h.ok) break;
    } catch { /* todavía despertando */ }
    await esperar(3000);
  }
  try {
    const r = await pedir(`${BACKEND}${RUTAS[que]}`, { method: 'POST' }, 12000);
    const cuerpo = await r.text();
    res.status(r.ok ? 200 : 502).json({ que, estado: r.status, respuesta: cuerpo.slice(0, 200) });
  } catch (e) {
    res.status(504).json({ que, error: String(e).slice(0, 200) });
  }
}
