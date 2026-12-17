import React from 'react';
import { Building2, Video, Home, MapPin, MicVocal, HelpCircle } from 'lucide-react';
import { EstiloLugar, Lugar, estiloLugar } from './centros';

/** Ícono del lugar: así el lugar se distingue también sin mirar el color. */
export function IconoLugar({ estilo, size = 14 }: { estilo: EstiloLugar; size?: number }) {
  switch (estilo.icono) {
    case 'edificio': return <Building2 size={size} aria-hidden />;
    case 'edificio-video':
      return (
        <span className="inline-flex items-center -space-x-0.5" aria-hidden>
          <Building2 size={size} /><Video size={size - 2} />
        </span>
      );
    case 'casa': return <Home size={size} aria-hidden />;
    case 'video': return <Video size={size} aria-hidden />;
    case 'pin': return <MapPin size={size} aria-hidden />;
    case 'micro': return <MicVocal size={size} aria-hidden />;
    default: return <HelpCircle size={size} aria-hidden />;
  }
}

/** Etiqueta de color con ícono y nombre del lugar de atención. */
export default function LugarBadge({ lugar, corto = false, className = '' }: {
  lugar: Lugar; corto?: boolean; className?: string;
}) {
  const e = estiloLugar(lugar);
  return (
    <span className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full border text-xs font-semibold whitespace-nowrap ${e.chip} ${className}`}
      title={e.nombre}>
      <IconoLugar estilo={e} size={13} />
      {corto ? e.corto : e.nombre}
    </span>
  );
}
