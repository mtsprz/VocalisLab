import React from 'react';
import { estiloLugar } from '../centros';
import { esCanto, lugarTurno, sinConfirmar } from './filtrosAgenda';
import LugarBadge from '../LugarBadge';
import { User, Mic, BarChart3, Activity, FileText, Phone, Mail, ExternalLink, Calendar, Video, Clock } from 'lucide-react';

interface PacienteData {
  id?: string;
  nombre_completo: string;
  dni?: string;
  telefono?: string;
  email?: string;
}

interface TurnoData {
  id: string;
  paciente_id?: string;
  pacientes?: PacienteData;
  fecha_hora: string;
  duracion_min: number;
  tipo: string;
  modalidad?: string;
  motivo?: string;
  notas?: string;
  meet_link?: string;
  google_event_id?: string;
  zoom_meeting_id?: string;
  zoom_password?: string;
  zoom_join_url?: string;
  estado?: string;
  sesion?: string;
}

interface Props {
  turno: TurnoData;
  onNavigate: (modulo: string, pacienteId?: string) => void;
  onSelectPaciente: (pacienteId: string) => void;
  onActualizarEstado?: (turnoId: string, nuevoEstado: string) => void;
  onEliminarTurno?: (turnoId: string) => void;
  onReprogramar?: (turno: any) => void;
  onEditarTurno?: (turno: TurnoData) => void;
  onZoom?: (turno: TurnoData) => void;
  onIngresarVideoconferencia?: (turno: TurnoData) => void;
}

