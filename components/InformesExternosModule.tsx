import React from 'react';
import { ScanLine } from 'lucide-react';
import ExternalAnalysisUpload from './ExternalAnalysisUpload';

interface Props {
  pacienteId: string | null;
}

// Sección propia para los informes de otros profesionales (ANAGRAF y otros
// análisis acústicos). Es la misma caja que aparece arriba de «Análisis Praat»
// y en la ficha, pero acá arranca abierta.
export default function InformesExternosModule({ pacienteId }: Props) {
  if (!pacienteId) {
    return (
      <p className="text-sm text-slate-500 max-w-5xl mx-auto flex items-center gap-2">
        <ScanLine size={16} /> Elegí un paciente en «Pacientes» para subir sus informes.
      </p>
    );
  }
  return (
    <div className="max-w-5xl mx-auto space-y-4">
      <ExternalAnalysisUpload pacienteId={pacienteId} abierto />
    </div>
  );
}