export default function TargetPacienteCard({
  turno,
  onNavigate,
  onSelectPaciente,
  onActualizarEstado,
  onEliminarTurno,
  onReprogramar,
  onEditarTurno,
  onZoom,
  onIngresarVideoconferencia,
}: Props) {
  const paciente = turno.pacientes;
  const pId = turno.paciente_id || paciente?.id;
  const esVirtual = turno.modalidad?.toUpperCase() === 'VIRTUAL' || Boolean(turno.meet_link);
  const lugar = lugarTurno(turno);
  const estilo = estiloLugar(lugar);
  const iniciales = (paciente?.nombre_completo || '').trim().split(/\s+/).filter(Boolean);
  const inicialesStr = iniciales.length
    ? ((iniciales[0][0] || '') + (iniciales.length > 1 ? iniciales[iniciales.length - 1][0] : '')).toUpperCase()
    : 'PA';
  const canto = esCanto(turno);
  const pendiente = sinConfirmar(turno);
  // Las notas de importación (origen, obra social, texto original) no son notas clínicas.
  const notasVisibles = (turno.notas || '')
    .split('\n').filter(l => l.trim() && !/^Importado de la (agenda de Fonoar|planilla de alumnos)/.test(l.trim()))
    .join('\n');

  const fechaObj = new Date(turno.fecha_hora);
  const horaStr = fechaObj.toLocaleTimeString('es-AR', { hour: '2-digit', minute: '2-digit' });
  const fechaStr = fechaObj.toLocaleDateString('es-AR', { weekday: 'short', day: 'numeric', month: 'short' });

  const handleAction = (modulo: string) => {
    if (pId) {
      onSelectPaciente(pId);
      onNavigate(modulo, pId);
    }
  };

  return (
    <div className="bg-white/80 dark:bg-white/[0.04] backdrop-blur-xl rounded-2xl border border-gray-200 dark:border-white/10 border-l-4 p-4 shadow-sm hover:shadow-md transition-all"
      style={{ borderLeftColor: estilo.color }}>
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-gray-100 dark:border-white/5 pb-3">
        <div className="flex items-center gap-3">
          <div className={`w-11 h-11 shrink-0 rounded-xl flex items-center justify-center font-black text-sm ${estilo.avatar}`}>
            {inicialesStr}
          </div>
          <div className="min-w-0">
            <h4 className="font-semibold text-base sm:text-lg leading-snug text-gray-900 dark:text-white">
              {paciente?.nombre_completo || 'Paciente sin registrar'}
            </h4>
            <div className="flex flex-wrap items-center gap-1.5 mt-1">
              <LugarBadge lugar={lugar} corto />
              {!canto && turno.sesion && (
                <span className="text-[10px] font-bold px-2 py-0.5 rounded-full tracking-wider bg-amber-100 text-amber-800 dark:bg-amber-950/50 dark:text-amber-300 border border-amber-300 dark:border-amber-800"
                  title="Número de sesión del tratamiento (la evaluación va aparte; faltas y cancelaciones no cuentan)">
                  {turno.sesion}
                </span>
              )}
            </div>
            <p className="text-xs text-gray-500 dark:text-gray-400 flex flex-wrap items-center gap-x-2 mt-1">
              <span>{turno.motivo || turno.tipo || 'Consulta Vocal'}</span>
              {!canto && <span>• {esVirtual ? 'Videollamada' : 'Presencial'}</span>}
              {paciente?.obra_social && <span>• {paciente.obra_social}</span>}
              {paciente?.dni && !String(paciente.dni).startsWith('SD-') && <span>• DNI {paciente.dni}</span>}
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2 text-right">
          <div className="text-xs">
            <span className="font-bold text-gray-900 dark:text-white block">{horaStr} hs</span>
            <span className="text-[11px] text-gray-500 dark:text-gray-400 capitalize">{fechaStr} ({turno.duracion_min}m)</span>
          </div>
        </div>
      </div>

      {/* Meet Link Button (si es virtual con Google Meet) */}
      {esVirtual && turno.meet_link && (
        <div className="mt-3 p-2.5 rounded-xl bg-emerald-500/10 border border-emerald-500/30 flex items-center justify-between gap-2">
          <div className="flex items-center gap-2 min-w-0">
            <Video size={16} className="text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span className="text-xs font-semibold text-emerald-800 dark:text-emerald-300 truncate">
              Google Meet Generado
            </span>
          </div>
          <a
            href={turno.meet_link}
            target="_blank"
            rel="noopener noreferrer"
            className="px-3 py-1 bg-emerald-600 hover:bg-emerald-500 text-white rounded-lg text-xs font-bold flex items-center gap-1 shadow-sm shrink-0"
          >
            <span>Unirse</span>
            <ExternalLink size={12} />
          </a>
        </div>
      )}

      {/* Zoom Teleconsulta (audio profesional) */}
      <div className="mt-3 flex items-center gap-2">
        {turno.zoom_join_url ? (
          <a
            href={turno.zoom_join_url}
            target="_blank"
            rel="noopener noreferrer"
            className="flex-1 px-3 py-2 rounded-xl bg-blue-600 hover:bg-blue-500 text-white text-xs font-bold flex items-center justify-center gap-2 shadow-sm"
          >
            <Video size={14} /> Unirse por Zoom
          </a>
        ) : (
          onZoom && (
            <button
              onClick={() => onZoom(turno)}
              className="flex-1 px-3 py-2 rounded-xl bg-blue-500/10 hover:bg-blue-500/20 border border-blue-500/30 text-blue-700 dark:text-blue-300 text-xs font-bold flex items-center justify-center gap-2 transition-all"
              title="Crear sala Zoom con audio profesional (sin filtros)"
            >
              <Video size={14} /> Crear sala Zoom
            </button>
          )
        )}
        {onZoom && turno.zoom_join_url && (
          <button
            onClick={() => onZoom(turno)}
            className="px-3 py-2 rounded-xl border border-blue-500/30 text-blue-700 dark:text-blue-300 text-xs font-bold hover:bg-blue-500/10 transition-all"
            title="Abrir panel de teleconsulta (guía de audio, notas)"
          >
            Panel
          </button>
        )}
      </div>

      {/* Ingresar a videoconferencia integrada */}
      {onIngresarVideoconferencia && (
        <button
          onClick={() => onIngresarVideoconferencia(turno)}
          className="mt-2 w-full px-3 py-2.5 rounded-xl bg-gradient-to-r from-indigo-600 to-purple-600 hover:from-indigo-500 hover:to-purple-500 text-white text-xs font-bold flex items-center justify-center gap-2 shadow-md shadow-indigo-600/25 transition-all"
        >
          <Video size={14} /> Ingresar a videoconferencia
        </button>
      )}

      {/* Patient info contact */}
      {(paciente?.telefono || paciente?.email) && (
        <div className="mt-2.5 flex flex-wrap items-center gap-3 text-xs text-gray-500 dark:text-gray-400">
          {paciente.telefono && (
            <span className="flex items-center gap-1">
              <Phone size={12} /> {paciente.telefono}
            </span>
          )}
          {paciente.email && (
            <span className="flex items-center gap-1">
              <Mail size={12} /> {paciente.email}
            </span>
          )}
        </div>
      )}

      {notasVisibles && (
        <p className="mt-2 text-xs text-gray-600 dark:text-gray-400 italic bg-gray-50 dark:bg-white/[0.02] p-2 rounded-lg whitespace-pre-line">
          {notasVisibles}
        </p>
      )}

      {/* El turno ya terminó: dejar sentado si vino (cuenta para el número de sesión). */}
      {pendiente && onActualizarEstado && (
        <div className="mt-2 p-2 rounded-xl bg-amber-500/10 border border-amber-500/30 flex flex-wrap items-center gap-2">
          <span className="text-[11px] font-semibold text-amber-800 dark:text-amber-300 flex-1 min-w-[8rem]">
            ¿{canto ? 'Vino a la clase' : 'Vino a la sesión'}?
          </span>
          <button onClick={() => onActualizarEstado(turno.id, 'completado')}
            className="px-2.5 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-bold">✅ Vino</button>
          <button onClick={() => onActualizarEstado(turno.id, 'no_asistio')}
            className="px-2.5 py-1 rounded-lg bg-red-600 hover:bg-red-500 text-white text-[11px] font-bold">❌ Faltó</button>
          <button onClick={() => onActualizarEstado(turno.id, 'cancelado')}
            className="px-2.5 py-1 rounded-lg bg-gray-500 hover:bg-gray-400 text-white text-[11px] font-bold">🚫 Canceló</button>
        </div>
      )}

      {/* Clinical Action Buttons: Anamnesis, Escalas, Praat, Cuadernillo */}
      <div className="mt-3 pt-3 border-t border-gray-100 dark:border-white/5 flex flex-wrap items-center justify-between gap-2">
        {canto ? (
          <button
            onClick={() => handleAction('canto')}
            className="px-2.5 py-1 rounded-lg bg-pink-50 dark:bg-pink-950/40 hover:bg-pink-100 text-pink-700 dark:text-pink-300 text-xs font-semibold flex items-center gap-1 border border-pink-200 dark:border-pink-800/40 transition-colors"
            title="Abrir el alumno en la sección Canto (repertorio, rutina, bitácora)"
          >
            <Mic size={12} /> Abrir en Canto
          </button>
        ) : (
        <div className="flex items-center gap-1">
          <button
            onClick={() => handleAction('anamnesis')}
            className="px-2.5 py-1 rounded-lg bg-indigo-50 dark:bg-indigo-950/40 hover:bg-indigo-100 text-indigo-700 dark:text-indigo-300 text-xs font-semibold flex items-center gap-1 border border-indigo-200 dark:border-indigo-800/40 transition-colors"
            title="Abrir Anamnesis Inteligente"
          >
            <Mic size={12} /> Anamnesis
          </button>
          <button
            onClick={() => handleAction('escalas')}
            className="px-2.5 py-1 rounded-lg bg-purple-50 dark:bg-purple-950/40 hover:bg-purple-100 text-purple-700 dark:text-purple-300 text-xs font-semibold flex items-center gap-1 border border-purple-200 dark:border-purple-800/40 transition-colors"
            title="Abrir Escalas y Riesgo Vocal"
          >
            <BarChart3 size={12} /> Escalas
          </button>
          <button
            onClick={() => handleAction('analisis')}
            className="px-2.5 py-1 rounded-lg bg-cyan-50 dark:bg-cyan-950/40 hover:bg-cyan-100 text-cyan-700 dark:text-cyan-300 text-xs font-semibold flex items-center gap-1 border border-cyan-200 dark:border-cyan-800/40 transition-colors"
            title="Abrir Análisis Bioacústico Praat"
          >
            <Activity size={12} /> Praat
          </button>
          <button
            onClick={() => handleAction('cuadernillo')}
            className="px-2.5 py-1 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 hover:bg-emerald-100 text-emerald-700 dark:text-emerald-300 text-xs font-semibold flex items-center gap-1 border border-emerald-200 dark:border-emerald-800/40 transition-colors"
            title="Abrir Cuadernillo Terapéutico"
          >
            <FileText size={12} /> Cuadernillo
          </button>
        </div>
        )}

        {/* State select & delete */}
        <div className="flex items-center gap-2">
          {turno.estado === 'tentativo' && onActualizarEstado && (
            <button
              onClick={() => onActualizarEstado(turno.id, 'programado')}
              className="text-[11px] font-bold text-amber-900 dark:text-amber-200 bg-amber-100 dark:bg-amber-500/20 border border-dashed border-amber-500 px-2 py-1 rounded-lg"
              title="El paciente confirmó: deja de ser tentativo"
            >
              Tentativo · Confirmar
            </button>
          )}
          {onReprogramar && ['cancelado', 'no_asistio'].includes(turno.estado) && (
            <button
              onClick={() => onReprogramar(turno)}
              className="text-[11px] font-bold text-indigo-600 dark:text-indigo-400 px-2 py-1 hover:bg-indigo-50 dark:hover:bg-indigo-950/30 rounded-lg"
              title="Darle un turno nuevo; este queda registrado como está"
            >
              Reprogramar
            </button>
          )}
          {onEditarTurno && !['cancelado', 'no_asistio'].includes(turno.estado) && (
            <button
              onClick={() => onEditarTurno(turno)}
              className="text-[11px] font-bold text-indigo-600 dark:text-indigo-400 hover:text-indigo-800 px-2 py-1 hover:bg-indigo-50 dark:hover:bg-indigo-950/30 rounded-lg transition-colors"
              title="Cambiar fecha, hora o modalidad, y sincronizar con Google"
            >
              Editar / reprogramar
            </button>
          )}
          {onActualizarEstado && (
            <select
              value={turno.estado || 'programado'}
              onChange={e => onActualizarEstado(turno.id, e.target.value)}
              className="text-[11px] font-semibold bg-gray-50 dark:bg-gray-800 border border-gray-200 dark:border-gray-700 rounded-lg px-2 py-1 text-gray-700 dark:text-gray-300 focus:outline-none"
            >
              <option value="programado">Programado</option>
              <option value="confirmado">Confirmado</option>
              <option value="tentativo">Tentativo</option>
              <option value="completado">Completado</option>
              <option value="cancelado">Cancelado</option>
              <option value="no_asistio">No Asistió</option>
            </select>
          )}
          {onEliminarTurno && (
            <button
              onClick={() => onEliminarTurno(turno.id)}
              className="text-xs text-red-500 hover:text-red-700 px-2 py-1 hover:bg-red-50 dark:hover:bg-red-950/30 rounded-lg transition-colors"
              title="Eliminar cita"
            >
              ×
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
